"""Dual-mode vector loader and atomic overwrite writer for files and live QGIS layers."""

from __future__ import annotations

import errno
import logging
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import shapely
from shapely.geometry.base import BaseGeometry

from vector_data_office_boy.core.geom_backend import (
    MetricCrsContext,
    empty_geometry_for,
    is_curved_qgs_geometry,
    qgs_geometry_from_shapely,
    restore_z,
    segmentize_qgs_geometry,
    to_2d,
    to_qgs_wkb_type,
)

logger = logging.getLogger(__name__)

try:
    import geopandas as gpd

    HAS_GEOPANDAS = True
except ImportError:
    gpd = None  # type: ignore[assignment]
    HAS_GEOPANDAS = False

try:
    import pyogrio

    HAS_PYOGRIO = True
except ImportError:
    pyogrio = None  # type: ignore[assignment]
    HAS_PYOGRIO = False

try:
    from qgis.core import NULL as QGS_NULL
    from qgis.core import (
        QgsCoordinateReferenceSystem,
        QgsFeature,
        QgsFeatureRequest,
        QgsField,
        QgsGeometry,
        QgsProject,
        QgsVectorDataProvider,
        QgsVectorLayer,
        QgsWkbTypes,
    )
    from qgis.PyQt.QtCore import QMetaType, QVariant

    HAS_QGIS = True
except ImportError:
    QGS_NULL = None  # type: ignore[assignment]
    QgsCoordinateReferenceSystem = None  # type: ignore[assignment,misc]
    QgsFeature = None  # type: ignore[assignment,misc]
    QgsFeatureRequest = None  # type: ignore[assignment,misc]
    QgsField = None  # type: ignore[assignment,misc]
    QgsGeometry = None  # type: ignore[assignment,misc]
    QgsProject = None  # type: ignore[assignment,misc]
    QgsVectorDataProvider = None  # type: ignore[assignment,misc]
    QgsVectorLayer = None  # type: ignore[assignment,misc]
    QgsWkbTypes = None  # type: ignore[assignment,misc]
    QMetaType = None  # type: ignore[assignment,misc]
    QVariant = None  # type: ignore[assignment,misc]
    HAS_QGIS = False

_DRIVER_BY_SUFFIX: dict[str, str] = {
    ".shp": "ESRI Shapefile",
    ".gpkg": "GPKG",
    ".gdb": "OpenFileGDB",
    ".geojson": "GeoJSON",
    ".json": "GeoJSON",
    ".fgb": "FlatGeobuf",
}

_READ_ONLY_DRIVERS: frozenset[str] = frozenset(
    {"CSV", "KML", "LIBKML", "GPX", "DXF", "GEORSS", "WFS", "DELIMITEDTEXT", "VIRTUAL"}
)

_STALE_SHP_INDEX_SUFFIXES: tuple[str, ...] = (".sbn", ".sbx", ".qix", ".aih", ".ain")


@dataclass
class LoadedLayerData:
    """In-memory normalized representation of an input vector layer."""

    source: Any
    is_qgis_layer: bool
    source_path: str
    layer_name: str
    crs_wkt: str
    driver: str
    encoding: str
    has_z: bool
    fids: list[int]
    field_names: list[str]
    attributes: list[dict[str, Any]]
    geometries_orig: list[BaseGeometry]
    geometries_2d: list[BaseGeometry]
    gdf: Any = None
    geometry_family: str = "Polygon"
    source_wkb_type: int | None = None
    has_curves: bool = False
    qgs_geoms_orig: list[Any] = field(default_factory=list)
    is_read_only: bool = False
    layer_uri_layername: str | None = None
    curve_chord_tol_m: float = 0.005
    selected_only: bool = False
    wrote_to_memory_layer: bool = False
    last_fallback_layer: Any = None


def _parse_vector_uri(raw_source: str) -> tuple[str, str | None]:
    parts = [part for part in (raw_source or "").split("|") if part]
    if not parts:
        return "", None
    base_path = parts[0]
    layername: str | None = None
    for part in parts[1:]:
        if "=" in part:
            key, val = part.split("=", 1)
            if key.strip().lower() == "layername" and val.strip():
                layername = val.strip()
    return base_path, layername


def _is_qgs_vector_layer(source: Any) -> bool:
    if isinstance(source, (str, Path)):
        return False
    if HAS_QGIS and QgsVectorLayer is not None and isinstance(source, QgsVectorLayer):
        return True
    return (
        hasattr(source, "dataProvider")
        and hasattr(source, "getFeatures")
        and hasattr(source, "fields")
    )


def _detect_shapefile_encoding(path: Path) -> str:
    cpg_path = path.with_suffix(".cpg")
    if cpg_path.exists():
        text = cpg_path.read_text(encoding="ascii", errors="ignore").strip()
        if text:
            return text
    return "UTF-8"


def _infer_geometry_family_from_shapely(geoms: list[BaseGeometry]) -> str:
    for geom in geoms:
        if geom is None or geom.is_empty:
            continue
        gtype = geom.geom_type
        if gtype in ("Point", "MultiPoint"):
            return "Point"
        if gtype in ("LineString", "MultiLineString", "LinearRing"):
            return "Line"
        if gtype in ("Polygon", "MultiPolygon"):
            return "Polygon"
    return "Polygon"


