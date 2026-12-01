"""PyQGIS temporary memory layer creation and single-symbol error styling."""

from __future__ import annotations

from typing import Any

from vector_data_office_boy.core.models import (
    ERROR_COLORS,
    SCAN_ATTRIBUTE_FIELDS,
    ScanResult,
)

try:
    from qgis.core import (
        QgsCoordinateReferenceSystem,
        QgsFeature,
        QgsField,
        QgsFillSymbol,
        QgsGeometry,
        QgsLineSymbol,
        QgsMarkerSymbol,
        QgsProject,
        QgsSingleSymbolRenderer,
        QgsVectorLayer,
        QgsWkbTypes,
    )
    from qgis.PyQt.QtCore import QMetaType, QVariant

    HAS_QGIS = True
except ImportError:
    QgsCoordinateReferenceSystem = None  # type: ignore[assignment,misc]
    QgsFeature = None  # type: ignore[assignment,misc]
    QgsField = None  # type: ignore[assignment,misc]
    QgsFillSymbol = None  # type: ignore[assignment,misc]
    QgsGeometry = None  # type: ignore[assignment,misc]
    QgsLineSymbol = None  # type: ignore[assignment,misc]
    QgsMarkerSymbol = None  # type: ignore[assignment,misc]
    QgsProject = None  # type: ignore[assignment,misc]
    QgsSingleSymbolRenderer = None  # type: ignore[assignment,misc]
    QgsVectorLayer = None  # type: ignore[assignment,misc]
    QgsWkbTypes = None  # type: ignore[assignment,misc]
    QMetaType = None  # type: ignore[assignment,misc]
    QVariant = None  # type: ignore[assignment,misc]
    HAS_QGIS = False

_FIELD_KINDS: dict[str, str] = {
    "error_id": "int",
    "error_type": "string",
    "severity": "string",
    "fid_1": "int",
    "fid_2": "string",
    "oid_ref": "string",
    "area_m2": "double",
    "perim_m": "double",
    "pp_index": "double",
    "length_m": "double",
    "dist_m": "double",
    "angle_deg": "double",
    "cluster_sz": "int",
    "error_x": "double",
    "error_y": "double",
}


def _require_qgis() -> None:
    if not HAS_QGIS:
        raise RuntimeError(
            "PyQGIS (qgis.core / qgis.PyQt) is required to create or style QGIS map layers."
        )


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


def _resolve_crs(crs_wkt: str) -> Any:
    crs = QgsCoordinateReferenceSystem()
    clean_wkt = (crs_wkt or "").strip()
    if clean_wkt:
        if not crs.createFromWkt(clean_wkt):
            crs.createFromUserInput(clean_wkt)
    return crs


def _normalize_memory_geom_type(raw_geom_type: str | None) -> str:
    text = (raw_geom_type or "Polygon").strip().lower()
    if text in ("point", "multipoint"):
        return "Point"
    if text in ("line", "linestring", "multilinestring"):
        return "LineString"
    return "Polygon"


def _resolve_layer_geom_family(layer: Any, style: dict[str, object]) -> str:
    if HAS_QGIS and QgsWkbTypes is not None and hasattr(layer, "geometryType"):
        gtype = layer.geometryType()
        if gtype == QgsWkbTypes.GeometryType.PointGeometry:
            return "Point"
        if gtype == QgsWkbTypes.GeometryType.LineGeometry:
            return "LineString"
        if gtype == QgsWkbTypes.GeometryType.PolygonGeometry:
            return "Polygon"
    return _normalize_memory_geom_type(str(style.get("geom_type", "Polygon")))


def _build_error_symbol(style: dict[str, object], geom_family: str) -> Any:
    if geom_family == "Point":
        marker_size_mm = float(style.get("marker_size_mm", style.get("stroke_width_mm", 4.5)))
        outline_width_mm = float(style.get("outline_width_mm", 0.6))
        fill_color = str(style.get("fill", style.get("stroke", "#FF2400")))
        outline_color = str(style.get("marker_outline", "#FFFFFF"))
        symbol = QgsMarkerSymbol.createSimple(
            {
                "name": "circle",
                "color": fill_color,
                "outline_color": outline_color,
                "outline_width": str(outline_width_mm),
                "outline_width_unit": "MM",
                "size": str(marker_size_mm),
                "size_unit": "MM",
            }
        )
        symbol.setOpacity(float(style.get("opacity", 0.85)))
        return symbol

    if geom_family == "LineString":
        line_width_mm = float(style.get("stroke_width_mm", 3.5))
        line_color = str(style.get("stroke", style.get("fill", "#FF2400")))
        symbol = QgsLineSymbol.createSimple(
            {
                "color": line_color,
                "line_width": str(line_width_mm),
                "line_width_unit": "MM",
                "line_style": "solid",
                "capstyle": "round",
                "joinstyle": "round",
            }
        )
        symbol.setOpacity(float(style.get("opacity", 0.85)))
        return symbol

    stroke_width_mm = float(style.get("stroke_width_mm", 0.6))
    symbol = QgsFillSymbol.createSimple(
        {
            "color": str(style["fill"]),
            "outline_color": str(style["stroke"]),
            "outline_width": str(stroke_width_mm),
            "outline_width_unit": "MM",
            "style": "solid",
            "outline_style": "solid",
        }
    )
    symbol.setOpacity(float(style["opacity"]))
    return symbol


