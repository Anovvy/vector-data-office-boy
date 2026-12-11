"""Geometry backend helpers, metric CRS normalization, and Z-dimension preservation."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

import shapely
from shapely import ops
from shapely.errors import GEOSException
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPoint,
    MultiPolygon,
    Point,
    Polygon,
)
from shapely.geometry.base import BaseGeometry

try:
    import pyproj

    HAS_PYPROJ = True
except ImportError:
    pyproj = None  # type: ignore[assignment]
    HAS_PYPROJ = False

try:
    from qgis.core import (
        QgsAbstractGeometry,
        QgsCoordinateReferenceSystem,
        QgsCoordinateTransform,
        QgsGeometry,
        QgsPointXY,
        QgsProject,
        QgsWkbTypes,
    )

    HAS_QGIS = True
except ImportError:
    QgsAbstractGeometry = None  # type: ignore[assignment,misc]
    QgsCoordinateReferenceSystem = None  # type: ignore[assignment,misc]
    QgsCoordinateTransform = None  # type: ignore[assignment,misc]
    QgsGeometry = None  # type: ignore[assignment,misc]
    QgsPointXY = None  # type: ignore[assignment,misc]
    QgsProject = None  # type: ignore[assignment,misc]
    QgsWkbTypes = None  # type: ignore[assignment,misc]
    HAS_QGIS = False

_VALIDITY_COORD_RE = re.compile(
    r"\[\s*([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)[,\s]+([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*\]"
)

_OID_CANDIDATE_KEYS: tuple[str, ...] = (
    "OBJECTID",
    "objectid",
    "OID",
    "oid",
    "ID",
    "id",
    "FID",
    "fid",
)


def _identity_xy(x: Any, y: Any) -> tuple[Any, Any]:
    return x, y


@dataclass
class MetricCrsContext:
    """Bidirectional transformation bridge between layer CRS and metric planar CRS."""

    source_crs_wkt: str
    metric_crs_wkt: str
    is_geographic: bool
    was_reprojected: bool
    _forward_fn: Callable[[Any, Any], tuple[Any, Any]] = _identity_xy
    _inverse_fn: Callable[[Any, Any], tuple[Any, Any]] = _identity_xy

    def to_metric(self, geom: BaseGeometry) -> BaseGeometry:
        """Transform a 2D geometry from source CRS into metric planar CRS."""
        if not self.was_reprojected or geom is None or geom.is_empty:
            return geom
        return ops.transform(self._forward_fn, geom)

    def to_source(self, geom: BaseGeometry) -> BaseGeometry:
        """Transform a 2D geometry from metric planar CRS back to source CRS."""
        if not self.was_reprojected or geom is None or geom.is_empty:
            return geom
        return ops.transform(self._inverse_fn, geom)

    def transform_point_to_metric(self, x: float, y: float) -> tuple[float, float]:
        """Transform a single coordinate pair to metric CRS."""
        if not self.was_reprojected:
            return float(x), float(y)
        mx, my = self._forward_fn(float(x), float(y))
        return float(mx), float(my)

    def transform_point_to_source(self, x: float, y: float) -> tuple[float, float]:
        """Transform a single coordinate pair back to source CRS."""
        if not self.was_reprojected:
            return float(x), float(y)
        sx, sy = self._inverse_fn(float(x), float(y))
        return float(sx), float(sy)


def _utm_epsg_from_lon_lat(lon: float, lat: float) -> int:
    clamped_lon = max(-180.0, min(179.999999, float(lon)))
    clamped_lat = max(-80.0, min(84.0, float(lat)))
    zone = int((clamped_lon + 180.0) // 6.0) + 1
    zone = max(1, min(60, zone))
    return (32600 + zone) if clamped_lat >= 0.0 else (32700 + zone)


def _representative_lon_lat(
    geoms: list[BaseGeometry],
    to_wgs84: Callable[[Any, Any], tuple[Any, Any]] | None = None,
) -> tuple[float, float]:
    xs: list[float] = []
    ys: list[float] = []
    for geom in geoms:
        if geom is None or geom.is_empty:
            continue
        minx, miny, maxx, maxy = geom.bounds
        if math.isfinite(minx) and math.isfinite(miny) and math.isfinite(maxx) and math.isfinite(maxy):
            xs.append(0.5 * (minx + maxx))
            ys.append(0.5 * (miny + maxy))
    if not xs:
        return 0.0, 0.0
    cx = sum(xs) / len(xs)
    cy = sum(ys) / len(ys)
    if to_wgs84 is not None:
        lon, lat = to_wgs84(cx, cy)
        return float(lon), float(lat)
    return float(cx), float(cy)


def _is_projected_in_meters(crs: Any) -> bool:
    if not crs.is_projected:
        return False
    axis_info = getattr(crs, "axis_info", None)
    if not axis_info:
        return True
    factor = getattr(axis_info[0], "unit_conversion_factor", 1.0)
    return abs(float(factor) - 1.0) < 1e-6


def build_metric_context(crs_wkt: str, geoms: list[BaseGeometry]) -> MetricCrsContext:
    """Build a metric CRS context, projecting degree or non-meter layers to UTM."""
    clean_wkt = (crs_wkt or "").strip()
    if not clean_wkt:
        return MetricCrsContext(
            source_crs_wkt="",
            metric_crs_wkt="",
            is_geographic=False,
            was_reprojected=False,
        )

    if HAS_PYPROJ and pyproj is not None:
        try:
            src_crs = pyproj.CRS.from_user_input(clean_wkt)
        except Exception:
            src_crs = None
        if src_crs is not None:
            if _is_projected_in_meters(src_crs):
                return MetricCrsContext(
                    source_crs_wkt=clean_wkt,
                    metric_crs_wkt=clean_wkt,
                    is_geographic=False,
                    was_reprojected=False,
                )
            wgs84 = pyproj.CRS.from_epsg(4326)
            to_wgs_fn = None
            if not src_crs.is_geographic:
                to_wgs = pyproj.Transformer.from_crs(src_crs, wgs84, always_xy=True)
                to_wgs_fn = to_wgs.transform
            lon, lat = _representative_lon_lat(geoms, to_wgs_fn)
            utm_epsg = _utm_epsg_from_lon_lat(lon, lat)
            utm_crs = pyproj.CRS.from_epsg(utm_epsg)
            forward = pyproj.Transformer.from_crs(src_crs, utm_crs, always_xy=True)
            inverse = pyproj.Transformer.from_crs(utm_crs, src_crs, always_xy=True)
            return MetricCrsContext(
                source_crs_wkt=clean_wkt,
                metric_crs_wkt=utm_crs.to_wkt(),
                is_geographic=bool(src_crs.is_geographic),
                was_reprojected=True,
                _forward_fn=forward.transform,
                _inverse_fn=inverse.transform,
            )

    if HAS_QGIS and QgsCoordinateReferenceSystem is not None:
        src_qgis = QgsCoordinateReferenceSystem()
        if src_qgis.createFromWkt(clean_wkt) or src_qgis.createFromUserInput(clean_wkt):
            is_geo = bool(src_qgis.isGeographic())
            if not is_geo:
                return MetricCrsContext(
                    source_crs_wkt=clean_wkt,
                    metric_crs_wkt=clean_wkt,
                    is_geographic=False,
                    was_reprojected=False,
                )
            lon, lat = _representative_lon_lat(geoms)
            utm_epsg = _utm_epsg_from_lon_lat(lon, lat)
            utm_qgis = QgsCoordinateReferenceSystem.fromEpsgId(utm_epsg)
            ctx_inst = QgsProject.instance().transformContext()
            fwd_tx = QgsCoordinateTransform(src_qgis, utm_qgis, ctx_inst)
            inv_tx = QgsCoordinateTransform(utm_qgis, src_qgis, ctx_inst)

            def _qgs_transform(tx: Any, x: Any, y: Any) -> tuple[Any, Any]:
                if isinstance(x, (int, float)):
                    pt = tx.transform(QgsPointXY(float(x), float(y)))
                    return float(pt.x()), float(pt.y())
                out_x: list[float] = []
                out_y: list[float] = []
                for xi, yi in zip(x, y, strict=False):
                    pt = tx.transform(QgsPointXY(float(xi), float(yi)))
                    out_x.append(float(pt.x()))
                    out_y.append(float(pt.y()))
                return out_x, out_y

            return MetricCrsContext(
                source_crs_wkt=clean_wkt,
                metric_crs_wkt=utm_qgis.toWkt(),
                is_geographic=True,
                was_reprojected=True,
                _forward_fn=lambda x, y: _qgs_transform(fwd_tx, x, y),
                _inverse_fn=lambda x, y: _qgs_transform(inv_tx, x, y),
            )

    return MetricCrsContext(
        source_crs_wkt=clean_wkt,
        metric_crs_wkt=clean_wkt,
        is_geographic=False,
        was_reprojected=False,
    )


_EMPTY_FACTORY_MAP: dict[str, Callable[[], BaseGeometry]] = {
    "Point": Point,
    "MultiPoint": MultiPoint,
    "Line": LineString,
    "LineString": LineString,
    "MultiLineString": MultiLineString,
    "Polygon": Polygon,
    "MultiPolygon": MultiPolygon,
    "GeometryCollection": GeometryCollection,
}


def empty_geometry_for(
    geom_or_family: BaseGeometry | str | None,
    default_family: str = "Polygon",
) -> BaseGeometry:
    """Return an empty Shapely geometry matching the requested family."""
    if isinstance(geom_or_family, BaseGeometry):
        factory = _EMPTY_FACTORY_MAP.get(geom_or_family.geom_type)
        if factory is not None:
            return factory()
    elif isinstance(geom_or_family, str) and geom_or_family:
        factory = _EMPTY_FACTORY_MAP.get(geom_or_family)
        if factory is not None:
            return factory()
    fallback_factory = _EMPTY_FACTORY_MAP.get(default_family, Polygon)
    return fallback_factory()


def to_2d(
    geom: BaseGeometry | None,
    empty_fallback: str | None = None,
) -> BaseGeometry:
    """Strip any Z coordinates from a Shapely geometry across all vector families."""
    if geom is None:
        return empty_geometry_for(empty_fallback, default_family="Polygon")
    if geom.is_empty:
        if empty_fallback is not None:
            return empty_geometry_for(empty_fallback, default_family="Polygon")
        if geom.geom_type in (
            "Point",
            "MultiPoint",
            "LineString",
            "MultiLineString",
            "Polygon",
            "MultiPolygon",
        ):
            return empty_geometry_for(geom, default_family="Polygon")
        return Polygon()
    if not geom.has_z:
        return geom
    if hasattr(shapely, "force_2d"):
        return shapely.force_2d(geom)
    return ops.transform(lambda x, y, *_z: (x, y), geom)


def _reference_z_lookup(reference_geom: BaseGeometry | None) -> tuple[dict[tuple[float, float], float], float]:
    if reference_geom is None or reference_geom.is_empty or not reference_geom.has_z:
        return {}, 0.0
    coords = shapely.get_coordinates(reference_geom, include_z=True)
    if len(coords) == 0:
        return {}, 0.0
    z_vals = coords[:, 2]
    if float(z_vals.min()) == 0.0 and float(z_vals.max()) == 0.0:
        return {}, 0.0
    lookup: dict[tuple[float, float], float] = {}
    for row in coords:
        z_val = float(row[2]) if math.isfinite(float(row[2])) else 0.0
        lookup[(round(float(row[0]), 6), round(float(row[1]), 6))] = z_val
    finite_zs = [float(v) for v in z_vals if math.isfinite(float(v))]
    default_z = (sum(finite_zs) / len(finite_zs)) if finite_zs else 0.0
    return lookup, default_z


def restore_z(
    geom: BaseGeometry | None,
    has_z: bool,
    default_z: float = 0.0,
    reference_geom: BaseGeometry | None = None,
    empty_fallback: str | None = None,
) -> BaseGeometry:
    """Preserve or restore Z dimension across Point, Line, and Polygon geometries."""
    if geom is None or geom.is_empty:
        if geom is not None and geom.is_empty and empty_fallback is None:
            base = empty_geometry_for(geom, default_family="Polygon")
        else:
            base = empty_geometry_for(
                empty_fallback if empty_fallback is not None else reference_geom,
                default_family="Polygon",
            )
        if has_z and hasattr(shapely, "force_3d"):
            return shapely.force_3d(base, z=default_z)
        return base

    geom_2d = to_2d(geom, empty_fallback=empty_fallback)
    if not has_z:
        return geom_2d

    lookup, ref_default = _reference_z_lookup(reference_geom)
    if not lookup:
        z_fill = ref_default if reference_geom is not None else default_z
        if hasattr(shapely, "force_3d"):
            return shapely.force_3d(geom_2d, z=z_fill)
        return ops.transform(lambda x, y: (x, y, z_fill), geom_2d)

    def _apply_z(x: Any, y: Any) -> tuple[Any, Any, Any]:
        if isinstance(x, (int, float)):
            return x, y, lookup.get((round(float(x), 6), round(float(y), 6)), ref_default)
        zs = [
            lookup.get((round(float(xi), 6), round(float(yi), 6)), ref_default)
            for xi, yi in zip(x, y, strict=False)
        ]
        return x, y, zs

    return ops.transform(_apply_z, geom_2d)


def to_qgs_wkb_type(wkb_type: int | Any) -> Any:
    """Normalize an integer or enum WKB type into QgsWkbTypes.Type for Qt6 PyQGIS."""
    if not HAS_QGIS or QgsWkbTypes is None or wkb_type is None:
        return None
    if isinstance(wkb_type, QgsWkbTypes.Type):
        return wkb_type
    return QgsWkbTypes.Type(int(wkb_type))


def is_curved_qgs_geometry(qgs_geom: Any) -> bool:
    """Return True if a QgsGeometry stores curved circular/compound primitives."""
    if not HAS_QGIS or QgsWkbTypes is None or qgs_geom is None:
        return False
    if hasattr(qgs_geom, "isNull") and qgs_geom.isNull():
        return False
    if hasattr(qgs_geom, "isEmpty") and qgs_geom.isEmpty():
        return False
    return bool(QgsWkbTypes.isCurvedType(qgs_geom.wkbType()))


def _empty_shapely_from_qgs_geometry(qgs_geom: Any) -> BaseGeometry:
    if HAS_QGIS and QgsWkbTypes is not None and qgs_geom is not None and hasattr(qgs_geom, "type"):
        gtype = qgs_geom.type()
        if gtype == QgsWkbTypes.GeometryType.PointGeometry:
            return Point()
        if gtype == QgsWkbTypes.GeometryType.LineGeometry:
            return LineString()
    return Polygon()


def segmentize_qgs_geometry(
    qgs_geom: Any,
    chord_tol_m: float = 0.005,
    is_geographic: bool = False,
) -> BaseGeometry:
    """Convert a QgsGeometry to Shapely, segmentizing true curves at high precision."""
    if not HAS_QGIS or QgsAbstractGeometry is None or QgsGeometry is None or QgsWkbTypes is None:
        raise RuntimeError("PyQGIS (qgis.core) is required to segmentize QgsGeometry objects.")

    if (
        qgs_geom is None
        or (hasattr(qgs_geom, "isNull") and qgs_geom.isNull())
        or (hasattr(qgs_geom, "isEmpty") and qgs_geom.isEmpty())
    ):
        return _empty_shapely_from_qgs_geometry(qgs_geom)

    if is_curved_qgs_geometry(qgs_geom):
        tol = max(1e-7, float(chord_tol_m))
        if is_geographic:
            tol = tol / 111320.0
        abstract = qgs_geom.constGet()
        seg_abstract = (
            abstract.segmentize(
                tol,
                QgsAbstractGeometry.SegmentationToleranceType.MaximumDifference,
            )
            if abstract is not None
            else None
        )
        seg_geom = QgsGeometry(seg_abstract) if seg_abstract is not None else qgs_geom
        wkb_bytes = bytes(seg_geom.asWkb())
    else:
        wkb_bytes = bytes(qgs_geom.asWkb())

    return shapely.from_wkb(wkb_bytes) if wkb_bytes else _empty_shapely_from_qgs_geometry(qgs_geom)


def qgs_geometry_from_shapely(
    geom: BaseGeometry | None,
    target_wkb_type: int | None = None,
    preserve_curve_type: bool = True,
) -> Any:
    """Build a QgsGeometry from a Shapely geometry with Z and curve-type coercion."""
    if not HAS_QGIS or QgsGeometry is None or QgsWkbTypes is None:
        raise RuntimeError("PyQGIS (qgis.core) is required to construct QgsGeometry objects.")

    if geom is None or geom.is_empty:
        return QgsGeometry()

    wkb_enum = to_qgs_wkb_type(target_wkb_type)
    working_geom = geom
    if wkb_enum is not None:
        if QgsWkbTypes.isMultiType(wkb_enum):
            if working_geom.geom_type == "Point":
                working_geom = MultiPoint([working_geom])
            elif working_geom.geom_type == "LineString":
                working_geom = MultiLineString([working_geom])
            elif working_geom.geom_type == "Polygon":
                working_geom = MultiPolygon([working_geom])
        elif working_geom.geom_type in ("MultiPoint", "MultiLineString", "MultiPolygon"):
            parts = list(working_geom.geoms)
            if len(parts) == 1:
                working_geom = parts[0]
        if QgsWkbTypes.hasZ(wkb_enum) and not working_geom.has_z:
            working_geom = restore_z(working_geom, has_z=True)

    linear_qgs = QgsGeometry()
    linear_qgs.fromWkb(working_geom.wkb)
    if wkb_enum is None or linear_qgs.isNull() or linear_qgs.isEmpty():
        return linear_qgs

    qgs_geom = QgsGeometry(linear_qgs)
    target_is_curved = bool(QgsWkbTypes.isCurvedType(wkb_enum))
    if preserve_curve_type and target_is_curved:
        abstract = qgs_geom.constGet()
        if abstract is not None:
            curved_abstract = abstract.toCurveType()
            if curved_abstract is not None:
                curved_candidate = QgsGeometry(curved_abstract)
                if not curved_candidate.isNull() and not curved_candidate.isEmpty():
                    qgs_geom = curved_candidate

    target_family = QgsWkbTypes.geometryType(wkb_enum)
    current_family = QgsWkbTypes.geometryType(qgs_geom.wkbType())
    if qgs_geom.wkbType() != wkb_enum and current_family == target_family:
        try:
            coerced = qgs_geom.coerceToType(wkb_enum)
        except Exception:
            coerced = []
        if len(coerced) == 1:
            candidate = coerced[0]
            if (
                candidate is not None
                and not candidate.isNull()
                and not candidate.isEmpty()
                and QgsWkbTypes.geometryType(candidate.wkbType()) == target_family
            ):
                if (
                    preserve_curve_type
                    and target_is_curved
                    and not QgsWkbTypes.isCurvedType(candidate.wkbType())
                    and candidate.constGet() is not None
                ):
                    rec_curved = candidate.constGet().toCurveType()
                    if rec_curved is not None:
                        rec_geom = QgsGeometry(rec_curved)
                        if not rec_geom.isNull() and not rec_geom.isEmpty():
                            candidate = rec_geom
                return candidate

    return qgs_geom


def _collect_polygons(geom: BaseGeometry, out: list[Polygon], min_area: float) -> None:
    if geom is None or geom.is_empty:
        return
    gtype = geom.geom_type
    if gtype == "Polygon":
        if geom.area > min_area and geom.area > 0.0:
            out.append(geom)
    elif gtype in ("MultiPolygon", "GeometryCollection"):
        for sub in geom.geoms:
            _collect_polygons(sub, out, min_area)


def extract_polygonal(geom: BaseGeometry | None, min_area: float = 0.0) -> BaseGeometry:
    """Extract only valid polygonal components, discarding points and lines."""
    if geom is None or geom.is_empty:
        return Polygon()
    parts: list[Polygon] = []
    _collect_polygons(geom, parts, min_area)
    if not parts:
        return Polygon()
    if len(parts) == 1:
        return parts[0]
    mp = MultiPolygon(parts)
    if mp.is_valid:
        return mp
    merged = safe_unary_union(parts)
    merged_parts: list[Polygon] = []
    _collect_polygons(merged, merged_parts, min_area)
    if not merged_parts:
        return Polygon()
    return merged_parts[0] if len(merged_parts) == 1 else MultiPolygon(merged_parts)


def _make_valid_compat(geom_2d: BaseGeometry) -> BaseGeometry:
    """Invoke shapely.make_valid with structure method and Shapely 2.0 compatibility."""
    try:
        return shapely.make_valid(geom_2d, method="structure")
    except TypeError:
        return shapely.make_valid(geom_2d)


def safe_make_valid(geom: BaseGeometry | None, min_area: float = 0.0) -> BaseGeometry:
    """Repair invalid polygon geometries via structure-preserving make_valid."""
    if geom is None or geom.is_empty:
        return Polygon()
    geom_2d = to_2d(geom)
    if geom_2d.is_valid:
        return extract_polygonal(geom_2d, min_area=min_area)

    repaired: BaseGeometry
    try:
        repaired = _make_valid_compat(geom_2d)
    except Exception:
        try:
            repaired = geom_2d.buffer(0.0)
        except GEOSException:
            return Polygon()

    poly = extract_polygonal(repaired, min_area=min_area)
    if not poly.is_empty and not poly.is_valid:
        poly = extract_polygonal(poly.buffer(0.0), min_area=min_area)
    return poly


_OVERLAY_PRECISION_GRID_SIZES: tuple[float, ...] = (1e-8, 1e-7, 1e-6, 1e-5, 1e-4, 1e-3)
_MAX_FALLBACK_UNION_OPS: int = 256


def _repair_for_overlay(geom: BaseGeometry | None) -> BaseGeometry:
    """Repair invalid geometry while preserving polygonal vs linear/point family."""
    if geom is None or geom.is_empty:
        return GeometryCollection()
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        return safe_make_valid(geom)
    geom_2d = to_2d(geom)
    if geom_2d.is_valid:
        return geom_2d
    try:
        return _make_valid_compat(geom_2d)
    except GEOSException:
        return GeometryCollection()


def _iter_atomic_parts(geom: BaseGeometry | None) -> list[BaseGeometry]:
    """Flatten multi-geometries and collections into non-empty atomic primitives."""
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type in ("MultiPolygon", "MultiLineString", "MultiPoint", "GeometryCollection"):
        parts: list[BaseGeometry] = []
        for sub in geom.geoms:
            parts.extend(_iter_atomic_parts(sub))
        return parts
    return [geom]


def _has_expected_dimension(orig_part: BaseGeometry, candidate: BaseGeometry | None) -> bool:
    """Check that a quantized or buffered atomic part retains its geometry family."""
    if candidate is None or candidate.is_empty:
        return False
    if orig_part.geom_type == "Polygon":
        return not extract_polygonal(candidate).is_empty
    if orig_part.geom_type in ("LineString", "LinearRing"):
        return not extract_linear(candidate).is_empty
    return not candidate.is_empty


def _preserves_member_coverage(
    whole: BaseGeometry | None,
    member_candidates: list[BaseGeometry],
) -> bool:
    """Verify combined geometry covers every member without demanding equal part counts."""
    if whole is None or whole.is_empty:
        return False
    for member in member_candidates:
        try:
            if not whole.covers(member):
                return False
        except GEOSException:
            return False
    return True


def _repair_preserving_components(geom: BaseGeometry) -> BaseGeometry | None:
    """Repair invalid geometry only if every atomic member retains its geometry dimension."""
    geom_2d = to_2d(geom)
    if geom_2d.is_empty:
        return None
    if geom_2d.is_valid:
        return geom_2d
    parts = _iter_atomic_parts(geom_2d)
    if not parts:
        return None
    repaired_parts = [_repair_for_overlay(part) for part in parts]
    if not all(
        _has_expected_dimension(part, rp)
        for part, rp in zip(parts, repaired_parts, strict=False)
    ):
        return None
    repaired = _repair_for_overlay(geom_2d)
    if not _preserves_member_coverage(repaired, repaired_parts):
        return None
    return repaired


def _quantize_for_overlay(geom: BaseGeometry, grid_size: float) -> BaseGeometry | None:
    """Snap coordinates onto a precision grid, returning None if GEOS fails or collapses."""
    if geom is None or geom.is_empty:
        return None
    if hasattr(shapely, "set_precision"):
        try:
            snapped = shapely.set_precision(geom, grid_size)
        except GEOSException:
            return None
        return None if snapped.is_empty else snapped
    return geom


def _quantize_preserving_components(
    geom: BaseGeometry,
    grid_size: float,
) -> BaseGeometry | None:
    """Quantize geometry only if every non-empty atomic component survives intact."""
    parts = _iter_atomic_parts(geom)
    if not parts:
        return None
    q_parts: list[BaseGeometry] = []
    for part in parts:
        q_part = _quantize_for_overlay(part, grid_size)
        if not _has_expected_dimension(part, q_part) or q_part is None:
            return None
        q_parts.append(q_part)
    q_full = _quantize_for_overlay(geom, grid_size)
    if not _preserves_member_coverage(q_full, q_parts):
        return None
    return q_full


def _buffer_zero_preserving_components(geom: BaseGeometry) -> BaseGeometry | None:
    """Apply buffer(0) to polygonal geometries only if every member's buffered coverage survives."""
    if geom is None or geom.is_empty:
        return None
    if geom.geom_type not in ("Polygon", "MultiPolygon"):
        return geom
    parts = _iter_atomic_parts(geom)
    if not parts:
        return None
    buffered_parts: list[BaseGeometry] = []
    try:
        for part in parts:
            bp = extract_polygonal(part.buffer(0.0))
            if bp.is_empty:
                return None
            buffered_parts.append(bp)
        cleaned = extract_polygonal(geom.buffer(0.0))
    except GEOSException:
        return None
    if not _preserves_member_coverage(cleaned, buffered_parts):
        return None
    return cleaned


