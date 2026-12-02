"""Data models, error constants, and configuration schemas for topology auditing."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

ERROR_SELF_INTERSECTION = "RING_SELF_INTERSECTION"
ERROR_OVERLAP = "OVERLAP"
ERROR_GAP = "GAP"
ERROR_SLIVER = "SLIVER_POLYGON"

ERROR_POINT_DUPLICATE = "POINT_DUPLICATE"
ERROR_POINT_MULTIPART = "POINT_MULTIPART"

ERROR_LINE_MULTIPART = "LINE_MULTIPART"
ERROR_LINE_SELF_OVERLAP = "LINE_SELF_OVERLAP"
ERROR_LINE_SELF_INTERSECT = "LINE_SELF_INTERSECT"
ERROR_LINE_SHARP_CORNER = "LINE_SHARP_CORNER"
ERROR_LINE_OVERLAP = "LINE_OVERLAP"
ERROR_LINE_INTERSECT = "LINE_INTERSECT"
ERROR_LINE_TOUCH_INTERIOR = "LINE_TOUCH_INTERIOR"
ERROR_LINE_DANGLE = "LINE_DANGLE"
ERROR_LINE_PSEUDO_NODE = "LINE_PSEUDO_NODE"

ERROR_COLORS: dict[str, dict[str, object]] = {
    ERROR_SELF_INTERSECTION: {
        "fill": "#FF8C00",
        "stroke": "#FF8C00",
        "stroke_width_mm": 5.0,
        "opacity": 0.65,
        "label": "Ring Self-Intersection",
    },
    ERROR_OVERLAP: {
        "fill": "#FF2400",
        "stroke": "#FF2400",
        "stroke_width_mm": 1.5,
        "opacity": 0.70,
        "label": "Overlap Polygon",
    },
    ERROR_GAP: {
        "fill": "#9B30FF",
        "stroke": "#9B30FF",
        "stroke_width_mm": 5.0,
        "opacity": 0.75,
        "label": "Internal Gap",
    },
    ERROR_SLIVER: {
        "fill": "#FFD700",
        "stroke": "#FFD700",
        "stroke_width_mm": 5.0,
        "opacity": 0.75,
        "label": "Sliver Polygon",
    },
    ERROR_POINT_DUPLICATE: {
        "fill": "#FF2400",
        "stroke": "#FF2400",
        "geom_type": "Point",
        "marker_size_mm": 5.0,
        "stroke_width_mm": 0.6,
        "marker_outline": "#FFFFFF",
        "opacity": 0.85,
        "label": "Duplicate Point",
    },
    ERROR_POINT_MULTIPART: {
        "fill": "#FF8C00",
        "stroke": "#FF8C00",
        "geom_type": "Point",
        "marker_size_mm": 5.0,
        "stroke_width_mm": 0.6,
        "marker_outline": "#FFFFFF",
        "opacity": 0.85,
        "label": "Multipart Point",
    },
    ERROR_LINE_MULTIPART: {
        "fill": "#FF8C00",
        "stroke": "#FF8C00",
        "geom_type": "LineString",
        "stroke_width_mm": 3.0,
        "opacity": 0.85,
        "label": "Multipart Line",
    },
    ERROR_LINE_SELF_OVERLAP: {
        "fill": "#FF5500",
        "stroke": "#FF5500",
        "geom_type": "LineString",
        "stroke_width_mm": 3.5,
        "opacity": 0.85,
        "label": "Line Self-Overlap",
    },
    ERROR_LINE_SELF_INTERSECT: {
        "fill": "#E6007A",
        "stroke": "#E6007A",
        "geom_type": "Point",
        "marker_size_mm": 4.5,
        "stroke_width_mm": 0.6,
        "marker_outline": "#FFFFFF",
        "opacity": 0.90,
        "label": "Line Self-Intersection",
    },
    ERROR_LINE_SHARP_CORNER: {
        "fill": "#0077FF",
        "stroke": "#0077FF",
        "geom_type": "Point",
        "marker_size_mm": 4.5,
        "stroke_width_mm": 0.6,
        "marker_outline": "#FFFFFF",
        "opacity": 0.90,
        "label": "Sharp Corner",
    },
    ERROR_LINE_OVERLAP: {
        "fill": "#FF2400",
        "stroke": "#FF2400",
        "geom_type": "LineString",
        "stroke_width_mm": 3.5,
        "opacity": 0.85,
        "label": "Line Overlap",
    },
    ERROR_LINE_INTERSECT: {
        "fill": "#D90429",
        "stroke": "#D90429",
        "geom_type": "Point",
        "marker_size_mm": 4.5,
        "stroke_width_mm": 0.6,
        "marker_outline": "#FFFFFF",
        "opacity": 0.90,
        "label": "Line Intersection",
    },
    ERROR_LINE_TOUCH_INTERIOR: {
        "fill": "#00B4D8",
        "stroke": "#00B4D8",
        "geom_type": "Point",
        "marker_size_mm": 4.5,
        "stroke_width_mm": 0.6,
        "marker_outline": "#FFFFFF",
        "opacity": 0.90,
        "label": "Line Touch Interior",
    },
    ERROR_LINE_DANGLE: {
        "fill": "#9B30FF",
        "stroke": "#9B30FF",
        "geom_type": "Point",
        "marker_size_mm": 4.5,
        "stroke_width_mm": 0.6,
        "marker_outline": "#FFFFFF",
        "opacity": 0.90,
        "label": "Line Dangle",
    },
    ERROR_LINE_PSEUDO_NODE: {
        "fill": "#FFD700",
        "stroke": "#FFD700",
        "geom_type": "Point",
        "marker_size_mm": 4.5,
        "stroke_width_mm": 0.6,
        "marker_outline": "#FFFFFF",
        "opacity": 0.90,
        "label": "Line Pseudo-Node",
    },
}

ERROR_LAYER_NAMES: dict[str, str] = {
    ERROR_SELF_INTERSECTION: "Error_Ring_Self_Intersection",
    ERROR_OVERLAP: "Error_Overlap_Polygon",
    ERROR_GAP: "Error_Internal_Gap",
    ERROR_SLIVER: "Error_Sliver_Polygon",
}

POINT_ERROR_LAYER_NAMES: dict[str, str] = {
    ERROR_POINT_DUPLICATE: "Error_Point_Duplicate",
    ERROR_POINT_MULTIPART: "Error_Point_Multipart",
}

LINE_ERROR_LAYER_NAMES: dict[str, str] = {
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

ALL_ERROR_LAYER_NAMES: dict[str, str] = {
    **ERROR_LAYER_NAMES,
    **POINT_ERROR_LAYER_NAMES,
    **LINE_ERROR_LAYER_NAMES,
}

SCAN_ATTRIBUTE_FIELDS: tuple[str, ...] = (
    "error_id",
    "error_type",
    "severity",
    "fid_1",
    "fid_2",
    "oid_ref",
    "area_m2",
    "perim_m",
    "pp_index",
    "error_x",
    "error_y",
)

POINT_SCAN_ATTRIBUTE_FIELDS: tuple[str, ...] = (
    "error_id",
    "error_type",
    "severity",
    "fid_1",
    "fid_2",
    "oid_ref",
    "dist_m",
    "cluster_sz",
    "error_x",
    "error_y",
)

LINE_SCAN_ATTRIBUTE_FIELDS: tuple[str, ...] = (
    "error_id",
    "error_type",
    "severity",
    "fid_1",
    "fid_2",
    "oid_ref",
    "length_m",
    "dist_m",
    "angle_deg",
    "error_x",
    "error_y",
)

VALID_OVERLAP_RULES: tuple[str, ...] = (
    "cut_hole_in_host",
    "subtract_from_larger",
    "keep_lower_fid",
)

VALID_GAP_MERGE_RULES: tuple[str, ...] = (
    "longest_shared_boundary",
    "largest_neighbor_area",
    "smallest_neighbor_area",
)

VALID_SLIVER_MERGE_RULES: tuple[str, ...] = (
    "longest_shared_boundary",
    "largest_neighbor_area",
    "same_attribute_class",
)

VALID_ATTR_MATCH_MODES: tuple[str, ...] = (
    "all_non_id",
    "field",
    "ignore_attributes",
)

VALID_POINT_DUPLICATE_FIX_RULES: tuple[str, ...] = (
    "delete_keep_most_complete",
    "delete_keep_lowest_fid",
    "delete_keep_highest_fid",
    "offset_radial",
)

VALID_LINE_SELF_INTERSECT_RULES: tuple[str, ...] = (
    "split_at_intersection",
    "remove_small_loop",
)

VALID_LINE_SHARP_CORNER_RULES: tuple[str, ...] = (
    "round_fillet",
    "prune_vertex",
)

VALID_ELEVATION_MODES: tuple[str, ...] = (
    "none",
    "field",
    "z_coord",
)

VALID_LINE_OVERLAP_RULES: tuple[str, ...] = (
    "keep_lower_fid",
    "keep_longer",
    "keep_most_complete",
)

VALID_LINE_INTERSECT_RULES: tuple[str, ...] = (
    "split_both",
    "trim_short_tail",
)

VALID_DANGLE_MODES: tuple[str, ...] = (
    "near_target_only",
    "all_free_endpoints",
)

VALID_AOI_MODES: tuple[str, ...] = (
    "none",
    "dataset_bbox",
    "layer",
)

VALID_UNDERSHOOT_FIX_RULES: tuple[str, ...] = (
    "snap_nearest",
    "ray_extend",
)


def _validate_choice(value: str, valid: tuple[str, ...], label: str) -> None:
    if value not in valid:
        raise ValueError(f"Unsupported {label} '{value}'. Expected one of {valid}.")


def _validate_common_options(curve_chord_tol_m: float) -> None:
    if curve_chord_tol_m <= 0.0:
        raise ValueError("curve_chord_tol_m must be strictly positive.")


def _normalize_match_fields(raw_fields: Any) -> tuple[str, ...]:
    if raw_fields is None:
        return ()
    if isinstance(raw_fields, str):
        cleaned = raw_fields.strip()
        return (cleaned,) if cleaned else ()
    return tuple(str(f).strip() for f in raw_fields if str(f).strip())


@dataclass
class SelfIntersectionConfig:
    """Configuration for ring self-intersection and boundary spike detection/repair."""

    detect_spikes: bool = True
    max_spike_angle_deg: float = 1.0
    max_spike_arm_m: float = 5.0
    min_part_area_m2: float = 0.01
    recalc_attributes: bool = True
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)
        if self.max_spike_angle_deg <= 0.0 or self.max_spike_angle_deg >= 180.0:
            raise ValueError("max_spike_angle_deg must be between 0 and 180 degrees.")
        if self.max_spike_arm_m <= 0.0:
            raise ValueError("max_spike_arm_m must be strictly positive.")
        if self.min_part_area_m2 < 0.0:
            raise ValueError("min_part_area_m2 cannot be negative.")


@dataclass
class OverlapConfig:
    """Configuration for polygon overlap detection and non-destructive resolution."""

    overlap_rule: str = "cut_hole_in_host"
    min_overlap_area_m2: float = 0.0001
    include_micro_overlaps: bool = False
    recalc_attributes: bool = True
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)
        if self.overlap_rule not in VALID_OVERLAP_RULES:
            raise ValueError(
                f"Unsupported overlap_rule '{self.overlap_rule}'. "
                f"Expected one of {VALID_OVERLAP_RULES}."
            )
        if self.min_overlap_area_m2 < 0.0:
            raise ValueError("min_overlap_area_m2 cannot be negative.")


@dataclass
class GapConfig:
    """Configuration for internal gap detection and full closure."""

    merge_rule: str = "longest_shared_boundary"
    recalc_attributes: bool = True
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)
        if self.merge_rule not in VALID_GAP_MERGE_RULES:
            raise ValueError(
                f"Unsupported gap merge_rule '{self.merge_rule}'. "
                f"Expected one of {VALID_GAP_MERGE_RULES}."
            )


@dataclass
class SliverConfig:
    """Configuration for sliver and multipart fragment detection and merging."""

    max_micro_sliver_area_m2: float = 10.0
    min_polsby_popper: float = 0.055
    max_thin_sliver_area_m2: float = 150.0
    min_multipart_area_m2: float = 1.0
    merge_rule: str = "longest_shared_boundary"
    recalc_attributes: bool = True
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)
        if self.merge_rule not in VALID_SLIVER_MERGE_RULES:
            raise ValueError(
                f"Unsupported sliver merge_rule '{self.merge_rule}'. "
                f"Expected one of {VALID_SLIVER_MERGE_RULES}."
            )
        if self.max_micro_sliver_area_m2 < 0.0 or self.max_thin_sliver_area_m2 < 0.0:
            raise ValueError("Sliver area thresholds cannot be negative.")
        if self.min_multipart_area_m2 < 0.0:
            raise ValueError("min_multipart_area_m2 cannot be negative.")
        if self.min_polsby_popper < 0.0 or self.min_polsby_popper > 1.0:
            raise ValueError("min_polsby_popper must be between 0.0 and 1.0.")


@dataclass
class PointDuplicateConfig:
    """Configuration for duplicate/stacked point clustering and resolution."""

    tolerance_m: float = 0.001
    match_mode: str = "all_non_id"
    match_field: str = ""
    match_fields: tuple[str, ...] = ()
    fix_rule: str = "delete_keep_most_complete"
    offset_distance_m: float = 1.0
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005
    recalc_attributes: bool = True

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)
        if self.tolerance_m < 0.0:
            raise ValueError("tolerance_m cannot be negative.")
        _validate_choice(self.match_mode, VALID_ATTR_MATCH_MODES, "match_mode")
        self.match_fields = _normalize_match_fields(self.match_fields)
        _validate_choice(
            self.fix_rule, VALID_POINT_DUPLICATE_FIX_RULES, "point duplicate fix_rule"
        )
        if self.offset_distance_m <= 0.0:
            raise ValueError("offset_distance_m must be strictly positive.")


@dataclass
class PointMultipartConfig:
    """Configuration for multipart point detection and single-part explosion."""

    selected_only: bool = False
    curve_chord_tol_m: float = 0.005
    recalc_attributes: bool = True

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)


@dataclass
class LineMultipartConfig:
    """Configuration for multipart line detection and explosion."""

    merge_connected_first: bool = False
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005
    recalc_attributes: bool = True

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)


@dataclass
class LineSelfOverlapConfig:
    """Configuration for single-feature line self-overlap detection and repair."""

    min_overlap_len_m: float = 0.01
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005
    recalc_attributes: bool = True

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)
        if self.min_overlap_len_m < 0.0:
            raise ValueError("min_overlap_len_m cannot be negative.")


@dataclass
class LineSelfIntersectConfig:
    """Configuration for line interior self-intersection detection and repair."""

    fix_rule: str = "split_at_intersection"
    max_loop_length_m: float = 5.0
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005
    recalc_attributes: bool = True

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)
        _validate_choice(
            self.fix_rule, VALID_LINE_SELF_INTERSECT_RULES, "self-intersection fix_rule"
        )
        if self.max_loop_length_m < 0.0:
            raise ValueError("max_loop_length_m cannot be negative.")


@dataclass
class LineSharpCornerConfig:
    """Configuration for acute line corner detection and smoothing/pruning."""

    min_corner_angle_deg: float = 30.0
    max_leg_length_m: float = 0.0
    ignore_junction_nodes: bool = True
    fix_rule: str = "round_fillet"
    fillet_distance_m: float = 3.0
    smooth_segments: int = 5
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005
    recalc_attributes: bool = True

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)
        if self.min_corner_angle_deg <= 0.0 or self.min_corner_angle_deg >= 180.0:
            raise ValueError("min_corner_angle_deg must be between 0 and 180 degrees.")
        if self.max_leg_length_m < 0.0:
            raise ValueError("max_leg_length_m cannot be negative.")
        _validate_choice(
            self.fix_rule, VALID_LINE_SHARP_CORNER_RULES, "sharp corner fix_rule"
        )
        if self.fillet_distance_m <= 0.0:
            raise ValueError("fillet_distance_m must be strictly positive.")
        if self.smooth_segments < 1:
            raise ValueError("smooth_segments must be at least 1.")


@dataclass
class LineOverlapConfig:
    """Configuration for pairwise line overlap detection and resolution."""

    min_overlap_len_m: float = 0.01
    elevation_mode: str = "none"
    elevation_field: str = ""
    z_tolerance_m: float = 2.0
    fix_rule: str = "keep_lower_fid"
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005
    recalc_attributes: bool = True

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)
        if self.min_overlap_len_m < 0.0:
            raise ValueError("min_overlap_len_m cannot be negative.")
        _validate_choice(self.elevation_mode, VALID_ELEVATION_MODES, "elevation_mode")
        if self.z_tolerance_m < 0.0:
            raise ValueError("z_tolerance_m cannot be negative.")
        _validate_choice(self.fix_rule, VALID_LINE_OVERLAP_RULES, "line overlap fix_rule")


@dataclass
class LineIntersectConfig:
    """Configuration for line crossing intersection detection and planar splitting."""

    elevation_mode: str = "none"
    elevation_field: str = ""
    z_tolerance_m: float = 2.0
    fix_rule: str = "split_both"
    max_trim_length_m: float = 3.0
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005
    recalc_attributes: bool = True

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)
        _validate_choice(self.elevation_mode, VALID_ELEVATION_MODES, "elevation_mode")
        if self.z_tolerance_m < 0.0:
            raise ValueError("z_tolerance_m cannot be negative.")
        _validate_choice(
            self.fix_rule, VALID_LINE_INTERSECT_RULES, "line intersection fix_rule"
        )
        if self.max_trim_length_m < 0.0:
            raise ValueError("max_trim_length_m cannot be negative.")


@dataclass
class LineTouchInteriorConfig:
    """Configuration for T-junction endpoint-to-interior touch detection and splitting."""

    snap_tolerance_m: float = 1e-4
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005
    recalc_attributes: bool = True

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)
        if self.snap_tolerance_m < 0.0:
            raise ValueError("snap_tolerance_m cannot be negative.")


@dataclass
class LineDangleConfig:
    """Configuration for line dangle (undershoot/overshoot) detection and repair."""

    dangle_mode: str = "near_target_only"
    max_dangle_dist_m: float = 3.0
    max_overshoot_len_m: float = 3.0
    aoi_mode: str = "none"
    aoi_geometry_wkb: bytes = b""
    aoi_crs_wkt: str = ""
    aoi_edge_tol_m: float = 1.0
    undershoot_fix_rule: str = "snap_nearest"
    split_target_at_snap: bool = True
    trim_overshoots: bool = True
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005
    recalc_attributes: bool = True

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)
        _validate_choice(self.dangle_mode, VALID_DANGLE_MODES, "dangle_mode")
        if self.max_dangle_dist_m <= 0.0:
            raise ValueError("max_dangle_dist_m must be strictly positive.")
        if self.max_overshoot_len_m < 0.0:
            raise ValueError("max_overshoot_len_m cannot be negative.")
        _validate_choice(self.aoi_mode, VALID_AOI_MODES, "aoi_mode")
        self.aoi_geometry_wkb = (
            bytes(self.aoi_geometry_wkb) if self.aoi_geometry_wkb is not None else b""
        )
        if self.aoi_edge_tol_m < 0.0:
            raise ValueError("aoi_edge_tol_m cannot be negative.")
        _validate_choice(
            self.undershoot_fix_rule, VALID_UNDERSHOOT_FIX_RULES, "undershoot_fix_rule"
        )


@dataclass
class LinePseudoNodeConfig:
    """Configuration for degree-2 pseudo-node detection and chain merging."""

    match_mode: str = "all_non_id"
    match_field: str = ""
    match_fields: tuple[str, ...] = ()
    snap_tolerance_m: float = 1e-4
    selected_only: bool = False
    curve_chord_tol_m: float = 0.005
    recalc_attributes: bool = True

    def __post_init__(self) -> None:
        _validate_common_options(self.curve_chord_tol_m)
        _validate_choice(self.match_mode, VALID_ATTR_MATCH_MODES, "match_mode")
        self.match_fields = _normalize_match_fields(self.match_fields)
        if self.snap_tolerance_m < 0.0:
            raise ValueError("snap_tolerance_m cannot be negative.")


@dataclass
class TopologyErrorRecord:
    """Single spatial topology issue matching the diagnostic schema."""

    error_id: int
    error_type: str
    severity: str
    fid_1: int
    fid_2: str
    oid_ref: str
    area_m2: float
    perim_m: float
    pp_index: float
    error_x: float
    error_y: float
    geometry_wkb: bytes
    length_m: float = 0.0
    dist_m: float = 0.0
    angle_deg: float = 0.0
    cluster_sz: int = 0

    def to_attributes(self, field_names: tuple[str, ...]) -> list[Any]:
        """Return attribute values ordered according to the target schema."""
        return [getattr(self, name, None) for name in field_names]


@dataclass
class ScanResult:
    """Aggregated scan diagnostics for one topology error category."""

    error_type: str
    layer_name: str
    crs_wkt: str
    error_count: int
    total_area_m2: float
    records: list[TopologyErrorRecord] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    geom_type: str = "Polygon"
    attribute_fields: tuple[str, ...] = SCAN_ATTRIBUTE_FIELDS
    curved_feature_count: int = 0


@dataclass
class FixResult:
    """Summary of an automated topology repair and atomic source overwrite."""

    error_type: str
    fixed_count: int
    features_before: int
    features_after: int
    remaining_errors: int
    area_changed_m2: float
    output_path: str
    logs: list[str] = field(default_factory=list)
    wrote_to_memory_layer: bool = False
    fallback_layer_name: str = ""