def _infer_geometry_family_from_qgs_layer(layer: Any) -> str | None:
    if HAS_QGIS and QgsWkbTypes is not None and hasattr(layer, "geometryType"):
        gtype = layer.geometryType()
        if gtype == QgsWkbTypes.GeometryType.PointGeometry:
            return "Point"
        if gtype == QgsWkbTypes.GeometryType.LineGeometry:
            return "Line"
        if gtype == QgsWkbTypes.GeometryType.PolygonGeometry:
            return "Polygon"
    return None


def _has_lock_files(path: Path) -> bool:
    if path.is_dir():
        return any(path.glob("*.lock"))
    parent = path.parent
    if not parent.exists():
        return False
    stem = path.stem
    return (
        any(parent.glob(f"{stem}*.sr.lock"))
        or any(parent.glob(f"{stem}*.lck"))
        or path.with_name(f"{path.name}.sr.lock").exists()
    )


def _detect_path_read_only(path_str: str, driver: str = "") -> bool:
    if driver.strip().upper() in _READ_ONLY_DRIVERS:
        return True
    if not path_str:
        return False
    path = Path(path_str)
    if not path.exists():
        return False
    if not os.access(path, os.W_OK):
        return True
    if _has_lock_files(path):
        return True
    if not path.is_dir() and not os.access(path.parent, os.W_OK):
        return True
    return False


def _detect_qgs_layer_read_only(layer: Any, source_path: str, storage_type: str) -> bool:
    if hasattr(layer, "readOnly") and callable(layer.readOnly) and layer.readOnly():
        return True
    provider = layer.dataProvider() if hasattr(layer, "dataProvider") else None
    if provider is None:
        return True
    if HAS_QGIS and QgsVectorDataProvider is not None and hasattr(provider, "capabilities"):
        caps = provider.capabilities()
        cap_enum = QgsVectorDataProvider.Capability
        can_change_geom = bool(caps & cap_enum.ChangeGeometries) or bool(
            caps & cap_enum.ChangeFeatures
        )
        can_delete_or_add = bool(caps & cap_enum.DeleteFeatures) or bool(
            caps & cap_enum.AddFeatures
        )
        if not can_change_geom or not can_delete_or_add:
            return True
    return _detect_path_read_only(source_path, storage_type)


def _load_from_qgs_layer(
    layer: Any,
    *,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
) -> LoadedLayerData:
    fields = layer.fields()
    field_names = [str(f.name()) for f in fields]
    fids: list[int] = []
    attributes: list[dict[str, Any]] = []
    geometries_orig: list[BaseGeometry] = []
    geometries_2d: list[BaseGeometry] = []
    qgs_geoms_orig: list[Any] = []

    crs_wkt = ""
    is_geographic = False
    if hasattr(layer, "crs") and layer.crs() is not None:
        crs_obj = layer.crs()
        crs_wkt = str(crs_obj.toWkt() or "")
        if hasattr(crs_obj, "isGeographic"):
            is_geographic = bool(crs_obj.isGeographic())

    source_wkb_enum = None
    source_wkb_type: int | None = None
    if hasattr(layer, "wkbType") and layer.wkbType() is not None:
        try:
            source_wkb_type = int(layer.wkbType())
            source_wkb_enum = to_qgs_wkb_type(source_wkb_type)
        except (TypeError, ValueError):
            source_wkb_type = None
            source_wkb_enum = None

    inferred_family = _infer_geometry_family_from_qgs_layer(layer)
    has_curves = bool(
        source_wkb_enum is not None
        and HAS_QGIS
        and QgsWkbTypes is not None
        and QgsWkbTypes.isCurvedType(source_wkb_enum)
    )

    req = QgsFeatureRequest() if (HAS_QGIS and QgsFeatureRequest is not None) else None
    if selected_only and hasattr(layer, "getSelectedFeatures"):
        feature_iter = (
            layer.getSelectedFeatures(req) if req is not None else layer.getSelectedFeatures()
        )
    else:
        feature_iter = layer.getFeatures(req) if req is not None else layer.getFeatures()

    for feat in feature_iter:
        fids.append(int(feat.id()))
        attrs = feat.attributes()
        row_dict: dict[str, Any] = {}
        for name, val in zip(field_names, attrs, strict=False):
            is_null = (
                val is None
                or (QGS_NULL is not None and val == QGS_NULL)
                or (hasattr(val, "isNull") and callable(val.isNull) and val.isNull())
            )
            row_dict[name] = None if is_null else val
        attributes.append(row_dict)

        raw_qgs_geom = feat.geometry()
        if HAS_QGIS and QgsGeometry is not None:
            qgs_copy = (
                QgsGeometry(raw_qgs_geom)
                if raw_qgs_geom is not None and not raw_qgs_geom.isNull()
                else QgsGeometry()
            )
        else:
            qgs_copy = raw_qgs_geom
        qgs_geoms_orig.append(qgs_copy)

        if qgs_copy is None or qgs_copy.isNull() or qgs_copy.isEmpty():
            geom = empty_geometry_for(inferred_family, default_family="Polygon")
        else:
            if is_curved_qgs_geometry(qgs_copy):
                has_curves = True
                geom = segmentize_qgs_geometry(
                    qgs_copy,
                    chord_tol_m=curve_chord_tol_m,
                    is_geographic=is_geographic,
                )
            else:
                wkb_bytes = bytes(qgs_copy.asWkb())
                geom = (
                    shapely.from_wkb(wkb_bytes)
                    if wkb_bytes
                    else empty_geometry_for(inferred_family, default_family="Polygon")
                )
        geometries_orig.append(geom)
        geometries_2d.append(to_2d(geom, empty_fallback=inferred_family))

    geometry_family = inferred_family or _infer_geometry_family_from_shapely(geometries_orig)
    has_z = any(g is not None and not g.is_empty and g.has_z for g in geometries_orig)
    if not has_z and HAS_QGIS and QgsWkbTypes is not None and source_wkb_enum is not None:
        has_z = bool(QgsWkbTypes.hasZ(source_wkb_enum))

    raw_src = ""
    if hasattr(layer, "source"):
        raw_src = str(layer.source() or "")
    source_path, uri_layername = _parse_vector_uri(raw_src)

    storage_type = ""
    if hasattr(layer, "dataProvider") and layer.dataProvider() is not None:
        provider = layer.dataProvider()
        if hasattr(provider, "storageType"):
            storage_type = str(provider.storageType() or "")

    layer_name = str(layer.name()) if hasattr(layer, "name") else "layer"
    is_read_only = _detect_qgs_layer_read_only(layer, source_path, storage_type)

    return LoadedLayerData(
        source=layer,
        is_qgis_layer=True,
        source_path=source_path,
        layer_name=layer_name,
        crs_wkt=crs_wkt,
        driver=storage_type,
        encoding="UTF-8",
        has_z=has_z,
        fids=fids,
        field_names=field_names,
        attributes=attributes,
        geometries_orig=geometries_orig,
        geometries_2d=geometries_2d,
        gdf=None,
        geometry_family=geometry_family,
        source_wkb_type=source_wkb_type,
        has_curves=has_curves,
        qgs_geoms_orig=qgs_geoms_orig,
        is_read_only=is_read_only,
        layer_uri_layername=uri_layername,
        curve_chord_tol_m=float(curve_chord_tol_m),
        selected_only=bool(selected_only),
    )


