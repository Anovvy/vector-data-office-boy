"""Dual-mode vector loader and atomic overwrite writer for files and live QGIS layers."""

from __future__ import annotations

import contextlib
import errno
import gc
import logging
import math
import os
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import shapely
from shapely.geometry import MultiLineString, MultiPoint, MultiPolygon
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
        QgsFieldConstraints,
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
    QgsFieldConstraints = None  # type: ignore[assignment,misc]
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
    source_geom_type: str = ""
    _owns_qgs_layer: bool = False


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


def _release_owned_qgs_layer(loaded: LoadedLayerData) -> None:
    if getattr(loaded, "_owns_qgs_layer", False) and loaded.is_qgis_layer:
        loaded.source = None
        loaded.qgs_geoms_orig = []
        loaded._owns_qgs_layer = False
        gc.collect()


def fallback_layer_info(loaded: LoadedLayerData) -> tuple[bool, str]:
    """Return fallback status flag and memory layer name for FixResult."""
    wrote_mem = bool(loaded.wrote_to_memory_layer)
    layer_name = (
        str(loaded.last_fallback_layer.name())
        if wrote_mem and loaded.last_fallback_layer is not None
        else ""
    )
    return wrote_mem, layer_name


def rescan_target_and_config(
    loaded: LoadedLayerData,
    source: str | Path | Any,
    cfg: Any,
) -> tuple[Any, Any]:
    """Choose rescan target and config, redirecting to fallback memory layer if created."""
    if loaded.wrote_to_memory_layer and loaded.last_fallback_layer is not None:
        return loaded.last_fallback_layer, replace(cfg, selected_only=False)
    return source, cfg


def _infer_source_geom_info(
    pyogrio_geom_type: str,
    raw_geoms: list[BaseGeometry],
    geometry_family: str,
    has_z: bool,
) -> tuple[str, int | None]:
    raw_norm = (pyogrio_geom_type or "").strip()
    is_3d = has_z or raw_norm.upper().startswith("3D ") or raw_norm.upper().endswith(" Z") or raw_norm.upper().endswith("Z")
    cleaned = raw_norm
    if cleaned.upper().startswith("3D "):
        cleaned = cleaned[3:].strip()
    if cleaned.upper().endswith(" Z"):
        cleaned = cleaned[:-2].strip()
    elif cleaned.upper().endswith("Z") and cleaned.lower() not in ("", "z"):
        cleaned = cleaned[:-1].strip()

    type_map_norm = {
        "point": "Point",
        "multipoint": "MultiPoint",
        "linestring": "LineString",
        "multilinestring": "MultiLineString",
        "polygon": "Polygon",
        "multipolygon": "MultiPolygon",
        "compoundcurve": "CompoundCurve",
        "multicurve": "MultiCurve",
        "curvepolygon": "CurvePolygon",
        "multisurface": "MultiSurface",
    }
    base = type_map_norm.get(cleaned.lower(), "")
    if not base:
        non_empty = [g for g in raw_geoms if g is not None and not g.is_empty]
        if any(g.geom_type == "MultiPoint" for g in non_empty):
            base = "MultiPoint"
        elif any(g.geom_type == "MultiLineString" for g in non_empty):
            base = "MultiLineString"
        elif any(g.geom_type == "MultiPolygon" for g in non_empty):
            base = "MultiPolygon"
        else:
            family_map = {"Point": "Point", "Line": "LineString", "Polygon": "Polygon"}
            base = family_map.get(geometry_family, "Polygon")

    full_type = f"{base}Z" if is_3d else base
    wkb_int: int | None = None
    if HAS_QGIS and QgsWkbTypes is not None:
        wkb_enum = QgsWkbTypes.parseType(full_type)
        if wkb_enum == QgsWkbTypes.Type.Unknown:
            wkb_enum = QgsWkbTypes.parseType(base)
        if wkb_enum != QgsWkbTypes.Type.Unknown:
            wkb_int = int(wkb_enum)
    return full_type, wkb_int


