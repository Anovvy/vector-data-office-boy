"""Shared Qt UI helpers for Point, Line, and Polygon topology dialogs."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from qgis.core import QgsProject, QgsVectorLayer, QgsWkbTypes
from qgis.PyQt import QtWidgets
from qgis.PyQt.QtCore import Qt

from vector_data_office_boy.processing_provider.core_bridge import (
    ALL_ERROR_LAYER_NAMES,
    OperationSummary,
)

_ERROR_SCHEMA_FIELDS = frozenset({"error_id", "error_type", "severity", "oid_ref"})
_ERROR_LAYER_NAME_SET = frozenset(ALL_ERROR_LAYER_NAMES.values())

_HELP_CSS = """
<style>
  body {
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 10pt;
    line-height: 1.45;
    margin: 4px;
  }
  .help-header {
    border-bottom: 2px solid #3c78b5;
    padding-bottom: 6px;
    margin-bottom: 10px;
  }
  .help-title {
    font-size: 12.5pt;
    font-weight: 700;
    margin: 0 0 4px 0;
  }
  .help-meta {
    font-size: 9pt;
    opacity: 0.85;
    font-family: Consolas, "Courier New", monospace;
  }
  .badge {
    display: inline-block;
    padding: 1px 6px;
    border-radius: 3px;
    font-weight: 700;
    font-size: 8.5pt;
    color: #ffffff;
  }
  .section-heading {
    font-weight: 700;
    margin-top: 10px;
    margin-bottom: 3px;
  }
  ul {
    margin-top: 4px;
    margin-bottom: 6px;
    padding-left: 18px;
  }
  li {
    margin-bottom: 5px;
  }
  .example {
    font-style: italic;
    opacity: 0.92;
  }
  .diagram-box {
    background-color: #ffffff;
    border: 1px solid #d0d7de;
    border-radius: 6px;
    padding: 8px;
    margin: 10px 0 8px 0;
    text-align: center;
  }