def _load_from_file_path(
    path_input: str | Path,
    *,
    curve_chord_tol_m: float = 0.005,
) -> LoadedLayerData:
    raw_str = str(path_input)
    base_path_str, uri_layername = _parse_vector_uri(raw_str)
    target = Path(base_path_str).resolve()
    if not target.exists():
        raise FileNotFoundError(f"Input vector file does not exist: {target}")

    if not HAS_GEOPANDAS or gpd is None:
        if HAS_QGIS and QgsVectorLayer is not None:
            qgs_uri = str(target) if not uri_layername else f"{target}|layername={uri_layername}"
            qgs_layer = QgsVectorLayer(qgs_uri, uri_layername or target.stem, "ogr")
            if not qgs_layer.isValid():
                raise RuntimeError(f"Unable to open vector file with QGIS OGR: {target}")
            loaded = _load_from_qgs_layer(qgs_layer, curve_chord_tol_m=curve_chord_tol_m)
            loaded.source_path = str(target)
            loaded.layer_uri_layername = uri_layername
            return loaded
        raise ImportError("geopandas is required to read vector file paths outside QGIS.")

    driver = _DRIVER_BY_SUFFIX.get(target.suffix.lower(), "")
    layer_name = uri_layername or target.stem
    encoding = _detect_shapefile_encoding(target) if target.suffix.lower() == ".shp" else "UTF-8"

    if HAS_PYOGRIO and pyogrio is not None:
        try:
            info = (
                pyogrio.read_info(target, layer=uri_layername)
                if uri_layername
                else pyogrio.read_info(target)
            )
            driver = str(info.get("driver") or driver)
            layer_name = str(info.get("layer_name") or layer_name)
            encoding = str(info.get("encoding") or encoding)
        except Exception as exc:
            logger.debug("Falling back from pyogrio.read_info for %s: %s", target, exc)

    gdf = gpd.read_file(target, layer=uri_layername) if uri_layername else gpd.read_file(target)
    geom_col = gdf.geometry.name
    field_names = [str(col) for col in gdf.columns if col != geom_col]

    raw_geoms = list(gdf[geom_col])
    geometry_family = _infer_geometry_family_from_shapely(
        [g for g in raw_geoms if g is not None]
    )

    fids: list[int] = []
    attributes: list[dict[str, Any]] = []
    geometries_orig: list[BaseGeometry] = []
    geometries_2d: list[BaseGeometry] = []

    records = (
        gdf[field_names].to_dict(orient="records")
        if field_names
        else [{} for _ in range(len(gdf))]
    )
    for idx, (row_attrs, geom) in enumerate(zip(records, raw_geoms, strict=False)):
        fids.append(idx)
        attributes.append(row_attrs)
        clean_geom = (
            geom
            if geom is not None
            else empty_geometry_for(geometry_family, default_family="Polygon")
        )
        geometries_orig.append(clean_geom)
        geometries_2d.append(to_2d(clean_geom, empty_fallback=geometry_family))

    has_z = any(g is not None and not g.is_empty and g.has_z for g in geometries_orig)
    crs_wkt = str(gdf.crs.to_wkt()) if gdf.crs is not None else ""
    final_driver = driver or "ESRI Shapefile"
    is_read_only = _detect_path_read_only(str(target), final_driver)

    return LoadedLayerData(
        source=target,
        is_qgis_layer=False,
        source_path=str(target),
        layer_name=layer_name,
        crs_wkt=crs_wkt,
        driver=final_driver,
        encoding=encoding or "UTF-8",
        has_z=has_z,
        fids=fids,
        field_names=field_names,
        attributes=attributes,
        geometries_orig=geometries_orig,
        geometries_2d=geometries_2d,
        gdf=gdf,
        geometry_family=geometry_family,
        source_wkb_type=None,
        has_curves=False,
        qgs_geoms_orig=[],
        is_read_only=is_read_only,
        layer_uri_layername=uri_layername,
        curve_chord_tol_m=float(curve_chord_tol_m),
        selected_only=False,
    )