@contextlib.contextmanager
def _preserve_ogr_nonlinear_flag() -> Iterator[None]:
    """Preserve GDAL's global OGR non-linear geometry flag across pyogrio/geopandas I/O."""
    ogr_mod = None
    prev_flag: int | None = None
    try:
        from osgeo import ogr as _ogr

        ogr_mod = _ogr
        prev_flag = int(ogr_mod.GetNonLinearGeometriesEnabledFlag())
    except (ImportError, AttributeError, RuntimeError):
        ogr_mod = None
    try:
        yield
    finally:
        if ogr_mod is not None and prev_flag is not None:
            try:
                ogr_mod.SetNonLinearGeometriesEnabledFlag(bool(prev_flag))
            except (AttributeError, RuntimeError):
                logger.debug("Unable to restore OGR non-linear geometry flag.")


def _has_nonlinear_ogr_geom(ogr_geom: Any) -> bool:
    if ogr_geom is None:
        return False
    from osgeo import ogr

    if ogr.GT_IsNonLinear(ogr_geom.GetGeometryType()):
        return True
    for i in range(ogr_geom.GetGeometryCount()):
        if _has_nonlinear_ogr_geom(ogr_geom.GetGeometryRef(i)):
            return True
    return False


def _gdb_layer_has_curves_ogr(target: Path, layer_name: str | None) -> bool:
    try:
        from osgeo import ogr
    except ImportError:
        return False
    ds = None
    lyr = None
    try:
        ds = ogr.Open(str(target), 0)
        if ds is None:
            return False
        lyr = ds.GetLayerByName(layer_name) if layer_name else ds.GetLayer(0)
        if lyr is None:
            return False
        for feat in lyr:
            if _has_nonlinear_ogr_geom(feat.GetGeometryRef()):
                return True
        return False
    except Exception:
        return False
    finally:
        lyr = None
        ds = None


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

    if target.suffix.lower() == ".gdb" and HAS_QGIS and QgsVectorLayer is not None:
        if _gdb_layer_has_curves_ogr(target, uri_layername) or not HAS_GEOPANDAS or gpd is None:
            qgs_uri = str(target) if not uri_layername else f"{target}|layername={uri_layername}"
            qgs_layer = QgsVectorLayer(qgs_uri, uri_layername or target.stem, "ogr")
            if qgs_layer.isValid():
                loaded = _load_from_qgs_layer(qgs_layer, curve_chord_tol_m=curve_chord_tol_m)
                loaded.source_path = str(target)
                loaded.layer_uri_layername = uri_layername
                loaded._owns_qgs_layer = True
                return loaded

    if not HAS_GEOPANDAS or gpd is None:
        if HAS_QGIS and QgsVectorLayer is not None:
            qgs_uri = str(target) if not uri_layername else f"{target}|layername={uri_layername}"
            qgs_layer = QgsVectorLayer(qgs_uri, uri_layername or target.stem, "ogr")
            if not qgs_layer.isValid():
                raise RuntimeError(f"Unable to open vector file with QGIS OGR: {target}")
            loaded = _load_from_qgs_layer(qgs_layer, curve_chord_tol_m=curve_chord_tol_m)
            loaded.source_path = str(target)
            loaded.layer_uri_layername = uri_layername
            loaded._owns_qgs_layer = True
            return loaded
        raise ImportError("geopandas is required to read vector file paths outside QGIS.")

    driver = _DRIVER_BY_SUFFIX.get(target.suffix.lower(), "")
    layer_name = uri_layername or target.stem
    encoding = _detect_shapefile_encoding(target) if target.suffix.lower() == ".shp" else "UTF-8"
    pyogrio_geom_type = ""

    with _preserve_ogr_nonlinear_flag():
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
                pyogrio_geom_type = str(info.get("geometry_type") or "")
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
    source_geom_type, source_wkb_type = _infer_source_geom_info(
        pyogrio_geom_type, raw_geoms, geometry_family, has_z
    )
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
        source_wkb_type=source_wkb_type,
        has_curves=False,
        qgs_geoms_orig=[],
        is_read_only=is_read_only,
        layer_uri_layername=uri_layername,
        curve_chord_tol_m=float(curve_chord_tol_m),
        selected_only=False,
        source_geom_type=source_geom_type,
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


def _sanitize_attr_val(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, float) and math.isnan(val):
        return None
    if type(val).__name__ in ("NAType", "NaTType"):
        return None
    return val