</style>
"""


def build_help_html(
    title: str,
    type_default: str,
    function_text: str,
    extra_sections: list[tuple[str, str]],
    *,
    accent_color: str = "#3c78b5",
    badge_text: str = "",
    diagram_file: str = "",
    diagram_width: int = 320,
) -> str:
    """Format a QGIS Processing-style HTML help page."""
    badge_html = (
        f'<span class="badge" style="background-color:{accent_color};">'
        f"{html.escape(badge_text)}</span> "
        if badge_text
        else ""
    )
    diagram_html = (
        f'<div class="diagram-box">'
        f'<img src="{html.escape(diagram_file)}" width="{int(diagram_width)}" '
        f'alt="Topology diagram"/></div>'
        if diagram_file
        else ""
    )
    sections_html = "".join(
        f'<div class="section-heading">{html.escape(heading)}</div><div>{body}</div>'
        for heading, body in extra_sections
    )
    return (
        f"<html><head>{_HELP_CSS}</head><body>"
        f'<div class="help-header" style="border-bottom-color:{accent_color};">'
        f'<div class="help-title">{badge_html}{html.escape(title)}</div>'
        f'<div class="help-meta">Type / Default: {html.escape(type_default)}</div>'
        f"</div>"
        f'<div class="section-heading">Function:</div>'
        f"<div>{function_text}</div>"
        f"{diagram_html}"
        f"{sections_html}"
        f"</body></html>"
    )


def configure_help_browser_resources(help_browser: QtWidgets.QTextBrowser) -> None:
    """Register help diagram directory as a search path on QTextBrowser."""
    diagrams_dir = Path(__file__).resolve().parent.parent / "resources" / "help_diagrams"
    help_browser.setSearchPaths([str(diagrams_dir)])


def is_plugin_error_layer(layer: QgsVectorLayer) -> bool:
    """Identify temporary diagnostic error layers created by this plugin."""
    if layer.customProperty("vector_data_office_boy/error_type"):
        return True
    if layer.customProperty("vdob_error_type"):
        return True
    if layer.name() in _ERROR_LAYER_NAME_SET:
        return True
    if layer.providerType() == "memory":
        field_names = {field.name().lower() for field in layer.fields()}
        if _ERROR_SCHEMA_FIELDS.issubset(field_names):
            return True
    return False


def configure_split_dialog_layout(
    splitter: QtWidgets.QSplitter,
    tbl_summary: QtWidgets.QTableWidget,
    progress_bar: QtWidgets.QProgressBar,
) -> None:
    """Configure standard splitter proportions, summary table headers, and progress bar."""
    splitter.setSizes([580, 420])
    header = tbl_summary.horizontalHeader()
    header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeMode.Stretch)
    progress_bar.setRange(0, 100)
    progress_bar.setValue(0)


def populate_vector_layer_combo(
    combo: QtWidgets.QComboBox,
    geom_type: QgsWkbTypes.GeometryType,
    iface: Any = None,
    *,
    leading_items: tuple[tuple[str, Any], ...] = (),
) -> None:
    """Populate a QComboBox with eligible QgsVectorLayers of the requested geometry type."""
    current_data = combo.currentData()
    active_layer = iface.activeLayer() if iface is not None else None
    active_layer_id = (
        active_layer.id()
        if isinstance(active_layer, QgsVectorLayer)
        and active_layer.isValid()
        and active_layer.geometryType() == geom_type
        and not is_plugin_error_layer(active_layer)
        else None
    )

    combo.blockSignals(True)
    try:
        combo.clear()
        for label, data in leading_items:
            combo.addItem(label, data)

        project = QgsProject.instance()
        if project is None:
            return

        layers = [
            layer
            for layer in project.mapLayers().values()
            if isinstance(layer, QgsVectorLayer)
            and layer.isValid()
            and layer.geometryType() == geom_type
            and not is_plugin_error_layer(layer)
        ]
        layers.sort(key=lambda lyr: lyr.name().lower())

        for layer in layers:
            crs_auth = layer.crs().authid() if layer.crs().isValid() else "No CRS"
            label = f"{layer.name()} [{crs_auth}] ({layer.featureCount()} features)"
            combo.addItem(label, layer.id())

        if leading_items:
            if current_data is not None:
                idx = combo.findData(current_data)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
        else:
            target_id = current_data or active_layer_id
            if target_id:
                idx = combo.findData(target_id)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
    finally:
        combo.blockSignals(False)


def get_validated_layer(
    parent: QtWidgets.QWidget,
    combo: QtWidgets.QComboBox,
    geometry_label: str,
    *,
    require_non_editable: bool = False,
) -> QgsVectorLayer | None:
    """Retrieve and validate the selected QgsVectorLayer from a combo box."""
    layer_id = combo.currentData()
    project = QgsProject.instance()
    layer = project.mapLayer(layer_id) if (project is not None and layer_id) else None
    if not isinstance(layer, QgsVectorLayer) or not layer.isValid():
        QtWidgets.QMessageBox.warning(
            parent,
            "Vector Data Office Boy",
            f"Please select a valid {geometry_label} layer in General Parameters.",
        )
        return None

    if require_non_editable and layer.isEditable():
        QtWidgets.QMessageBox.warning(
            parent,
            "Unsaved Layer Edits",
            f"Layer '{layer.name()}' currently has an active edit session in QGIS.\n\n"
            "Please save or roll back your edits before running Fix It so the source file "
            "can be overwritten safely.",
        )
        return None
    return layer


def upsert_summary_row(
    table: QtWidgets.QTableWidget,
    summary_rows: dict[tuple[str, str], int],
    section: str,
    action: str,
    count: int | str,
    metric_value: float | str,
    status: str,
) -> None:
    """Insert or update a summary row for a (Section, Action) pair."""
    key = (section, action)
    if key in summary_rows:
        row_idx = summary_rows[key]
    else:
        row_idx = table.rowCount()
        table.insertRow(row_idx)
        summary_rows[key] = row_idx

    metric_text = (
        f"{metric_value:.4f}"
        if isinstance(metric_value, (int, float))
        else str(metric_value)
    )
    values = (section, action, str(count), metric_text, status)
    for col_idx, val in enumerate(values):
        item = QtWidgets.QTableWidgetItem(val)
        if col_idx in (2, 3):
            item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        table.setItem(row_idx, col_idx, item)


def notify_memory_fallback(
    parent: QtWidgets.QWidget,
    layer_name: str,
    summary: OperationSummary,
    append_log: Any,
) -> None:
    """Ensure fallback memory layer is registered once and notify the user."""
    if not summary.wrote_to_memory_layer:
        return
    fb_name = summary.fallback_layer_name or f"{layer_name}_Cleaned"
    project = QgsProject.instance()
    if (
        project is not None
        and summary.layer is not None
        and not project.mapLayersByName(fb_name)
    ):
        project.addMapLayer(summary.layer)

    append_log(
        f"Source '{layer_name}' is read-only or locked; cleaned output was written "
        f"to temporary memory layer '{fb_name}'."
    )
    QtWidgets.QMessageBox.information(
        parent,
        "Read-Only Source Fallback",
        f"Source layer '{layer_name}' is read-only or locked.\n\n"
        f"Cleaned features were written to a new temporary memory layer named "
        f"'{fb_name}' in the QGIS Layers panel.",
    )


def install_help_event_filters(
    dialog: QtWidgets.QDialog,
    help_widget_map: dict[Any, str],
    interactive_widgets: list[tuple[str, QtWidgets.QWidget]],
    show_help_fn: Any,
) -> None:
    """Register eventFilter and value/index change signals for contextual help."""
    for key, widget in interactive_widgets:
        help_widget_map[widget] = key
        widget.installEventFilter(dialog)

        if isinstance(widget, (QtWidgets.QDoubleSpinBox, QtWidgets.QSpinBox)):
            line_edit = widget.lineEdit()
            if line_edit is not None:
                help_widget_map[line_edit] = key
                line_edit.installEventFilter(dialog)
            widget.valueChanged.connect(lambda _val, k=key: show_help_fn(k))
        elif isinstance(widget, QtWidgets.QComboBox):
            widget.currentIndexChanged.connect(lambda _idx, k=key: show_help_fn(k))
        elif isinstance(widget, QtWidgets.QCheckBox):
            widget.toggled.connect(lambda _checked, k=key: show_help_fn(k))


def populate_attr_match_mode_combo(
    combo: QtWidgets.QComboBox,
    ignore_label: str,
) -> None:
    """Populate Attribute Matching Mode combo with All Non-ID, Ignore, and Multi-Field modes."""
    prev_data = combo.currentData()
    combo.blockSignals(True)
    try:
        combo.clear()
        combo.addItem("(All Non-ID Attributes)", "all_non_id")
        combo.addItem(ignore_label, "ignore_attributes")
        combo.addItem("Select Specific Fields (1 or more)...", "field")
        if prev_data is not None:
            idx = combo.findData(prev_data)
            if idx >= 0:
                combo.setCurrentIndex(idx)
    finally:
        combo.blockSignals(False)


def get_checked_field_names(list_widget: QtWidgets.QListWidget) -> tuple[str, ...]:
    """Return the checked attribute field names from a checkable QListWidget."""
    selected: list[str] = []
    for idx in range(list_widget.count()):
        item = list_widget.item(idx)
        if item is not None and item.checkState() == Qt.CheckState.Checked:
            name = item.text().strip()
            if name:
                selected.append(name)
    return tuple(selected)


def update_checked_fields_label(
    list_widget: QtWidgets.QListWidget,
    count_label: QtWidgets.QLabel,
) -> None:
    """Update the live selection counter label beside Select All / Clear buttons."""
    checked = get_checked_field_names(list_widget)
    count = len(checked)
    if count == 0:
        count_label.setText("0 fields selected")
    elif count == 1:
        count_label.setText(f"1 field selected: {checked[0]}")
    elif count <= 3:
        count_label.setText(f"{count} fields selected: {', '.join(checked)}")
    else:
        preview = ", ".join(checked[:3])
        count_label.setText(f"{count} fields selected: {preview} (+{count - 3} more)")


def populate_checkable_field_list(
    list_widget: QtWidgets.QListWidget,
    layer: Any,
    count_label: QtWidgets.QLabel,
) -> None:
    """Populate a checkable QListWidget from a layer's fields while preserving checked names."""
    previously_checked = set(get_checked_field_names(list_widget))
    list_widget.blockSignals(True)
    try:
        list_widget.clear()
        if isinstance(layer, QgsVectorLayer) and layer.isValid():
            for field in layer.fields():
                fname = str(field.name())
                item = QtWidgets.QListWidgetItem(fname)
                item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                state = (
                    Qt.CheckState.Checked
                    if fname in previously_checked
                    else Qt.CheckState.Unchecked
                )
                item.setCheckState(state)
                list_widget.addItem(item)
    finally:
        list_widget.blockSignals(False)
    update_checked_fields_label(list_widget, count_label)