def load_vector_source(
    source: str | Path | Any,
    *,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
) -> LoadedLayerData:
    """Load features and metadata cleanly from a file path or QgsVectorLayer."""
    if _is_qgs_vector_layer(source):
        return _load_from_qgs_layer(
            source,
            selected_only=selected_only,
            curve_chord_tol_m=curve_chord_tol_m,
        )
    if isinstance(source, (str, Path)):
        loaded = _load_from_file_path(source, curve_chord_tol_m=curve_chord_tol_m)
        loaded.selected_only = bool(selected_only)
        return loaded
    raise TypeError(
        f"Unsupported vector source type '{type(source).__name__}'. "
        "Expected str, pathlib.Path, or QgsVectorLayer."
    )


def _compute_recalc_values(
    area_m2: float,
    perim_or_len_m: float,
    geometry_family: str = "Polygon",
) -> dict[str, float]:
    if geometry_family == "Line":
        length_m = float(perim_or_len_m)
        return {
            "Shape_Leng": length_m,
            "Shape_Le_1": length_m,
            "PANJANG_M": length_m,
            "LENGTH_M": length_m,
        }
    if geometry_family == "Point":
        return {}
    return {
        "LUAS_HA": round(float(area_m2) / 10000.0, 4),
        "Shape_Area": float(area_m2),
        "Shape_Le_1": float(perim_or_len_m),
    }


def _is_feature_changed(
    idx: int,
    loaded: LoadedLayerData,
    new_geom: BaseGeometry,
    modified_flags: list[bool] | None,
) -> bool:
    if modified_flags is not None:
        return bool(modified_flags[idx])
    orig_geom = loaded.geometries_orig[idx]
    return (
        orig_geom is None
        or orig_geom.is_empty
        or new_geom.has_z != orig_geom.has_z
        or new_geom.wkb != orig_geom.wkb
    )


def _metric_measure_for_geom(
    geom: BaseGeometry,
    metric_pair: tuple[float, float] | None,
) -> tuple[float, float]:
    if metric_pair is not None:
        return metric_pair
    g2d = to_2d(geom)
    return float(g2d.area), float(g2d.length)


def _build_recalc_updates(
    loaded: LoadedLayerData,
    geom: BaseGeometry,
    metric_pair: tuple[float, float] | None,
    row_attrs: dict[str, Any],
    force_update: bool,
) -> dict[str, float]:
    area_m2, perim_or_len_m = _metric_measure_for_geom(geom, metric_pair)
    recalc = _compute_recalc_values(
        area_m2,
        perim_or_len_m,
        geometry_family=loaded.geometry_family,
    )
    updates: dict[str, float] = {}
    for field_name, new_val in recalc.items():
        if field_name not in loaded.field_names:
            continue
        old_val = row_attrs.get(field_name)
        try:
            differs = old_val is None or abs(float(old_val) - new_val) > 1e-6
        except (TypeError, ValueError):
            differs = True
        if force_update or differs:
            updates[field_name] = new_val
    return updates


def _make_qgs_field(name: str, kind: str) -> Any:
    if QMetaType is not None and hasattr(QMetaType, "Type"):
        qmeta_map = {
            "int": QMetaType.Type.LongLong,
            "double": QMetaType.Type.Double,
            "string": QMetaType.Type.QString,
        }
        try:
            return QgsField(name, qmeta_map[kind])
        except TypeError:
            pass
    qvar_map = {
        "int": QVariant.LongLong,
        "double": QVariant.Double,
        "string": QVariant.String,
    }
    return QgsField(name, qvar_map[kind])


def _infer_field_kind(field_name: str, attributes: list[dict[str, Any]]) -> str:
    for row in attributes:
        val = row.get(field_name)
        if val is None:
            continue
        if isinstance(val, bool) or isinstance(val, int):
            return "int"
        if isinstance(val, float):
            return "double"
        return "string"
    return "string"