def _difference_preserves_uncovered(
    orig_a: BaseGeometry,
    orig_b: BaseGeometry,
    candidate: BaseGeometry,
    tol: float,
) -> bool:
    """Reject snapped/buffered difference results that erase uncovered parts or hosts."""
    a_2d = to_2d(orig_a)
    b_2d = to_2d(orig_b)
    if candidate.is_empty:
        try:
            return bool(b_2d.covers(a_2d))
        except GEOSException:
            return False

    pad = max(float(tol) * 2.0, 1e-9)
    for part in _iter_atomic_parts(a_2d):
        try:
            is_disjoint = bool(part.disjoint(b_2d))
        except GEOSException:
            return False
        if not is_disjoint:
            continue
        try:
            near = candidate.intersection(part.buffer(pad))
        except GEOSException:
            return False
        if not _has_expected_dimension(part, near):
            return False
    return True


def _run_pairwise_overlay(
    op_fn: Callable[[BaseGeometry, BaseGeometry], BaseGeometry],
    geom_a: BaseGeometry,
    geom_b: BaseGeometry,
    grid_sizes: tuple[float, ...],
    approx_validator: Callable[[BaseGeometry, float], bool] | None = None,
) -> BaseGeometry:
    try:
        return op_fn(geom_a, geom_b)
    except GEOSException as exc:
        last_exc: GEOSException = exc

    base_a = geom_a
    base_b = geom_b
    rep_a = _repair_preserving_components(geom_a)
    rep_b = _repair_preserving_components(geom_b)
    if rep_a is not None and rep_b is not None:
        base_a = rep_a
        base_b = rep_b
        try:
            return op_fn(base_a, base_b)
        except GEOSException as exc:
            last_exc = exc

    for grid_size in grid_sizes:
        qa = _quantize_preserving_components(base_a, grid_size)
        qb = _quantize_preserving_components(base_b, grid_size)
        if qa is None or qb is None:
            continue
        try:
            cand = op_fn(qa, qb)
        except GEOSException as exc:
            last_exc = exc
            continue
        if approx_validator is not None and not approx_validator(cand, grid_size):
            continue
        return cand

    if base_a.geom_type in ("Polygon", "MultiPolygon") or base_b.geom_type in (
        "Polygon",
        "MultiPolygon",
    ):
        buf_a = _buffer_zero_preserving_components(base_a)
        buf_b = _buffer_zero_preserving_components(base_b)
        if buf_a is not None and buf_b is not None:
            try:
                cand = op_fn(buf_a, buf_b)
            except GEOSException as exc:
                last_exc = exc
            else:
                if approx_validator is None or approx_validator(cand, 1e-9):
                    return cand

    raise last_exc