def _infer_field_kind(field_name: str, attributes: list[dict[str, Any]]) -> str:
    seen_int = False
    seen_float = False
    for row in attributes:
        val = _sanitize_attr_val(row.get(field_name))
        if val is None:
            continue
        if isinstance(val, bool) or isinstance(val, int):
            seen_int = True
            continue
        if isinstance(val, float):
            seen_float = True
            continue
        return "string"
    if seen_float:
        return "double"
    if seen_int:
        return "int"
    return "string"


def _memory_layer_uri(loaded: LoadedLayerData) -> tuple[str, Any]:
    wkb_str = ""
    if loaded.source_wkb_type is not None and QgsWkbTypes is not None:
        wkb_enum = to_qgs_wkb_type(loaded.source_wkb_type)
        if wkb_enum is not None:
            wkb_str = str(QgsWkbTypes.displayString(wkb_enum) or "")
            if wkb_str.lower() in ("unknown", "nogeometry", ""):
                wkb_str = ""
    if not wkb_str and loaded.source_geom_type:
        wkb_str = loaded.source_geom_type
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


def _clear_field_constraints(qgs_field: Any) -> Any:
    cloned = QgsField(qgs_field)
    if QgsFieldConstraints is not None:
        cloned.setConstraints(QgsFieldConstraints())
    return cloned


def _unique_pk_field_names(fields: Any, driver: str) -> set[str]:
    pk_names: set[str] = set()
    unique_flag = None
    if QgsFieldConstraints is not None:
        unique_flag = getattr(QgsFieldConstraints, "ConstraintUnique", None)
        if unique_flag is None and hasattr(QgsFieldConstraints, "Constraint"):
            unique_flag = getattr(QgsFieldConstraints.Constraint, "ConstraintUnique", None)

    is_db_driver = any(tok in (driver or "").lower() for tok in ("gdb", "gpkg", "geopackage"))
    for f in fields:
        name = str(f.name())
        if is_db_driver and name.lower() in {"objectid", "objectid_1", "fid", "ogc_fid", "gid"}:
            pk_names.add(name)
            continue
        if unique_flag is not None and hasattr(f, "constraints"):
            try:
                if bool(f.constraints().constraints() & unique_flag):
                    pk_names.add(name)
            except (TypeError, AttributeError):
                continue
    return pk_names


def _coerce_qgs_geom_for_wkb(
    qgs_geom: Any,
    shapely_geom: BaseGeometry | None,
    target_wkb_type: int | None,
    preserve_curve_type: bool,
) -> Any:
    if (
        not HAS_QGIS
        or QgsGeometry is None
        or QgsWkbTypes is None
        or target_wkb_type is None
        or qgs_geom is None
    ):
        return qgs_geom
    target_enum = to_qgs_wkb_type(target_wkb_type)
    if target_enum is None or qgs_geom.isNull() or qgs_geom.isEmpty():
        return qgs_geom

    actual_enum = qgs_geom.wkbType()
    if int(actual_enum) == int(target_enum):
        return qgs_geom

    target_is_curved = bool(QgsWkbTypes.isCurvedType(target_enum))
    geom_is_curved = is_curved_qgs_geometry(qgs_geom)

    if geom_is_curved and target_is_curved and preserve_curve_type:
        out = QgsGeometry(qgs_geom)
        if QgsWkbTypes.isMultiType(target_enum) and not QgsWkbTypes.isMultiType(actual_enum):
            out.convertToMultiType()
        elif not QgsWkbTypes.isMultiType(target_enum) and QgsWkbTypes.isMultiType(actual_enum):
            out.convertToSingleType()
        return out

    if shapely_geom is not None and not shapely_geom.is_empty:
        return qgs_geometry_from_shapely(
            shapely_geom,
            target_wkb_type=int(target_enum),
            preserve_curve_type=preserve_curve_type and target_is_curved,
        )

    out = QgsGeometry(qgs_geom)
    if QgsWkbTypes.isMultiType(target_enum) and not QgsWkbTypes.isMultiType(actual_enum):
        out.convertToMultiType()
    elif not QgsWkbTypes.isMultiType(target_enum) and QgsWkbTypes.isMultiType(actual_enum):
        out.convertToSingleType()
    if QgsWkbTypes.hasZ(target_enum) and not QgsWkbTypes.hasZ(out.wkbType()):
        geom_ptr = out.get()
        if geom_ptr is not None and hasattr(geom_ptr, "addZValue"):
            geom_ptr.addZValue(0.0)
    return out


