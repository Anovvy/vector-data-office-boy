"""Shared bridge between UI/Processing wrappers and vector_data_office_boy.core."""

from __future__ import annotations

import dataclasses
import inspect
from collections.abc import Callable
from enum import Enum
from typing import Any, Literal, get_args, get_origin, get_type_hints

OVERLAP_RULE_LABELS: tuple[str, ...] = (
    "Cut Hole in Host Polygon",
    "Subtract Overlap from Larger Polygon",
    "Keep Lower FID",
)

GAP_RULE_LABELS: tuple[str, ...] = (
    "Longest Shared Boundary",
    "Largest Neighbor Area",
    "Smallest Neighbor Area",
)

SLIVER_RULE_LABELS: tuple[str, ...] = (
    "Longest Shared Boundary",
    "Largest Neighbor Area",
    "Same Attribute Class",
)

ATTR_MATCH_MODE_LABELS: tuple[str, ...] = (
    "All Non-ID Attributes",
    "Ignore Attributes",
    "Selected Attribute Fields (1 or more)",
)

ATTR_MATCH_MODE_SLUGS: tuple[str, ...] = (
    "all_non_id",
    "ignore_attributes",
    "field",
)

POINT_DUPLICATE_FIX_RULE_LABELS: tuple[str, ...] = (
    "Delete Duplicate (Keep Most Complete Attributes)",
    "Delete Duplicate (Keep Lowest FID)",
    "Delete Duplicate (Keep Highest FID)",
    "Offset / Nudge Duplicates Radially",
)

POINT_DUPLICATE_FIX_RULE_SLUGS: tuple[str, ...] = (
    "delete_keep_most_complete",
    "delete_keep_lowest_fid",
    "delete_keep_highest_fid",
    "offset_radial",
)

LINE_SELF_INTERSECT_RULE_LABELS: tuple[str, ...] = (
    "Split at Self-Intersection Point",
    "Remove Small Self-Intersecting Loop",
)

LINE_SELF_INTERSECT_RULE_SLUGS: tuple[str, ...] = (
    "split_at_intersection",
    "remove_small_loop",
)

LINE_SHARP_CORNER_RULE_LABELS: tuple[str, ...] = (
    "Round Corner with Bezier Fillet",
    "Prune Sharp Kickback Vertex",
)

LINE_SHARP_CORNER_RULE_SLUGS: tuple[str, ...] = (
    "round_fillet",
    "prune_vertex",
)

ELEVATION_MODE_LABELS: tuple[str, ...] = (
    "None (2D Planar Mode)",
    "Use 3D Geometry Z-Coordinate",
    "Elevation Attribute Field",
)

ELEVATION_MODE_SLUGS: tuple[str, ...] = (
    "none",
    "z_coord",
    "field",
)

LINE_OVERLAP_RULE_LABELS: tuple[str, ...] = (
    "Keep Lower FID",
    "Keep Longer Feature",
    "Keep Most Complete Attributes",
)

LINE_OVERLAP_RULE_SLUGS: tuple[str, ...] = (
    "keep_lower_fid",
    "keep_longer",
    "keep_most_complete",
)

LINE_INTERSECT_RULE_LABELS: tuple[str, ...] = (
    "Split Both Lines at Crossing",
    "Trim Short Tail",
)

LINE_INTERSECT_RULE_SLUGS: tuple[str, ...] = (
    "split_both",
    "trim_short_tail",
)

LINE_DANGLE_MODE_LABELS: tuple[str, ...] = (
    "Near Target Undershoot / Short Overshoot Only",
    "Flag All Free Endpoints (Strict Closed Network)",
)

LINE_DANGLE_MODE_SLUGS: tuple[str, ...] = (
    "near_target_only",
    "all_free_endpoints",
)

LINE_AOI_MODE_LABELS: tuple[str, ...] = (
    "None",
    "Auto: Dataset Bounding Box",
    "AOI Polygon Layer",
)

LINE_AOI_MODE_SLUGS: tuple[str, ...] = (
    "none",
    "dataset_bbox",
    "layer",
)

LINE_UNDERSHOOT_RULE_LABELS: tuple[str, ...] = (
    "Snap to Nearest Point on Target",
    "Ray-Extend Straight Along End Segment",
)

LINE_UNDERSHOOT_RULE_SLUGS: tuple[str, ...] = (
    "snap_nearest",
    "ray_extend",
)

_RULE_KEYWORDS: dict[str, tuple[tuple[str, ...], ...]] = {
    "overlap": (
        ("cut_hole_in_host", "cut_hole", "option_a", "cut", "hole", "host", "keep_all"),
        ("subtract_from_larger", "subtract_larger", "larger", "from_larger", "option_b"),
        ("keep_lower_fid", "lower_fid", "keep_lower", "higher_fid", "option_c"),
    ),
    "gap": (
        ("longest_shared_boundary", "longest_shared", "longest_boundary", "shared_boundary"),
        ("largest_neighbor_area", "largest_neighbor", "largest_area", "largest"),
        ("smallest_neighbor_area", "smallest_neighbor", "smallest_area", "smallest"),
    ),
    "sliver": (
        ("longest_shared_boundary", "longest_shared", "longest_boundary", "shared_boundary"),
        ("largest_neighbor_area", "largest_neighbor", "largest_area", "largest"),
        ("same_attribute_class", "same_attribute", "same_class", "attribute", "tema", "jenis"),
    ),
}