def safe_intersection(
    geom_a: BaseGeometry | None,
    geom_b: BaseGeometry | None,
    grid_sizes: tuple[float, ...] = _OVERLAY_PRECISION_GRID_SIZES,
) -> BaseGeometry:
    """Compute intersection with progressive GEOS TopologyException recovery."""
    if geom_a is None or geom_b is None or geom_a.is_empty or geom_b.is_empty:
        return GeometryCollection()
    return _run_pairwise_overlay(
        op_fn=lambda a, b: a.intersection(b),
        geom_a=geom_a,
        geom_b=geom_b,
        grid_sizes=grid_sizes,
    )


def safe_difference(
    geom_a: BaseGeometry | None,
    geom_b: BaseGeometry | None,
    grid_sizes: tuple[float, ...] = _OVERLAY_PRECISION_GRID_SIZES,
) -> BaseGeometry:
    """Compute difference with progressive GEOS TopologyException recovery."""
    if geom_a is None or geom_a.is_empty:
        return GeometryCollection()
    if geom_b is None or geom_b.is_empty:
        return geom_a
    return _run_pairwise_overlay(
        op_fn=lambda a, b: a.difference(b),
        geom_a=geom_a,
        geom_b=geom_b,
        grid_sizes=grid_sizes,
        approx_validator=lambda cand, tol: _difference_preserves_uncovered(
            geom_a, geom_b, cand, tol
        ),
    )