def _memory_layer_uri(loaded: LoadedLayerData) -> tuple[str, Any]:
    wkb_str = ""
    if loaded.source_wkb_type is not None and QgsWkbTypes is not None:
        wkb_enum = to_qgs_wkb_type(loaded.source_wkb_type)
        if wkb_enum is not None:
            wkb_str = str(QgsWkbTypes.displayString(wkb_enum) or "")
            if wkb_str.lower() in ("unknown", "nogeometry", ""):
                wkb_str = ""
    if not wkb_str:
        base_map = {"Point": "Point", "Line": "LineString", "Polygon": "Polygon"}
        base = base_map.get(loaded.geometry_family, "Polygon")
        wkb_str = f"{base}Z" if loaded.has_z else base

    crs = QgsCoordinateReferenceSystem()
    clean_wkt = (loaded.crs_wkt or "").strip()
    if clean_wkt and not crs.createFromWkt(clean_wkt):
        crs.createFromUserInput(clean_wkt)
    authid = str(crs.authid() or "") if crs.isValid() else ""
    uri = f"{wkb_str}?crs={authid}" if authid else wkb_str
    return uri, crs


def _write_fallback_memory_layer(
    loaded: LoadedLayerData,
    new_geometries_source: list[BaseGeometry],
    metric_areas_perims: list[tuple[float, float]] | None,
    recalc_attributes: bool,
    new_features: list[tuple[BaseGeometry, dict[str, Any]]] | None,
    modified_flags: list[bool] | None,
) -> tuple[str, int]:
    if not HAS_QGIS or QgsVectorLayer is None or QgsFeature is None or QgsGeometry is None:
        raise RuntimeError(
            "PyQGIS is required to write read-only fallback results to a memory layer."
        )

    uri, crs = _memory_layer_uri(loaded)
    mem_name = f"{loaded.layer_name}_Cleaned"
    mem_layer = QgsVectorLayer(uri, mem_name, "memory")
    if not mem_layer.isValid():
        raise RuntimeError(f"Failed to initialize fallback memory layer '{mem_name}'.")
    if crs.isValid():
        mem_layer.setCrs(crs)

    provider = mem_layer.dataProvider()
    if loaded.is_qgis_layer and hasattr(loaded.source, "fields"):
        qgs_fields = [QgsField(f) for f in loaded.source.fields()]
    else:
        qgs_fields = [
            _make_qgs_field(name, _infer_field_kind(name, loaded.attributes))
            for name in loaded.field_names
        ]
    if qgs_fields:
        provider.addAttributes(qgs_fields)
        mem_layer.updateFields()

    mem_fields = mem_layer.fields()
    mem_field_names = [str(f.name()) for f in mem_fields]
    out_features: list[Any] = []

    for idx, _fid in enumerate(loaded.fids):
        new_geom = new_geometries_source[idx]
        if new_geom is None or new_geom.is_empty:
            continue
        is_mod = _is_feature_changed(idx, loaded, new_geom, modified_flags)
        if (
            not is_mod
            and idx < len(loaded.qgs_geoms_orig)
            and loaded.qgs_geoms_orig[idx] is not None
            and not loaded.qgs_geoms_orig[idx].isNull()
        ):
            qgs_geom = QgsGeometry(loaded.qgs_geoms_orig[idx])
        else:
            qgs_geom = qgs_geometry_from_shapely(
                new_geom,
                target_wkb_type=loaded.source_wkb_type,
                preserve_curve_type=loaded.has_curves,
            )

        row_attrs = dict(loaded.attributes[idx])
        if recalc_attributes:
            metric_pair = metric_areas_perims[idx] if metric_areas_perims is not None else None
            row_attrs.update(
                _build_recalc_updates(
                    loaded=loaded,
                    geom=new_geom,
                    metric_pair=metric_pair,
                    row_attrs=row_attrs,
                    force_update=is_mod,
                )
            )

        feat = QgsFeature(mem_fields)
        feat.setGeometry(qgs_geom)
        feat.setAttributes([row_attrs.get(name) for name in mem_field_names])
        out_features.append(feat)

    for extra_geom, extra_attrs in new_features or ():
        if extra_geom is None or extra_geom.is_empty:
            continue
        qgs_geom = qgs_geometry_from_shapely(
            extra_geom,
            target_wkb_type=loaded.source_wkb_type,
            preserve_curve_type=loaded.has_curves,
        )
        row_attrs = dict(extra_attrs or {})
        if recalc_attributes:
            row_attrs.update(
                _build_recalc_updates(
                    loaded=loaded,
                    geom=extra_geom,
                    metric_pair=None,
                    row_attrs=row_attrs,
                    force_update=True,
                )
            )
        feat = QgsFeature(mem_fields)
        feat.setGeometry(qgs_geom)
        feat.setAttributes([row_attrs.get(name) for name in mem_field_names])
        out_features.append(feat)

    if out_features:
        res = provider.addFeatures(out_features)
        ok = res[0] if isinstance(res, tuple) else bool(res)
        if not ok:
            raise RuntimeError("Failed to populate fallback temporary memory layer.")

    mem_layer.updateExtents()
    loaded.last_fallback_layer = mem_layer
    loaded.wrote_to_memory_layer = True

    if QgsProject is not None:
        proj = QgsProject.instance()
        if proj is not None:
            proj.addMapLayer(mem_layer)

    return f"memory:{mem_layer.name()}", len(out_features)


