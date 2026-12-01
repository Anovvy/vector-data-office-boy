"""QGIS Processing algorithms for Line Topology (9 Scan + 9 Fix)."""

from __future__ import annotations

from typing import Any

from vector_data_office_boy.processing_provider.algorithms_base import (
    QGIS_AVAILABLE,
    _BaseVectorTopologyAlgorithm,
)
from vector_data_office_boy.processing_provider.core_bridge import (
    ATTR_MATCH_MODE_LABELS,
    ATTR_MATCH_MODE_SLUGS,
    ELEVATION_MODE_LABELS,
    ELEVATION_MODE_SLUGS,
    LINE_AOI_MODE_LABELS,
    LINE_AOI_MODE_SLUGS,
    LINE_DANGLE_MODE_LABELS,
    LINE_INTERSECT_RULE_LABELS,
    LINE_OVERLAP_RULE_LABELS,
    LINE_SELF_INTERSECT_RULE_LABELS,
    LINE_SHARP_CORNER_RULE_LABELS,
    LINE_UNDERSHOOT_RULE_LABELS,
    build_line_dangle_config,
    build_line_intersect_config,
    build_line_multipart_config,
    build_line_overlap_config,
    build_line_pseudo_node_config,
    build_line_self_intersect_config,
    build_line_self_overlap_config,
    build_line_sharp_corner_config,
    build_line_touch_interior_config,
    extract_aoi_wkb_from_layer,
    fix_line_dangles,
    fix_line_intersections,
    fix_line_multiparts,
    fix_line_overlaps,
    fix_line_pseudo_nodes,
    fix_line_self_intersections,
    fix_line_self_overlaps,
    fix_line_sharp_corners,
    fix_line_touch_interior,
    scan_line_dangles,
    scan_line_intersections,
    scan_line_multiparts,
    scan_line_overlaps,
    scan_line_pseudo_nodes,
    scan_line_self_intersections,
    scan_line_self_overlaps,
    scan_line_sharp_corners,
    scan_line_touch_interior,
)

if QGIS_AVAILABLE:
    from qgis.core import (
        QgsProcessing,
        QgsProcessingException,
        QgsProcessingParameterBoolean,
        QgsProcessingParameterEnum,
        QgsProcessingParameterField,
        QgsProcessingParameterNumber,
        QgsProcessingParameterVectorLayer,
        QgsWkbTypes,
    )


class _BaseLineAlgorithm(_BaseVectorTopologyAlgorithm):
    """Base configuration for Line Topology Processing algorithms."""

    _geom_label = "line"
    _expected_geom_type = QgsWkbTypes.GeometryType.LineGeometry if QGIS_AVAILABLE else None
    _input_source_type = QgsProcessing.SourceType.TypeVectorLine if QGIS_AVAILABLE else None
    _sink_source_type = QgsProcessing.SourceType.TypeVectorPoint if QGIS_AVAILABLE else None
    _fallback_wkb_type = QgsWkbTypes.Type.Point if QGIS_AVAILABLE else None
    _scan_field_specs = (
        ("error_id", "int"),
        ("error_type", "string"),
        ("severity", "string"),
        ("fid_1", "int"),
        ("fid_2", "string"),
        ("oid_ref", "string"),
        ("length_m", "double"),
        ("dist_m", "double"),
        ("angle_deg", "double"),
        ("error_x", "double"),
        ("error_y", "double"),
    )

    def _resolve_elevation_params(
        self,
        parameters: dict[str, Any],
        context: Any,
        mode_key: str,
        field_key: str,
    ) -> tuple[str, str]:
        idx = self.parameterAsEnum(parameters, mode_key, context)
        idx = max(0, min(idx, len(ELEVATION_MODE_SLUGS) - 1))
        elev_mode = ELEVATION_MODE_SLUGS[idx]
        elev_field = self.parameterAsString(parameters, field_key, context).strip()
        if elev_mode == "field" and not elev_field:
            raise QgsProcessingException(
                "Please select an Elevation Attribute Field when Elevation Mode is "
                "'Elevation Attribute Field'."
            )
        return elev_mode, elev_field

    def _resolve_match_params(
        self,
        parameters: dict[str, Any],
        context: Any,
        mode_key: str,
        field_key: str,
    ) -> tuple[str, str]:
        idx = self.parameterAsEnum(parameters, mode_key, context)
        idx = max(0, min(idx, len(ATTR_MATCH_MODE_SLUGS) - 1))
        match_mode = ATTR_MATCH_MODE_SLUGS[idx]
        match_field = self.parameterAsString(parameters, field_key, context).strip()
        if match_mode == "field" and not match_field:
            raise QgsProcessingException(
                "Please select an Attribute Field when Attribute Matching Mode is 'Specific Field'."
            )
        return match_mode, match_field


class _BaseLineLinearErrorScanAlgorithm(_BaseLineAlgorithm):
    """Line scan algorithm whose diagnostic output features are LineString/MultiLineString."""

    _sink_source_type = QgsProcessing.SourceType.TypeVectorLine if QGIS_AVAILABLE else None
    _fallback_wkb_type = QgsWkbTypes.Type.MultiLineString if QGIS_AVAILABLE else None


class _BaseLineFixAlgorithm(_BaseLineAlgorithm):
    """Base for all 9 Line Topology Fix algorithms."""

    _group_name = "Line Topology (Fix)"
    _group_id = "line_fix"