def _union_pair_with_grid(
    acc: BaseGeometry,
    item: BaseGeometry,
    grid_sizes: tuple[float, ...],
) -> BaseGeometry:
    try:
        return ops.unary_union([acc, item])
    except GEOSException as exc:
        last_exc: GEOSException = exc

    for grid_size in grid_sizes:
        qa = _quantize_preserving_components(acc, grid_size)
        qi = _quantize_preserving_components(item, grid_size)
        if qa is None or qi is None:
            continue
        try:
            return ops.unary_union([qa, qi])
        except GEOSException as exc:
            last_exc = exc

    if acc.geom_type in ("Polygon", "MultiPolygon") or item.geom_type in (
        "Polygon",
        "MultiPolygon",
    ):
        buf_a = _buffer_zero_preserving_components(acc)
        buf_i = _buffer_zero_preserving_components(item)
        if buf_a is not None and buf_i is not None:
            try:
                return ops.unary_union([buf_a, buf_i])
            except GEOSException as exc:
                last_exc = exc

    raise last_exc


def _balanced_unary_union(
    geoms: list[BaseGeometry],
    grid_sizes: tuple[float, ...],
    last_exc: GEOSException,
    max_ops: int = _MAX_FALLBACK_UNION_OPS,
) -> BaseGeometry:
    """Merge geometries via bounded balanced divide-and-conquer, propagating failures."""
    state: dict[str, Any] = {"ops": 0, "last_exc": last_exc}

    def _merge_slice(subset: list[BaseGeometry], allow_bulk: bool = True) -> BaseGeometry:
        if len(subset) == 1:
            return subset[0]
        if state["ops"] >= max_ops:
            raise state["last_exc"]
        state["ops"] += 1
        if len(subset) == 2:
            return _union_pair_with_grid(subset[0], subset[1], grid_sizes)
        if allow_bulk:
            try:
                return ops.unary_union(subset)
            except GEOSException as exc:
                state["last_exc"] = exc
        mid = len(subset) // 2
        left = _merge_slice(subset[:mid], allow_bulk=True)
        right = _merge_slice(subset[mid:], allow_bulk=True)
        return _union_pair_with_grid(left, right, grid_sizes)

    return _merge_slice(geoms, allow_bulk=False)