def _create_fallback_memory_layer(loaded: LoadedLayerData) -> tuple[Any, Any]:
    uri, crs = _memory_layer_uri(loaded)
    mem_name = f"{loaded.layer_name}_Cleaned"
    mem_layer = QgsVectorLayer(uri, mem_name, "memory")
    if not mem_layer.isValid():
        base_map = {"Point": "Point", "Line": "LineString", "Polygon": "Polygon"}
        base = base_map.get(loaded.geometry_family, "Polygon")
        fallback_wkb = f"{base}Z" if loaded.has_z else base
        authid = str(crs.authid() or "") if crs.isValid() else ""
        fallback_uri = f"{fallback_wkb}?crs={authid}" if authid else fallback_wkb
        mem_layer = QgsVectorLayer(fallback_uri, mem_name, "memory")
    if not mem_layer.isValid():
        raise RuntimeError(f"Failed to initialize fallback memory layer '{mem_name}'.")
    if crs.isValid():
        mem_layer.setCrs(crs)
    return mem_layer, crs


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

    mem_layer, _crs = _create_fallback_memory_layer(loaded)
    provider = mem_layer.dataProvider()
    if loaded.is_qgis_layer and hasattr(loaded.source, "fields"):
        qgs_fields = [_clear_field_constraints(f) for f in loaded.source.fields()]
    else:
        qgs_fields = [
            _clear_field_constraints(
                _make_qgs_field(name, _infer_field_kind(name, loaded.attributes))
            )
            for name in loaded.field_names
        ]
    if qgs_fields:
        provider.addAttributes(qgs_fields)
        mem_layer.updateFields()

    mem_fields = mem_layer.fields()
    mem_field_names = [str(f.name()) for f in mem_fields]
    target_wkb = int(mem_layer.wkbType()) if hasattr(mem_layer, "wkbType") else loaded.source_wkb_type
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
                target_wkb_type=target_wkb,
                preserve_curve_type=loaded.has_curves,
            )
        qgs_geom = _coerce_qgs_geom_for_wkb(
            qgs_geom,
            new_geom,
            target_wkb,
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
        feat.setAttributes([_sanitize_attr_val(row_attrs.get(name)) for name in mem_field_names])
        out_features.append(feat)

    for extra_geom, extra_attrs in new_features or ():
        if extra_geom is None or extra_geom.is_empty:
            continue
        qgs_geom = qgs_geometry_from_shapely(
            extra_geom,
            target_wkb_type=target_wkb,
            preserve_curve_type=loaded.has_curves,
        )
        qgs_geom = _coerce_qgs_geom_for_wkb(
            qgs_geom,
            extra_geom,
            target_wkb,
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
        feat.setAttributes([_sanitize_attr_val(row_attrs.get(name)) for name in mem_field_names])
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

    pk_names = _unique_pk_field_names(fields, loaded.driver)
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
        feat.setAttributes(
            [None if name in pk_names else row_attrs.get(name) for name in loaded.field_names]
        )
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
    if hasattr(provider, "reloadData"):
        provider.reloadData()
    elif hasattr(provider, "forceReload"):
        provider.forceReload()
    layer.triggerRepaint()
    return loaded.source_path or loaded.layer_name, surviving


def _homogenize_gdf_for_driver(
    out_gdf: Any,
    geom_col: str,
    driver: str,
    suffix: str,
    source_geom_type: str,
) -> Any:
    if driver not in ("ESRI Shapefile", "OpenFileGDB") and suffix not in (".shp", ".gdb"):
        return out_gdf
    if len(out_gdf) == 0:
        return out_gdf

    is_gdb = driver == "OpenFileGDB" or suffix == ".gdb"
    src_lower = (source_geom_type or "").lower()
    raw_geoms = list(out_gdf[geom_col])
    geom_types = {g.geom_type for g in raw_geoms if g is not None and not g.is_empty}
    if not geom_types:
        return out_gdf

    if geom_types <= {"Point", "MultiPoint"}:
        need_multi = ("Point" in geom_types and "MultiPoint" in geom_types) or (
            is_gdb and "multipoint" in src_lower
        )
        if not need_multi:
            return out_gdf
        fixed = [
            MultiPoint([g]) if g is not None and not g.is_empty and g.geom_type == "Point" else g
            for g in raw_geoms
        ]
    elif geom_types <= {"LineString", "MultiLineString"}:
        need_multi = ("LineString" in geom_types and "MultiLineString" in geom_types) or (
            is_gdb and "multiline" in src_lower
        )
        if not need_multi:
            return out_gdf
        fixed = [
            MultiLineString([g])
            if g is not None and not g.is_empty and g.geom_type == "LineString"
            else g
            for g in raw_geoms
        ]
    elif geom_types <= {"Polygon", "MultiPolygon"}:
        need_multi = ("Polygon" in geom_types and "MultiPolygon" in geom_types) or (
            is_gdb and ("multipolygon" in src_lower or "multisurface" in src_lower)
        )
        if not need_multi:
            return out_gdf
        fixed = [
            MultiPolygon([g])
            if g is not None and not g.is_empty and g.geom_type == "Polygon"
            else g
            for g in raw_geoms
        ]
    else:
        return out_gdf

    out_gdf = out_gdf.copy()
    out_gdf[geom_col] = gpd.GeoSeries(fixed, index=out_gdf.index, crs=out_gdf.crs)
    return out_gdf.set_geometry(geom_col)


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
        with tempfile.TemporaryDirectory(
            dir=str(target_path.parent),
            prefix=".vdob_gdb_",
            ignore_cleanup_errors=True,
        ) as tmp_str:
            tmp_dir = Path(tmp_str)
            staged_gdb = tmp_dir / target_path.name
            shutil.copytree(target_path, staged_gdb)

            staged_geom_type = loaded.source_geom_type
            with _preserve_ogr_nonlinear_flag():
                if not staged_geom_type and HAS_PYOGRIO and pyogrio is not None:
                    try:
                        info = pyogrio.read_info(staged_gdb, layer=layer_target)
                        staged_geom_type = str(info.get("geometry_type") or "")
                    except Exception:
                        staged_geom_type = ""

                staged_gdf = _homogenize_gdf_for_driver(
                    out_gdf, geom_col, driver, suffix, staged_geom_type
                )
                staged_gdf.to_file(staged_gdb, driver="OpenFileGDB", layer=layer_target)
                gc.collect()

                if HAS_PYOGRIO and pyogrio is not None:
                    verify_info = pyogrio.read_info(staged_gdb, layer=layer_target)
                    feat_count = int(verify_info.get("features", -1))
                    if feat_count != len(staged_gdf):
                        raise RuntimeError(
                            f"Staged FileGDB verification failed for layer '{layer_target}': "
                            f"expected {len(staged_gdf)} feature(s), found {feat_count}."
                        )

            backup_gdb = tmp_dir / f"{target_path.stem}_backup.gdb"
            shutil.move(str(target_path), str(backup_gdb))
            try:
                shutil.move(str(staged_gdb), str(target_path))
            except Exception:
                if not target_path.exists() and backup_gdb.exists():
                    shutil.move(str(backup_gdb), str(target_path))
                raise

        return str(target_path), len(staged_gdf)

    out_gdf = _homogenize_gdf_for_driver(
        out_gdf, geom_col, driver, suffix, loaded.source_geom_type
    )

    with tempfile.TemporaryDirectory(dir=str(target_path.parent), prefix=".vdob_tmp_") as tmp_str:
        tmp_dir = Path(tmp_str)
        staged_path = tmp_dir / target_path.name

        with _preserve_ogr_nonlinear_flag():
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
        _release_owned_qgs_layer(loaded)
        return loaded.source_path or loaded.layer_name, len(loaded.fids), 0.0

    try:
        out_path, features_after = atomic_overwrite_vector_source(
            loaded=loaded,
            new_geometries_source=source_geoms,
            metric_areas_perims=areas_perims,
            recalc_attributes=recalc_attributes,
            new_features=new_features_source,
            modified_flags=computed_flags,
        )
    finally:
        _release_owned_qgs_layer(loaded)
    return out_path, features_after, float(area_changed_m2)
