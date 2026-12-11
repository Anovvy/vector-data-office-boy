"""Topology error scanners for all 9 line topology rules."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import shapely
from shapely import STRtree, ops
from shapely.geometry import LineString, Point, box
from shapely.geometry.base import BaseGeometry

from vector_data_office_boy.core.detector_point import (
    attribute_signature,
    normalize_attr_value,
    prepare_metric_features,
    resolve_match_fields,
)
from vector_data_office_boy.core.geom_backend import (
    HAS_PYPROJ,
    HAS_QGIS,
    MetricCrsContext,
    endpoint_key,
    extract_linear,
    extract_points,
    safe_intersection,
    safe_unary_union,
    vertex_interior_angle_deg,
)
from vector_data_office_boy.core.models import (
    ERROR_LINE_DANGLE,
    ERROR_LINE_INTERSECT,
    ERROR_LINE_MULTIPART,
    ERROR_LINE_OVERLAP,
    ERROR_LINE_PSEUDO_NODE,
    ERROR_LINE_SELF_INTERSECT,
    ERROR_LINE_SELF_OVERLAP,
    ERROR_LINE_SHARP_CORNER,
    ERROR_LINE_TOUCH_INTERIOR,
    LINE_ERROR_LAYER_NAMES,
    LINE_SCAN_ATTRIBUTE_FIELDS,
    LineDangleConfig,
    LineIntersectConfig,
    LineMultipartConfig,
    LineOverlapConfig,
    LinePseudoNodeConfig,
    LineSelfIntersectConfig,
    LineSelfOverlapConfig,
    LineSharpCornerConfig,
    LineTouchInteriorConfig,
    ScanResult,
    TopologyErrorRecord,
)
from vector_data_office_boy.core.overwrite_writer import LoadedLayerData

if HAS_PYPROJ:
    import pyproj
if HAS_QGIS:
    from qgis.core import (
        QgsCoordinateReferenceSystem,
        QgsCoordinateTransform,
        QgsPointXY,
        QgsProject,
    )


def safe_linemerge(geom_or_lines: BaseGeometry | list[LineString]) -> BaseGeometry:
    """Safely merge connected LineStrings whether input is single, multi, or list."""
    if isinstance(geom_or_lines, BaseGeometry):
        if geom_or_lines.is_empty or geom_or_lines.geom_type == "LineString":
            return geom_or_lines
        if geom_or_lines.geom_type == "MultiLineString":
            return ops.linemerge(geom_or_lines)
        parts = line_parts(geom_or_lines)
        if not parts:
            return LineString()
        if len(parts) == 1:
            return parts[0]
        return ops.linemerge(parts)
    parts = [p for p in geom_or_lines if p is not None and not p.is_empty]
    if not parts:
        return LineString()
    if len(parts) == 1:
        return parts[0]
    return ops.linemerge(parts)


def line_parts(geom: BaseGeometry | None) -> list[LineString]:
    """Extract non-empty LineString components from any linear or collection geometry."""
    linear = extract_linear(geom)
    if linear.is_empty:
        return []
    if linear.geom_type == "LineString":
        return [linear]
    if linear.geom_type == "MultiLineString":
        return [part for part in linear.geoms if not part.is_empty and part.length > 0.0]
    return []


def is_closed_coords(coords: list[tuple[float, float]], tol: float = 1e-7) -> bool:
    """Return True if a coordinate sequence starts and ends at the same location."""
    if len(coords) < 3:
        return False
    return math.hypot(coords[0][0] - coords[-1][0], coords[0][1] - coords[-1][1]) <= tol


def line_endpoints(geom: BaseGeometry | None) -> list[Point]:
    """Return start and end Points of all LineString parts in a geometry."""
    pts: list[Point] = []
    for part in line_parts(geom):
        coords = list(part.coords)
        if len(coords) >= 2:
            pts.append(Point(float(coords[0][0]), float(coords[0][1])))
            pts.append(Point(float(coords[-1][0]), float(coords[-1][1])))
    return pts


def is_near_endpoint(pt: Point, geom: BaseGeometry, tol: float = 1e-7) -> bool:
    """Return True if pt is within tol of any endpoint of geom."""
    return any(float(pt.distance(ep)) <= tol for ep in line_endpoints(geom))


def _dedup_points(points: list[Point], tol: float = 1e-6) -> list[Point]:
    unique: list[Point] = []
    for pt in points:
        if not any(float(pt.distance(existing)) <= tol for existing in unique):
            unique.append(pt)
    return unique


def _extract_intersection_points(geom: BaseGeometry) -> list[Point]:
    if geom is None or geom.is_empty:
        return []
    pts = extract_points(geom)
    if pts.is_empty:
        return []
    if pts.geom_type == "Point":
        return [pts]
    if pts.geom_type == "MultiPoint":
        return list(pts.geoms)
    return []


def make_line_record(
    *,
    error_id: int,
    error_type: str,
    severity: str,
    fid_1: int,
    fid_2: str,
    oid_ref: str,
    geom_metric: BaseGeometry,
    ctx: MetricCrsContext,
    length_m: float = 0.0,
    dist_m: float = 0.0,
    angle_deg: float = 0.0,
    cluster_sz: int = 0,
    error_xy_metric: tuple[float, float] | None = None,
) -> TopologyErrorRecord:
    """Build a Line-family TopologyErrorRecord transformed to source CRS."""
    if error_xy_metric is None:
        rep = geom_metric.representative_point()
        mx, my = float(rep.x), float(rep.y)
    else:
        mx, my = error_xy_metric
    err_x, err_y = ctx.transform_point_to_source(mx, my)
    geom_src = ctx.to_source(geom_metric)
    return TopologyErrorRecord(
        error_id=error_id,
        error_type=error_type,
        severity=severity,
        fid_1=int(fid_1),
        fid_2=str(fid_2),
        oid_ref=str(oid_ref),
        area_m2=0.0,
        perim_m=float(length_m),
        pp_index=0.0,
        error_x=float(err_x),
        error_y=float(err_y),
        geometry_wkb=geom_src.wkb,
        length_m=float(length_m),
        dist_m=float(dist_m),
        angle_deg=float(angle_deg),
        cluster_sz=int(cluster_sz),
    )


def _interpolate_z_at_xy(geom_3d: BaseGeometry | None, sx: float, sy: float) -> float | None:
    if geom_3d is None or geom_3d.is_empty or not geom_3d.has_z:
        return None
    best_dist = float("inf")
    best_z: float | None = None
    for part in line_parts(geom_3d):
        coords = list(part.coords)
        for k in range(len(coords) - 1):
            x0, y0 = float(coords[k][0]), float(coords[k][1])
            z0 = float(coords[k][2]) if len(coords[k]) >= 3 else 0.0
            x1, y1 = float(coords[k + 1][0]), float(coords[k + 1][1])
            z1 = float(coords[k + 1][2]) if len(coords[k + 1]) >= 3 else 0.0
            dx = x1 - x0
            dy = y1 - y0
            seg_len2 = dx * dx + dy * dy
            if seg_len2 <= 0.0:
                d = math.hypot(sx - x0, sy - y0)
                t = 0.0
            else:
                t = max(0.0, min(1.0, ((sx - x0) * dx + (sy - y0) * dy) / seg_len2))
                d = math.hypot(sx - (x0 + t * dx), sy - (y0 + t * dy))
            if d < best_dist:
                best_dist = d
                best_z = z0 + t * (z1 - z0)
    return best_z


def are_different_elevation(
    idx_a: int,
    idx_b: int,
    loaded: LoadedLayerData,
    ctx: MetricCrsContext,
    elevation_mode: str,
    elevation_field: str,
    z_tolerance_m: float,
    sample_points_metric: list[Point],
) -> bool:
    """Return True if two features are separated in elevation beyond z_tolerance_m."""
    if elevation_mode == "none":
        return False

    if elevation_mode == "field":
        field_name = elevation_field.strip()
        if not field_name:
            raise ValueError("elevation_field must be provided when elevation_mode is 'field'.")
        raw_a = loaded.attributes[idx_a].get(field_name)
        raw_b = loaded.attributes[idx_b].get(field_name)
        norm_a = normalize_attr_value(raw_a)
        norm_b = normalize_attr_value(raw_b)
        if norm_a == "" or norm_b == "":
            return False
        return norm_a != norm_b

    # elevation_mode == "z_coord"
    geom_orig_a = loaded.geometries_orig[idx_a]
    geom_orig_b = loaded.geometries_orig[idx_b]
    if (
        geom_orig_a is None
        or geom_orig_b is None
        or geom_orig_a.is_empty
        or geom_orig_b.is_empty
        or not geom_orig_a.has_z
        or not geom_orig_b.has_z
    ):
        return False

    diffs: list[float] = []
    for pt_m in sample_points_metric:
        sx, sy = ctx.transform_point_to_source(float(pt_m.x), float(pt_m.y))
        za = _interpolate_z_at_xy(geom_orig_a, sx, sy)
        zb = _interpolate_z_at_xy(geom_orig_b, sx, sy)
        if za is not None and zb is not None and math.isfinite(za) and math.isfinite(zb):
            diffs.append(abs(za - zb))
    if not diffs:
        return False
    return min(diffs) > float(z_tolerance_m)


def _line_scan_result(
    error_type: str,
    loaded: LoadedLayerData,
    records: list[TopologyErrorRecord],
    logs: list[str],
    curved_count: int,
    geom_type: str,
) -> ScanResult:
    return ScanResult(
        error_type=error_type,
        layer_name=LINE_ERROR_LAYER_NAMES[error_type],
        crs_wkt=loaded.crs_wkt,
        error_count=len(records),
        total_area_m2=0.0,
        records=records,
        logs=logs,
        geom_type=geom_type,
        attribute_fields=LINE_SCAN_ATTRIBUTE_FIELDS,
        curved_feature_count=curved_count,
    )


def scan_line_multiparts(
    source: str | Path | Any,
    config: LineMultipartConfig | None = None,
) -> ScanResult:
    """Detect MultiLineString features containing multiple linear parts."""
    cfg = config or LineMultipartConfig()
    loaded, ctx, metric_geoms, oid_refs, curved_count = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for multipart line scan ({loaded.layer_name})."
        )

    records: list[TopologyErrorRecord] = []
    for fid, oid_ref, geom_m in zip(loaded.fids, oid_refs, metric_geoms, strict=False):
        parts = line_parts(geom_m)
        if geom_m is None or geom_m.is_empty or len(parts) <= 1:
            continue
        records.append(
            make_line_record(
                error_id=len(records) + 1,
                error_type=ERROR_LINE_MULTIPART,
                severity="HIGH",
                fid_1=fid,
                fid_2=f"parts:{len(parts)}",
                oid_ref=oid_ref,
                geom_metric=parts[0],
                ctx=ctx,
                length_m=float(sum(p.length for p in parts)),
                cluster_sz=len(parts),
            )
        )

    logs.append(
        f"Line multipart scan completed on {len(metric_geoms)} features: "
        f"{len(records)} multipart line(s) found."
    )
    return _line_scan_result(
        ERROR_LINE_MULTIPART, loaded, records, logs, curved_count, "LineString"
    )


def detect_self_overlap_segments(
    geom_m: BaseGeometry,
    min_overlap_len_m: float = 0.01,
) -> list[LineString]:
    """Find merged 1D self-overlapping segments inside a single linear feature."""
    parts = line_parts(geom_m)
    if not parts:
        return []

    segments: list[tuple[int, int, LineString]] = []
    for p_idx, part in enumerate(parts):
        coords = [(float(c[0]), float(c[1])) for c in part.coords]
        for k in range(len(coords) - 1):
            seg = LineString([coords[k], coords[k + 1]])
            if seg.length > 1e-9:
                segments.append((p_idx, k, seg))

    if len(segments) < 2:
        return []

    seg_geoms = [item[2] for item in segments]
    tree = STRtree(seg_geoms)
    overlap_pieces: list[BaseGeometry] = []

    for a_idx, (pa, ka, seg_a) in enumerate(segments):
        for b_raw in tree.query(seg_a.buffer(1e-6), predicate="intersects"):
            b_idx = int(b_raw)
            if b_idx <= a_idx:
                continue
            pb, kb, seg_b = segments[b_idx]
            if pa == pb and kb == ka + 1:
                ac = list(seg_a.coords)
                bc = list(seg_b.coords)
                angle = vertex_interior_angle_deg(
                    (ac[0][0], ac[0][1]),
                    (ac[1][0], ac[1][1]),
                    (bc[1][0], bc[1][1]),
                )
                if angle < 0.5:
                    exact = extract_linear(safe_intersection(seg_a, seg_b))
                    if not exact.is_empty and exact.length > 1e-7:
                        overlap_pieces.append(exact)
                    else:
                        shorter = seg_a if seg_a.length <= seg_b.length else seg_b
                        overlap_pieces.append(shorter)
                continue

            inter = extract_linear(safe_intersection(seg_a, seg_b))
            if not inter.is_empty and inter.length > 1e-7:
                overlap_pieces.append(inter)

    if not overlap_pieces:
        return []

    merged = safe_linemerge(safe_unary_union(overlap_pieces))
    min_len = max(float(min_overlap_len_m), 1e-9) if min_overlap_len_m > 0.0 else 1e-9
    return [part for part in line_parts(merged) if float(part.length) >= min_len]


def scan_line_self_overlaps(
    source: str | Path | Any,
    config: LineSelfOverlapConfig | None = None,
) -> ScanResult:
    """Detect single-feature line self-overlaps and 180-degree backtrack segments."""
    cfg = config or LineSelfOverlapConfig()
    loaded, ctx, metric_geoms, oid_refs, curved_count = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for line self-overlap scan ({loaded.layer_name})."
        )

    records: list[TopologyErrorRecord] = []
    for fid, oid_ref, geom_m in zip(loaded.fids, oid_refs, metric_geoms, strict=False):
        for piece in detect_self_overlap_segments(geom_m, cfg.min_overlap_len_m):
            records.append(
                make_line_record(
                    error_id=len(records) + 1,
                    error_type=ERROR_LINE_SELF_OVERLAP,
                    severity="HIGH",
                    fid_1=fid,
                    fid_2="",
                    oid_ref=oid_ref,
                    geom_metric=piece,
                    ctx=ctx,
                    length_m=float(piece.length),
                )
            )

    logs.append(
        f"Line self-overlap scan completed on {len(metric_geoms)} features: "
        f"{len(records)} self-overlap(s) found."
    )
    return _line_scan_result(
        ERROR_LINE_SELF_OVERLAP, loaded, records, logs, curved_count, "LineString"
    )


def detect_self_intersection_points(geom_m: BaseGeometry) -> list[Point]:
    """Detect interior self-crossing points while allowing simple closed loops."""
    parts = line_parts(geom_m)
    if not parts:
        return []

    segments: list[tuple[int, int, int, bool, LineString, Point]] = []
    for p_idx, part in enumerate(parts):
        coords = [(float(c[0]), float(c[1])) for c in part.coords]
        closed = is_closed_coords(coords)
        start_pt = Point(coords[0])
        seg_count = len(coords) - 1
        for k in range(seg_count):
            seg = LineString([coords[k], coords[k + 1]])
            if seg.length > 1e-9:
                segments.append((p_idx, k, seg_count, closed, seg, start_pt))

    if len(segments) < 2:
        return []

    seg_geoms = [item[4] for item in segments]
    tree = STRtree(seg_geoms)
    raw_pts: list[Point] = []

    for a_idx, (pa, ka, seg_count_a, closed_a, seg_a, start_a) in enumerate(segments):
        for b_raw in tree.query(seg_a, predicate="intersects"):
            b_idx = int(b_raw)
            if b_idx <= a_idx:
                continue
            pb, kb, _seg_count_b, _closed_b, seg_b, _start_b = segments[b_idx]
            if pa == pb:
                if kb == ka + 1:
                    continue
                if closed_a and ka == 0 and kb == seg_count_a - 1:
                    pts = _extract_intersection_points(safe_intersection(seg_a, seg_b))
                    for pt in pts:
                        if float(pt.distance(start_a)) > 1e-7:
                            raw_pts.append(pt)
                    continue
                pts = _extract_intersection_points(safe_intersection(seg_a, seg_b))
                raw_pts.extend(pts)
            else:
                pts = _extract_intersection_points(safe_intersection(seg_a, seg_b))
                ends_a = line_endpoints(parts[pa])
                ends_b = line_endpoints(parts[pb])
                for pt in pts:
                    in_end_a = any(float(pt.distance(ep)) <= 1e-7 for ep in ends_a)
                    in_end_b = any(float(pt.distance(ep)) <= 1e-7 for ep in ends_b)
                    if not (in_end_a and in_end_b):
                        raw_pts.append(pt)

    return _dedup_points(raw_pts, tol=1e-6)


def scan_line_self_intersections(
    source: str | Path | Any,
    config: LineSelfIntersectConfig | None = None,
) -> ScanResult:
    """Detect interior line self-crossings without flagging valid closed loops."""
    cfg = config or LineSelfIntersectConfig()
    loaded, ctx, metric_geoms, oid_refs, curved_count = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for line self-intersection scan ({loaded.layer_name})."
        )

    records: list[TopologyErrorRecord] = []
    for fid, oid_ref, geom_m in zip(loaded.fids, oid_refs, metric_geoms, strict=False):
        for pt in detect_self_intersection_points(geom_m):
            records.append(
                make_line_record(
                    error_id=len(records) + 1,
                    error_type=ERROR_LINE_SELF_INTERSECT,
                    severity="CRITICAL",
                    fid_1=fid,
                    fid_2="",
                    oid_ref=oid_ref,
                    geom_metric=pt,
                    ctx=ctx,
                    length_m=float(geom_m.length),
                )
            )

    logs.append(
        f"Line self-intersection scan completed on {len(metric_geoms)} features: "
        f"{len(records)} self-crossing(s) found."
    )
    return _line_scan_result(
        ERROR_LINE_SELF_INTERSECT, loaded, records, logs, curved_count, "Point"
    )


def build_vertex_degree_context(
    metric_geoms: list[BaseGeometry],
) -> tuple[dict[tuple[float, float], int], STRtree, list[Point]]:
    """Compute topological vertex degree counts and endpoint spatial index."""
    degree_map: dict[tuple[float, float], int] = {}
    all_endpoints: list[Point] = []
    for geom_m in metric_geoms:
        for part in line_parts(geom_m):
            coords = [(float(c[0]), float(c[1])) for c in part.coords]
            if len(coords) < 2:
                continue
            closed = is_closed_coords(coords)
            if closed:
                pts = coords[:-1]
                for x, y in pts:
                    key = endpoint_key(x, y, precision=4)
                    degree_map[key] = degree_map.get(key, 0) + 2
            else:
                k_start = endpoint_key(coords[0][0], coords[0][1], precision=4)
                k_end = endpoint_key(coords[-1][0], coords[-1][1], precision=4)
                degree_map[k_start] = degree_map.get(k_start, 0) + 1
                degree_map[k_end] = degree_map.get(k_end, 0) + 1
                all_endpoints.append(Point(coords[0]))
                all_endpoints.append(Point(coords[-1]))
                for x, y in coords[1:-1]:
                    key = endpoint_key(x, y, precision=4)
                    degree_map[key] = degree_map.get(key, 0) + 2
    ep_tree = STRtree(all_endpoints) if all_endpoints else STRtree([])
    return degree_map, ep_tree, all_endpoints


def is_junction_vertex(
    x: float,
    y: float,
    degree_map: dict[tuple[float, float], int],
    ep_tree: STRtree,
    all_endpoints: list[Point],
) -> bool:
    """Return True if vertex (x, y) has degree >= 3 across the dataset."""
    if degree_map.get(endpoint_key(x, y, precision=4), 0) >= 3:
        return True
    if not all_endpoints:
        return False
    pt = Point(x, y)
    hits = [
        int(idx)
        for idx in ep_tree.query(pt.buffer(1e-4), predicate="intersects")
        if float(pt.distance(all_endpoints[int(idx)])) <= 1e-4
    ]
    return len(hits) >= 1 and degree_map.get(endpoint_key(x, y, precision=4), 0) >= 2 and any(
        endpoint_key(all_endpoints[idx].x, all_endpoints[idx].y, precision=4)
        != endpoint_key(x, y, precision=4)
        for idx in hits
    )


def find_sharp_corners_in_part(
    part: LineString,
    cfg: LineSharpCornerConfig,
    degree_map: dict[tuple[float, float], int],
    ep_tree: STRtree,
    all_endpoints: list[Point],
) -> list[tuple[int, float, float, float, float]]:
    """Return sharp corners as (vertex_idx, x, y, angle_deg, min_leg_m)."""
    coords = [(float(c[0]), float(c[1])) for c in part.coords]
    if len(coords) < 3:
        return []
    closed = is_closed_coords(coords)
    pts = coords[:-1] if closed else coords
    n = len(pts)
    if n < 3:
        return []

    indices = range(n) if closed else range(1, n - 1)
    hits: list[tuple[int, float, float, float, float]] = []

    for idx in indices:
        p_prev = pts[(idx - 1) % n]
        p_curr = pts[idx]
        p_next = pts[(idx + 1) % n]
        leg1 = math.hypot(p_curr[0] - p_prev[0], p_curr[1] - p_prev[1])
        leg2 = math.hypot(p_next[0] - p_curr[0], p_next[1] - p_curr[1])
        if leg1 <= 1e-9 or leg2 <= 1e-9:
            continue
        min_leg = min(leg1, leg2)
        if cfg.max_leg_length_m > 0.0 and min_leg > cfg.max_leg_length_m:
            continue
        if cfg.ignore_junction_nodes and is_junction_vertex(
            p_curr[0], p_curr[1], degree_map, ep_tree, all_endpoints
        ):
            continue
        angle_deg = vertex_interior_angle_deg(p_prev, p_curr, p_next)
        if angle_deg < cfg.min_corner_angle_deg:
            hits.append((idx, p_curr[0], p_curr[1], angle_deg, min_leg))
    return hits


def scan_line_sharp_corners(
    source: str | Path | Any,
    config: LineSharpCornerConfig | None = None,
) -> ScanResult:
    """Detect acute line corners below min_corner_angle_deg with junction/leg protection."""
    cfg = config or LineSharpCornerConfig()
    loaded, ctx, metric_geoms, oid_refs, curved_count = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for sharp corner scan ({loaded.layer_name})."
        )

    degree_map, ep_tree, all_endpoints = build_vertex_degree_context(metric_geoms)
    records: list[TopologyErrorRecord] = []

    for fid, oid_ref, geom_m in zip(loaded.fids, oid_refs, metric_geoms, strict=False):
        for part in line_parts(geom_m):
            for _vidx, sx, sy, angle_deg, min_leg in find_sharp_corners_in_part(
                part, cfg, degree_map, ep_tree, all_endpoints
            ):
                records.append(
                    make_line_record(
                        error_id=len(records) + 1,
                        error_type=ERROR_LINE_SHARP_CORNER,
                        severity="MEDIUM" if angle_deg >= 10.0 else "HIGH",
                        fid_1=fid,
                        fid_2="",
                        oid_ref=oid_ref,
                        geom_metric=Point(sx, sy),
                        ctx=ctx,
                        length_m=min_leg,
                        angle_deg=angle_deg,
                    )
                )

    logs.append(
        f"Sharp corner scan completed on {len(metric_geoms)} features "
        f"(min_angle={cfg.min_corner_angle_deg} deg): {len(records)} sharp corner(s) found."
    )
    return _line_scan_result(
        ERROR_LINE_SHARP_CORNER, loaded, records, logs, curved_count, "Point"
    )


def scan_line_overlaps(
    source: str | Path | Any,
    config: LineOverlapConfig | None = None,
) -> ScanResult:
    """Detect pairwise overlapping line segments with optional elevation protection."""
    cfg = config or LineOverlapConfig()
    loaded, ctx, metric_geoms, oid_refs, curved_count = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for line overlap scan ({loaded.layer_name})."
        )

    working = [extract_linear(g) for g in metric_geoms]
    tree = STRtree(working)
    records: list[TopologyErrorRecord] = []
    min_len = max(float(cfg.min_overlap_len_m), 1e-9) if cfg.min_overlap_len_m > 0.0 else 1e-9

    for i, gi in enumerate(working):
        if gi.is_empty:
            continue
        candidates = sorted(int(j) for j in tree.query(gi, predicate="intersects") if int(j) > i)
        for j in candidates:
            gj = working[j]
            if gj.is_empty:
                continue
            inter = extract_linear(safe_intersection(gi, gj))
            if inter.is_empty or float(inter.length) < min_len:
                continue
            sample_pts = [inter.representative_point()]
            if are_different_elevation(
                i,
                j,
                loaded,
                ctx,
                cfg.elevation_mode,
                cfg.elevation_field,
                cfg.z_tolerance_m,
                sample_pts,
            ):
                continue

            for piece in line_parts(inter):
                if float(piece.length) < min_len:
                    continue
                is_full_dup = gi.covers(gj) or gj.covers(gi)
                records.append(
                    make_line_record(
                        error_id=len(records) + 1,
                        error_type=ERROR_LINE_OVERLAP,
                        severity="HIGH" if is_full_dup else "MEDIUM",
                        fid_1=loaded.fids[i],
                        fid_2=str(loaded.fids[j]),
                        oid_ref=f"{oid_refs[i]},{oid_refs[j]}",
                        geom_metric=piece,
                        ctx=ctx,
                        length_m=float(piece.length),
                    )
                )

    logs.append(
        f"Line overlap scan completed on {len(working)} features: "
        f"{len(records)} overlap segment(s) found."
    )
    return _line_scan_result(
        ERROR_LINE_OVERLAP, loaded, records, logs, curved_count, "LineString"
    )


def find_pairwise_interior_intersections(
    working: list[BaseGeometry],
    snap_tolerance_m: float = 0.0,
    mode: str = "all",
    endpoint_tol_m: float = 1e-4,
) -> list[tuple[int, int, Point]]:
    """Find pairwise 0D interior crossing and/or T-junction touch points."""
    tree = STRtree(working)
    hits: list[tuple[int, int, Point]] = []
    pad = max(float(snap_tolerance_m), 0.0)
    ep_tol = max(float(endpoint_tol_m), 1e-7)

    for i, gi in enumerate(working):
        if gi.is_empty:
            continue
        query_geom = gi.buffer(pad) if pad > 0.0 and mode != "crossing_only" else gi
        candidates = sorted(
            int(j) for j in tree.query(query_geom, predicate="intersects") if int(j) > i
        )
        ends_i = line_endpoints(gi)
        for j in candidates:
            gj = working[j]
            if gj.is_empty:
                continue
            ends_j = line_endpoints(gj)
            pair_pts: list[Point] = []

            for pt in _extract_intersection_points(safe_intersection(gi, gj)):
                in_ei = any(float(pt.distance(ep)) <= ep_tol for ep in ends_i)
                in_ej = any(float(pt.distance(ep)) <= ep_tol for ep in ends_j)
                if in_ei and in_ej:
                    continue
                if mode == "crossing_only":
                    if not in_ei and not in_ej:
                        pair_pts.append(pt)
                elif mode == "touch_only":
                    if in_ei != in_ej:
                        pair_pts.append(pt)
                else:
                    pair_pts.append(pt)

            if pad > 0.0 and mode != "crossing_only":
                for ep in ends_i:
                    if ep_tol < float(ep.distance(gj)) <= pad and not any(
                        float(ep.distance(ej)) <= max(pad, ep_tol) for ej in ends_j
                    ):
                        pair_pts.append(ep)
                for ep in ends_j:
                    if ep_tol < float(ep.distance(gi)) <= pad and not any(
                        float(ep.distance(ei)) <= max(pad, ep_tol) for ei in ends_i
                    ):
                        pair_pts.append(ep)

            for pt in _dedup_points(pair_pts, tol=1e-6):
                hits.append((i, j, pt))
    return hits


def scan_line_intersections(
    source: str | Path | Any,
    config: LineIntersectConfig | None = None,
) -> ScanResult:
    """Detect pairwise interior line intersections excluding shared endpoints, T-touches, and overpasses."""
    cfg = config or LineIntersectConfig()
    loaded, ctx, metric_geoms, oid_refs, curved_count = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for line intersection scan ({loaded.layer_name})."
        )

    working = [extract_linear(g) for g in metric_geoms]
    records: list[TopologyErrorRecord] = []

    for i, j, pt in find_pairwise_interior_intersections(
        working, snap_tolerance_m=0.0, mode="crossing_only"
    ):
        if are_different_elevation(
            i,
            j,
            loaded,
            ctx,
            cfg.elevation_mode,
            cfg.elevation_field,
            cfg.z_tolerance_m,
            [pt],
        ):
            continue
        records.append(
            make_line_record(
                error_id=len(records) + 1,
                error_type=ERROR_LINE_INTERSECT,
                severity="HIGH",
                fid_1=loaded.fids[i],
                fid_2=str(loaded.fids[j]),
                oid_ref=f"{oid_refs[i]},{oid_refs[j]}",
                geom_metric=pt,
                ctx=ctx,
            )
        )

    logs.append(
        f"Line intersection scan completed on {len(working)} features: "
        f"{len(records)} unsplit intersection(s) found."
    )
    return _line_scan_result(
        ERROR_LINE_INTERSECT, loaded, records, logs, curved_count, "Point"
    )


def scan_line_touch_interior(
    source: str | Path | Any,
    config: LineTouchInteriorConfig | None = None,
) -> ScanResult:
    """Detect T-junction endpoint-to-interior touches and unsplit interior crossings."""
    cfg = config or LineTouchInteriorConfig()
    loaded, ctx, metric_geoms, oid_refs, curved_count = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for touch-interior scan ({loaded.layer_name})."
        )

    working = [extract_linear(g) for g in metric_geoms]
    records: list[TopologyErrorRecord] = []

    for i, j, pt in find_pairwise_interior_intersections(
        working, snap_tolerance_m=cfg.snap_tolerance_m, mode="touch_only"
    ):
        records.append(
            make_line_record(
                error_id=len(records) + 1,
                error_type=ERROR_LINE_TOUCH_INTERIOR,
                severity="HIGH",
                fid_1=loaded.fids[i],
                fid_2=str(loaded.fids[j]),
                oid_ref=f"{oid_refs[i]},{oid_refs[j]}",
                geom_metric=pt,
                ctx=ctx,
            )
        )

    logs.append(
        f"Line touch-interior scan completed on {len(working)} features: "
        f"{len(records)} touch/crossing node(s) found."
    )
    return _line_scan_result(
        ERROR_LINE_TOUCH_INTERIOR, loaded, records, logs, curved_count, "Point"
    )


@dataclass
class DangleIssue:
    """Internal descriptor for a single detected dangle endpoint."""

    feat_idx: int
    part_idx: int
    is_start: bool
    endpoint: Point
    kind: str  # "OVERSHOOT" | "UNDERSHOOT" | "FREE_ENDPOINT"
    dist_m: float
    target_idx: int | None = None
    target_point: Point | None = None


def _resolve_aoi_boundary_metric(
    cfg: LineDangleConfig,
    working: list[BaseGeometry],
    ctx: MetricCrsContext,
) -> BaseGeometry | None:
    if cfg.aoi_mode == "none":
        return None
    if cfg.aoi_mode == "dataset_bbox":
        non_empty = [g for g in working if g is not None and not g.is_empty]
        if not non_empty:
            return None
        bounds = safe_unary_union(non_empty).bounds
        return box(*bounds).boundary

    # aoi_mode == "layer"
    if not cfg.aoi_geometry_wkb:
        return None
    raw_wkb = bytes(cfg.aoi_geometry_wkb)
    if not raw_wkb:
        return None
    aoi_geom = shapely.from_wkb(raw_wkb)
    if aoi_geom is None or aoi_geom.is_empty:
        return None
    aoi_crs = (cfg.aoi_crs_wkt or "").strip()
    target_crs = (ctx.metric_crs_wkt or "").strip()
    if aoi_crs and target_crs and aoi_crs != target_crs:
        if HAS_PYPROJ and pyproj is not None:
            try:
                src = pyproj.CRS.from_user_input(aoi_crs)
                dst = pyproj.CRS.from_user_input(target_crs)
                if src != dst:
                    tx = pyproj.Transformer.from_crs(src, dst, always_xy=True)
                    aoi_geom = ops.transform(tx.transform, aoi_geom)
            except Exception:
                if aoi_crs == ctx.source_crs_wkt:
                    aoi_geom = ctx.to_metric(aoi_geom)
        elif aoi_crs == ctx.source_crs_wkt:
            aoi_geom = ctx.to_metric(aoi_geom)
        elif HAS_QGIS and QgsCoordinateReferenceSystem is not None:
            src_q = QgsCoordinateReferenceSystem()
            dst_q = QgsCoordinateReferenceSystem()
            if src_q.createFromWkt(aoi_crs) and dst_q.createFromWkt(target_crs):
                qtx = QgsCoordinateTransform(src_q, dst_q, QgsProject.instance().transformContext())
                aoi_geom = ops.transform(
                    lambda x, y: (
                        float(qtx.transform(QgsPointXY(float(x), float(y))).x()),
                        float(qtx.transform(QgsPointXY(float(x), float(y))).y()),
                    )
                    if isinstance(x, (int, float))
                    else (
                        [float(qtx.transform(QgsPointXY(float(xi), float(yi))).x()) for xi, yi in zip(x, y, strict=False)],
                        [float(qtx.transform(QgsPointXY(float(xi), float(yi))).y()) for xi, yi in zip(x, y, strict=False)],
                    ),
                    aoi_geom,
                )
    if aoi_geom.geom_type in ("Polygon", "MultiPolygon"):
        return aoi_geom.boundary
    return aoi_geom


def _is_endpoint_connected(
    feat_idx: int,
    part_idx: int,
    is_start: bool,
    ep: Point,
    working_parts: list[list[LineString]],
    tree: STRtree,
    working: list[BaseGeometry],
    snap_tol: float = 1e-4,
) -> bool:
    parts_self = working_parts[feat_idx]
    part = parts_self[part_idx]
    coords = list(part.coords)
    if is_closed_coords([(float(c[0]), float(c[1])) for c in coords]):
        return True

    for other_p_idx, other_part in enumerate(parts_self):
        if other_p_idx != part_idx and float(ep.distance(other_part)) <= snap_tol:
            return True

    for j_raw in tree.query(ep.buffer(snap_tol), predicate="intersects"):
        j = int(j_raw)
        if j == feat_idx:
            continue
        if float(ep.distance(working[j])) <= snap_tol:
            return True

    # Self-touch elsewhere along the same part (not near the endpoint itself)
    if len(coords) >= 4:
        sub_coords = coords[2:] if is_start else coords[:-2]
        if len(sub_coords) >= 2 and float(ep.distance(LineString(sub_coords))) <= snap_tol:
            return True
    return False


def _detect_overshoot_for_endpoint(
    feat_idx: int,
    part: LineString,
    is_start: bool,
    max_overshoot_len_m: float,
    tree: STRtree,
    working: list[BaseGeometry],
) -> tuple[float, int, Point] | None:
    if max_overshoot_len_m <= 0.0 or part.length <= 1e-6:
        return None
    total_len = float(part.length)
    best: tuple[float, int, Point] | None = None

    for j_raw in tree.query(part.buffer(1e-4), predicate="intersects"):
        j = int(j_raw)
        if j == feat_idx or working[j].is_empty:
            continue
        pts = _extract_intersection_points(safe_intersection(part, working[j]))
        for pt in pts:
            proj_d = float(part.project(pt))
            dist_from_ep = proj_d if is_start else (total_len - proj_d)
            if 1e-6 < dist_from_ep <= max_overshoot_len_m and (total_len - dist_from_ep) > 1e-4:
                if best is None or dist_from_ep < best[0]:
                    best = (dist_from_ep, j, pt)
    return best


def _ray_target_intersection(
    ep: Point,
    prev_pt: tuple[float, float],
    max_dist_m: float,
    cand_indices: list[int],
    working: list[BaseGeometry],
) -> tuple[float, int, Point] | None:
    dx = float(ep.x) - float(prev_pt[0])
    dy = float(ep.y) - float(prev_pt[1])
    norm = math.hypot(dx, dy)
    if norm <= 1e-12:
        return None
    ux, uy = dx / norm, dy / norm
    ray = LineString([ep, (float(ep.x) + ux * max_dist_m, float(ep.y) + uy * max_dist_m)])
    best: tuple[float, int, Point] | None = None
    for j in cand_indices:
        pts = _extract_intersection_points(safe_intersection(ray, working[j]))
        for pt in pts:
            d = float(ep.distance(pt))
            if 1e-7 < d <= max_dist_m and (best is None or d < best[0]):
                best = (d, j, pt)
    return best


def detect_dangle_issues(
    working: list[BaseGeometry],
    cfg: LineDangleConfig,
    ctx: MetricCrsContext,
) -> list[DangleIssue]:
    """Detect and classify degree-1 dangles with AOI boundary protection."""
    working_parts = [line_parts(g) for g in working]
    tree = STRtree(working)
    aoi_boundary = _resolve_aoi_boundary_metric(cfg, working, ctx)
    issues: list[DangleIssue] = []

    for i, parts in enumerate(working_parts):
        for p_idx, part in enumerate(parts):
            coords = [(float(c[0]), float(c[1])) for c in part.coords]
            if len(coords) < 2 or is_closed_coords(coords):
                continue

            endpoints_info = [
                (True, Point(coords[0]), coords[1]),
                (False, Point(coords[-1]), coords[-2]),
            ]
            for is_start, ep, neighbor_xy in endpoints_info:
                if _is_endpoint_connected(
                    i, p_idx, is_start, ep, working_parts, tree, working
                ):
                    continue

                if aoi_boundary is not None and float(ep.distance(aoi_boundary)) <= cfg.aoi_edge_tol_m:
                    continue

                overshoot = _detect_overshoot_for_endpoint(
                    i, part, is_start, cfg.max_overshoot_len_m, tree, working
                )
                if overshoot is not None:
                    d_over, target_j, cross_pt = overshoot
                    issues.append(
                        DangleIssue(
                            feat_idx=i,
                            part_idx=p_idx,
                            is_start=is_start,
                            endpoint=ep,
                            kind="OVERSHOOT",
                            dist_m=d_over,
                            target_idx=target_j,
                            target_point=cross_pt,
                        )
                    )
                    continue

                cand_indices = [
                    int(j)
                    for j in tree.query(ep.buffer(cfg.max_dangle_dist_m), predicate="intersects")
                    if int(j) != i and not working[int(j)].is_empty
                ]

                best_under: tuple[float, int, Point] | None = None
                if cfg.undershoot_fix_rule == "ray_extend" and cand_indices:
                    best_under = _ray_target_intersection(
                        ep, neighbor_xy, cfg.max_dangle_dist_m, cand_indices, working
                    )
                if best_under is None:
                    for j in cand_indices:
                        d = float(ep.distance(working[j]))
                        if 1e-4 < d <= cfg.max_dangle_dist_m:
                            _, snap_pt = ops.nearest_points(ep, working[j])
                            if best_under is None or d < best_under[0]:
                                best_under = (d, j, snap_pt)

                if best_under is not None:
                    d_under, target_j, snap_pt = best_under
                    issues.append(
                        DangleIssue(
                            feat_idx=i,
                            part_idx=p_idx,
                            is_start=is_start,
                            endpoint=ep,
                            kind="UNDERSHOOT",
                            dist_m=d_under,
                            target_idx=target_j,
                            target_point=snap_pt,
                        )
                    )
                elif cfg.dangle_mode == "all_free_endpoints":
                    issues.append(
                        DangleIssue(
                            feat_idx=i,
                            part_idx=p_idx,
                            is_start=is_start,
                            endpoint=ep,
                            kind="FREE_ENDPOINT",
                            dist_m=0.0,
                        )
                    )
    return issues


def scan_line_dangles(
    source: str | Path | Any,
    config: LineDangleConfig | None = None,
) -> ScanResult:
    """Detect line dangles (undershoots, overshoots, and optional free endpoints)."""
    cfg = config or LineDangleConfig()
    loaded, ctx, metric_geoms, oid_refs, curved_count = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for dangle scan ({loaded.layer_name})."
        )

    working = [extract_linear(g) for g in metric_geoms]
    issues = detect_dangle_issues(working, cfg, ctx)
    records: list[TopologyErrorRecord] = []

    for issue in issues:
        fid_2_val = str(loaded.fids[issue.target_idx]) if issue.target_idx is not None else ""
        sev = "LOW" if issue.kind == "FREE_ENDPOINT" else "HIGH"
        records.append(
            make_line_record(
                error_id=len(records) + 1,
                error_type=ERROR_LINE_DANGLE,
                severity=sev,
                fid_1=loaded.fids[issue.feat_idx],
                fid_2=fid_2_val,
                oid_ref=oid_refs[issue.feat_idx],
                geom_metric=issue.endpoint,
                ctx=ctx,
                dist_m=issue.dist_m,
            )
        )

    logs.append(
        f"Line dangle scan completed on {len(working)} features "
        f"(mode={cfg.dangle_mode}, aoi={cfg.aoi_mode}): {len(records)} dangle(s) found."
    )
    return _line_scan_result(
        ERROR_LINE_DANGLE, loaded, records, logs, curved_count, "Point"
    )


@dataclass
class PseudoNodeMatch:
    """Internal descriptor for a mergeable degree-2 pseudo-node."""

    idx_a: int
    idx_b: int
    node_point: Point


def detect_pseudo_nodes(
    loaded: LoadedLayerData,
    working: list[BaseGeometry],
    cfg: LinePseudoNodeConfig,
) -> list[PseudoNodeMatch]:
    """Find degree-2 shared endpoints matching attributes without touching a third line."""
    if cfg.match_mode == "field" and not resolve_match_fields(
        cfg.match_field, cfg.match_fields
    ):
        raise ValueError(
            "At least one attribute field must be provided when match_mode is 'field'."
        )

    signatures = [
        attribute_signature(
            attrs,
            loaded.field_names,
            cfg.match_mode,
            cfg.match_field,
            match_fields=cfg.match_fields,
        )
        for attrs in loaded.attributes
    ]

    endpoint_entries: list[tuple[int, int, bool, Point]] = []
    for idx, geom in enumerate(working):
        parts = line_parts(geom)
        if len(parts) != 1:
            continue
        part = parts[0]
        coords = [(float(c[0]), float(c[1])) for c in part.coords]
        if len(coords) < 2 or is_closed_coords(coords):
            continue
        endpoint_entries.append((idx, 0, True, Point(coords[0])))
        endpoint_entries.append((idx, 0, False, Point(coords[-1])))

    if len(endpoint_entries) < 2:
        return []

    ep_points = [item[3] for item in endpoint_entries]
    ep_tree = STRtree(ep_points)
    parent = list(range(len(endpoint_entries)))

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(a: int, b: int) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    tol = max(float(cfg.snap_tolerance_m), 1e-7)
    for a, (_fa, _pa, _sa, pt_a) in enumerate(endpoint_entries):
        for b_raw in ep_tree.query(pt_a.buffer(tol), predicate="intersects"):
            b = int(b_raw)
            if b <= a:
                continue
            if float(pt_a.distance(ep_points[b])) <= tol:
                _union(a, b)

    clusters: dict[int, list[int]] = {}
    for pos in range(len(endpoint_entries)):
        clusters.setdefault(_find(pos), []).append(pos)

    geom_tree = STRtree(working)
    matches: list[PseudoNodeMatch] = []

    for member_positions in clusters.values():
        if len(member_positions) != 2:
            continue
        entry_a = endpoint_entries[member_positions[0]]
        entry_b = endpoint_entries[member_positions[1]]
        idx_a, idx_b = entry_a[0], entry_b[0]
        if idx_a == idx_b:
            continue
        if signatures[idx_a] != signatures[idx_b]:
            continue

        node_pt = Point(
            0.5 * (float(entry_a[3].x) + float(entry_b[3].x)),
            0.5 * (float(entry_a[3].y) + float(entry_b[3].y)),
        )
        touches_other = False
        for k_raw in geom_tree.query(node_pt.buffer(tol), predicate="intersects"):
            k = int(k_raw)
            if k in (idx_a, idx_b):
                continue
            if float(node_pt.distance(working[k])) <= tol:
                touches_other = True
                break
        if touches_other:
            continue

        if loaded.fids[idx_a] > loaded.fids[idx_b]:
            idx_a, idx_b = idx_b, idx_a
        matches.append(PseudoNodeMatch(idx_a=idx_a, idx_b=idx_b, node_point=node_pt))

    matches.sort(key=lambda m: (loaded.fids[m.idx_a], loaded.fids[m.idx_b]))
    return matches


def scan_line_pseudo_nodes(
    source: str | Path | Any,
    config: LinePseudoNodeConfig | None = None,
) -> ScanResult:
    """Detect degree-2 pseudo-nodes connecting features with matching attributes."""
    cfg = config or LinePseudoNodeConfig()
    if cfg.match_mode == "field" and not resolve_match_fields(
        cfg.match_field, cfg.match_fields
    ):
        raise ValueError(
            "At least one attribute field must be provided when match_mode is 'field'."
        )
    loaded, ctx, metric_geoms, oid_refs, curved_count = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for pseudo-node scan ({loaded.layer_name})."
        )

    working = [extract_linear(g) for g in metric_geoms]
    matches = detect_pseudo_nodes(loaded, working, cfg)
    records: list[TopologyErrorRecord] = []

    for match in matches:
        records.append(
            make_line_record(
                error_id=len(records) + 1,
                error_type=ERROR_LINE_PSEUDO_NODE,
                severity="MEDIUM",
                fid_1=loaded.fids[match.idx_a],
                fid_2=str(loaded.fids[match.idx_b]),
                oid_ref=f"{oid_refs[match.idx_a]},{oid_refs[match.idx_b]}",
                geom_metric=match.node_point,
                ctx=ctx,
            )
        )

    logs.append(
        f"Line pseudo-node scan completed on {len(working)} features "
        f"(mode={cfg.match_mode}): {len(records)} pseudo-node(s) found."
    )
    return _line_scan_result(
        ERROR_LINE_PSEUDO_NODE, loaded, records, logs, curved_count, "Point"
    )