def safe_unary_union(
    geoms: Iterable[BaseGeometry | None],
    grid_sizes: tuple[float, ...] = _OVERLAY_PRECISION_GRID_SIZES,
) -> BaseGeometry:
    """Compute unary_union with progressive GEOS TopologyException recovery."""
    valid_geoms = [g for g in geoms if g is not None and not g.is_empty]
    if not valid_geoms:
        return GeometryCollection()
    try:
        return ops.unary_union(valid_geoms)
    except GEOSException as exc:
        last_exc: GEOSException = exc

    repaired_raw = [_repair_preserving_components(g) for g in valid_geoms]
    if all(rg is not None for rg in repaired_raw):
        working = [rg for rg in repaired_raw if rg is not None]
        try:
            return ops.unary_union(working)
        except GEOSException as exc:
            last_exc = exc
    else:
        working = valid_geoms

    for grid_size in grid_sizes:
        q_raw = [_quantize_preserving_components(g, grid_size) for g in working]
        if all(qg is not None for qg in q_raw):
            quantized = [qg for qg in q_raw if qg is not None]
            try:
                return ops.unary_union(quantized)
            except GEOSException as exc:
                last_exc = exc

    buf_raw = [_buffer_zero_preserving_components(g) for g in working]
    if all(bg is not None for bg in buf_raw):
        buffered = [bg for bg in buf_raw if bg is not None]
        try:
            return ops.unary_union(buffered)
        except GEOSException as exc:
            last_exc = exc
        if len(buffered) >= 2:
            return _balanced_unary_union(buffered, grid_sizes, last_exc=last_exc)

    if len(working) >= 2:
        return _balanced_unary_union(working, grid_sizes, last_exc=last_exc)
    raise last_exc


