"""Tests for symbology constants, metadata, UI XML, help diagrams, and PyQGIS integration."""

from __future__ import annotations

import configparser
import os
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator

import pytest
from PIL import Image

from tests.conftest import REPO_ROOT
from vector_data_office_boy import classFactory
from vector_data_office_boy.core import (
    ALL_ERROR_LAYER_NAMES,
    ERROR_COLORS,
    ERROR_GAP,
    ERROR_LAYER_NAMES,
    ERROR_LINE_DANGLE,
    ERROR_LINE_INTERSECT,
    ERROR_LINE_MULTIPART,
    ERROR_LINE_OVERLAP,
    ERROR_LINE_PSEUDO_NODE,
    ERROR_LINE_SELF_INTERSECT,
    ERROR_LINE_SELF_OVERLAP,
    ERROR_LINE_SHARP_CORNER,
    ERROR_LINE_TOUCH_INTERIOR,
    ERROR_OVERLAP,
    ERROR_POINT_DUPLICATE,
    ERROR_POINT_MULTIPART,
    ERROR_SELF_INTERSECTION,
    ERROR_SLIVER,
    LINE_ERROR_LAYER_NAMES,
    LINE_SCAN_ATTRIBUTE_FIELDS,
    POINT_ERROR_LAYER_NAMES,
    POINT_SCAN_ATTRIBUTE_FIELDS,
    SCAN_ATTRIBUTE_FIELDS,
    ScanResult,
    TopologyErrorRecord,
)
from vector_data_office_boy.core.geom_backend import build_marker_point, build_marker_polygon
from vector_data_office_boy.core.symbology import (
    HAS_QGIS,
    apply_single_error_symbology,
    create_temporary_error_layer,
)

PLUGIN_DIR = REPO_ROOT / "vector_data_office_boy"
METADATA_PATH = PLUGIN_DIR / "metadata.txt"
UI_DIR = PLUGIN_DIR / "ui"
UI_PATH = UI_DIR / "office_boy_dialog_base.ui"
POINT_UI_PATH = UI_DIR / "point_dialog_base.ui"
LINE_UI_PATH = UI_DIR / "line_dialog_base.ui"
DIAGRAMS_DIR = PLUGIN_DIR / "resources" / "help_diagrams"

EMOJI_PATTERN = re.compile(
    "["
    "\U0001f300-\U0001f5ff"
    "\U0001f600-\U0001f64f"
    "\U0001f680-\U0001f6ff"
    "\U0001f900-\U0001f9ff"
    "\U0001fa70-\U0001faff"
    "\u2600-\u26ff"
    "\u2700-\u27bf"
    "]+",
    flags=re.UNICODE,
)

REQUIRED_UI_OBJECT_NAMES: tuple[str, ...] = (
    "tabMain",
    "tabParameters",
    "tabLog",
    "cmbInputLayer",
    "btnRefreshLayers",
    "chkRecalcAttrs",
    "chkPruneSpikes",
    "spinSpikeAngle",
    "btnScanSelfIntersect",
    "btnFixSelfIntersect",
    "cmbOverlapRule",
    "spinMinOverlapArea",
    "chkIncludeMicroOverlap",
    "btnScanOverlap",
    "btnFixOverlap",
    "cmbGapRule",
    "btnScanGap",
    "btnFixGap",
    "spinSliverArea",
    "spinSliverPP",
    "spinSliverMaxAreaPP",
    "spinPartMinArea",
    "cmbSliverRule",
    "btnScanSliver",
    "btnFixSliver",
    "txtParameterHelp",
    "tblSummary",
    "txtLog",
    "progressBar",
    "btnClose",
)

EXPECTED_HELP_DIAGRAM_FILES: tuple[str, ...] = (
    "poly_self_intersection.png",
    "poly_overlap.png",
    "poly_gap.png",
    "poly_sliver.png",
    "point_duplicate.png",
    "point_multipart.png",
    "line_multipart.png",
    "line_self_overlap.png",
    "line_self_intersect.png",
    "line_sharp_corner.png",
    "line_overlap.png",
    "line_intersect.png",
    "line_touch_interior.png",
    "line_dangle.png",
    "line_pseudo_node.png",
)