# ---------------------------------------------------------------------------
# 1.1 Must Be Single Part (BIG 2.6)
# ---------------------------------------------------------------------------


class ScanLineMultipartsAlgorithm(_BaseLineLinearErrorScanAlgorithm):
    """Scan a line layer for MultiLineString features with multiple parts."""

    _alg_name = "scan_line_multiparts"
    _display_name = "1.1 Scan Multipart Lines"
    _group_name = "Line Topology (Scan)"
    _group_id = "line_scan"
    _section_label = "1.1 Must Be Single Part"
    _short_help = (
        "Detects MultiLineString features containing multiple disconnected or unmerged parts "
        "(BIG 2.6 Must Be Single Part) and outputs a styled diagnostic line layer."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_common_input_layer_param("Input Line Layer")
        self._add_common_execution_params(include_recalc=False)
        self._register_scan_outputs("Multipart Line Errors (Orange)")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        cfg = build_line_multipart_config(
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=False,
        )
        return self._run_scan(parameters, context, feedback, scan_line_multiparts, cfg)


class FixLineMultipartsAlgorithm(_BaseLineFixAlgorithm):
    """Explode MultiLineString features into single-part LineStrings."""

    MERGE_CONNECTED_FIRST = "MERGE_CONNECTED_FIRST"

    _alg_name = "fix_line_multiparts"
    _display_name = "1.1 Fix Multipart Lines (In-Place)"
    _section_label = "1.1 Must Be Single Part"
    _short_help = (
        "Optionally welds connected segments first, then explodes MultiLineString features into "
        "single-part LineString records with duplicated attributes."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_common_input_layer_param("Input Line Layer")
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.MERGE_CONNECTED_FIRST,
                "Merge contiguous segments with identical attributes before exploding",
                defaultValue=False,
            )
        )
        self._add_common_execution_params(include_recalc=True)
        self._register_fix_outputs("Cleaned Line Layer")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        recalc = self.parameterAsBool(parameters, self.RECALC_ATTRS, context)
        cfg = build_line_multipart_config(
            merge_connected_first=self.parameterAsBool(
                parameters, self.MERGE_CONNECTED_FIRST, context
            ),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=recalc,
        )
        return self._run_fix(
            parameters, context, feedback, fix_line_multiparts, cfg, recalc_attrs=recalc
        )


# ---------------------------------------------------------------------------
# 1.2 Must Not Self-Overlap (BIG 2.4)
# ---------------------------------------------------------------------------