def polsby_popper(area_m2: float, perim_m: float) -> float:
    """Compute Polsby-Popper compactness index: 4 * pi * area / perimeter^2."""
    if area_m2 <= 0.0 or perim_m <= 0.0:
        return 0.0
    score = (4.0 * math.pi * area_m2) / (perim_m * perim_m)
    return max(0.0, min(1.0, float(score)))


def parse_validity_location(explanation: str, fallback_geom: BaseGeometry) -> tuple[float, float]:
    """Extract [x, y] error coordinates from GEOS explain_validity output."""
    match = _VALIDITY_COORD_RE.search(explanation or "")
    if match:
        return float(match.group(1)), float(match.group(2))
    if fallback_geom is not None and not fallback_geom.is_empty:
        rep = fallback_geom.representative_point()
        return float(rep.x), float(rep.y)
    return 0.0, 0.0


def _ring_spike_indices(
    pts: list[tuple[float, float]],
    max_spike_angle_deg: float,
    max_spike_arm_m: float,
) -> list[tuple[int, float, float, float]]:
    n = len(pts)
    if n < 4:
        return []
    hits: list[tuple[int, float, float, float]] = []
    for idx in range(n):
        p_prev = pts[(idx - 1) % n]
        p_curr = pts[idx]
        p_next = pts[(idx + 1) % n]
        vx1 = p_prev[0] - p_curr[0]
        vy1 = p_prev[1] - p_curr[1]
        vx2 = p_next[0] - p_curr[0]
        vy2 = p_next[1] - p_curr[1]
        len1 = math.hypot(vx1, vy1)
        len2 = math.hypot(vx2, vy2)
        if len1 == 0.0 or len2 == 0.0:
            continue
        cos_theta = max(-1.0, min(1.0, (vx1 * vx2 + vy1 * vy2) / (len1 * len2)))
        angle_deg = math.degrees(math.acos(cos_theta))
        min_arm = min(len1, len2)
        if angle_deg < max_spike_angle_deg and min_arm < max_spike_arm_m:
            hits.append((idx, float(p_curr[0]), float(p_curr[1]), float(angle_deg)))
    return hits