EXPECTED_ALGORITHM_NAMES: set[str] = {
    "scan_ring_self_intersections",
    "scan_overlaps",
    "scan_internal_gaps",
    "scan_slivers",
    "fix_ring_self_intersections",
    "fix_overlaps",
    "fix_internal_gaps",
    "fix_slivers",
    "scan_point_duplicates",
    "scan_point_multiparts",
    "fix_point_duplicates",
    "fix_point_multiparts",
    "scan_line_multiparts",
    "scan_line_self_overlaps",
    "scan_line_self_intersections",
    "scan_line_sharp_corners",
    "scan_line_overlaps",
    "scan_line_intersections",
    "scan_line_touch_interior",
    "scan_line_dangles",
    "scan_line_pseudo_nodes",
    "fix_line_multiparts",
    "fix_line_self_overlaps",
    "fix_line_self_intersections",
    "fix_line_sharp_corners",
    "fix_line_overlaps",
    "fix_line_intersections",
    "fix_line_touch_interior",
    "fix_line_dangles",
    "fix_line_pseudo_nodes",
}


@pytest.fixture(scope="module")
def qgis_app() -> Iterator[object]:
    """Initialize a headless QgsApplication once per module when PyQGIS is available."""
    if not HAS_QGIS:
        yield None
        return

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from qgis.core import QgsApplication

    existing = QgsApplication.instance()
    if existing is not None:
        yield existing
        return

    app = QgsApplication([], False)
    app.initQgis()
    yield app
    app.exitQgis()


def test_error_colors_and_layer_names_contract() -> None:
    """Verify exact color codes, stroke styles, and layer names for all 15 rules."""
    assert len(ERROR_COLORS) == 15
    assert ERROR_COLORS[ERROR_SELF_INTERSECTION]["fill"] == "#FF8C00"
    assert ERROR_COLORS[ERROR_OVERLAP]["fill"] == "#FF2400"
    assert ERROR_COLORS[ERROR_GAP]["fill"] == "#9B30FF"
    assert ERROR_COLORS[ERROR_SLIVER]["fill"] == "#FFD700"
    assert ERROR_COLORS[ERROR_POINT_DUPLICATE]["fill"] == "#FF2400"
    assert ERROR_COLORS[ERROR_POINT_MULTIPART]["fill"] == "#FF8C00"
    assert ERROR_COLORS[ERROR_LINE_MULTIPART]["fill"] == "#FF8C00"
    assert ERROR_COLORS[ERROR_LINE_SELF_OVERLAP]["fill"] == "#FF5500"
    assert ERROR_COLORS[ERROR_LINE_SELF_INTERSECT]["fill"] == "#E6007A"
    assert ERROR_COLORS[ERROR_LINE_SHARP_CORNER]["fill"] == "#0077FF"
    assert ERROR_COLORS[ERROR_LINE_OVERLAP]["fill"] == "#FF2400"
    assert ERROR_COLORS[ERROR_LINE_INTERSECT]["fill"] == "#D90429"
    assert ERROR_COLORS[ERROR_LINE_TOUCH_INTERIOR]["fill"] == "#00B4D8"
    assert ERROR_COLORS[ERROR_LINE_DANGLE]["fill"] == "#9B30FF"
    assert ERROR_COLORS[ERROR_LINE_PSEUDO_NODE]["fill"] == "#FFD700"

    for error_type, style in ERROR_COLORS.items():
        assert style["stroke"] == style["fill"], (
            f"Stroke color must match fill color for {error_type}"
        )
        if style.get("geom_type") == "Point":
            assert style.get("marker_outline") == "#FFFFFF"

    assert ERROR_COLORS[ERROR_SELF_INTERSECTION]["stroke_width_mm"] == 5.0
    assert ERROR_COLORS[ERROR_OVERLAP]["stroke_width_mm"] == 1.5
    assert ERROR_COLORS[ERROR_GAP]["stroke_width_mm"] == 5.0
    assert ERROR_COLORS[ERROR_SLIVER]["stroke_width_mm"] == 5.0

    assert ERROR_LAYER_NAMES == {
        ERROR_SELF_INTERSECTION: "Error_Ring_Self_Intersection",
        ERROR_OVERLAP: "Error_Overlap_Polygon",
        ERROR_GAP: "Error_Internal_Gap",
        ERROR_SLIVER: "Error_Sliver_Polygon",
    }
    assert POINT_ERROR_LAYER_NAMES == {
        ERROR_POINT_DUPLICATE: "Error_Point_Duplicate",
        ERROR_POINT_MULTIPART: "Error_Point_Multipart",
    }
    assert LINE_ERROR_LAYER_NAMES == {
        ERROR_LINE_MULTIPART: "Error_Line_Multipart",
        ERROR_LINE_SELF_OVERLAP: "Error_Line_Self_Overlap",
        ERROR_LINE_SELF_INTERSECT: "Error_Line_Self_Intersection",
        ERROR_LINE_SHARP_CORNER: "Error_Line_Sharp_Corner",
        ERROR_LINE_OVERLAP: "Error_Line_Overlap",
        ERROR_LINE_INTERSECT: "Error_Line_Intersection",
        ERROR_LINE_TOUCH_INTERIOR: "Error_Line_Touch_Interior",
        ERROR_LINE_DANGLE: "Error_Line_Dangle",
        ERROR_LINE_PSEUDO_NODE: "Error_Line_Pseudo_Node",
    }
    assert len(ALL_ERROR_LAYER_NAMES) == 15
    assert ALL_ERROR_LAYER_NAMES == {
        **ERROR_LAYER_NAMES,
        **POINT_ERROR_LAYER_NAMES,
        **LINE_ERROR_LAYER_NAMES,
    }