def _overwrite_qgs_layer(
    loaded: LoadedLayerData,
    new_geometries_source: list[BaseGeometry],
    metric_areas_perims: list[tuple[float, float]] | None,
    recalc_attributes: bool,
    new_features: list[tuple[BaseGeometry, dict[str, Any]]] | None = None,
    modified_flags: list[bool] | None = None,
) -> tuple[str, int]:
    layer = loaded.source
    provider = layer.dataProvider()
    fields = layer.fields()

    geom_changes: dict[int, Any] = {}
    attr_changes: dict[int, dict[int, Any]] = {}
    delete_fids: list[int] = []
    surviving = 0

    for idx, fid in enumerate(loaded.fids):
        new_geom = new_geometries_source[idx]
        if new_geom is None or new_geom.is_empty:
            delete_fids.append(fid)
            continue
        surviving += 1
        changed = _is_feature_changed(idx, loaded, new_geom, modified_flags)
        if changed:
            geom_changes[fid] = qgs_geometry_from_shapely(
                new_geom,
                target_wkb_type=loaded.source_wkb_type,
                preserve_curve_type=loaded.has_curves,
            )

        if recalc_attributes:
            metric_pair = metric_areas_perims[idx] if metric_areas_perims is not None else None
            updates = _build_recalc_updates(
                loaded=loaded,
                geom=new_geom,
                metric_pair=metric_pair,
                row_attrs=loaded.attributes[idx],
                force_update=changed,
            )
            fid_attrs: dict[int, Any] = {}
            for field_name, new_val in updates.items():
                field_idx = fields.indexFromName(field_name)
                if field_idx >= 0:
                    fid_attrs[field_idx] = new_val
            if fid_attrs:
                attr_changes[fid] = fid_attrs

    added_qgs_features: list[Any] = []
    for extra_geom, extra_attrs in new_features or ():
        if extra_geom is None or extra_geom.is_empty:
            continue
        row_attrs = dict(extra_attrs or {})
        if recalc_attributes:
            row_attrs.update(
                _build_recalc_updates(
                    loaded=loaded,
                    geom=extra_geom,
                    metric_pair=None,
                    row_attrs=row_attrs,
                    force_update=True,
                )
            )
        feat = QgsFeature(fields)
        feat.setGeometry(
            qgs_geometry_from_shapely(
                extra_geom,
                target_wkb_type=loaded.source_wkb_type,
                preserve_curve_type=loaded.has_curves,
            )
        )
        feat.setAttributes([row_attrs.get(name) for name in loaded.field_names])
        added_qgs_features.append(feat)
    surviving += len(added_qgs_features)

    was_editable = bool(hasattr(layer, "isEditable") and layer.isEditable())
    if was_editable:
        for fid, qgs_geom in geom_changes.items():
            layer.changeGeometry(fid, qgs_geom)
        for fid, fid_attrs in attr_changes.items():
            for attr_idx, val in fid_attrs.items():
                layer.changeAttributeValue(fid, attr_idx, val)
        for fid in delete_fids:
            layer.deleteFeature(fid)
        if added_qgs_features and not layer.addFeatures(added_qgs_features):
            raise RuntimeError("Failed to add split/exploded features on active QGIS edit session.")
        if not layer.commitChanges():
            raise RuntimeError("Failed to commit topology edits on active QGIS edit session.")
    else:
        if geom_changes and not provider.changeGeometryValues(geom_changes):
            raise RuntimeError("QgsVectorDataProvider.changeGeometryValues failed.")
        if attr_changes and not provider.changeAttributeValues(attr_changes):
            raise RuntimeError("QgsVectorDataProvider.changeAttributeValues failed.")
        if delete_fids and not provider.deleteFeatures(delete_fids):
            raise RuntimeError("QgsVectorDataProvider.deleteFeatures failed.")
        if added_qgs_features:
            res = provider.addFeatures(added_qgs_features)
            ok = res[0] if isinstance(res, tuple) else bool(res)
            if not ok:
                raise RuntimeError("QgsVectorDataProvider.addFeatures failed.")

    layer.updateExtents()
    provider.forceReload()
    layer.triggerRepaint()
    return loaded.source_path or loaded.layer_name, surviving