_RULE_FALLBACK_SLUGS: dict[str, tuple[str, ...]] = {
    "overlap": ("cut_hole_in_host", "subtract_from_larger", "keep_lower_fid"),
    "gap": ("longest_shared_boundary", "largest_neighbor_area", "smallest_neighbor_area"),
    "sliver": ("longest_shared_boundary", "largest_neighbor_area", "same_attribute_class"),
}

_CORE_IMPORT_ERROR: ImportError | None = None

try:
    from vector_data_office_boy.core import models as core_models
    from vector_data_office_boy.core.detector import (
        scan_internal_gaps,
        scan_overlaps,
        scan_ring_self_intersections,
        scan_slivers,
    )
    from vector_data_office_boy.core.detector_line import (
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
    from vector_data_office_boy.core.detector_point import (
        scan_point_duplicates,
        scan_point_multiparts,
    )
    from vector_data_office_boy.core.fixer_gap import fix_internal_gaps
    from vector_data_office_boy.core.fixer_line import (
        fix_line_dangles,
        fix_line_intersections,
        fix_line_multiparts,
        fix_line_overlaps,
        fix_line_pseudo_nodes,
        fix_line_self_intersections,
        fix_line_self_overlaps,
        fix_line_sharp_corners,
        fix_line_touch_interior,
    )
    from vector_data_office_boy.core.fixer_overlap import fix_overlaps
    from vector_data_office_boy.core.fixer_point import (
        fix_point_duplicates,
        fix_point_multiparts,
    )
    from vector_data_office_boy.core.fixer_self_intersection import fix_ring_self_intersections
    from vector_data_office_boy.core.fixer_sliver import fix_slivers
    from vector_data_office_boy.core.geom_backend import (
        is_curved_qgs_geometry,
        segmentize_qgs_geometry,
        to_2d,
    )
    from vector_data_office_boy.core.models import (
        ALL_ERROR_LAYER_NAMES,
        ERROR_GAP,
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
        LINE_SCAN_ATTRIBUTE_FIELDS,
        POINT_SCAN_ATTRIBUTE_FIELDS,
        SCAN_ATTRIBUTE_FIELDS,
        FixResult,
        GapConfig,
        LineDangleConfig,
        LineIntersectConfig,
        LineMultipartConfig,
        LineOverlapConfig,
        LinePseudoNodeConfig,
        LineSelfIntersectConfig,
        LineSelfOverlapConfig,
        LineSharpCornerConfig,
        LineTouchInteriorConfig,
        OverlapConfig,
        PointDuplicateConfig,
        PointMultipartConfig,
        ScanResult,
        SelfIntersectionConfig,
        SliverConfig,
    )
    from vector_data_office_boy.core.symbology import (
        add_cleaned_layer_to_project,
        add_or_replace_error_layer_in_project,
    )
except ImportError as exc:  # pragma: no cover - allows standalone inspection before core merge
    _CORE_IMPORT_ERROR = exc
    core_models = None  # type: ignore[assignment]
    ALL_ERROR_LAYER_NAMES = {
        "RING_SELF_INTERSECTION": "Error_Ring_Self_Intersection",
        "OVERLAP": "Error_Overlap_Polygon",
        "GAP": "Error_Internal_Gap",
        "SLIVER_POLYGON": "Error_Sliver_Polygon",
        "POINT_DUPLICATE": "Error_Point_Duplicate",
        "POINT_MULTIPART": "Error_Point_Multipart",
        "LINE_MULTIPART": "Error_Line_Multipart",
        "LINE_SELF_OVERLAP": "Error_Line_Self_Overlap",
        "LINE_SELF_INTERSECT": "Error_Line_Self_Intersection",
        "LINE_SHARP_CORNER": "Error_Line_Sharp_Corner",
        "LINE_OVERLAP": "Error_Line_Overlap",
        "LINE_INTERSECT": "Error_Line_Intersection",
        "LINE_TOUCH_INTERIOR": "Error_Line_Touch_Interior",
        "LINE_DANGLE": "Error_Line_Dangle",
        "LINE_PSEUDO_NODE": "Error_Line_Pseudo_Node",
    }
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
    SCAN_ATTRIBUTE_FIELDS = (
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
    POINT_SCAN_ATTRIBUTE_FIELDS = (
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
    LINE_SCAN_ATTRIBUTE_FIELDS = (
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
    SelfIntersectionConfig = None  # type: ignore[assignment,misc]
    OverlapConfig = None  # type: ignore[assignment,misc]
    GapConfig = None  # type: ignore[assignment,misc]
    SliverConfig = None  # type: ignore[assignment,misc]
    PointDuplicateConfig = None  # type: ignore[assignment,misc]
    PointMultipartConfig = None  # type: ignore[assignment,misc]
    LineMultipartConfig = None  # type: ignore[assignment,misc]
    LineSelfOverlapConfig = None  # type: ignore[assignment,misc]
    LineSelfIntersectConfig = None  # type: ignore[assignment,misc]
    LineSharpCornerConfig = None  # type: ignore[assignment,misc]
    LineOverlapConfig = None  # type: ignore[assignment,misc]
    LineIntersectConfig = None  # type: ignore[assignment,misc]
    LineTouchInteriorConfig = None  # type: ignore[assignment,misc]
    LineDangleConfig = None  # type: ignore[assignment,misc]
    LinePseudoNodeConfig = None  # type: ignore[assignment,misc]
    ScanResult = Any  # type: ignore[assignment,misc]
    FixResult = Any  # type: ignore[assignment,misc]
    scan_ring_self_intersections = None  # type: ignore[assignment]
    scan_overlaps = None  # type: ignore[assignment]
    scan_internal_gaps = None  # type: ignore[assignment]
    scan_slivers = None  # type: ignore[assignment]
    scan_point_duplicates = None  # type: ignore[assignment]
    scan_point_multiparts = None  # type: ignore[assignment]
    scan_line_multiparts = None  # type: ignore[assignment]
    scan_line_self_overlaps = None  # type: ignore[assignment]
    scan_line_self_intersections = None  # type: ignore[assignment]
    scan_line_sharp_corners = None  # type: ignore[assignment]
    scan_line_overlaps = None  # type: ignore[assignment]
    scan_line_intersections = None  # type: ignore[assignment]
    scan_line_touch_interior = None  # type: ignore[assignment]
    scan_line_dangles = None  # type: ignore[assignment]
    scan_line_pseudo_nodes = None  # type: ignore[assignment]
    add_cleaned_layer_to_project = None  # type: ignore[assignment]
    add_or_replace_error_layer_in_project = None  # type: ignore[assignment]
    fix_ring_self_intersections = None  # type: ignore[assignment]
    fix_overlaps = None  # type: ignore[assignment]
    fix_internal_gaps = None  # type: ignore[assignment]
    fix_slivers = None  # type: ignore[assignment]
    fix_point_duplicates = None  # type: ignore[assignment]
    fix_point_multiparts = None  # type: ignore[assignment]
    fix_line_multiparts = None  # type: ignore[assignment]
    fix_line_self_overlaps = None  # type: ignore[assignment]
    fix_line_self_intersections = None  # type: ignore[assignment]
    fix_line_sharp_corners = None  # type: ignore[assignment]
    fix_line_overlaps = None  # type: ignore[assignment]
    fix_line_intersections = None  # type: ignore[assignment]
    fix_line_touch_interior = None  # type: ignore[assignment]
    fix_line_dangles = None  # type: ignore[assignment]
    fix_line_pseudo_nodes = None  # type: ignore[assignment]
    is_curved_qgs_geometry = None  # type: ignore[assignment]
    segmentize_qgs_geometry = None  # type: ignore[assignment]
    to_2d = None  # type: ignore[assignment]


@dataclasses.dataclass
class OperationSummary:
    """Normalized scan/fix operation summary for UI tables and Processing outputs."""

    section: str
    action: str
    count: int
    total_area_m2: float
    status: str
    messages: list[str]
    layer: Any = None
    total_length_m: float = 0.0
    max_dist_m: float = 0.0
    wrote_to_memory_layer: bool = False
    fallback_layer_name: str = ""


def ensure_core_available() -> None:
    """Verify vector_data_office_boy.core was imported cleanly."""
    if _CORE_IMPORT_ERROR is not None:
        raise RuntimeError(
            "The core spatial topology engine (vector_data_office_boy.core) is not available: "
            f"{_CORE_IMPORT_ERROR}"
        ) from _CORE_IMPORT_ERROR


def _get_field_names_and_defaults(cls: type[Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Inspect accepted parameter names, default values, and type hints for a config class."""
    defaults: dict[str, Any] = {}
    hints: dict[str, Any] = {}
    try:
        hints = get_type_hints(cls)
    except Exception:
        hints = {}

    if dataclasses.is_dataclass(cls):
        for field in dataclasses.fields(cls):
            if field.default is not dataclasses.MISSING:
                defaults[field.name] = field.default
            elif field.default_factory is not dataclasses.MISSING:  # type: ignore[misc]
                defaults[field.name] = field.default_factory()
            else:
                defaults[field.name] = inspect.Parameter.empty
        return defaults, hints

    sig = inspect.signature(cls.__init__)
    for name, param in sig.parameters.items():
        if name == "self" or param.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            continue
        defaults[name] = param.default
    return defaults, hints


def _match_keywords(candidate_text: str, keywords: tuple[str, ...]) -> int:
    """Score how strongly a candidate string matches expected rule keywords."""
    lowered = candidate_text.strip().lower()
    for rank, keyword in enumerate(keywords):
        if lowered == keyword:
            return 100 - rank
    for rank, keyword in enumerate(keywords):
        if keyword in lowered:
            return 50 - rank
    return 0


def _resolve_rule_value(
    section: str,
    rule_index: int,
    labels: tuple[str, ...],
    default_val: Any,
    hint: Any,
) -> Any:
    """Resolve an integer UI rule index into the concrete value expected by core."""
    clamped_idx = max(0, min(rule_index, len(labels) - 1))
    keywords_tuple = _RULE_KEYWORDS[section]
    target_keywords = keywords_tuple[clamped_idx]

    enum_cls: type[Enum] | None = None
    if isinstance(hint, type) and issubclass(hint, Enum):
        enum_cls = hint
    elif isinstance(default_val, Enum):
        enum_cls = type(default_val)

    if enum_cls is not None:
        members = list(enum_cls)
        best_member = None
        best_score = 0
        for member in members:
            score = max(
                _match_keywords(member.name, target_keywords),
                _match_keywords(str(member.value), target_keywords),
            )
            if score > best_score:
                best_score = score
                best_member = member
        if best_member is not None:
            return best_member
        if clamped_idx < len(members):
            return members[clamped_idx]

    if get_origin(hint) is Literal:
        literal_args = list(get_args(hint))
        best_arg = None
        best_score = 0
        for arg in literal_args:
            score = _match_keywords(str(arg), target_keywords)
            if score > best_score:
                best_score = score
                best_arg = arg
        if best_arg is not None:
            return best_arg
        if clamped_idx < len(literal_args):
            return literal_args[clamped_idx]

    if isinstance(default_val, int) and not isinstance(default_val, bool):
        return clamped_idx

    if isinstance(default_val, str):
        if default_val == labels[0] or " " in default_val:
            return labels[clamped_idx]
        if "option_" in default_val.lower():
            return ("option_a", "option_b", "option_c")[clamped_idx]
        if core_models is not None:
            valid_list_map = {
                "overlap": "VALID_OVERLAP_RULES",
                "gap": "VALID_GAP_MERGE_RULES",
                "sliver": "VALID_SLIVER_MERGE_RULES",
            }
            valid_rules = getattr(core_models, valid_list_map.get(section, ""), None)
            if isinstance(valid_rules, (tuple, list)) and clamped_idx < len(valid_rules):
                return valid_rules[clamped_idx]

            best_const = None
            best_score = 0
            for attr_name, attr_val in vars(core_models).items():
                if not isinstance(attr_val, str) or attr_name.startswith("_"):
                    continue
                if attr_name.startswith("ERROR_"):
                    continue
                score = max(
                    _match_keywords(attr_val, target_keywords),
                    _match_keywords(attr_name, target_keywords),
                )
                if score > best_score:
                    best_score = score
                    best_const = attr_val
            if best_const is not None:
                return best_const

    return _RULE_FALLBACK_SLUGS[section][clamped_idx]


def _slug_from_index(rule_index: int, slugs: tuple[str, ...]) -> str:
    """Clamp an integer combo index into a validated core slug."""
    clamped = max(0, min(int(rule_index), len(slugs) - 1))
    return slugs[clamped]


def _assign_first_matching_field(
    kwargs: dict[str, Any],
    available_fields: dict[str, Any],
    candidates: tuple[str, ...],
    value: Any,
) -> None:
    """Assign value to the first matching field name present on the config class."""
    for name in candidates:
        if name in available_fields:
            kwargs[name] = value
            return


def _assign_common_options(
    kwargs: dict[str, Any],
    fields: dict[str, Any],
    *,
    selected_only: bool,
    curve_chord_tol_m: float,
    recalc_attrs: bool,
) -> None:
    """Assign common selected_only, curve_chord_tol_m, and recalc_attributes fields."""
    _assign_first_matching_field(kwargs, fields, ("selected_only",), bool(selected_only))
    _assign_first_matching_field(
        kwargs,
        fields,
        ("curve_chord_tol_m", "curve_chord_tol"),
        float(curve_chord_tol_m),
    )
    _assign_first_matching_field(
        kwargs,
        fields,
        (
            "recalc_attributes",
            "recalc_attrs",
            "recalculate_attributes",
            "recalculate_fields",
            "update_area_fields",
        ),
        bool(recalc_attrs),
    )


def build_self_intersection_config(
    prune_spikes: bool = True,
    spike_angle: float = 1.0,
    recalc_attrs: bool = True,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
) -> Any:
    """Construct SelfIntersectionConfig compatible with core.models."""
    ensure_core_available()
    fields, _ = _get_field_names_and_defaults(SelfIntersectionConfig)
    kwargs: dict[str, Any] = {}
    _assign_first_matching_field(
        kwargs,
        fields,
        ("detect_spikes", "prune_spikes", "enable_spike_pruning", "remove_spikes"),
        bool(prune_spikes),
    )
    _assign_first_matching_field(
        kwargs,
        fields,
        (
            "max_spike_angle_deg",
            "spike_angle_deg",
            "spike_angle",
            "min_spike_angle_deg",
            "min_spike_angle",
            "angle_threshold_deg",
            "angle_threshold",
        ),
        float(spike_angle),
    )
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return SelfIntersectionConfig(**kwargs)


def build_overlap_config(
    rule_index: int = 0,
    min_overlap_area: float = 0.0001,
    include_micro_overlap: bool = False,
    recalc_attrs: bool = True,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
) -> Any:
    """Construct OverlapConfig compatible with core.models."""
    ensure_core_available()
    fields, hints = _get_field_names_and_defaults(OverlapConfig)
    kwargs: dict[str, Any] = {}
    for rule_field in ("overlap_rule", "rule", "resolution_rule", "strategy", "mode"):
        if rule_field in fields:
            kwargs[rule_field] = _resolve_rule_value(
                "overlap",
                rule_index,
                OVERLAP_RULE_LABELS,
                fields[rule_field],
                hints.get(rule_field),
            )
            break
    _assign_first_matching_field(
        kwargs,
        fields,
        ("min_overlap_area_m2", "min_overlap_area", "min_area_m2", "min_area", "area_threshold_m2"),
        float(min_overlap_area),
    )
    _assign_first_matching_field(
        kwargs,
        fields,
        (
            "include_micro_overlaps",
            "include_micro_overlap",
            "include_micro",
            "allow_micro_overlaps",
        ),
        bool(include_micro_overlap),
    )
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return OverlapConfig(**kwargs)


def build_gap_config(
    rule_index: int = 0,
    recalc_attrs: bool = True,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
) -> Any:
    """Construct GapConfig compatible with core.models."""
    ensure_core_available()
    fields, hints = _get_field_names_and_defaults(GapConfig)
    kwargs: dict[str, Any] = {}
    for rule_field in ("merge_rule", "rule", "gap_rule", "strategy", "mode"):
        if rule_field in fields:
            kwargs[rule_field] = _resolve_rule_value(
                "gap",
                rule_index,
                GAP_RULE_LABELS,
                fields[rule_field],
                hints.get(rule_field),
            )
            break
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return GapConfig(**kwargs)


def build_sliver_config(
    sliver_area: float = 10.0,
    sliver_pp: float = 0.055,
    sliver_max_area_pp: float = 150.0,
    part_min_area: float = 1.0,
    rule_index: int = 0,
    recalc_attrs: bool = True,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
) -> Any:
    """Construct SliverConfig compatible with core.models."""
    ensure_core_available()
    fields, hints = _get_field_names_and_defaults(SliverConfig)
    kwargs: dict[str, Any] = {}
    _assign_first_matching_field(
        kwargs,
        fields,
        (
            "max_micro_sliver_area_m2",
            "sliver_area_m2",
            "max_sliver_area_m2",
            "sliver_area",
            "area_threshold_m2",
            "max_area_m2",
        ),
        float(sliver_area),
    )
    _assign_first_matching_field(
        kwargs,
        fields,
        (
            "min_polsby_popper",
            "sliver_pp_threshold",
            "pp_threshold",
            "sliver_pp",
            "polsby_popper_threshold",
            "max_pp",
        ),
        float(sliver_pp),
    )
    _assign_first_matching_field(
        kwargs,
        fields,
        (
            "max_thin_sliver_area_m2",
            "sliver_max_area_pp_m2",
            "pp_max_area_m2",
            "sliver_max_area_pp",
            "max_area_for_pp_m2",
            "max_pp_area_m2",
        ),
        float(sliver_max_area_pp),
    )
    _assign_first_matching_field(
        kwargs,
        fields,
        (
            "min_multipart_area_m2",
            "part_min_area_m2",
            "min_part_area_m2",
            "part_min_area",
            "min_part_area",
        ),
        float(part_min_area),
    )
    for rule_field in ("merge_rule", "rule", "sliver_rule", "strategy", "mode"):
        if rule_field in fields:
            kwargs[rule_field] = _resolve_rule_value(
                "sliver",
                rule_index,
                SLIVER_RULE_LABELS,
                fields[rule_field],
                hints.get(rule_field),
            )
            break
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return SliverConfig(**kwargs)


def _assign_attr_match_fields(
    kwargs: dict[str, Any],
    fields: dict[str, Any],
    match_mode: str,
    match_field: str,
    match_fields: tuple[str, ...] | list[str],
) -> None:
    """Assign attribute match mode, legacy single field, and multi-field tuple cleanly."""
    resolved_fields = tuple(str(name).strip() for name in match_fields if str(name).strip())
    single_field = str(match_field).strip()
    if not resolved_fields and single_field:
        resolved_fields = (single_field,)
    if not single_field and resolved_fields:
        single_field = resolved_fields[0]
    _assign_first_matching_field(kwargs, fields, ("match_mode",), str(match_mode))
    _assign_first_matching_field(kwargs, fields, ("match_field",), single_field)
    _assign_first_matching_field(kwargs, fields, ("match_fields",), resolved_fields)


def build_point_duplicate_config(
    tolerance_m: float = 0.001,
    match_mode: str = "all_non_id",
    match_field: str = "",
    match_fields: tuple[str, ...] | list[str] = (),
    rule_index: int = 0,
    offset_distance_m: float = 1.0,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
    recalc_attrs: bool = True,
) -> Any:
    """Construct PointDuplicateConfig compatible with core.models."""
    ensure_core_available()
    fields, _ = _get_field_names_and_defaults(PointDuplicateConfig)
    kwargs: dict[str, Any] = {}
    _assign_first_matching_field(kwargs, fields, ("tolerance_m",), float(tolerance_m))
    _assign_attr_match_fields(kwargs, fields, match_mode, match_field, match_fields)
    _assign_first_matching_field(
        kwargs,
        fields,
        ("fix_rule",),
        _slug_from_index(rule_index, POINT_DUPLICATE_FIX_RULE_SLUGS),
    )
    _assign_first_matching_field(kwargs, fields, ("offset_distance_m",), float(offset_distance_m))
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return PointDuplicateConfig(**kwargs)


def build_point_multipart_config(
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
    recalc_attrs: bool = True,
) -> Any:
    """Construct PointMultipartConfig compatible with core.models."""
    ensure_core_available()
    fields, _ = _get_field_names_and_defaults(PointMultipartConfig)
    kwargs: dict[str, Any] = {}
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return PointMultipartConfig(**kwargs)


def build_line_multipart_config(
    merge_connected_first: bool = False,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
    recalc_attrs: bool = True,
) -> Any:
    """Construct LineMultipartConfig compatible with core.models."""
    ensure_core_available()
    fields, _ = _get_field_names_and_defaults(LineMultipartConfig)
    kwargs: dict[str, Any] = {}
    _assign_first_matching_field(
        kwargs, fields, ("merge_connected_first",), bool(merge_connected_first)
    )
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return LineMultipartConfig(**kwargs)


def build_line_self_overlap_config(
    min_overlap_len_m: float = 0.01,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
    recalc_attrs: bool = True,
) -> Any:
    """Construct LineSelfOverlapConfig compatible with core.models."""
    ensure_core_available()
    fields, _ = _get_field_names_and_defaults(LineSelfOverlapConfig)
    kwargs: dict[str, Any] = {}
    _assign_first_matching_field(kwargs, fields, ("min_overlap_len_m",), float(min_overlap_len_m))
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return LineSelfOverlapConfig(**kwargs)


def build_line_self_intersect_config(
    rule_index: int = 0,
    max_loop_length_m: float = 5.0,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
    recalc_attrs: bool = True,
) -> Any:
    """Construct LineSelfIntersectConfig compatible with core.models."""
    ensure_core_available()
    fields, _ = _get_field_names_and_defaults(LineSelfIntersectConfig)
    kwargs: dict[str, Any] = {}
    _assign_first_matching_field(
        kwargs,
        fields,
        ("fix_rule",),
        _slug_from_index(rule_index, LINE_SELF_INTERSECT_RULE_SLUGS),
    )
    _assign_first_matching_field(kwargs, fields, ("max_loop_length_m",), float(max_loop_length_m))
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return LineSelfIntersectConfig(**kwargs)


def build_line_sharp_corner_config(
    min_corner_angle_deg: float = 30.0,
    max_leg_length_m: float = 0.0,
    ignore_junction_nodes: bool = True,
    rule_index: int = 0,
    fillet_distance_m: float = 3.0,
    smooth_segments: int = 5,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
    recalc_attrs: bool = True,
) -> Any:
    """Construct LineSharpCornerConfig compatible with core.models."""
    ensure_core_available()
    fields, _ = _get_field_names_and_defaults(LineSharpCornerConfig)
    kwargs: dict[str, Any] = {}
    _assign_first_matching_field(
        kwargs, fields, ("min_corner_angle_deg",), float(min_corner_angle_deg)
    )
    _assign_first_matching_field(kwargs, fields, ("max_leg_length_m",), float(max_leg_length_m))
    _assign_first_matching_field(
        kwargs, fields, ("ignore_junction_nodes",), bool(ignore_junction_nodes)
    )
    _assign_first_matching_field(
        kwargs,
        fields,
        ("fix_rule",),
        _slug_from_index(rule_index, LINE_SHARP_CORNER_RULE_SLUGS),
    )
    _assign_first_matching_field(kwargs, fields, ("fillet_distance_m",), float(fillet_distance_m))
    _assign_first_matching_field(kwargs, fields, ("smooth_segments",), int(smooth_segments))
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return LineSharpCornerConfig(**kwargs)


def build_line_overlap_config(
    min_overlap_len_m: float = 0.01,
    elevation_mode: str = "none",
    elevation_field: str = "",
    z_tolerance_m: float = 2.0,
    rule_index: int = 0,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
    recalc_attrs: bool = True,
) -> Any:
    """Construct LineOverlapConfig compatible with core.models."""
    ensure_core_available()
    fields, _ = _get_field_names_and_defaults(LineOverlapConfig)
    kwargs: dict[str, Any] = {}
    _assign_first_matching_field(kwargs, fields, ("min_overlap_len_m",), float(min_overlap_len_m))
    _assign_first_matching_field(kwargs, fields, ("elevation_mode",), str(elevation_mode))
    _assign_first_matching_field(kwargs, fields, ("elevation_field",), str(elevation_field))
    _assign_first_matching_field(kwargs, fields, ("z_tolerance_m",), float(z_tolerance_m))
    _assign_first_matching_field(
        kwargs,
        fields,
        ("fix_rule",),
        _slug_from_index(rule_index, LINE_OVERLAP_RULE_SLUGS),
    )
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return LineOverlapConfig(**kwargs)


def build_line_intersect_config(
    elevation_mode: str = "none",
    elevation_field: str = "",
    z_tolerance_m: float = 2.0,
    rule_index: int = 0,
    max_trim_length_m: float = 3.0,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
    recalc_attrs: bool = True,
) -> Any:
    """Construct LineIntersectConfig compatible with core.models."""
    ensure_core_available()
    fields, _ = _get_field_names_and_defaults(LineIntersectConfig)
    kwargs: dict[str, Any] = {}
    _assign_first_matching_field(kwargs, fields, ("elevation_mode",), str(elevation_mode))
    _assign_first_matching_field(kwargs, fields, ("elevation_field",), str(elevation_field))
    _assign_first_matching_field(kwargs, fields, ("z_tolerance_m",), float(z_tolerance_m))
    _assign_first_matching_field(
        kwargs,
        fields,
        ("fix_rule",),
        _slug_from_index(rule_index, LINE_INTERSECT_RULE_SLUGS),
    )
    _assign_first_matching_field(kwargs, fields, ("max_trim_length_m",), float(max_trim_length_m))
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return LineIntersectConfig(**kwargs)


def build_line_touch_interior_config(
    snap_tolerance_m: float = 1e-4,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
    recalc_attrs: bool = True,
) -> Any:
    """Construct LineTouchInteriorConfig compatible with core.models."""
    ensure_core_available()
    fields, _ = _get_field_names_and_defaults(LineTouchInteriorConfig)
    kwargs: dict[str, Any] = {}
    _assign_first_matching_field(kwargs, fields, ("snap_tolerance_m",), float(snap_tolerance_m))
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return LineTouchInteriorConfig(**kwargs)


def build_line_dangle_config(
    dangle_mode_index: int = 0,
    max_dangle_dist_m: float = 3.0,
    max_overshoot_len_m: float = 3.0,
    aoi_mode: str = "none",
    aoi_geometry_wkb: bytes = b"",
    aoi_crs_wkt: str = "",
    aoi_edge_tol_m: float = 1.0,
    undershoot_rule_index: int = 0,
    split_target_at_snap: bool = True,
    trim_overshoots: bool = True,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
    recalc_attrs: bool = True,
) -> Any:
    """Construct LineDangleConfig compatible with core.models."""
    ensure_core_available()
    fields, _ = _get_field_names_and_defaults(LineDangleConfig)
    kwargs: dict[str, Any] = {}
    _assign_first_matching_field(
        kwargs,
        fields,
        ("dangle_mode",),
        _slug_from_index(dangle_mode_index, LINE_DANGLE_MODE_SLUGS),
    )
    _assign_first_matching_field(kwargs, fields, ("max_dangle_dist_m",), float(max_dangle_dist_m))
    _assign_first_matching_field(
        kwargs, fields, ("max_overshoot_len_m",), float(max_overshoot_len_m)
    )
    _assign_first_matching_field(kwargs, fields, ("aoi_mode",), str(aoi_mode))
    _assign_first_matching_field(kwargs, fields, ("aoi_geometry_wkb",), bytes(aoi_geometry_wkb))
    _assign_first_matching_field(kwargs, fields, ("aoi_crs_wkt",), str(aoi_crs_wkt))
    _assign_first_matching_field(kwargs, fields, ("aoi_edge_tol_m",), float(aoi_edge_tol_m))
    _assign_first_matching_field(
        kwargs,
        fields,
        ("undershoot_fix_rule",),
        _slug_from_index(undershoot_rule_index, LINE_UNDERSHOOT_RULE_SLUGS),
    )
    _assign_first_matching_field(
        kwargs, fields, ("split_target_at_snap",), bool(split_target_at_snap)
    )
    _assign_first_matching_field(kwargs, fields, ("trim_overshoots",), bool(trim_overshoots))
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return LineDangleConfig(**kwargs)


def build_line_pseudo_node_config(
    match_mode: str = "all_non_id",
    match_field: str = "",
    match_fields: tuple[str, ...] | list[str] = (),
    snap_tolerance_m: float = 1e-4,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
    recalc_attrs: bool = True,
) -> Any:
    """Construct LinePseudoNodeConfig compatible with core.models."""
    ensure_core_available()
    fields, _ = _get_field_names_and_defaults(LinePseudoNodeConfig)
    kwargs: dict[str, Any] = {}
    _assign_attr_match_fields(kwargs, fields, match_mode, match_field, match_fields)
    _assign_first_matching_field(kwargs, fields, ("snap_tolerance_m",), float(snap_tolerance_m))
    _assign_common_options(
        kwargs,
        fields,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
        recalc_attrs=recalc_attrs,
    )
    return LinePseudoNodeConfig(**kwargs)


def extract_aoi_wkb_from_layer(
    aoi_layer: Any,
    curve_chord_tol_m: float = 0.005,
) -> tuple[bytes, str]:
    """Union valid polygon geometries from a QGIS layer into 2D WKB bytes and CRS WKT."""
    if aoi_layer is None or not hasattr(aoi_layer, "isValid") or not aoi_layer.isValid():
        return b"", ""

    import shapely
    from shapely import ops

    crs_wkt = ""
    is_geographic = False
    if hasattr(aoi_layer, "crs") and aoi_layer.crs() is not None:
        crs_obj = aoi_layer.crs()
        crs_wkt = str(crs_obj.toWkt() or "")
        if hasattr(crs_obj, "isGeographic"):
            is_geographic = bool(crs_obj.isGeographic())

    geoms: list[Any] = []
    for feat in aoi_layer.getFeatures():
        qgs_geom = feat.geometry()
        if qgs_geom is None or qgs_geom.isNull() or qgs_geom.isEmpty():
            continue
        if is_curved_qgs_geometry is not None and is_curved_qgs_geometry(qgs_geom):
            sgeom = segmentize_qgs_geometry(
                qgs_geom,
                chord_tol_m=curve_chord_tol_m,
                is_geographic=is_geographic,
            )
        else:
            wkb = bytes(qgs_geom.asWkb())
            sgeom = shapely.from_wkb(wkb) if wkb else None
        if sgeom is None or sgeom.is_empty:
            continue
        if to_2d is not None:
            sgeom = to_2d(sgeom, empty_fallback="Polygon")
        if not sgeom.is_empty:
            geoms.append(sgeom)

    if not geoms:
        return b"", crs_wkt
    merged = ops.unary_union(geoms)
    return bytes(merged.wkb), crs_wkt


def invoke_core_operation(
    fn: Callable[..., Any],
    layer: Any,
    config: Any,
    *,
    recalc_attrs: bool | None = None,
    progress_callback: Callable[[int], None] | None = None,
) -> Any:
    """Invoke a core scan_* or fix_* function adapting smoothly to its signature."""
    ensure_core_available()
    sig = inspect.signature(fn)
    params = sig.parameters
    positional_args: list[Any] = []
    keyword_args: dict[str, Any] = {}

    layer_param = next(
        (
            name
            for name in ("source", "layer", "vector_layer", "input_layer", "qgs_layer")
            if name in params
        ),
        None,
    )
    if layer_param is not None:
        keyword_args[layer_param] = layer
    else:
        positional_args.append(layer)

    config_param = next(
        (name for name in ("config", "cfg", "params", "options", "settings") if name in params),
        None,
    )
    if config_param is not None:
        keyword_args[config_param] = config
    elif len(params) >= 2 and not layer_param:
        positional_args.append(config)

    if recalc_attrs is not None:
        for attr_param in (
            "recalc_attributes",
            "recalc_attrs",
            "recalculate_attributes",
            "recalculate_fields",
            "update_area_fields",
        ):
            if attr_param in params:
                keyword_args[attr_param] = bool(recalc_attrs)
                break

    if progress_callback is not None:
        for cb_param in ("progress_callback", "callback"):
            if cb_param in params:
                keyword_args[cb_param] = progress_callback
                break

    return fn(*positional_args, **keyword_args)


def register_error_layer(scan_result: Any, project: Any, iface: Any = None) -> Any:
    """Call add_or_replace_error_layer_in_project matching its parameter signature."""
    ensure_core_available()
    sig = inspect.signature(add_or_replace_error_layer_in_project)
    if len(sig.parameters) >= 3 or "iface" in sig.parameters:
        return add_or_replace_error_layer_in_project(scan_result, project, iface)
    return add_or_replace_error_layer_in_project(scan_result, project)


def _read_first_attr(obj: Any, candidates: tuple[str, ...], default: Any = None) -> Any:
    """Return the first present non-None attribute from candidate names."""
    if isinstance(obj, dict):
        for name in candidates:
            if name in obj and obj[name] is not None:
                return obj[name]
        return default
    for name in candidates:
        if hasattr(obj, name):
            val = getattr(obj, name)
            if val is not None:
                return val
    return default


def _collect_messages(obj: Any) -> list[str]:
    """Extract normalized log messages/warnings from a core result object."""
    messages: list[str] = []
    for attr in ("message", "summary", "detail", "details"):
        val = _read_first_attr(obj, (attr,))
        if isinstance(val, str) and val.strip():
            messages.append(val.strip())
        elif isinstance(val, (list, tuple)):
            messages.extend(str(item).strip() for item in val if str(item).strip())
    for attr in ("warnings", "messages", "notes", "logs"):
        val = _read_first_attr(obj, (attr,))
        if isinstance(val, (list, tuple)):
            messages.extend(str(item).strip() for item in val if str(item).strip())
    return messages


def extract_operation_summary(
    result: Any,
    *,
    section: str,
    action: str,
) -> OperationSummary:
    """Normalize a ScanResult or FixResult into an OperationSummary."""
    layer = _read_first_attr(
        result,
        ("memory_layer", "error_layer", "output_layer", "reloaded_layer", "layer"),
    )
    count_val = _read_first_attr(
        result,
        (
            "error_count",
            "fixed_count",
            "repaired_count",
            "resolved_count",
            "count",
            "num_errors",
            "num_fixed",
            "total_count",
        ),
    )
    records_seq = _read_first_attr(result, ("records", "errors", "features", "items"))
    if count_val is None:
        if records_seq is not None and hasattr(records_seq, "__len__"):
            count_val = len(records_seq)
        elif layer is not None and hasattr(layer, "featureCount"):
            count_val = layer.featureCount()
        else:
            count_val = 0

    area_val = _read_first_attr(
        result,
        (
            "total_area_m2",
            "area_changed_m2",
            "area_m2",
            "total_area",
            "fixed_area_m2",
            "error_area_m2",
            "resolved_area_m2",
        ),
        0.0,
    )

    total_length_m = 0.0
    max_dist_m = 0.0
    if isinstance(records_seq, (list, tuple)):
        for rec in records_seq:
            total_length_m += float(getattr(rec, "length_m", 0.0) or 0.0)
            rec_dist = float(getattr(rec, "dist_m", 0.0) or 0.0)
            if rec_dist > max_dist_m:
                max_dist_m = rec_dist

    wrote_mem = bool(_read_first_attr(result, ("wrote_to_memory_layer",), False))
    fallback_name = str(_read_first_attr(result, ("fallback_layer_name",), "") or "")
    output_path = str(_read_first_attr(result, ("output_path",), "") or "")
    if not wrote_mem and output_path.startswith("memory:"):
        wrote_mem = True
        fallback_name = fallback_name or output_path.split(":", 1)[1]

    messages = _collect_messages(result)
    explicit_status = _read_first_attr(result, ("status",))
    if isinstance(explicit_status, str) and explicit_status.strip():
        status = explicit_status.strip()
    elif action == "Scan":
        status = "Clean (0 errors)" if int(count_val) == 0 else f"Found {int(count_val)} error(s)"
    else:
        remaining = _read_first_attr(result, ("remaining_errors",))
        before = _read_first_attr(result, ("features_before",))
        after = _read_first_attr(result, ("features_after",))
        if before is not None and after is not None and remaining is not None:
            status = (
                f"Repaired {int(count_val)} (features: {before}->{after}, "
                f"remaining: {remaining})"
            )
        elif int(count_val) == 0:
            status = "No changes needed"
        else:
            status = f"Repaired {int(count_val)} item(s)"

    return OperationSummary(
        section=section,
        action=action,
        count=int(count_val),
        total_area_m2=float(area_val),
        status=status,
        messages=messages,
        layer=layer,
        total_length_m=float(total_length_m),
        max_dist_m=float(max_dist_m),
        wrote_to_memory_layer=wrote_mem,
        fallback_layer_name=fallback_name,
    )