def test_metadata_txt_required_keys() -> None:
    """Verify metadata.txt adheres to QGIS Plugin Repository v1.1.2 specifications."""
    assert METADATA_PATH.is_file()
    parser = configparser.RawConfigParser()
    parser.optionxform = str
    parser.read(METADATA_PATH, encoding="utf-8")
    assert parser.has_section("general")
    general = dict(parser.items("general"))

    assert general["name"] == "Vector Data Office Boy"
    assert general["version"] == "1.1.2"
    assert general["qgisMinimumVersion"] == "3.22"
    assert general["author"] == "Bayu Nabiil"
    assert general["email"] == "bayunabiil1365@gmail.com"
    assert general["license"] == "GPL-2.0-or-later"
    assert general["tracker"] == "https://github.com/Anovvy/vector-data-office-boy/issues"
    assert general["repository"] == "https://github.com/Anovvy/vector-data-office-boy"
    assert general["homepage"] == "https://github.com/Anovvy/vector-data-office-boy"
    assert general["icon"] == "resources/icon.png"
    assert general["hasProcessingProvider"] == "yes"
    assert general["supportsQt6"] == "True"
    for icon_name in ("icon.png", "icon_point.png", "icon_line.png", "icon_polygon.png"):
        assert (PLUGIN_DIR / "resources" / icon_name).is_file()
    assert (PLUGIN_DIR / "LICENSE").is_file()


