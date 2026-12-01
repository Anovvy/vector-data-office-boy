"""Shared base class for Point and Line QGIS Processing algorithms."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from vector_data_office_boy.processing_provider.core_bridge import (
    ensure_core_available,
    extract_operation_summary,
    invoke_core_operation,
    register_error_layer,
)

try:
    from qgis.core import (
        QgsCoordinateReferenceSystem,
        QgsFeature,
        QgsField,
        QgsFields,
        QgsGeometry,
        QgsProcessingAlgorithm,
        QgsProcessingException,
        QgsProcessingOutputNumber,
        QgsProcessingOutputVectorLayer,
        QgsProcessingParameterBoolean,
        QgsProcessingParameterFeatureSink,
        QgsProcessingParameterNumber,
        QgsProcessingParameterVectorLayer,
        QgsProject,
    )
    from qgis.PyQt.QtCore import QMetaType, QVariant

    QGIS_AVAILABLE = True
except ImportError:  # pragma: no cover - allows importing package outside QGIS
    QGIS_AVAILABLE = False
    QgsProcessingAlgorithm = object  # type: ignore[assignment,misc]
    QMetaType = None  # type: ignore[assignment,misc]
    QVariant = None  # type: ignore[assignment,misc]


class _BaseVectorTopologyAlgorithm(QgsProcessingAlgorithm):
    """Shared base class for Point and Line Scan/Fix Processing algorithms."""

    INPUT = "INPUT"
    OUTPUT = "OUTPUT"
    OUTPUT_LAYER = "OUTPUT_LAYER"
    ERROR_COUNT = "ERROR_COUNT"
    FIXED_COUNT = "FIXED_COUNT"
    ADD_STYLED_LAYER = "ADD_STYLED_LAYER"
    RECALC_ATTRS = "RECALC_ATTRS"
    SELECTED_ONLY = "SELECTED_ONLY"
    CURVE_CHORD_TOL_M = "CURVE_CHORD_TOL_M"

    _alg_name: str = ""
    _display_name: str = ""
    _group_name: str = ""
    _group_id: str = ""
    _short_help: str = ""
    _section_label: str = ""
    _geom_label: str = "vector"
    _expected_geom_type: Any = None
    _input_source_type: Any = None
    _sink_source_type: Any = None
    _fallback_wkb_type: Any = None
    _scan_field_specs: tuple[tuple[str, str], ...] = ()

    def createInstance(self) -> _BaseVectorTopologyAlgorithm:
        """Create a fresh instance for the QGIS Processing registry."""
        return type(self)()

    def name(self) -> str:
        """Return unique machine-readable algorithm ID."""
        return self._alg_name

    def displayName(self) -> str:
        """Return human-readable algorithm title."""
        return self._display_name

    def group(self) -> str:
        """Return Processing Toolbox subgroup title."""
        return self._group_name

    def groupId(self) -> str:
        """Return Processing Toolbox subgroup identifier."""
        return self._group_id

    def shortHelpString(self) -> str:
        """Return English algorithm help text."""
        return self._short_help

    def flags(self) -> Any:
        """Execute on the main thread when reading/modifying live QGIS layers."""
        if not QGIS_AVAILABLE:
            return 0
        return super().flags() | QgsProcessingAlgorithm.Flag.FlagNoThreading

    def _require_valid_layer(
        self,
        parameters: dict[str, Any],
        context: Any,
        *,
        for_fix: bool = False,
    ) -> Any:
        """Fetch and validate the input vector layer."""
        if not QGIS_AVAILABLE:
            raise RuntimeError("QGIS Processing environment is not available.")
        ensure_core_available()

        layer = self.parameterAsVectorLayer(parameters, self.INPUT, context)
        if layer is None or not layer.isValid():
            raise QgsProcessingException(f"Please select a valid {self._geom_label} vector layer.")
        if (
            self._expected_geom_type is not None
            and layer.geometryType() != self._expected_geom_type
        ):
            raise QgsProcessingException(
                f"Input layer must be a {self._geom_label} geometry layer."
            )
        if for_fix and layer.isEditable():
            raise QgsProcessingException(
                "Input layer currently has an active edit session. Save or roll back edits "
                "before running an in-place geometry fix."
            )
        return layer

    def _add_common_input_layer_param(self, label: str) -> None:
        """Register the mandatory input layer parameter."""
        self.addParameter(
            QgsProcessingParameterVectorLayer(
                self.INPUT,
                label,
                [self._input_source_type],
            )
        )

    def _add_common_execution_params(self, *, include_recalc: bool = False) -> None:
        """Register shared selected-only, curve tolerance, and optional attribute recalculation."""
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.SELECTED_ONLY,
                "Process selected features only",
                defaultValue=False,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.CURVE_CHORD_TOL_M,
                "Curve Chord Tolerance (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=0.005,
                minValue=0.0001,
                maxValue=5.0,
            )
        )
        if include_recalc:
            self.addParameter(
                QgsProcessingParameterBoolean(
                    self.RECALC_ATTRS,
                    "Recalculate length attribute fields after fix",
                    defaultValue=True,
                )
            )

    @staticmethod
    def _build_field(name: str, kind: str) -> Any:
        """Construct a QgsField using Qt6 QMetaType.Type with Qt5 QVariant fallback."""
        if QMetaType is not None and hasattr(QMetaType, "Type"):
            qmeta_map = {
                "int": QMetaType.Type.Int,
                "double": QMetaType.Type.Double,
                "string": QMetaType.Type.QString,
            }
            try:
                return QgsField(name, qmeta_map[kind])
            except TypeError:
                pass
        qvar_map = {
            "int": QVariant.Int,
            "double": QVariant.Double,
            "string": QVariant.String,
        }
        return QgsField(name, qvar_map[kind])

    @classmethod
    def _build_scan_fields(cls) -> Any:
        """Build the diagnostic scan attribute schema for this geometry family."""
        fields = QgsFields()
        for name, kind in cls._scan_field_specs:
            fields.append(cls._build_field(name, kind))
        return fields

    def _register_scan_outputs(self, output_label: str) -> None:
        """Register common scan sink, styled-layer toggle, and error count output."""
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.ADD_STYLED_LAYER,
                "Add or replace styled temporary error layer in current QGIS project",
                defaultValue=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT,
                output_label,
                self._sink_source_type,
            )
        )
        self.addOutput(QgsProcessingOutputNumber(self.ERROR_COUNT, "Detected Error Count"))

    def _register_fix_outputs(self, output_label: str) -> None:
        """Register in-place fix outputs."""
        self.addOutput(QgsProcessingOutputVectorLayer(self.OUTPUT_LAYER, output_label))
        self.addOutput(QgsProcessingOutputNumber(self.FIXED_COUNT, "Repaired Item Count"))

    def _run_scan(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
        scan_fn: Callable[..., Any],
        config: Any,
    ) -> dict[str, Any]:
        """Execute a core scan function and populate Processing sink outputs."""
        layer = self._require_valid_layer(parameters, context, for_fix=False)
        add_styled = self.parameterAsBool(parameters, self.ADD_STYLED_LAYER, context)

        feedback.pushInfo(f"Scanning '{layer.name()}' for {self._section_label}...")
        scan_result = invoke_core_operation(scan_fn, layer, config)
        summary = extract_operation_summary(
            scan_result,
            section=self._section_label,
            action="Scan",
        )

        mem_layer = summary.layer
        if add_styled:
            project = context.project() or QgsProject.instance()
            if project is not None:
                registered = register_error_layer(scan_result, project, None)
                if mem_layer is None and registered is not None:
                    mem_layer = registered

        if mem_layer is not None:
            fields = mem_layer.fields()
            wkb_type = mem_layer.wkbType()
            crs = mem_layer.crs()
        else:
            fields = self._build_scan_fields()
            wkb_type = self._fallback_wkb_type
            crs_wkt = getattr(scan_result, "crs_wkt", "")
            crs = (
                QgsCoordinateReferenceSystem.fromWkt(crs_wkt)
                if crs_wkt
                else layer.crs()
            )

        sink, dest_id = self.parameterAsSink(
            parameters,
            self.OUTPUT,
            context,
            fields,
            wkb_type,
            crs,
        )
        if sink is None:
            raise QgsProcessingException("Unable to create output error feature sink.")

        if mem_layer is not None:
            for feat in mem_layer.getFeatures():
                if feedback.isCanceled():
                    break
                sink.addFeature(QgsFeature(feat))
        elif hasattr(scan_result, "records"):
            field_names = tuple(f.name() for f in fields)
            for rec in scan_result.records:
                if feedback.isCanceled():
                    break
                feat = QgsFeature(fields)
                if hasattr(rec, "to_attributes") and callable(rec.to_attributes):
                    feat.setAttributes(rec.to_attributes(field_names))
                else:
                    feat.setAttributes([getattr(rec, name, None) for name in field_names])
                geom = QgsGeometry()
                if rec.geometry_wkb:
                    geom.fromWkb(rec.geometry_wkb)
                feat.setGeometry(geom)
                sink.addFeature(feat)

        feedback.pushInfo(
            f"{self._section_label} scan complete: {summary.count} error(s) ({summary.status})."
        )
        for msg in summary.messages:
            feedback.pushInfo(f"  - {msg}")

        return {
            self.OUTPUT: dest_id,
            self.ERROR_COUNT: summary.count,
        }

    def _run_fix(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
        fix_fn: Callable[..., Any],
        config: Any,
        *,
        recalc_attrs: bool = False,
    ) -> dict[str, Any]:
        """Execute a core fix function, reload the layer, and report fallback status."""
        layer = self._require_valid_layer(parameters, context, for_fix=True)

        feedback.pushInfo(f"Fixing {self._section_label} on '{layer.name()}'...")
        fix_result = invoke_core_operation(
            fix_fn,
            layer,
            config,
            recalc_attrs=recalc_attrs,
        )
        summary = extract_operation_summary(
            fix_result,
            section=self._section_label,
            action="Fix It",
        )

        layer.reload()
        layer.triggerRepaint()

        output_layer_id = layer.id()
        if summary.wrote_to_memory_layer:
            fb_name = summary.fallback_layer_name or f"{layer.name()}_Cleaned"
            feedback.pushInfo(
                f"Source '{layer.name()}' is read-only or locked; cleaned output was written "
                f"to temporary memory layer '{fb_name}'."
            )
            project = context.project() or QgsProject.instance()
            if project is not None:
                matches = project.mapLayersByName(fb_name)
                if matches:
                    output_layer_id = matches[-1].id()

        feedback.pushInfo(
            f"{self._section_label} fix complete: {summary.count} item(s) processed "
            f"({summary.status})."
        )
        for msg in summary.messages:
            feedback.pushInfo(f"  - {msg}")

        return {
            self.OUTPUT_LAYER: output_layer_id,
            self.FIXED_COUNT: summary.count,
        }


__all__ = ["QGIS_AVAILABLE", "_BaseVectorTopologyAlgorithm"]