def find_boundary_spikes(
    geom: BaseGeometry,
    max_spike_angle_deg: float = 1.0,
    max_spike_arm_m: float = 5.0,
) -> list[tuple[float, float, float]]:
    """Detect acute boundary spike vertices across all exterior and interior rings."""
    if geom is None or geom.is_empty:
        return []
    polys: list[Polygon] = []
    _collect_polygons(geom, polys, min_area=0.0)
    spikes: list[tuple[float, float, float]] = []
    for poly in polys:
        rings = [poly.exterior, *list(poly.interiors)]
        for ring in rings:
            coords = [(float(c[0]), float(c[1])) for c in ring.coords]
            if len(coords) < 4:
                continue
            pts = coords[:-1]
            for _idx, sx, sy, angle_deg in _ring_spike_indices(
                pts, max_spike_angle_deg, max_spike_arm_m
            ):
                spikes.append((sx, sy, angle_deg))
    return spikes


def _prune_ring_coords(
    coords: list[tuple[float, float]],
    max_spike_angle_deg: float,
    max_spike_arm_m: float,
) -> list[tuple[float, float]]:
    if len(coords) < 5:
        return coords
    pts = list(coords[:-1])
    orig_area = float(Polygon([*pts, pts[0]]).area)
    for _ in range(25):
        if len(pts) < 4:
            break
        hits = _ring_spike_indices(pts, max_spike_angle_deg, max_spike_arm_m)
        if not hits:
            break
        removed = False
        for idx, _sx, _sy, _ang in hits:
            candidate = [*pts[:idx], *pts[idx + 1 :]]
            if len(candidate) < 3:
                continue
            test_poly = Polygon([*candidate, candidate[0]])
            if test_poly.is_valid and test_poly.area > 0.0:
                pts = candidate
                removed = True
                break
            repaired = safe_make_valid(test_poly, min_area=1e-4)
            if (
                repaired.geom_type == "Polygon"
                and repaired.area > 0.9 * orig_area
                and len(repaired.interiors) == 0
            ):
                new_pts = [(float(c[0]), float(c[1])) for c in repaired.exterior.coords][:-1]
                if len(new_pts) >= 3 and len(
                    _ring_spike_indices(new_pts, max_spike_angle_deg, max_spike_arm_m)
                ) < len(hits):
                    pts = new_pts
                    removed = True
                    break
        if not removed:
            break
    return [*pts, pts[0]]


def prune_boundary_spikes(
    geom: BaseGeometry,
    max_spike_angle_deg: float = 1.0,
    max_spike_arm_m: float = 5.0,
    min_part_area_m2: float = 0.0,
) -> BaseGeometry:
    """Remove acute boundary spike vertices while maintaining ring validity."""
    if geom is None or geom.is_empty:
        return Polygon()
    polys: list[Polygon] = []
    _collect_polygons(geom, polys, min_area=0.0)
    rebuilt: list[Polygon] = []
    for poly in polys:
        ext_coords = [(float(c[0]), float(c[1])) for c in poly.exterior.coords]
        new_ext = _prune_ring_coords(ext_coords, max_spike_angle_deg, max_spike_arm_m)
        new_holes: list[list[tuple[float, float]]] = []
        for interior in poly.interiors:
            hole_coords = [(float(c[0]), float(c[1])) for c in interior.coords]
            pruned_hole = _prune_ring_coords(hole_coords, max_spike_angle_deg, max_spike_arm_m)
            if len(pruned_hole) >= 4:
                new_holes.append(pruned_hole)
        candidate = Polygon(new_ext, new_holes)
        if not candidate.is_valid:
            candidate_valid = safe_make_valid(candidate, min_area=min_part_area_m2)
            _collect_polygons(candidate_valid, rebuilt, min_area=min_part_area_m2)
        elif candidate.area > min_part_area_m2:
            rebuilt.append(candidate)
    if not rebuilt:
        return Polygon()
    return rebuilt[0] if len(rebuilt) == 1 else extract_polygonal(MultiPolygon(rebuilt), min_area=min_part_area_m2)