def test_qt6_scoped_enums_compliance() -> None:
    """Verify plugin Python modules use Qt6-compatible scoped Qt and QGIS enums."""
    unscoped_patterns = (
        r"\bQt\.Window\b",
        r"\bQt\.(?:WindowMinimized|WindowMaximized|WindowActive|WindowMinimizeButtonHint|WindowMaximizeButtonHint|WindowSystemMenuHint|WindowCloseButtonHint)\b",
        r"\bQt\.Align(?:Right|Left|Center|Top|Bottom|VCenter|HCenter)\b",
        r"\bQt\.(?:ItemIsUserCheckable|Checked|Unchecked)\b",
        r"\bQEvent\.(?:FocusIn|Enter|MouseButtonPress)\b",
        r"\bQHeaderView\.(?:ResizeToContents|Stretch)\b",
        r"\bQToolButton\.InstantPopup\b",
        r"\bQgsWkbTypes\.(?:PolygonGeometry|PointGeometry|LineGeometry|MultiPolygon|Point|MultiPoint|LineString|MultiLineString)\b",
        r"\bQgsProcessing\.(?:TypeVectorPolygon|TypeVectorPoint|TypeVectorLine)\b",
        r"\bQgsProcessingAlgorithm\.FlagNoThreading\b",
        r"\bQgsProcessingParameterNumber\.(?:Double|Integer)\b",
        r"\bQVariant\.Type\.\w+\b",
    )
    compiled = [re.compile(pattern) for pattern in unscoped_patterns]
    for py_path in sorted(PLUGIN_DIR.rglob("*.py")):
        if "__pycache__" in py_path.parts:
            continue
        source = py_path.read_text(encoding="utf-8")
        for regex in compiled:
            match = regex.search(source)
            assert match is None, (
                f"Unscoped Qt5/QGIS enum '{match.group(0)}' found in {py_path.relative_to(REPO_ROOT)}"
            )