def _overwrite_file_path(
    loaded: LoadedLayerData,
    new_geometries_source: list[BaseGeometry],
    metric_areas_perims: list[tuple[float, float]] | None,
    recalc_attributes: bool,
    new_features: list[tuple[BaseGeometry, dict[str, Any]]] | None = None,
) -> tuple[str, int]:
    if not HAS_GEOPANDAS or gpd is None or loaded.gdf is None:
        raise RuntimeError("geopandas GeoDataFrame context is required for file overwrite.")

    target_path = Path(loaded.source_path).resolve()
    gdf = loaded.gdf
    geom_col = gdf.geometry.name

    keep_indices: list[int] = []
    surviving_geoms: list[BaseGeometry] = []
    recalc_columns: dict[str, list[float]] = {}

    for idx, new_geom in enumerate(new_geometries_source):
        if new_geom is None or new_geom.is_empty:
            continue
        keep_indices.append(idx)
        surviving_geoms.append(new_geom)
        if recalc_attributes:
            metric_pair = metric_areas_perims[idx] if metric_areas_perims is not None else None
            area_m2, perim_or_len_m = _metric_measure_for_geom(new_geom, metric_pair)
            vals = _compute_recalc_values(
                area_m2,
                perim_or_len_m,
                geometry_family=loaded.geometry_family,
            )
            for key, val in vals.items():
                recalc_columns.setdefault(key, []).append(val)

    out_gdf = gdf.iloc[keep_indices].copy().reset_index(drop=True)
    out_gdf[geom_col] = gpd.GeoSeries(surviving_geoms, index=out_gdf.index, crs=gdf.crs)
    out_gdf = out_gdf.set_geometry(geom_col)

    if recalc_attributes:
        for col_name, col_vals in recalc_columns.items():
            if col_name in out_gdf.columns:
                out_gdf[col_name] = col_vals

    if new_features:
        import pandas as pd

        extra_rows: list[dict[str, Any]] = []
        extra_geoms: list[BaseGeometry] = []
        for extra_geom, extra_attrs in new_features:
            if extra_geom is None or extra_geom.is_empty:
                continue
            row = {col: (extra_attrs or {}).get(col) for col in loaded.field_names}
            if recalc_attributes:
                area_m2, perim_or_len_m = _metric_measure_for_geom(extra_geom, None)
                vals = _compute_recalc_values(
                    area_m2,
                    perim_or_len_m,
                    geometry_family=loaded.geometry_family,
                )
                for col_name, col_val in vals.items():
                    if col_name in out_gdf.columns:
                        row[col_name] = col_val
            extra_rows.append(row)
            extra_geoms.append(extra_geom)

        if extra_rows:
            extra_gdf = gpd.GeoDataFrame(extra_rows, geometry=extra_geoms, crs=gdf.crs)
            if geom_col != extra_gdf.geometry.name:
                extra_gdf = extra_gdf.rename_geometry(geom_col)
            if len(out_gdf) == 0:
                out_gdf = extra_gdf
            else:
                out_gdf = gpd.GeoDataFrame(
                    pd.concat([out_gdf, extra_gdf], ignore_index=True),
                    geometry=geom_col,
                    crs=gdf.crs,
                )

    suffix = target_path.suffix.lower()
    driver = loaded.driver or _DRIVER_BY_SUFFIX.get(suffix, "ESRI Shapefile")

    if driver == "OpenFileGDB" or suffix == ".gdb":
        layer_target = loaded.layer_uri_layername or loaded.layer_name
        out_gdf.to_file(target_path, driver="OpenFileGDB", layer=layer_target)
        return str(target_path), len(out_gdf)

    with tempfile.TemporaryDirectory(dir=str(target_path.parent), prefix=".vdob_tmp_") as tmp_str:
        tmp_dir = Path(tmp_str)
        staged_path = tmp_dir / target_path.name

        if driver == "GPKG" or suffix == ".gpkg":
            out_gdf.to_file(
                staged_path,
                driver="GPKG",
                layer=loaded.layer_uri_layername or loaded.layer_name,
            )
        elif driver == "ESRI Shapefile" or suffix == ".shp":
            out_gdf.to_file(
                staged_path,
                driver="ESRI Shapefile",
                encoding=loaded.encoding or "UTF-8",
            )
        else:
            out_gdf.to_file(staged_path, driver=driver)

        if driver == "ESRI Shapefile" or suffix == ".shp":
            stem = target_path.stem
            for stale_ext in _STALE_SHP_INDEX_SUFFIXES:
                stale_file = target_path.parent / f"{stem}{stale_ext}"
                if stale_file.exists():
                    stale_file.unlink()
            for staged_sidecar in tmp_dir.glob(f"{stem}.*"):
                dest_sidecar = target_path.parent / staged_sidecar.name
                os.replace(staged_sidecar, dest_sidecar)
        else:
            if suffix == ".gpkg":
                for wal_tail in ("-wal", "-shm"):
                    wal_file = target_path.with_name(f"{target_path.name}{wal_tail}")
                    if wal_file.exists():
                        wal_file.unlink()
            os.replace(staged_path, target_path)

    return str(target_path), len(out_gdf)


def _is_fallback_eligible_error(exc: Exception) -> bool:
    if isinstance(exc, PermissionError):
        return True
    if isinstance(exc, OSError) and getattr(exc, "errno", None) in {
        errno.EACCES,
        errno.EPERM,
        errno.EROFS,
        errno.EBUSY,
    }:
        return True
    msg = str(exc).lower()
    keywords = (
        "read-only",
        "read only",
        "readonly",
        "locked",
        "lock",
        "permission",
        "unsupported",
        "not supported",
        "denied",
        "driver",
        "failed",
    )
    return any(tok in msg for tok in keywords)


