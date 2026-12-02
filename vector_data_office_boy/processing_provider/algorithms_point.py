"""QGIS Processing algorithms for Point Topology (2 Scan + 2 Fix)."""

from __future__ import annotations

from typing import Any

from vector_data_office_boy.processing_provider.algorithms_base import (
    QGIS_AVAILABLE,
    _BaseVectorTopologyAlgorithm,
)
from vector_data_office_boy.processing_provider.core_bridge import (
    ATTR_MATCH_MODE_LABELS,
    ATTR_MATCH_MODE_SLUGS,
    POINT_DUPLICATE_FIX_RULE_LABELS,
    build_point_duplicate_config,
    build_point_multipart_config,
    fix_point_duplicates,
    fix_point_multiparts,
    scan_point_duplicates,
    scan_point_multiparts,
)

if QGIS_AVAILABLE:
    from qgis.core import (
        QgsProcessing,
        QgsProcessingException,
        QgsProcessingParameterEnum,
        QgsProcessingParameterField,
        QgsProcessingParameterNumber,
        QgsWkbTypes,
    )


class _BasePointAlgorithm(_BaseVectorTopologyAlgorithm):
    """Base configuration for Point Topology Processing algorithms."""

    _geom_label = "point"
    _expected_geom_type = QgsWkbTypes.GeometryType.PointGeometry if QGIS_AVAILABLE else None
    _input_source_type = QgsProcessing.SourceType.TypeVectorPoint if QGIS_AVAILABLE else None
    _sink_source_type = QgsProcessing.SourceType.TypeVectorPoint if QGIS_AVAILABLE else None
    _fallback_wkb_type = QgsWkbTypes.Type.Point if QGIS_AVAILABLE else None
    _scan_field_specs = (
        ("error_id", "int"),
        ("error_type", "string"),
        ("severity", "string"),
        ("fid_1", "int"),
        ("fid_2", "string"),
        ("oid_ref", "string"),
        ("dist_m", "double"),
        ("cluster_sz", "int"),
        ("error_x", "double"),
        ("error_y", "double"),
    )