def apply_single_error_symbology(layer: Any, error_type: str) -> None:
    """Apply a single-symbol Point, Line, or Polygon style from ERROR_COLORS."""
    _require_qgis()
    if error_type not in ERROR_COLORS:
        raise ValueError(f"Unsupported error_type '{error_type}' for symbology.")

    style = ERROR_COLORS[error_type]
    geom_family = _resolve_layer_geom_family(layer, style)
    symbol = _build_error_symbol(style, geom_family)
    renderer = QgsSingleSymbolRenderer(symbol)
    layer.setRenderer(renderer)
    layer.triggerRepaint()


def create_temporary_error_layer(scan_result: ScanResult) -> Any:
    """Build an in-memory QgsVectorLayer containing the scan diagnostic schema."""
    _require_qgis()
    style = ERROR_COLORS.get(scan_result.error_type, {})
    raw_geom_type = getattr(scan_result, "geom_type", None) or str(style.get("geom_type", "Polygon"))
    geom_type = _normalize_memory_geom_type(raw_geom_type)

    crs = _resolve_crs(scan_result.crs_wkt)
    authid = str(crs.authid() or "") if crs.isValid() else ""
    uri = f"{geom_type}?crs={authid}" if authid else geom_type

    layer = QgsVectorLayer(uri, scan_result.layer_name, "memory")
    if crs.isValid():
        layer.setCrs(crs)
    layer.setCustomProperty("vector_data_office_boy/error_type", str(scan_result.error_type))

    field_names = tuple(getattr(scan_result, "attribute_fields", None) or SCAN_ATTRIBUTE_FIELDS)
    provider = layer.dataProvider()
    fields = [_make_qgs_field(name, _FIELD_KINDS.get(name, "string")) for name in field_names]
    provider.addAttributes(fields)
    layer.updateFields()

    qgs_fields = layer.fields()
    features: list[Any] = []
    for record in scan_result.records:
        feat = QgsFeature(qgs_fields)
        qgs_geom = QgsGeometry()
        if record.geometry_wkb:
            qgs_geom.fromWkb(record.geometry_wkb)
        feat.setGeometry(qgs_geom)
        if hasattr(record, "to_attributes") and callable(record.to_attributes):
            attrs = record.to_attributes(field_names)
        else:
            attrs = [getattr(record, name, None) for name in field_names]
        feat.setAttributes(attrs)
        features.append(feat)

    if features:
        provider.addFeatures(features)

    layer.updateExtents()
    apply_single_error_symbology(layer, scan_result.error_type)
    return layer


def _refresh_iface_layer(layer: Any, iface: Any) -> None:
    if iface is None:
        return
    layer_tree = iface.layerTreeView() if hasattr(iface, "layerTreeView") else None
    if layer_tree is not None and hasattr(layer_tree, "refreshLayerSymbology"):
        layer_tree.refreshLayerSymbology(layer.id())
    canvas = iface.mapCanvas() if hasattr(iface, "mapCanvas") else None
    if canvas is not None and hasattr(canvas, "refresh"):
        canvas.refresh()


def add_cleaned_layer_to_project(
    layer: Any,
    project: Any = None,
    iface: Any = None,
) -> Any:
    """Register a read-only fallback cleaned memory layer in the QGIS project."""
    _require_qgis()
    proj = project if project is not None else QgsProject.instance()
    if proj is not None:
        if proj.mapLayer(layer.id()) is None:
            proj.addMapLayer(layer)
        layer.triggerRepaint()
    _refresh_iface_layer(layer, iface)
    return layer


def add_or_replace_error_layer_in_project(
    scan_result: ScanResult,
    project: Any = None,
    iface: Any = None,
) -> Any:
    """Replace any existing temporary error layer with the same name and style it."""
    _require_qgis()
    proj = project if project is not None else QgsProject.instance()
    existing_ids = [
        lyr.id()
        for lyr in proj.mapLayers().values()
        if lyr.name() == scan_result.layer_name and lyr.providerType() == "memory"
    ]
    if existing_ids:
        proj.removeMapLayers(existing_ids)

    layer = create_temporary_error_layer(scan_result)
    apply_single_error_symbology(layer, scan_result.error_type)
    proj.addMapLayer(layer)
    layer.triggerRepaint()
    _refresh_iface_layer(layer, iface)

    return layer