def set_all_checkable_fields(
    list_widget: QtWidgets.QListWidget,
    checked: bool,
    count_label: QtWidgets.QLabel,
) -> None:
    """Check or uncheck all items in a checkable field QListWidget."""
    target_state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
    list_widget.blockSignals(True)
    try:
        for idx in range(list_widget.count()):
            item = list_widget.item(idx)
            if item is not None:
                item.setCheckState(target_state)
    finally:
        list_widget.blockSignals(False)
    update_checked_fields_label(list_widget, count_label)


def validate_attr_match_fields(
    parent: QtWidgets.QWidget,
    match_mode: str,
    list_widget: QtWidgets.QListWidget,
) -> tuple[bool, tuple[str, ...]]:
    """Validate that at least one field is checked when multi-field mode is active."""
    if match_mode != "field":
        return True, ()
    checked = get_checked_field_names(list_widget)
    if not checked:
        QtWidgets.QMessageBox.warning(
            parent,
            "Attribute Field Selection Required",
            "Please check at least one attribute field in the field list when "
            "'Select Specific Fields (1 or more)...' mode is active.",
        )
        return False, ()
    return True, checked


def configure_non_modal_window(dialog: QtWidgets.QDialog) -> None:
    """Configure a dialog as a non-modal top-level window with minimize/maximize buttons."""
    dialog.setWindowFlags(
        Qt.WindowType.Window
        | Qt.WindowType.WindowSystemMenuHint
        | Qt.WindowType.WindowMinimizeButtonHint
        | Qt.WindowType.WindowMaximizeButtonHint
        | Qt.WindowType.WindowCloseButtonHint
    )
    dialog.setModal(False)


def restore_and_focus_dialog(dialog: QtWidgets.QDialog) -> None:
    """Restore a minimized or hidden non-modal dialog and bring it to focus."""
    state = dialog.windowState()
    if state & Qt.WindowState.WindowMinimized:
        dialog.setWindowState(
            (state & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive
        )
    if dialog.windowState() & Qt.WindowState.WindowMaximized:
        dialog.showMaximized()
    else:
        dialog.showNormal()
    dialog.raise_()
    dialog.activateWindow()