class _BasePointDuplicateAlgorithm(_BasePointAlgorithm):
    """Shared parameter definitions for Point Duplicate Scan and Fix algorithms."""

    TOLERANCE_M = "TOLERANCE_M"
    MATCH_MODE = "MATCH_MODE"
    MATCH_FIELD = "MATCH_FIELD"

    def _add_duplicate_scan_params(self) -> None:
        self._add_common_input_layer_param("Input Point Layer")
        self.addParameter(
            QgsProcessingParameterNumber(
                self.TOLERANCE_M,
                "Cluster Distance Tolerance (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=0.001,
                minValue=0.0,
                maxValue=1000.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.MATCH_MODE,
                "Attribute Matching Mode",
                options=list(ATTR_MATCH_MODE_LABELS),
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterField(
                self.MATCH_FIELD,
                "Attribute Field(s) (used when Mode is 'Selected Attribute Fields')",
                parentLayerParameterName=self.INPUT,
                allowMultiple=True,
                optional=True,
            )
        )

    def _resolve_match_mode_and_fields(
        self,
        parameters: dict[str, Any],
        context: Any,
    ) -> tuple[str, tuple[str, ...]]:
        mode_idx = self.parameterAsEnum(parameters, self.MATCH_MODE, context)
        mode_idx = max(0, min(mode_idx, len(ATTR_MATCH_MODE_SLUGS) - 1))
        match_mode = ATTR_MATCH_MODE_SLUGS[mode_idx]
        selected_fields = tuple(
            str(f).strip()
            for f in self.parameterAsFields(parameters, self.MATCH_FIELD, context)
            if str(f).strip()
        )
        if match_mode == "field" and not selected_fields:
            raise QgsProcessingException(
                "Please select at least one Attribute Field when Attribute Matching Mode is "
                "'Selected Attribute Fields (1 or more)'."
            )
        return match_mode, selected_fields


class ScanPointDuplicatesAlgorithm(_BasePointDuplicateAlgorithm):
    """Scan a point layer for duplicate or stacked point clusters."""

    _alg_name = "scan_point_duplicates"
    _display_name = "1. Scan Duplicate Points"
    _group_name = "Point Topology (Scan)"
    _group_id = "point_scan"
    _section_label = "1. Duplicate Points"
    _short_help = (
        "Detects coincident or near-coincident duplicate point clusters within the specified "
        "distance tolerance and attribute matching mode. Outputs a diagnostic point layer styled "
        "in Red (#FF2400)."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        """Define algorithm parameters and outputs."""
        if not QGIS_AVAILABLE:
            return
        self._add_duplicate_scan_params()
        self._add_common_execution_params(include_recalc=False)
        self._register_scan_outputs("Duplicate Point Errors (Red)")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        """Run duplicate point scan."""
        match_mode, match_fields = self._resolve_match_mode_and_fields(parameters, context)
        cfg = build_point_duplicate_config(
            tolerance_m=self.parameterAsDouble(parameters, self.TOLERANCE_M, context),
            match_mode=match_mode,
            match_fields=match_fields,
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=False,
        )
        return self._run_scan(parameters, context, feedback, scan_point_duplicates, cfg)


class ScanPointMultipartsAlgorithm(_BasePointAlgorithm):
    """Scan a point layer for MultiPoint features with more than one part."""

    _alg_name = "scan_point_multiparts"
    _display_name = "2. Scan Multipart Points"
    _group_name = "Point Topology (Scan)"
    _group_id = "point_scan"
    _section_label = "2. Multipart Points"
    _short_help = (
        "Detects MultiPoint features containing multiple point vertices and outputs a diagnostic "
        "point layer styled in Orange (#FF8C00)."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        """Define algorithm parameters and outputs."""
        if not QGIS_AVAILABLE:
            return
        self._add_common_input_layer_param("Input Point Layer")
        self._add_common_execution_params(include_recalc=False)
        self._register_scan_outputs("Multipart Point Errors (Orange)")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        """Run multipart point scan."""
        cfg = build_point_multipart_config(
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=False,
        )
        return self._run_scan(parameters, context, feedback, scan_point_multiparts, cfg)


class FixPointDuplicatesAlgorithm(_BasePointDuplicateAlgorithm):
    """Resolve duplicate point clusters by deleting duplicates or offsetting radially."""

    FIX_RULE = "FIX_RULE"
    OFFSET_DISTANCE_M = "OFFSET_DISTANCE_M"

    _alg_name = "fix_point_duplicates"
    _display_name = "1. Fix Duplicate Points (In-Place)"
    _group_name = "Point Topology (Fix)"
    _group_id = "point_fix"
    _section_label = "1. Duplicate Points"
    _short_help = (
        "Resolves detected duplicate point clusters either by retaining one feature per cluster "
        "or by nudging stacked points radially, overwriting the source layer atomically in place "
        "(or writing to a temporary memory layer when the source is read-only)."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        """Define algorithm parameters and outputs."""
        if not QGIS_AVAILABLE:
            return
        self._add_duplicate_scan_params()
        self.addParameter(
            QgsProcessingParameterEnum(
                self.FIX_RULE,
                "Resolution Rule",
                options=list(POINT_DUPLICATE_FIX_RULE_LABELS),
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.OFFSET_DISTANCE_M,
                "Radial Offset Distance (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=1.0,
                minValue=0.01,
                maxValue=1000.0,
            )
        )
        self._add_common_execution_params(include_recalc=False)
        self._register_fix_outputs("Cleaned Point Layer")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        """Run in-place duplicate point repair."""
        match_mode, match_fields = self._resolve_match_mode_and_fields(parameters, context)
        cfg = build_point_duplicate_config(
            tolerance_m=self.parameterAsDouble(parameters, self.TOLERANCE_M, context),
            match_mode=match_mode,
            match_fields=match_fields,
            rule_index=self.parameterAsEnum(parameters, self.FIX_RULE, context),
            offset_distance_m=self.parameterAsDouble(parameters, self.OFFSET_DISTANCE_M, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=False,
        )
        return self._run_fix(
            parameters,
            context,
            feedback,
            fix_point_duplicates,
            cfg,
            recalc_attrs=False,
        )


class FixPointMultipartsAlgorithm(_BasePointAlgorithm):
    """Explode MultiPoint features into single-part Point features."""

    _alg_name = "fix_point_multiparts"
    _display_name = "2. Fix Multipart Points (In-Place)"
    _group_name = "Point Topology (Fix)"
    _group_id = "point_fix"
    _section_label = "2. Multipart Points"
    _short_help = (
        "Explodes MultiPoint features containing multiple parts into individual single-part Point "
        "features with duplicated attributes."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        """Define algorithm parameters and outputs."""
        if not QGIS_AVAILABLE:
            return
        self._add_common_input_layer_param("Input Point Layer")
        self._add_common_execution_params(include_recalc=False)
        self._register_fix_outputs("Cleaned Point Layer")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        """Run in-place multipart point explosion."""
        cfg = build_point_multipart_config(
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=False,
        )
        return self._run_fix(
            parameters,
            context,
            feedback,
            fix_point_multiparts,
            cfg,
            recalc_attrs=False,
        )


ALL_POINT_ALGORITHMS: tuple[type[_BaseVectorTopologyAlgorithm], ...] = (
    ScanPointDuplicatesAlgorithm,
    ScanPointMultipartsAlgorithm,
    FixPointDuplicatesAlgorithm,
    FixPointMultipartsAlgorithm,
)

__all__ = [
    "ALL_POINT_ALGORITHMS",
    "FixPointDuplicatesAlgorithm",
    "FixPointMultipartsAlgorithm",
    "ScanPointDuplicatesAlgorithm",
    "ScanPointMultipartsAlgorithm",
]