def atomic_overwrite_vector_source(
    loaded: LoadedLayerData,
    new_geometries_source: list[BaseGeometry],
    metric_areas_perims: list[tuple[float, float]] | None = None,
    recalc_attributes: bool = True,
    new_features: list[tuple[BaseGeometry, dict[str, Any]]] | None = None,
    modified_flags: list[bool] | None = None,
) -> tuple[str, int]:
    """Atomically overwrite the input vector dataset or fall back to a memory layer."""
    if len(new_geometries_source) != len(loaded.fids):
        raise ValueError(
            "Length of new_geometries_source must match loaded feature count."
        )

    loaded.wrote_to_memory_layer = False
    loaded.last_fallback_layer = None

    if loaded.is_read_only:
        if HAS_QGIS:
            logger.warning(
                "Source '%s' is read-only or locked; writing cleaned features to temporary memory layer.",
                loaded.source_path or loaded.layer_name,
            )
            return _write_fallback_memory_layer(
                loaded=loaded,
                new_geometries_source=new_geometries_source,
                metric_areas_perims=metric_areas_perims,
                recalc_attributes=recalc_attributes,
                new_features=new_features,
                modified_flags=modified_flags,
            )
        raise PermissionError(
            f"Vector source is read-only or locked: {loaded.source_path or loaded.layer_name}"
        )

    try:
        if loaded.is_qgis_layer:
            return _overwrite_qgs_layer(
                loaded=loaded,
                new_geometries_source=new_geometries_source,
                metric_areas_perims=metric_areas_perims,
                recalc_attributes=recalc_attributes,
                new_features=new_features,
                modified_flags=modified_flags,
            )
        return _overwrite_file_path(
            loaded=loaded,
            new_geometries_source=new_geometries_source,
            metric_areas_perims=metric_areas_perims,
            recalc_attributes=recalc_attributes,
            new_features=new_features,
        )
    except Exception as exc:
        if HAS_QGIS and _is_fallback_eligible_error(exc):
            logger.warning(
                "In-place overwrite failed for '%s' (%s); falling back to temporary memory layer.",
                loaded.source_path or loaded.layer_name,
                exc,
            )
            return _write_fallback_memory_layer(
                loaded=loaded,
                new_geometries_source=new_geometries_source,
                metric_areas_perims=metric_areas_perims,
                recalc_attributes=recalc_attributes,
                new_features=new_features,
                modified_flags=modified_flags,
            )
        raise


def commit_metric_geometries(
    loaded: LoadedLayerData,
    ctx: MetricCrsContext,
    orig_metric_geoms: list[BaseGeometry],
    fixed_metric_geoms: list[BaseGeometry],
    recalc_attributes: bool = True,
    modified_flags: list[bool] | None = None,
    new_features_metric: list[tuple[BaseGeometry, dict[str, Any]]] | None = None,
) -> tuple[str, int, float]:
    """Convert metric fixed geometries back to source CRS/Z and overwrite source."""
    source_geoms: list[BaseGeometry] = []
    areas_perims: list[tuple[float, float]] = []
    area_changed_m2 = 0.0
    any_changed = False
    computed_flags: list[bool] = []

    for idx, (orig_m, fixed_m) in enumerate(zip(orig_metric_geoms, fixed_metric_geoms, strict=False)):
        orig_area = float(orig_m.area) if orig_m is not None and not orig_m.is_empty else 0.0
        new_area = float(fixed_m.area) if fixed_m is not None and not fixed_m.is_empty else 0.0
        new_perim = float(fixed_m.length) if fixed_m is not None and not fixed_m.is_empty else 0.0
        areas_perims.append((new_area, new_perim))
        area_changed_m2 += abs(new_area - orig_area)

        if modified_flags is not None:
            is_mod = bool(modified_flags[idx])
        else:
            is_mod = (
                fixed_m is None
                or orig_m is None
                or fixed_m.is_empty != orig_m.is_empty
                or (not orig_m.is_empty and not orig_m.is_valid)
                or (not fixed_m.is_empty and not fixed_m.equals_exact(orig_m, 1e-12))
            )
        computed_flags.append(is_mod)

        if is_mod:
            any_changed = True
            if fixed_m is None or fixed_m.is_empty:
                source_geoms.append(
                    empty_geometry_for(loaded.geometry_family, default_family="Polygon")
                )
            else:
                src_2d = ctx.to_source(fixed_m)
                source_geoms.append(
                    restore_z(
                        src_2d,
                        has_z=loaded.has_z,
                        reference_geom=loaded.geometries_orig[idx],
                        empty_fallback=loaded.geometry_family,
                    )
                )
        else:
            source_geoms.append(loaded.geometries_orig[idx])

    new_features_source: list[tuple[BaseGeometry, dict[str, Any]]] | None = None
    if new_features_metric:
        new_features_source = []
        for feat_m, attrs in new_features_metric:
            if feat_m is None or feat_m.is_empty:
                continue
            row_attrs = dict(attrs or {})
            if recalc_attributes:
                recalc_vals = _compute_recalc_values(
                    float(feat_m.area),
                    float(feat_m.length),
                    geometry_family=loaded.geometry_family,
                )
                for col_name, col_val in recalc_vals.items():
                    if col_name in loaded.field_names:
                        row_attrs[col_name] = col_val
            src_2d = ctx.to_source(feat_m)
            src_geom = restore_z(
                src_2d,
                has_z=loaded.has_z,
                empty_fallback=loaded.geometry_family,
            )
            new_features_source.append((src_geom, row_attrs))
            any_changed = True

    if not any_changed:
        return loaded.source_path or loaded.layer_name, len(loaded.fids), 0.0

    out_path, features_after = atomic_overwrite_vector_source(
        loaded=loaded,
        new_geometries_source=source_geoms,
        metric_areas_perims=areas_perims,
        recalc_attributes=recalc_attributes,
        new_features=new_features_source,
        modified_flags=computed_flags,
    )
    return out_path, features_after, float(area_changed_m2)