class ScanLineSelfOverlapsAlgorithm(_BaseLineLinearErrorScanAlgorithm):
    """Scan a line layer for single-feature self-overlapping segments."""

    MIN_OVERLAP_LEN_M = "MIN_OVERLAP_LEN_M"

    _alg_name = "scan_line_self_overlaps"
    _display_name = "1.2 Scan Line Self-Overlaps"
    _group_name = "Line Topology (Scan)"
    _group_id = "line_scan"
    _section_label = "1.2 Must Not Self-Overlap"
    _short_help = (
        "Detects sub-segments where a single line feature doubles back over itself "
        "(BIG 2.4 Must Not Self-Overlap)."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_common_input_layer_param("Input Line Layer")
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_OVERLAP_LEN_M,
                "Minimum Self-Overlap Length (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=0.01,
                minValue=0.0,
                maxValue=1000.0,
            )
        )
        self._add_common_execution_params(include_recalc=False)
        self._register_scan_outputs("Line Self-Overlap Errors")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        cfg = build_line_self_overlap_config(
            min_overlap_len_m=self.parameterAsDouble(parameters, self.MIN_OVERLAP_LEN_M, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=False,
        )
        return self._run_scan(parameters, context, feedback, scan_line_self_overlaps, cfg)


class FixLineSelfOverlapsAlgorithm(_BaseLineFixAlgorithm):
    """Remove redundant doubled-back sub-segments within individual line features."""

    MIN_OVERLAP_LEN_M = "MIN_OVERLAP_LEN_M"

    _alg_name = "fix_line_self_overlaps"
    _display_name = "1.2 Fix Line Self-Overlaps (In-Place)"
    _section_label = "1.2 Must Not Self-Overlap"
    _short_help = "Deduplicates self-overlapping segments inside single line features."

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_common_input_layer_param("Input Line Layer")
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_OVERLAP_LEN_M,
                "Minimum Self-Overlap Length (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=0.01,
                minValue=0.0,
                maxValue=1000.0,
            )
        )
        self._add_common_execution_params(include_recalc=True)
        self._register_fix_outputs("Cleaned Line Layer")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        recalc = self.parameterAsBool(parameters, self.RECALC_ATTRS, context)
        cfg = build_line_self_overlap_config(
            min_overlap_len_m=self.parameterAsDouble(parameters, self.MIN_OVERLAP_LEN_M, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=recalc,
        )
        return self._run_fix(
            parameters, context, feedback, fix_line_self_overlaps, cfg, recalc_attrs=recalc
        )


# ---------------------------------------------------------------------------
# 1.3 Must Not Self-Intersect (BIG 2.3)
# ---------------------------------------------------------------------------


class ScanLineSelfIntersectionsAlgorithm(_BaseLineAlgorithm):
    """Scan a line layer for interior self-intersection points."""

    _alg_name = "scan_line_self_intersections"
    _display_name = "1.3 Scan Line Self-Intersections"
    _group_name = "Line Topology (Scan)"
    _group_id = "line_scan"
    _section_label = "1.3 Must Not Self-Intersect"
    _short_help = (
        "Detects interior self-crossings inside individual line features (BIG 2.3 Must Not "
        "Self-Intersect) and outputs a diagnostic point error layer."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_common_input_layer_param("Input Line Layer")
        self._add_common_execution_params(include_recalc=False)
        self._register_scan_outputs("Line Self-Intersection Errors")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        cfg = build_line_self_intersect_config(
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=False,
        )
        return self._run_scan(parameters, context, feedback, scan_line_self_intersections, cfg)


class FixLineSelfIntersectionsAlgorithm(_BaseLineFixAlgorithm):
    """Repair line self-intersections by splitting or removing small accidental loops."""

    FIX_RULE = "FIX_RULE"
    MAX_LOOP_LENGTH_M = "MAX_LOOP_LENGTH_M"

    _alg_name = "fix_line_self_intersections"
    _display_name = "1.3 Fix Line Self-Intersections (In-Place)"
    _section_label = "1.3 Must Not Self-Intersect"
    _short_help = (
        "Resolves interior line self-intersections either by splitting at crossings or removing "
        "small accidental loops below Max Loop Length."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_common_input_layer_param("Input Line Layer")
        self.addParameter(
            QgsProcessingParameterEnum(
                self.FIX_RULE,
                "Self-Intersection Fix Rule",
                options=list(LINE_SELF_INTERSECT_RULE_LABELS),
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MAX_LOOP_LENGTH_M,
                "Max Loop Length to Remove (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=5.0,
                minValue=0.0,
                maxValue=10000.0,
            )
        )
        self._add_common_execution_params(include_recalc=True)
        self._register_fix_outputs("Cleaned Line Layer")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        recalc = self.parameterAsBool(parameters, self.RECALC_ATTRS, context)
        cfg = build_line_self_intersect_config(
            rule_index=self.parameterAsEnum(parameters, self.FIX_RULE, context),
            max_loop_length_m=self.parameterAsDouble(parameters, self.MAX_LOOP_LENGTH_M, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=recalc,
        )
        return self._run_fix(
            parameters, context, feedback, fix_line_self_intersections, cfg, recalc_attrs=recalc
        )


# ---------------------------------------------------------------------------
# 1.4 Sharp Road Cornering (OSM Quality)
# ---------------------------------------------------------------------------


class _BaseLineSharpCornerAlgorithm(_BaseLineAlgorithm):
    MIN_CORNER_ANGLE_DEG = "MIN_CORNER_ANGLE_DEG"
    MAX_LEG_LENGTH_M = "MAX_LEG_LENGTH_M"
    IGNORE_JUNCTION_NODES = "IGNORE_JUNCTION_NODES"

    def _add_sharp_corner_scan_params(self) -> None:
        self._add_common_input_layer_param("Input Line Layer")
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_CORNER_ANGLE_DEG,
                "Minimum Corner Angle (deg)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=30.0,
                minValue=1.0,
                maxValue=179.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MAX_LEG_LENGTH_M,
                "Max Adjacent Leg Length (m, 0 = unlimited)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=0.0,
                minValue=0.0,
                maxValue=10000.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.IGNORE_JUNCTION_NODES,
                "Ignore sharp angles at network junctions (degree >= 3)",
                defaultValue=True,
            )
        )


class ScanLineSharpCornersAlgorithm(_BaseLineSharpCornerAlgorithm):
    """Scan a line layer for acute sharp corners and kickback vertices."""

    _alg_name = "scan_line_sharp_corners"
    _display_name = "1.4 Scan Sharp Road Corners"
    _group_name = "Line Topology (Scan)"
    _group_id = "line_scan"
    _section_label = "1.4 Sharp Road Cornering"
    _short_help = (
        "Detects interior line vertices sharper than Minimum Corner Angle (OSM Quality), "
        "optionally ignoring network junctions."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_sharp_corner_scan_params()
        self._add_common_execution_params(include_recalc=False)
        self._register_scan_outputs("Sharp Road Corner Errors")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        cfg = build_line_sharp_corner_config(
            min_corner_angle_deg=self.parameterAsDouble(
                parameters, self.MIN_CORNER_ANGLE_DEG, context
            ),
            max_leg_length_m=self.parameterAsDouble(parameters, self.MAX_LEG_LENGTH_M, context),
            ignore_junction_nodes=self.parameterAsBool(
                parameters, self.IGNORE_JUNCTION_NODES, context
            ),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=False,
        )
        return self._run_scan(parameters, context, feedback, scan_line_sharp_corners, cfg)


class FixLineSharpCornersAlgorithm(_BaseLineSharpCornerAlgorithm, _BaseLineFixAlgorithm):
    """Round sharp road corners with Bezier fillets or prune kickback vertices."""

    FIX_RULE = "FIX_RULE"
    FILLET_DISTANCE_M = "FILLET_DISTANCE_M"
    SMOOTH_SEGMENTS = "SMOOTH_SEGMENTS"

    _alg_name = "fix_line_sharp_corners"
    _display_name = "1.4 Fix Sharp Road Corners (In-Place)"
    _section_label = "1.4 Sharp Road Cornering"
    _short_help = (
        "Smooths acute road vertices with quadratic Bezier fillets or prunes sharp kickback "
        "vertices in place."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_sharp_corner_scan_params()
        self.addParameter(
            QgsProcessingParameterEnum(
                self.FIX_RULE,
                "Corner Fix Rule",
                options=list(LINE_SHARP_CORNER_RULE_LABELS),
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.FILLET_DISTANCE_M,
                "Fillet Distance (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=3.0,
                minValue=0.1,
                maxValue=1000.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SMOOTH_SEGMENTS,
                "Bezier Smoothing Segments",
                type=QgsProcessingParameterNumber.Type.Integer,
                defaultValue=5,
                minValue=1,
                maxValue=32,
            )
        )
        self._add_common_execution_params(include_recalc=True)
        self._register_fix_outputs("Cleaned Line Layer")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        recalc = self.parameterAsBool(parameters, self.RECALC_ATTRS, context)
        cfg = build_line_sharp_corner_config(
            min_corner_angle_deg=self.parameterAsDouble(
                parameters, self.MIN_CORNER_ANGLE_DEG, context
            ),
            max_leg_length_m=self.parameterAsDouble(parameters, self.MAX_LEG_LENGTH_M, context),
            ignore_junction_nodes=self.parameterAsBool(
                parameters, self.IGNORE_JUNCTION_NODES, context
            ),
            rule_index=self.parameterAsEnum(parameters, self.FIX_RULE, context),
            fillet_distance_m=self.parameterAsDouble(parameters, self.FILLET_DISTANCE_M, context),
            smooth_segments=self.parameterAsInt(parameters, self.SMOOTH_SEGMENTS, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=recalc,
        )
        return self._run_fix(
            parameters, context, feedback, fix_line_sharp_corners, cfg, recalc_attrs=recalc
        )


# ---------------------------------------------------------------------------
# 2.1 Must Not Overlap (BIG 2.1)
# ---------------------------------------------------------------------------


class _BaseLineOverlapAlgorithm(_BaseLineAlgorithm):
    MIN_OVERLAP_LEN_M = "MIN_OVERLAP_LEN_M"
    ELEVATION_MODE = "ELEVATION_MODE"
    ELEVATION_FIELD = "ELEVATION_FIELD"
    Z_TOLERANCE_M = "Z_TOLERANCE_M"

    def _add_overlap_params(self) -> None:
        self._add_common_input_layer_param("Input Line Layer")
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_OVERLAP_LEN_M,
                "Minimum Overlap Length (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=0.01,
                minValue=0.0,
                maxValue=1000.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.ELEVATION_MODE,
                "Elevation / Grade Mode",
                options=list(ELEVATION_MODE_LABELS),
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterField(
                self.ELEVATION_FIELD,
                "Elevation Attribute Field (when Elevation Mode is 'Elevation Attribute Field')",
                parentLayerParameterName=self.INPUT,
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.Z_TOLERANCE_M,
                "Elevation / Z Tolerance (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=2.0,
                minValue=0.0,
                maxValue=1000.0,
            )
        )


class ScanLineOverlapsAlgorithm(_BaseLineOverlapAlgorithm, _BaseLineLinearErrorScanAlgorithm):
    """Scan a line layer for pairwise collinear overlaps."""

    _alg_name = "scan_line_overlaps"
    _display_name = "2.1 Scan Line Overlaps"
    _group_name = "Line Topology (Scan)"
    _group_id = "line_scan"
    _section_label = "2.1 Must Not Overlap"
    _short_help = (
        "Detects pairwise collinear overlaps between line features (BIG 2.1 Must Not Overlap) "
        "with optional 3D Z or elevation field separation."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_overlap_params()
        self._add_common_execution_params(include_recalc=False)
        self._register_scan_outputs("Line Overlap Errors (Red)")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        elev_mode, elev_field = self._resolve_elevation_params(
            parameters, context, self.ELEVATION_MODE, self.ELEVATION_FIELD
        )
        cfg = build_line_overlap_config(
            min_overlap_len_m=self.parameterAsDouble(parameters, self.MIN_OVERLAP_LEN_M, context),
            elevation_mode=elev_mode,
            elevation_field=elev_field,
            z_tolerance_m=self.parameterAsDouble(parameters, self.Z_TOLERANCE_M, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=False,
        )
        return self._run_scan(parameters, context, feedback, scan_line_overlaps, cfg)


class FixLineOverlapsAlgorithm(_BaseLineOverlapAlgorithm, _BaseLineFixAlgorithm):
    """Resolve pairwise line overlaps according to the selected priority rule."""

    FIX_RULE = "FIX_RULE"

    _alg_name = "fix_line_overlaps"
    _display_name = "2.1 Fix Line Overlaps (In-Place)"
    _section_label = "2.1 Must Not Overlap"
    _short_help = (
        "Subtracts overlapping line portions from lower-priority features according to the "
        "selected overlap resolution rule."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_overlap_params()
        self.addParameter(
            QgsProcessingParameterEnum(
                self.FIX_RULE,
                "Overlap Resolution Rule",
                options=list(LINE_OVERLAP_RULE_LABELS),
                defaultValue=0,
            )
        )
        self._add_common_execution_params(include_recalc=True)
        self._register_fix_outputs("Cleaned Line Layer")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        recalc = self.parameterAsBool(parameters, self.RECALC_ATTRS, context)
        elev_mode, elev_field = self._resolve_elevation_params(
            parameters, context, self.ELEVATION_MODE, self.ELEVATION_FIELD
        )
        cfg = build_line_overlap_config(
            min_overlap_len_m=self.parameterAsDouble(parameters, self.MIN_OVERLAP_LEN_M, context),
            elevation_mode=elev_mode,
            elevation_field=elev_field,
            z_tolerance_m=self.parameterAsDouble(parameters, self.Z_TOLERANCE_M, context),
            rule_index=self.parameterAsEnum(parameters, self.FIX_RULE, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=recalc,
        )
        return self._run_fix(
            parameters, context, feedback, fix_line_overlaps, cfg, recalc_attrs=recalc
        )


# ---------------------------------------------------------------------------
# 2.2 Must Not Intersect (BIG 2.2)
# ---------------------------------------------------------------------------


class _BaseLineIntersectAlgorithm(_BaseLineAlgorithm):
    ELEVATION_MODE = "ELEVATION_MODE"
    ELEVATION_FIELD = "ELEVATION_FIELD"
    Z_TOLERANCE_M = "Z_TOLERANCE_M"

    def _add_intersect_params(self) -> None:
        self._add_common_input_layer_param("Input Line Layer")
        self.addParameter(
            QgsProcessingParameterEnum(
                self.ELEVATION_MODE,
                "Elevation / Grade Mode",
                options=list(ELEVATION_MODE_LABELS),
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterField(
                self.ELEVATION_FIELD,
                "Elevation Attribute Field (when Elevation Mode is 'Elevation Attribute Field')",
                parentLayerParameterName=self.INPUT,
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.Z_TOLERANCE_M,
                "Elevation / Z Tolerance (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=2.0,
                minValue=0.0,
                maxValue=1000.0,
            )
        )


class ScanLineIntersectionsAlgorithm(_BaseLineIntersectAlgorithm):
    """Scan a line layer for un-noded interior crossings between features."""

    _alg_name = "scan_line_intersections"
    _display_name = "2.2 Scan Line Intersections"
    _group_name = "Line Topology (Scan)"
    _group_id = "line_scan"
    _section_label = "2.2 Must Not Intersect"
    _short_help = (
        "Detects un-noded interior crossing points between separate line features (BIG 2.2 Must "
        "Not Intersect), respecting optional elevation separation."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_intersect_params()
        self._add_common_execution_params(include_recalc=False)
        self._register_scan_outputs("Line Intersection Errors")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        elev_mode, elev_field = self._resolve_elevation_params(
            parameters, context, self.ELEVATION_MODE, self.ELEVATION_FIELD
        )
        cfg = build_line_intersect_config(
            elevation_mode=elev_mode,
            elevation_field=elev_field,
            z_tolerance_m=self.parameterAsDouble(parameters, self.Z_TOLERANCE_M, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=False,
        )
        return self._run_scan(parameters, context, feedback, scan_line_intersections, cfg)


class FixLineIntersectionsAlgorithm(_BaseLineIntersectAlgorithm, _BaseLineFixAlgorithm):
    """Split crossing lines at planar intersections or trim short crossing tails."""

    FIX_RULE = "FIX_RULE"
    MAX_TRIM_LENGTH_M = "MAX_TRIM_LENGTH_M"

    _alg_name = "fix_line_intersections"
    _display_name = "2.2 Fix Line Intersections (In-Place)"
    _section_label = "2.2 Must Not Intersect"
    _short_help = (
        "Splits both crossing lines at intersection nodes or trims short overshoot tails up to "
        "Max Tail Length to Trim."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_intersect_params()
        self.addParameter(
            QgsProcessingParameterEnum(
                self.FIX_RULE,
                "Intersection Resolution Rule",
                options=list(LINE_INTERSECT_RULE_LABELS),
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MAX_TRIM_LENGTH_M,
                "Max Tail Length to Trim (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=3.0,
                minValue=0.0,
                maxValue=10000.0,
            )
        )
        self._add_common_execution_params(include_recalc=True)
        self._register_fix_outputs("Cleaned Line Layer")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        recalc = self.parameterAsBool(parameters, self.RECALC_ATTRS, context)
        elev_mode, elev_field = self._resolve_elevation_params(
            parameters, context, self.ELEVATION_MODE, self.ELEVATION_FIELD
        )
        cfg = build_line_intersect_config(
            elevation_mode=elev_mode,
            elevation_field=elev_field,
            z_tolerance_m=self.parameterAsDouble(parameters, self.Z_TOLERANCE_M, context),
            rule_index=self.parameterAsEnum(parameters, self.FIX_RULE, context),
            max_trim_length_m=self.parameterAsDouble(parameters, self.MAX_TRIM_LENGTH_M, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=recalc,
        )
        return self._run_fix(
            parameters, context, feedback, fix_line_intersections, cfg, recalc_attrs=recalc
        )


# ---------------------------------------------------------------------------
# 2.3 Must Not Touch Interior (BIG 2.8)
# ---------------------------------------------------------------------------


class _BaseLineTouchInteriorAlgorithm(_BaseLineAlgorithm):
    SNAP_TOLERANCE_M = "SNAP_TOLERANCE_M"

    def _add_touch_params(self) -> None:
        self._add_common_input_layer_param("Input Line Layer")
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SNAP_TOLERANCE_M,
                "Endpoint Snap Tolerance (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=0.0001,
                minValue=0.0,
                maxValue=10.0,
            )
        )


class ScanLineTouchInteriorAlgorithm(_BaseLineTouchInteriorAlgorithm):
    """Scan a line layer for T-junction endpoint-to-interior touches."""

    _alg_name = "scan_line_touch_interior"
    _display_name = "2.3 Scan Line Touch Interior (T-Junctions)"
    _group_name = "Line Topology (Scan)"
    _group_id = "line_scan"
    _section_label = "2.3 Must Not Touch Interior"
    _short_help = (
        "Detects endpoints touching the interior of another line segment without a shared vertex "
        "(BIG 2.8 Must Not Touch Interior)."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_touch_params()
        self._add_common_execution_params(include_recalc=False)
        self._register_scan_outputs("Line Touch-Interior Errors")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        cfg = build_line_touch_interior_config(
            snap_tolerance_m=self.parameterAsDouble(parameters, self.SNAP_TOLERANCE_M, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=False,
        )
        return self._run_scan(parameters, context, feedback, scan_line_touch_interior, cfg)


class FixLineTouchInteriorAlgorithm(_BaseLineTouchInteriorAlgorithm, _BaseLineFixAlgorithm):
    """Split target lines at T-junction endpoint touch locations."""

    _alg_name = "fix_line_touch_interior"
    _display_name = "2.3 Fix Line Touch Interior (In-Place)"
    _section_label = "2.3 Must Not Touch Interior"
    _short_help = "Splits target lines at T-junction touch points so segments share valid nodes."

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_touch_params()
        self._add_common_execution_params(include_recalc=True)
        self._register_fix_outputs("Cleaned Line Layer")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        recalc = self.parameterAsBool(parameters, self.RECALC_ATTRS, context)
        cfg = build_line_touch_interior_config(
            snap_tolerance_m=self.parameterAsDouble(parameters, self.SNAP_TOLERANCE_M, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=recalc,
        )
        return self._run_fix(
            parameters, context, feedback, fix_line_touch_interior, cfg, recalc_attrs=recalc
        )


# ---------------------------------------------------------------------------
# 3.1 Must Not Have Dangles (BIG 2.7)
# ---------------------------------------------------------------------------


class _BaseLineDangleAlgorithm(_BaseLineAlgorithm):
    DANGLE_MODE = "DANGLE_MODE"
    MAX_DANGLE_DIST_M = "MAX_DANGLE_DIST_M"
    MAX_OVERSHOOT_LEN_M = "MAX_OVERSHOOT_LEN_M"
    AOI_MODE = "AOI_MODE"
    AOI_LAYER = "AOI_LAYER"
    AOI_EDGE_TOL_M = "AOI_EDGE_TOL_M"

    def _add_dangle_scan_params(self) -> None:
        self._add_common_input_layer_param("Input Line Layer")
        self.addParameter(
            QgsProcessingParameterEnum(
                self.DANGLE_MODE,
                "Dangle Detection Mode",
                options=list(LINE_DANGLE_MODE_LABELS),
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MAX_DANGLE_DIST_M,
                "Max Undershoot Snap Distance (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=3.0,
                minValue=0.01,
                maxValue=1000.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MAX_OVERSHOOT_LEN_M,
                "Max Overshoot Length (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=3.0,
                minValue=0.0,
                maxValue=1000.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.AOI_MODE,
                "AOI Boundary Mode (Exempt Perimeter)",
                options=list(LINE_AOI_MODE_LABELS),
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterVectorLayer(
                self.AOI_LAYER,
                "AOI Polygon Layer (when AOI Mode is 'AOI Polygon Layer')",
                [QgsProcessing.SourceType.TypeVectorPolygon],
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.AOI_EDGE_TOL_M,
                "AOI Edge Tolerance (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=1.0,
                minValue=0.0,
                maxValue=1000.0,
            )
        )

    def _resolve_aoi_params(
        self,
        parameters: dict[str, Any],
        context: Any,
        curve_chord_tol_m: float,
    ) -> tuple[str, bytes, str]:
        aoi_idx = self.parameterAsEnum(parameters, self.AOI_MODE, context)
        aoi_idx = max(0, min(aoi_idx, len(LINE_AOI_MODE_SLUGS) - 1))
        aoi_mode = LINE_AOI_MODE_SLUGS[aoi_idx]
        if aoi_mode != "layer":
            return aoi_mode, b"", ""
        aoi_layer = self.parameterAsVectorLayer(parameters, self.AOI_LAYER, context)
        if aoi_layer is None or not aoi_layer.isValid():
            raise QgsProcessingException(
                "Please provide a valid AOI Polygon Layer when AOI Mode is 'AOI Polygon Layer'."
            )
        wkb, crs_wkt = extract_aoi_wkb_from_layer(aoi_layer, curve_chord_tol_m=curve_chord_tol_m)
        if not wkb:
            return "none", b"", ""
        return "layer", wkb, crs_wkt


class ScanLineDanglesAlgorithm(_BaseLineDangleAlgorithm):
    """Scan a line layer for undershoots, overshoots, and optional free endpoints."""

    _alg_name = "scan_line_dangles"
    _display_name = "3.1 Scan Line Dangles"
    _group_name = "Line Topology (Scan)"
    _group_id = "line_scan"
    _section_label = "3.1 Must Not Have Dangles"
    _short_help = (
        "Detects line dangles (undershoots, overshoots, and optional free endpoints) while "
        "supporting AOI perimeter exemption (BIG 2.7 Must Not Have Dangles)."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_dangle_scan_params()
        self._add_common_execution_params(include_recalc=False)
        self._register_scan_outputs("Line Dangle Errors (Purple)")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        chord_tol = self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context)
        aoi_mode, aoi_wkb, aoi_crs_wkt = self._resolve_aoi_params(parameters, context, chord_tol)
        cfg = build_line_dangle_config(
            dangle_mode_index=self.parameterAsEnum(parameters, self.DANGLE_MODE, context),
            max_dangle_dist_m=self.parameterAsDouble(parameters, self.MAX_DANGLE_DIST_M, context),
            max_overshoot_len_m=self.parameterAsDouble(
                parameters, self.MAX_OVERSHOOT_LEN_M, context
            ),
            aoi_mode=aoi_mode,
            aoi_geometry_wkb=aoi_wkb,
            aoi_crs_wkt=aoi_crs_wkt,
            aoi_edge_tol_m=self.parameterAsDouble(parameters, self.AOI_EDGE_TOL_M, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=chord_tol,
            recalc_attrs=False,
        )
        return self._run_scan(parameters, context, feedback, scan_line_dangles, cfg)


class FixLineDanglesAlgorithm(_BaseLineDangleAlgorithm, _BaseLineFixAlgorithm):
    """Snap/extend undershoots and trim overshoots in place."""

    UNDERSHOOT_FIX_RULE = "UNDERSHOOT_FIX_RULE"
    SPLIT_TARGET_AT_SNAP = "SPLIT_TARGET_AT_SNAP"
    TRIM_OVERSHOOTS = "TRIM_OVERSHOOTS"

    _alg_name = "fix_line_dangles"
    _display_name = "3.1 Fix Line Dangles (In-Place)"
    _section_label = "3.1 Must Not Have Dangles"
    _short_help = (
        "Repairs undershoots via nearest-snap or ray extension (optionally splitting the target "
        "line at the snap point) and trims short overshoots."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_dangle_scan_params()
        self.addParameter(
            QgsProcessingParameterEnum(
                self.UNDERSHOOT_FIX_RULE,
                "Undershoot Repair Rule",
                options=list(LINE_UNDERSHOOT_RULE_LABELS),
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.SPLIT_TARGET_AT_SNAP,
                "Split target line at snap junction (avoid T-junction)",
                defaultValue=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.TRIM_OVERSHOOTS,
                "Trim detected overshoots during Fix It",
                defaultValue=True,
            )
        )
        self._add_common_execution_params(include_recalc=True)
        self._register_fix_outputs("Cleaned Line Layer")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        recalc = self.parameterAsBool(parameters, self.RECALC_ATTRS, context)
        chord_tol = self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context)
        aoi_mode, aoi_wkb, aoi_crs_wkt = self._resolve_aoi_params(parameters, context, chord_tol)
        cfg = build_line_dangle_config(
            dangle_mode_index=self.parameterAsEnum(parameters, self.DANGLE_MODE, context),
            max_dangle_dist_m=self.parameterAsDouble(parameters, self.MAX_DANGLE_DIST_M, context),
            max_overshoot_len_m=self.parameterAsDouble(
                parameters, self.MAX_OVERSHOOT_LEN_M, context
            ),
            aoi_mode=aoi_mode,
            aoi_geometry_wkb=aoi_wkb,
            aoi_crs_wkt=aoi_crs_wkt,
            aoi_edge_tol_m=self.parameterAsDouble(parameters, self.AOI_EDGE_TOL_M, context),
            undershoot_rule_index=self.parameterAsEnum(
                parameters, self.UNDERSHOOT_FIX_RULE, context
            ),
            split_target_at_snap=self.parameterAsBool(
                parameters, self.SPLIT_TARGET_AT_SNAP, context
            ),
            trim_overshoots=self.parameterAsBool(parameters, self.TRIM_OVERSHOOTS, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=chord_tol,
            recalc_attrs=recalc,
        )
        return self._run_fix(
            parameters, context, feedback, fix_line_dangles, cfg, recalc_attrs=recalc
        )


# ---------------------------------------------------------------------------
# 4.1 Must Not Have Pseudo Nodes (BIG 2.5)
# ---------------------------------------------------------------------------


class _BaseLinePseudoNodeAlgorithm(_BaseLineAlgorithm):
    MATCH_MODE = "MATCH_MODE"
    MATCH_FIELD = "MATCH_FIELD"
    SNAP_TOLERANCE_M = "SNAP_TOLERANCE_M"

    def _add_pseudo_node_params(self) -> None:
        self._add_common_input_layer_param("Input Line Layer")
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
                "Attribute Field (used when Mode is 'Specific Field')",
                parentLayerParameterName=self.INPUT,
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SNAP_TOLERANCE_M,
                "Endpoint Snap Tolerance (m)",
                type=QgsProcessingParameterNumber.Type.Double,
                defaultValue=0.0001,
                minValue=0.0,
                maxValue=10.0,
            )
        )


class ScanLinePseudoNodesAlgorithm(_BaseLinePseudoNodeAlgorithm):
    """Scan a line layer for degree-2 pseudo-nodes between compatible features."""

    _alg_name = "scan_line_pseudo_nodes"
    _display_name = "4.1 Scan Line Pseudo Nodes"
    _group_name = "Line Topology (Scan)"
    _group_id = "line_scan"
    _section_label = "4.1 Must Not Have Pseudo Nodes"
    _short_help = (
        "Detects unnecessary degree-2 pseudo-nodes between line segments matching the selected "
        "attribute comparison rule (BIG 2.5 Must Not Have Pseudo Nodes)."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_pseudo_node_params()
        self._add_common_execution_params(include_recalc=False)
        self._register_scan_outputs("Line Pseudo-Node Errors (Yellow)")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        match_mode, match_field = self._resolve_match_params(
            parameters, context, self.MATCH_MODE, self.MATCH_FIELD
        )
        cfg = build_line_pseudo_node_config(
            match_mode=match_mode,
            match_field=match_field,
            snap_tolerance_m=self.parameterAsDouble(parameters, self.SNAP_TOLERANCE_M, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=False,
        )
        return self._run_scan(parameters, context, feedback, scan_line_pseudo_nodes, cfg)


class FixLinePseudoNodesAlgorithm(_BaseLinePseudoNodeAlgorithm, _BaseLineFixAlgorithm):
    """Merge degree-2 pseudo-node chains into continuous single-part LineStrings."""

    _alg_name = "fix_line_pseudo_nodes"
    _display_name = "4.1 Fix Line Pseudo Nodes (In-Place)"
    _section_label = "4.1 Must Not Have Pseudo Nodes"
    _short_help = (
        "Dissolves unnecessary degree-2 pseudo-nodes into continuous LineString features while "
        "preserving network junctions and attribute boundaries."
    )

    def initAlgorithm(self, config: dict[str, Any] | None = None) -> None:
        if not QGIS_AVAILABLE:
            return
        self._add_pseudo_node_params()
        self._add_common_execution_params(include_recalc=True)
        self._register_fix_outputs("Cleaned Line Layer")

    def processAlgorithm(
        self,
        parameters: dict[str, Any],
        context: Any,
        feedback: Any,
    ) -> dict[str, Any]:
        recalc = self.parameterAsBool(parameters, self.RECALC_ATTRS, context)
        match_mode, match_field = self._resolve_match_params(
            parameters, context, self.MATCH_MODE, self.MATCH_FIELD
        )
        cfg = build_line_pseudo_node_config(
            match_mode=match_mode,
            match_field=match_field,
            snap_tolerance_m=self.parameterAsDouble(parameters, self.SNAP_TOLERANCE_M, context),
            selected_only=self.parameterAsBool(parameters, self.SELECTED_ONLY, context),
            curve_chord_tol_m=self.parameterAsDouble(parameters, self.CURVE_CHORD_TOL_M, context),
            recalc_attrs=recalc,
        )
        return self._run_fix(
            parameters, context, feedback, fix_line_pseudo_nodes, cfg, recalc_attrs=recalc
        )


ALL_LINE_ALGORITHMS: tuple[type[_BaseVectorTopologyAlgorithm], ...] = (
    ScanLineMultipartsAlgorithm,
    ScanLineSelfOverlapsAlgorithm,
    ScanLineSelfIntersectionsAlgorithm,
    ScanLineSharpCornersAlgorithm,
    ScanLineOverlapsAlgorithm,
    ScanLineIntersectionsAlgorithm,
    ScanLineTouchInteriorAlgorithm,
    ScanLineDanglesAlgorithm,
    ScanLinePseudoNodesAlgorithm,
    FixLineMultipartsAlgorithm,
    FixLineSelfOverlapsAlgorithm,
    FixLineSelfIntersectionsAlgorithm,
    FixLineSharpCornersAlgorithm,
    FixLineOverlapsAlgorithm,
    FixLineIntersectionsAlgorithm,
    FixLineTouchInteriorAlgorithm,
    FixLineDanglesAlgorithm,
    FixLinePseudoNodesAlgorithm,
)

__all__ = [
    "ALL_LINE_ALGORITHMS",
    "FixLineDanglesAlgorithm",
    "FixLineIntersectionsAlgorithm",
    "FixLineMultipartsAlgorithm",
    "FixLineOverlapsAlgorithm",
    "FixLinePseudoNodesAlgorithm",
    "FixLineSelfIntersectionsAlgorithm",
    "FixLineSelfOverlapsAlgorithm",
    "FixLineSharpCornersAlgorithm",
    "FixLineTouchInteriorAlgorithm",
    "ScanLineDanglesAlgorithm",
    "ScanLineIntersectionsAlgorithm",
    "ScanLineMultipartsAlgorithm",
    "ScanLineOverlapsAlgorithm",
    "ScanLinePseudoNodesAlgorithm",
    "ScanLineSelfIntersectionsAlgorithm",
    "ScanLineSelfOverlapsAlgorithm",
    "ScanLineSharpCornersAlgorithm",
    "ScanLineTouchInteriorAlgorithm",
]