def build_marker_polygon(x: float, y: float, radius_m: float = 5.0) -> Polygon:
    """Create a circular polygon marker centered at (x, y) in metric coordinates."""
    return Point(float(x), float(y)).buffer(float(radius_m), quad_segs=16)


def shared_boundary_length(geom_a: BaseGeometry, geom_b: BaseGeometry) -> float:
    """Measure shared boundary length with tolerance fallback for float drift."""
    if geom_a is None or geom_b is None or geom_a.is_empty or geom_b.is_empty:
        return 0.0
    exact_len = float(safe_intersection(geom_a.boundary, geom_b.boundary).length)
    if exact_len > 0.0:
        return exact_len
    return float(safe_intersection(geom_a.boundary, geom_b.buffer(1e-4)).length)


def resolve_oid_ref(attrs: dict[str, Any], fallback_fid: int) -> str:
    """Resolve human-readable object identifier string from feature attributes."""
    for key in _OID_CANDIDATE_KEYS:
        if key not in attrs:
            continue
        val = attrs[key]
        if val is None:
            continue
        if isinstance(val, float) and (math.isnan(val) or not math.isfinite(val)):
            continue
        if isinstance(val, bool):
            continue
        if isinstance(val, int):
            return str(val)
        text = str(val).strip()
        if text and text.lower() not in ("nan", "none", "null"):
            return text
    return str(fallback_fid)


def _polygon_part_count(geom: BaseGeometry) -> int:
    if geom is None or geom.is_empty:
        return 0
    if geom.geom_type == "Polygon":
        return 1
    if geom.geom_type in ("MultiPolygon", "GeometryCollection"):
        return len(geom.geoms)
    return 0


def merge_adjacent_polygons(neighbor: BaseGeometry, piece: BaseGeometry) -> BaseGeometry:
    """Union an adjacent gap or sliver piece into a neighbor, healing hairline cracks."""
    merged = extract_polygonal(safe_make_valid(safe_unary_union([neighbor, piece])))
    orig_parts = _polygon_part_count(neighbor)
    if _polygon_part_count(merged) <= orig_parts or not hasattr(shapely, "snap"):
        return merged

    dist = float(neighbor.distance(piece))
    snap_tol = max(1e-6, min(1e-3, dist * 2.0 + 1e-5))
    snapped_piece = shapely.snap(piece, neighbor, snap_tol)
    merged_piece = extract_polygonal(
        safe_make_valid(safe_unary_union([neighbor, snapped_piece]))
    )
    if not merged_piece.is_empty and _polygon_part_count(merged_piece) <= orig_parts:
        return merged_piece

    snapped_nbr = shapely.snap(neighbor, piece, snap_tol)
    merged_nbr = extract_polygonal(
        safe_make_valid(safe_unary_union([snapped_nbr, piece]))
    )
    if not merged_nbr.is_empty and _polygon_part_count(merged_nbr) <= orig_parts:
        return merged_nbr

    return merged


def _collect_lines(geom: BaseGeometry, out: list[LineString], min_length: float) -> None:
    if geom is None or geom.is_empty:
        return
    gtype = geom.geom_type
    if gtype == "LineString":
        if geom.length > min_length and geom.length > 0.0:
            out.append(geom)
    elif gtype == "LinearRing":
        line = LineString(geom.coords)
        if line.length > min_length and line.length > 0.0:
            out.append(line)
    elif gtype in ("MultiLineString", "GeometryCollection"):
        for sub in geom.geoms:
            _collect_lines(sub, out, min_length)


def extract_linear(geom: BaseGeometry | None, min_length: float = 0.0) -> BaseGeometry:
    """Extract only linear components, discarding points and polygonal areas."""
    if geom is None or geom.is_empty:
        return LineString()
    parts: list[LineString] = []
    _collect_lines(geom, parts, min_length)
    if not parts:
        return LineString()
    if len(parts) == 1:
        return parts[0]
    return MultiLineString(parts)


def _collect_points(geom: BaseGeometry, out: list[Point]) -> None:
    if geom is None or geom.is_empty:
        return
    gtype = geom.geom_type
    if gtype == "Point":
        out.append(geom)
    elif gtype in ("MultiPoint", "GeometryCollection"):
        for sub in geom.geoms:
            _collect_points(sub, out)


def extract_points(geom: BaseGeometry | None) -> BaseGeometry:
    """Extract only point components from a Shapely geometry."""
    if geom is None or geom.is_empty:
        return Point()
    parts: list[Point] = []
    _collect_points(geom, parts)
    if not parts:
        return Point()
    if len(parts) == 1:
        return parts[0]
    return MultiPoint(parts)


def vertex_interior_angle_deg(
    p_prev: tuple[float, float],
    p_curr: tuple[float, float],
    p_next: tuple[float, float],
) -> float:
    """Compute interior angle in degrees [0, 180] at p_curr between p_prev and p_next."""
    vx1 = float(p_prev[0]) - float(p_curr[0])
    vy1 = float(p_prev[1]) - float(p_curr[1])
    vx2 = float(p_next[0]) - float(p_curr[0])
    vy2 = float(p_next[1]) - float(p_curr[1])
    len1 = math.hypot(vx1, vy1)
    len2 = math.hypot(vx2, vy2)
    if len1 == 0.0 or len2 == 0.0:
        return 180.0
    cos_theta = max(-1.0, min(1.0, (vx1 * vx2 + vy1 * vy2) / (len1 * len2)))
    return float(math.degrees(math.acos(cos_theta)))


def build_marker_point(x: float, y: float) -> Point:
    """Create a Point marker geometry at (x, y)."""
    return Point(float(x), float(y))


def endpoint_key(x: float, y: float, precision: int = 6) -> tuple[float, float]:
    """Return a rounded coordinate tuple suitable for endpoint node hashing."""
    return (round(float(x), precision) + 0.0, round(float(y), precision) + 0.0)