def test_zero_emoji_compliance_in_plugin_and_readme() -> None:
    """Enforce zero-emoji policy across README.md and all plugin source/UI files."""
    readme_path = REPO_ROOT / "README.md"
    assert readme_path.is_file()
    readme_text = readme_path.read_text(encoding="utf-8")
    assert not EMOJI_PATTERN.search(readme_text), "Emoji detected inside README.md"

    text_extensions = {".py", ".ui", ".txt", ".md"}
    for path in sorted(PLUGIN_DIR.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        if path.suffix.lower() not in text_extensions:
            continue
        content = path.read_text(encoding="utf-8")
        assert not EMOJI_PATTERN.search(content), f"Emoji detected inside {path}"


def test_all_ui_xml_files_use_standard_widgets_and_clean_terminology() -> None:
    """Verify all 3 .ui XML files use standard Qt widgets, Help title, and clean wording."""
    ui_files = (UI_PATH, POINT_UI_PATH, LINE_UI_PATH)
    forbidden_substrings = (
        "Parameter Help",
        "(Orange)",
        "(Red)",
        "(Yellow)",
        "(TEMA/JENIS)",
    )
    forbidden_words = ("BIG", "OSM", "RDTR")

    for ui_file in ui_files:
        assert ui_file.is_file(), f"Missing UI file: {ui_file}"
        raw_text = ui_file.read_text(encoding="utf-8")
        for bad in forbidden_substrings:
            assert bad not in raw_text, f"Forbidden label '{bad}' found in {ui_file.name}"
        for bad_word in forbidden_words:
            assert not re.search(rf"\b{bad_word}\b", raw_text), (
                f"Forbidden term '{bad_word}' found in {ui_file.name}"
            )

        tree = ET.parse(ui_file)
        root = tree.getroot()
        assert root.findall(".//customwidgets") == [], f"Found <customwidgets> in {ui_file.name}"
        assert root.findall(".//customwidget") == [], f"Found <customwidget> in {ui_file.name}"

        widget_classes = {elem.attrib.get("class", "") for elem in root.findall(".//widget")}
        qgs_classes = sorted(cls for cls in widget_classes if cls.startswith("Qgs"))
        assert qgs_classes == [], f"Forbidden Qgs* widget classes in {ui_file.name}: {qgs_classes}"

        grp_help = next(
            (e for e in root.findall(".//widget") if e.attrib.get("name") == "grpHelp"),
            None,
        )
        assert grp_help is not None, f"Missing grpHelp in {ui_file.name}"
        title_str = grp_help.find("./property[@name='title']/string")
        assert title_str is not None and title_str.text == "Help", (
            f"grpHelp title in {ui_file.name} must be 'Help'"
        )

    poly_names = {
        elem.attrib["name"]
        for elem in ET.parse(UI_PATH).getroot().findall(".//widget")
        if "name" in elem.attrib
    }
    missing = [name for name in REQUIRED_UI_OBJECT_NAMES if name not in poly_names]
    assert missing == [], f"Missing required widget objectName(s) in polygon .ui: {missing}"


def test_help_diagrams_exist_and_have_vertical_portrait_dimensions() -> None:
    """Verify all 15 help diagram PNGs exist and are oriented vertically (height > width)."""
    assert DIAGRAMS_DIR.is_dir()
    for filename in EXPECTED_HELP_DIAGRAM_FILES:
        img_path = DIAGRAMS_DIR / filename
        assert img_path.is_file(), f"Missing help diagram: {img_path}"
        with Image.open(img_path) as img:
            width, height = img.size
        assert height > width, (
            f"Help diagram {filename} must be vertical/portrait (got {width}x{height})"
        )


@pytest.mark.skipif(not HAS_QGIS, reason="PyQGIS is not available in this Python environment.")
@pytest.mark.parametrize(
    ("error_type", "geom_kind", "expected_hex"),
    [
        (ERROR_SELF_INTERSECTION, "Polygon", "#ff8c00"),
        (ERROR_OVERLAP, "Polygon", "#ff2400"),
        (ERROR_GAP, "Polygon", "#9b30ff"),
        (ERROR_SLIVER, "Polygon", "#ffd700"),
        (ERROR_POINT_DUPLICATE, "Point", "#ff2400"),
        (ERROR_POINT_MULTIPART, "Point", "#ff8c00"),
        (ERROR_LINE_OVERLAP, "LineString", "#ff2400"),
        (ERROR_LINE_DANGLE, "Point", "#9b30ff"),
        (ERROR_LINE_PSEUDO_NODE, "Point", "#ffd700"),
    ],
)
def test_pyqgis_temporary_error_layer_and_single_symbol_renderer(
    qgis_app: object,
    error_type: str,
    geom_kind: str,
    expected_hex: str,
) -> None:
    """Verify PyQGIS temporary memory layers across Polygon, Point, and Line error types."""
    _ = qgis_app
    from qgis.core import QgsCoordinateReferenceSystem, QgsSingleSymbolRenderer
    from shapely.geometry import LineString

    crs_wkt = QgsCoordinateReferenceSystem("EPSG:32748").toWkt()
    if geom_kind == "Point":
        geom = build_marker_point(680000.0, 9300000.0)
        schema = (
            POINT_SCAN_ATTRIBUTE_FIELDS
            if error_type in POINT_ERROR_LAYER_NAMES
            else LINE_SCAN_ATTRIBUTE_FIELDS
        )
    elif geom_kind == "LineString":
        geom = LineString([(680000.0, 9300000.0), (680050.0, 9300000.0)])
        schema = LINE_SCAN_ATTRIBUTE_FIELDS
    else:
        geom = build_marker_polygon(680000.0, 9300000.0, radius_m=5.0)
        schema = SCAN_ATTRIBUTE_FIELDS

    record = TopologyErrorRecord(
        error_id=1,
        error_type=error_type,
        severity="HIGH",
        fid_1=10,
        fid_2="11",
        oid_ref="10,11",
        area_m2=float(geom.area),
        perim_m=float(geom.length),
        pp_index=0.99 if geom_kind == "Polygon" else 0.0,
        error_x=680000.0,
        error_y=9300000.0,
        geometry_wkb=geom.wkb,
        length_m=float(geom.length),
        dist_m=1.0,
        angle_deg=15.0,
        cluster_sz=2,
    )
    scan_res = ScanResult(
        error_type=error_type,
        layer_name=ALL_ERROR_LAYER_NAMES[error_type],
        crs_wkt=crs_wkt,
        error_count=1,
        total_area_m2=float(geom.area),
        records=[record],
        logs=["Unit test scan result."],
        geom_type=geom_kind,
        attribute_fields=schema,
    )

    layer = create_temporary_error_layer(scan_res)
    assert layer.isValid()
    assert layer.providerType() == "memory"
    assert layer.name() == ALL_ERROR_LAYER_NAMES[error_type]
    assert tuple(f.name() for f in layer.fields()) == schema
    assert layer.featureCount() == 1

    apply_single_error_symbology(layer, error_type)
    renderer = layer.renderer()
    assert isinstance(renderer, QgsSingleSymbolRenderer)
    symbol = renderer.symbol()
    assert symbol.color().name().lower() == expected_hex


@pytest.mark.skipif(not HAS_QGIS, reason="PyQGIS is not available in this Python environment.")
def test_pyqgis_all_dialogs_provider_menu_and_toolbar(qgis_app: object) -> None:
    """Verify 30 Processing algorithms, all 3 dialogs, ? diagrams, multi-field pickers, & GUI."""
    _ = qgis_app
    from qgis.core import QgsApplication
    from qgis.PyQt import QtWidgets
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QToolButton

    from vector_data_office_boy.processing_provider import VectorDataOfficeBoyProvider
    from vector_data_office_boy.ui.line_dialog import (
        PARAMETER_HELP_DOCS as LINE_HELP_DOCS,
    )
    from vector_data_office_boy.ui.line_dialog import (
        LineTopologyDialog,
    )
    from vector_data_office_boy.ui.office_boy_dialog import (
        PARAMETER_HELP_DOCS as POLY_HELP_DOCS,
    )
    from vector_data_office_boy.ui.office_boy_dialog import (
        OfficeBoyDialog,
    )
    from vector_data_office_boy.ui.point_dialog import (
        PARAMETER_HELP_DOCS as POINT_HELP_DOCS,
    )
    from vector_data_office_boy.ui.point_dialog import (
        PointTopologyDialog,
    )

    plugin = classFactory(None)
    poly_dlg = None
    pt_dlg = None
    ln_dlg = None
    try:
        plugin.initGui()
        assert plugin.menu is not None and not plugin.menu.icon().isNull()
        assert len(plugin.actions) == 3
        for act in plugin.actions:
            assert not act.icon().isNull()
        assert plugin.tool_button is not None
        assert (
            plugin.tool_button.popupMode()
            == QToolButton.ToolButtonPopupMode.InstantPopup
        )

        registry = QgsApplication.processingRegistry()
        provider = (
            registry.providerById("vector_data_office_boy")
            if registry is not None
            else None
        )
        if provider is None:
            provider = VectorDataOfficeBoyProvider()
            provider.loadAlgorithms()

        alg_names = {alg.name() for alg in provider.algorithms()}
        assert len(alg_names) == 30
        assert alg_names == EXPECTED_ALGORITHM_NAMES

        polygon_alg_names = {
            "scan_self_intersections",
            "fix_self_intersections",
            "scan_overlaps",
            "fix_overlaps",
            "scan_gaps",
            "fix_gaps",
            "scan_slivers",
            "fix_slivers",
        }
        for alg in provider.algorithms():
            if alg.name() in polygon_alg_names:
                param_names = {p.name() for p in alg.parameterDefinitions()}
                assert "SELECTED_ONLY" in param_names, f"{alg.name()} missing SELECTED_ONLY"
                assert "CURVE_CHORD_TOL_M" in param_names, f"{alg.name()} missing CURVE_CHORD_TOL_M"

        poly_dlg = OfficeBoyDialog(iface=None)
        pt_dlg = PointTopologyDialog(iface=None)
        ln_dlg = LineTopologyDialog(iface=None)

        for dlg, docs in (
            (poly_dlg, POLY_HELP_DOCS),
            (pt_dlg, POINT_HELP_DOCS),
            (ln_dlg, LINE_HELP_DOCS),
        ):
            for key in set(dlg._help_widget_map.values()):
                assert key in docs, f"Missing help doc for {key}"
                dlg._show_help_for(key)
                assert len(dlg.txtParameterHelp.toPlainText().strip()) > 20

        # Click every ? help button and verify its vertical diagram is referenced in HTML
        poly_help_btns = (
            (poly_dlg.btnHelpSelfIntersect, "poly_self_intersection.png"),
            (poly_dlg.btnHelpOverlap, "poly_overlap.png"),
            (poly_dlg.btnHelpGap, "poly_gap.png"),
            (poly_dlg.btnHelpSliver, "poly_sliver.png"),
        )
        pt_help_btns = (
            (pt_dlg.btnHelpPointDuplicate, "point_duplicate.png"),
            (pt_dlg.btnHelpPointMultipart, "point_multipart.png"),
        )
        ln_help_btns = (
            (ln_dlg.btnHelpLineMultipart, "line_multipart.png"),
            (ln_dlg.btnHelpLineSelfOverlap, "line_self_overlap.png"),
            (ln_dlg.btnHelpLineSelfIntersect, "line_self_intersect.png"),
            (ln_dlg.btnHelpLineSharpCorner, "line_sharp_corner.png"),
            (ln_dlg.btnHelpLineOverlap, "line_overlap.png"),
            (ln_dlg.btnHelpLineIntersect, "line_intersect.png"),
            (ln_dlg.btnHelpLineTouchInterior, "line_touch_interior.png"),
            (ln_dlg.btnHelpLineDangle, "line_dangle.png"),
            (ln_dlg.btnHelpLinePseudoNode, "line_pseudo_node.png"),
        )
        for dlg, btns in (
            (poly_dlg, poly_help_btns),
            (pt_dlg, pt_help_btns),
            (ln_dlg, ln_help_btns),
        ):
            for btn, expected_png in btns:
                btn.click()
                assert expected_png in dlg.txtParameterHelp.toHtml()

        # Verify multi-field picker controls toggle cleanly when 'field' mode is chosen
        pt_field_idx = pt_dlg.cmbAttrMatchField.findData("field")
        assert pt_field_idx >= 0
        pt_dlg.cmbAttrMatchField.setCurrentIndex(pt_field_idx)
        assert pt_dlg.widgetAttrFields.isHidden() is False

        ln_field_idx = ln_dlg.cmbPseudoAttrField.findData("field")
        assert ln_field_idx >= 0
        ln_dlg.cmbPseudoAttrField.setCurrentIndex(ln_field_idx)
        assert ln_dlg.widgetPseudoAttrFields.isHidden() is False

        # Verify plugin.run_* instantiates top-level dialogs with Minimize/Maximize and restores them
        for opener, attr_name in (
            (plugin.run_point, "point_dialog"),
            (plugin.run_line, "line_dialog"),
            (plugin.run_polygon, "dialog"),
        ):
            opener()
            QtWidgets.QApplication.processEvents()
            managed_dlg = getattr(plugin, attr_name)
            assert managed_dlg is not None
            assert managed_dlg.parent() is None
            flags = managed_dlg.windowFlags()
            assert bool(flags & Qt.WindowType.WindowMinimizeButtonHint)
            assert bool(flags & Qt.WindowType.WindowMaximizeButtonHint)
            assert bool(flags & Qt.WindowType.WindowSystemMenuHint)
            assert bool(flags & Qt.WindowType.WindowCloseButtonHint)

            managed_dlg.showMinimized()
            QtWidgets.QApplication.processEvents()
            assert managed_dlg.isMinimized()

            opener()
            QtWidgets.QApplication.processEvents()
            assert not managed_dlg.isMinimized()
            assert not (managed_dlg.windowState() & Qt.WindowState.WindowMinimized)
            assert managed_dlg.isVisible()
    finally:
        for dlg in (poly_dlg, pt_dlg, ln_dlg):
            if dlg is not None:
                dlg.cleanup()
                dlg.close()
                dlg.deleteLater()
        plugin.unload()
