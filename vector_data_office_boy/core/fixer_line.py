"""Automated repair for all 9 line topology error categories."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import shapely
from shapely import STRtree, ops
from shapely.geometry import LineString, MultiLineString, Point
from shapely.geometry.base import BaseGeometry

from vector_data_office_boy.core.detector_line import (
    are_different_elevation,
    build_vertex_degree_context,
    detect_dangle_issues,
    detect_pseudo_nodes,
    detect_self_intersection_points,
    detect_self_overlap_segments,
    find_pairwise_interior_intersections,
    find_sharp_corners_in_part,
    is_closed_coords,
    is_near_endpoint,
    line_parts,
    safe_linemerge,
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
    attribute_completeness,
    prepare_metric_features,
)
from vector_data_office_boy.core.geom_backend import (
    extract_linear,
    safe_difference,
    safe_intersection,
    safe_unary_union,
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
    FixResult,
    LineDangleConfig,
    LineIntersectConfig,
    LineMultipartConfig,
    LineOverlapConfig,
    LinePseudoNodeConfig,
    LineSelfIntersectConfig,
    LineSelfOverlapConfig,
    LineSharpCornerConfig,
    LineTouchInteriorConfig,
)
from vector_data_office_boy.core.overwrite_writer import (
    LoadedLayerData,
    commit_metric_geometries,
)


def _fallback_info(loaded: LoadedLayerData) -> tuple[bool, str]:
    wrote_mem = bool(loaded.wrote_to_memory_layer)
    layer_name = (
        str(loaded.last_fallback_layer.name())
        if wrote_mem and loaded.last_fallback_layer is not None
        else ""
    )
    return wrote_mem, layer_name


def _rescan_target_and_cfg(
    loaded: LoadedLayerData,
    source: str | Path | Any,
    cfg: Any,
) -> tuple[Any, Any]:
    if loaded.wrote_to_memory_layer and loaded.last_fallback_layer is not None:
        return loaded.last_fallback_layer, replace(cfg, selected_only=False)
    return source, cfg


def _explode_parts_into_working(
    idx: int,
    parts: list[LineString],
    working: list[BaseGeometry],
    modified_flags: list[bool],
    loaded: LoadedLayerData,
    new_features_metric: list[tuple[BaseGeometry, dict[str, Any]]],
) -> None:
    if not parts:
        working[idx] = LineString()
        modified_flags[idx] = True
        return
    working[idx] = parts[0]
    modified_flags[idx] = True
    base_attrs = dict(loaded.attributes[idx])
    for extra in parts[1:]:
        new_features_metric.append((extra, dict(base_attrs)))


def _split_part_at_points(
    part: LineString,
    split_points: list[Point],
    snap_tol: float,
    merge_closed_seam: bool = True,
) -> list[LineString]:
    if not split_points:
        return [part]
    coords = [(float(c[0]), float(c[1])) for c in part.coords]
    if len(coords) < 2:
        return [part]
    closed = is_closed_coords(coords)
    tol = max(float(snap_tol), 1e-6)

    seg_insertions: dict[int, list[tuple[float, tuple[float, float]]]] = {}
    split_vertices: set[int] = set()
    vertex_snaps: dict[int, tuple[float, float]] = {}

    for pt in split_points:
        px, py = float(pt.x), float(pt.y)
        best_seg = -1
        best_dist = float("inf")
        best_t = 0.0
        best_seg_len = 0.0
        for seg_idx in range(len(coords) - 1):
            x0, y0 = coords[seg_idx]
            x1, y1 = coords[seg_idx + 1]
            dx = x1 - x0
            dy = y1 - y0
            seg_len2 = dx * dx + dy * dy
            if seg_len2 <= 0.0:
                continue
            seg_len = math.sqrt(seg_len2)
            t = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / seg_len2))
            d = math.hypot(px - (x0 + t * dx), py - (y0 + t * dy))
            if d < best_dist:
                best_dist = d
                best_seg = seg_idx
                best_t = t
                best_seg_len = seg_len

        if best_seg < 0 or best_dist > tol:
            continue

        if best_t * best_seg_len <= 1e-7:
            v_idx = best_seg
            if 0 < v_idx < len(coords) - 1:
                split_vertices.add(v_idx)
                vertex_snaps[v_idx] = (px, py)
            elif closed:
                split_vertices.add(0)
                split_vertices.add(len(coords) - 1)
                vertex_snaps[0] = (px, py)
                vertex_snaps[len(coords) - 1] = (px, py)
            else:
                vertex_snaps[v_idx] = (px, py)
        elif (1.0 - best_t) * best_seg_len <= 1e-7:
            v_idx = best_seg + 1
            if 0 < v_idx < len(coords) - 1:
                split_vertices.add(v_idx)
                vertex_snaps[v_idx] = (px, py)
            elif closed:
                split_vertices.add(0)
                split_vertices.add(len(coords) - 1)
                vertex_snaps[0] = (px, py)
                vertex_snaps[len(coords) - 1] = (px, py)
            else:
                vertex_snaps[v_idx] = (px, py)
        else:
            seg_insertions.setdefault(best_seg, []).append((best_t, (px, py)))

    if not seg_insertions and not split_vertices and not vertex_snaps:
        return [part]

    verts: list[tuple[float, float]] = []
    vert_is_split: list[bool] = []
    for seg_idx in range(len(coords) - 1):
        v_coord = vertex_snaps.get(seg_idx, coords[seg_idx])
        verts.append(v_coord)
        vert_is_split.append(seg_idx in split_vertices)
        ins = sorted(seg_insertions.get(seg_idx, []), key=lambda item: item[0])
        for _t, pt_xy in ins:
            if math.hypot(pt_xy[0] - verts[-1][0], pt_xy[1] - verts[-1][1]) > 1e-9:
                verts.append(pt_xy)
                vert_is_split.append(True)

    last_idx = len(coords) - 1
    verts.append(vertex_snaps.get(last_idx, coords[last_idx]))
    vert_is_split.append(last_idx in split_vertices)

    pieces: list[LineString] = []
    current: list[tuple[float, float]] = [verts[0]]
    for k in range(1, len(verts)):
        if math.hypot(verts[k][0] - current[-1][0], verts[k][1] - current[-1][1]) > 1e-9:
            current.append(verts[k])
        if vert_is_split[k] and len(current) >= 2:
            seg_line = LineString(current)
            if seg_line.length > 1e-7:
                pieces.append(seg_line)
            current = [verts[k]]

    if len(current) >= 2:
        seg_line = LineString(current)
        if seg_line.length > 1e-7:
            pieces.append(seg_line)

    if closed and merge_closed_seam and len(pieces) >= 2 and (0 not in split_vertices):
        merged_seam = LineString([*list(pieces[-1].coords)[:-1], *list(pieces[0].coords)])
        pieces = [merged_seam, *pieces[1:-1]]

    return pieces if pieces else [part]


def _has_connected_closed_seam(
    idx: int,
    geom: BaseGeometry,
    tree: STRtree,
    working: list[BaseGeometry],
    tol: float,
) -> bool:
    for part in line_parts(geom):
        coords = [(float(c[0]), float(c[1])) for c in part.coords]
        if not is_closed_coords(coords):
            continue
        seam_pt = Point(coords[0][0], coords[0][1])
        for cand_raw in tree.query(seam_pt.buffer(tol), predicate="intersects"):
            cand = int(cand_raw)
            if cand != idx and not working[cand].is_empty and float(seam_pt.distance(working[cand])) <= tol:
                return True
    return False


def _split_geom_at_points(
    geom: BaseGeometry,
    split_points: list[Point],
    snap_tol: float = 1e-4,
    merge_closed_seam: bool = True,
) -> list[LineString]:
    out: list[LineString] = []
    for part in line_parts(geom):
        out.extend(_split_part_at_points(part, split_points, snap_tol, merge_closed_seam))
    return out


def fix_line_multiparts(
    source: str | Path | Any,
    config: LineMultipartConfig | None = None,
) -> FixResult:
    """Explode MultiLineString features into single-part LineString features."""
    cfg = config or LineMultipartConfig()
    loaded, ctx, orig_metric, _oid_refs, _curved = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    features_before = len(orig_metric)
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for multipart line repair ({loaded.layer_name})."
        )

    working: list[BaseGeometry] = list(orig_metric)
    modified_flags = [False] * len(working)
    new_features_metric: list[tuple[BaseGeometry, dict[str, Any]]] = []
    fixed_count = 0

    for idx, geom_m in enumerate(orig_metric):
        parts = line_parts(geom_m)
        if geom_m is None or geom_m.is_empty or len(parts) <= 1:
            continue
        if cfg.merge_connected_first:
            merged = safe_linemerge(MultiLineString(parts))
            parts = line_parts(merged)
        _explode_parts_into_working(
            idx, parts, working, modified_flags, loaded, new_features_metric
        )
        fixed_count += 1

    out_path, features_after, area_changed_m2 = commit_metric_geometries(
        loaded=loaded,
        ctx=ctx,
        orig_metric_geoms=orig_metric,
        fixed_metric_geoms=working,
        recalc_attributes=cfg.recalc_attributes,
        modified_flags=modified_flags,
        new_features_metric=new_features_metric or None,
    )
    wrote_mem, fb_name = _fallback_info(loaded)
    rescan_target, rescan_cfg = _rescan_target_and_cfg(loaded, source, cfg)
    rescan = scan_line_multiparts(rescan_target, rescan_cfg)
    logs.append(
        f"Line multipart repair: {fixed_count} feature(s) resolved, "
        f"{len(new_features_metric)} extra part(s) emitted, {rescan.error_count} remaining."
    )
    return FixResult(
        error_type=ERROR_LINE_MULTIPART,
        fixed_count=fixed_count,
        features_before=features_before,
        features_after=features_after,
        remaining_errors=rescan.error_count,
        area_changed_m2=area_changed_m2,
        output_path=out_path,
        logs=logs,
        wrote_to_memory_layer=wrote_mem,
        fallback_layer_name=fb_name,
    )


def _orient_like_original(part: LineString, orig_geom: BaseGeometry) -> LineString:
    orig_parts = line_parts(orig_geom)
    if not orig_parts or len(part.coords) < 2:
        return part
    orig_start = Point(orig_parts[0].coords[0][:2])
    p_start = Point(part.coords[0][:2])
    p_end = Point(part.coords[-1][:2])
    if float(p_end.distance(orig_start)) < float(p_start.distance(orig_start)):
        return LineString(list(reversed(part.coords)))
    return part


def fix_line_self_overlaps(
    source: str | Path | Any,
    config: LineSelfOverlapConfig | None = None,
) -> FixResult:
    """Repair self-overlapping line segments via segment union and linemerge."""
    cfg = config or LineSelfOverlapConfig()
    loaded, ctx, orig_metric, _oid_refs, _curved = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    features_before = len(orig_metric)
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for line self-overlap repair ({loaded.layer_name})."
        )

    working: list[BaseGeometry] = list(orig_metric)
    modified_flags = [False] * len(working)
    new_features_metric: list[tuple[BaseGeometry, dict[str, Any]]] = []
    fixed_count = 0

    for idx, geom_m in enumerate(orig_metric):
        overlaps = detect_self_overlap_segments(geom_m, cfg.min_overlap_len_m)
        if not overlaps:
            continue
        segs: list[LineString] = []
        for part in line_parts(geom_m):
            coords = [(float(c[0]), float(c[1])) for c in part.coords]
            for k in range(len(coords) - 1):
                seg = LineString([coords[k], coords[k + 1]])
                if seg.length > 1e-9:
                    segs.append(seg)
        rebuilt = safe_linemerge(safe_unary_union(segs))
        if detect_self_overlap_segments(rebuilt, cfg.min_overlap_len_m):
            snapped = shapely.set_precision(rebuilt, 1e-5)
            rebuilt = safe_linemerge(safe_unary_union(line_parts(snapped)))
        parts = line_parts(rebuilt)
        if len(parts) == 1:
            parts = [_orient_like_original(parts[0], geom_m)]
        _explode_parts_into_working(
            idx, parts, working, modified_flags, loaded, new_features_metric
        )
        fixed_count += len(overlaps)

    out_path, features_after, area_changed_m2 = commit_metric_geometries(
        loaded=loaded,
        ctx=ctx,
        orig_metric_geoms=orig_metric,
        fixed_metric_geoms=working,
        recalc_attributes=cfg.recalc_attributes,
        modified_flags=modified_flags,
        new_features_metric=new_features_metric or None,
    )
    wrote_mem, fb_name = _fallback_info(loaded)
    rescan_target, rescan_cfg = _rescan_target_and_cfg(loaded, source, cfg)
    rescan = scan_line_self_overlaps(rescan_target, rescan_cfg)
    logs.append(
        f"Line self-overlap repair: {fixed_count} overlap(s) resolved, "
        f"{rescan.error_count} remaining."
    )
    return FixResult(
        error_type=ERROR_LINE_SELF_OVERLAP,
        fixed_count=fixed_count,
        features_before=features_before,
        features_after=features_after,
        remaining_errors=rescan.error_count,
        area_changed_m2=area_changed_m2,
        output_path=out_path,
        logs=logs,
        wrote_to_memory_layer=wrote_mem,
        fallback_layer_name=fb_name,
    )


def fix_line_self_intersections(
    source: str | Path | Any,
    config: LineSelfIntersectConfig | None = None,
) -> FixResult:
    """Repair line interior self-intersections by splitting or pruning small loops."""
    cfg = config or LineSelfIntersectConfig()
    loaded, ctx, orig_metric, _oid_refs, _curved = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    features_before = len(orig_metric)
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for line self-intersection repair ({loaded.layer_name})."
        )

    working: list[BaseGeometry] = list(orig_metric)
    modified_flags = [False] * len(working)
    new_features_metric: list[tuple[BaseGeometry, dict[str, Any]]] = []
    fixed_count = 0

    for idx, geom_m in enumerate(orig_metric):
        crossings = detect_self_intersection_points(geom_m)
        if not crossings:
            continue
        noded = safe_unary_union(line_parts(geom_m))
        merged = safe_linemerge(noded)
        parts = line_parts(merged)

        if cfg.fix_rule == "remove_small_loop":
            kept = [
                p
                for p in parts
                if not (
                    is_closed_coords([(float(c[0]), float(c[1])) for c in p.coords])
                    and float(p.length) <= cfg.max_loop_length_m
                )
            ]
            if len(kept) < len(parts) and kept:
                healed = line_parts(safe_linemerge(kept))
                if len(healed) == 1:
                    healed = [_orient_like_original(healed[0], geom_m)]
                _explode_parts_into_working(
                    idx, healed, working, modified_flags, loaded, new_features_metric
                )
                fixed_count += len(crossings)
            continue

        _explode_parts_into_working(
            idx, parts, working, modified_flags, loaded, new_features_metric
        )
        fixed_count += len(crossings)

    out_path, features_after, area_changed_m2 = commit_metric_geometries(
        loaded=loaded,
        ctx=ctx,
        orig_metric_geoms=orig_metric,
        fixed_metric_geoms=working,
        recalc_attributes=cfg.recalc_attributes,
        modified_flags=modified_flags,
        new_features_metric=new_features_metric or None,
    )
    wrote_mem, fb_name = _fallback_info(loaded)
    rescan_target, rescan_cfg = _rescan_target_and_cfg(loaded, source, cfg)
    rescan = scan_line_self_intersections(rescan_target, rescan_cfg)
    logs.append(
        f"Line self-intersection repair ({cfg.fix_rule}): {fixed_count} crossing(s) resolved, "
        f"{rescan.error_count} remaining."
    )
    return FixResult(
        error_type=ERROR_LINE_SELF_INTERSECT,
        fixed_count=fixed_count,
        features_before=features_before,
        features_after=features_after,
        remaining_errors=rescan.error_count,
        area_changed_m2=area_changed_m2,
        output_path=out_path,
        logs=logs,
        wrote_to_memory_layer=wrote_mem,
        fallback_layer_name=fb_name,
    )


def _apply_fillet_to_part(
    part: LineString,
    sharp_indices: set[int],
    fillet_distance_m: float,
    smooth_segments: int,
    alpha: float,
) -> LineString:
    coords = [(float(c[0]), float(c[1])) for c in part.coords]
    closed = is_closed_coords(coords)
    pts = coords[:-1] if closed else coords
    n = len(pts)

    new_pts: list[tuple[float, float]] = []
    start_i = 0 if closed else 1
    end_i = n if closed else n - 1
    if not closed:
        new_pts.append(pts[0])

    for i in range(start_i, end_i):
        if i not in sharp_indices:
            new_pts.append(pts[i])
            continue
        p_prev = pts[(i - 1) % n]
        p_curr = pts[i]
        p_next = pts[(i + 1) % n]
        leg1 = math.hypot(p_prev[0] - p_curr[0], p_prev[1] - p_curr[1])
        leg2 = math.hypot(p_next[0] - p_curr[0], p_next[1] - p_curr[1])
        d = min(fillet_distance_m * alpha, 0.4 * leg1, 0.4 * leg2)
        if d <= 1e-9:
            new_pts.append(p_curr)
            continue
        ax = p_curr[0] + (d / leg1) * (p_prev[0] - p_curr[0])
        ay = p_curr[1] + (d / leg1) * (p_prev[1] - p_curr[1])
        bx = p_curr[0] + (d / leg2) * (p_next[0] - p_curr[0])
        by = p_curr[1] + (d / leg2) * (p_next[1] - p_curr[1])

        new_pts.append((ax, ay))
        for step in range(1, smooth_segments + 1):
            t = float(step) / float(smooth_segments + 1)
            omt = 1.0 - t
            qx = omt * omt * ax + 2.0 * omt * t * p_curr[0] + t * t * bx
            qy = omt * omt * ay + 2.0 * omt * t * p_curr[1] + t * t * by
            new_pts.append((qx, qy))
        new_pts.append((bx, by))

    if not closed:
        new_pts.append(pts[-1])
    else:
        new_pts.append(new_pts[0])

    dedup: list[tuple[float, float]] = [new_pts[0]]
    for pt in new_pts[1:]:
        if math.hypot(pt[0] - dedup[-1][0], pt[1] - dedup[-1][1]) > 1e-9:
            dedup.append(pt)
    if closed and len(dedup) >= 3 and math.hypot(dedup[0][0] - dedup[-1][0], dedup[0][1] - dedup[-1][1]) > 1e-9:
        dedup.append(dedup[0])
    if len(dedup) < 2:
        return part
    return LineString(dedup)


def _prune_sharp_vertices_part(part: LineString, sharp_indices: set[int]) -> LineString:
    coords = [(float(c[0]), float(c[1])) for c in part.coords]
    closed = is_closed_coords(coords)
    pts = coords[:-1] if closed else coords
    kept = [pt for idx, pt in enumerate(pts) if idx not in sharp_indices]
    if closed:
        if len(kept) < 3:
            return part
        return LineString([*kept, kept[0]])
    if len(kept) < 2:
        return part
    return LineString(kept)


def fix_line_sharp_corners(
    source: str | Path | Any,
    config: LineSharpCornerConfig | None = None,
) -> FixResult:
    """Smooth acute sharp corners via quadratic Bezier fillets or vertex pruning."""
    cfg = config or LineSharpCornerConfig()
    loaded, ctx, orig_metric, _oid_refs, _curved = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    features_before = len(orig_metric)
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for sharp corner repair ({loaded.layer_name})."
        )

    degree_map, ep_tree, all_endpoints = build_vertex_degree_context(orig_metric)
    working: list[BaseGeometry] = list(orig_metric)
    modified_flags = [False] * len(working)
    fixed_count = 0

    for idx, geom_m in enumerate(orig_metric):
        parts = line_parts(geom_m)
        if not parts:
            continue
        updated_parts: list[LineString] = []
        feat_changed = False

        for part in parts:
            hits = find_sharp_corners_in_part(
                part, cfg, degree_map, ep_tree, all_endpoints
            )
            if not hits:
                updated_parts.append(part)
                continue

            sharp_indices = {h[0] for h in hits}
            if cfg.fix_rule == "prune_vertex":
                repaired = _prune_sharp_vertices_part(part, sharp_indices)
            else:
                repaired = part
                accepted = False
                candidates = (
                    (1.0, cfg.smooth_segments),
                    (1.0, max(cfg.smooth_segments, 12)),
                    (1.5, max(cfg.smooth_segments, 16)),
                    (2.0, max(cfg.smooth_segments, 24)),
                    (0.5, max(cfg.smooth_segments, 12)),
                    (0.25, max(cfg.smooth_segments, 12)),
                )
                for alpha, segs in candidates:
                    cand = _apply_fillet_to_part(
                        part,
                        sharp_indices,
                        cfg.fillet_distance_m,
                        segs,
                        alpha,
                    )
                    if (
                        cand.is_simple
                        and cand.length > 0.0
                        and not find_sharp_corners_in_part(
                            cand, cfg, degree_map, ep_tree, all_endpoints
                        )
                    ):
                        repaired = cand
                        accepted = True
                        break
                if not accepted:
                    repaired = _prune_sharp_vertices_part(part, sharp_indices)

            updated_parts.append(repaired)
            if not repaired.equals_exact(part, 1e-12):
                feat_changed = True
                fixed_count += len(hits)

        if feat_changed:
            working[idx] = (
                updated_parts[0]
                if len(updated_parts) == 1
                else MultiLineString(updated_parts)
            )
            modified_flags[idx] = True

    out_path, features_after, area_changed_m2 = commit_metric_geometries(
        loaded=loaded,
        ctx=ctx,
        orig_metric_geoms=orig_metric,
        fixed_metric_geoms=working,
        recalc_attributes=cfg.recalc_attributes,
        modified_flags=modified_flags,
    )
    wrote_mem, fb_name = _fallback_info(loaded)
    rescan_target, rescan_cfg = _rescan_target_and_cfg(loaded, source, cfg)
    rescan = scan_line_sharp_corners(rescan_target, rescan_cfg)
    logs.append(
        f"Sharp corner repair ({cfg.fix_rule}): {fixed_count} corner(s) repaired, "
        f"{rescan.error_count} remaining."
    )
    return FixResult(
        error_type=ERROR_LINE_SHARP_CORNER,
        fixed_count=fixed_count,
        features_before=features_before,
        features_after=features_after,
        remaining_errors=rescan.error_count,
        area_changed_m2=area_changed_m2,
        output_path=out_path,
        logs=logs,
        wrote_to_memory_layer=wrote_mem,
        fallback_layer_name=fb_name,
    )


def _choose_line_overlap_loser(
    idx_a: int,
    idx_b: int,
    working: list[BaseGeometry],
    loaded: LoadedLayerData,
    fix_rule: str,
) -> tuple[int, int]:
    if fix_rule == "keep_longer":
        la = float(working[idx_a].length)
        lb = float(working[idx_b].length)
        if abs(la - lb) > 1e-9:
            return (idx_a, idx_b) if la > lb else (idx_b, idx_a)
    elif fix_rule == "keep_most_complete":
        ca = attribute_completeness(loaded.attributes[idx_a], loaded.field_names)
        cb = attribute_completeness(loaded.attributes[idx_b], loaded.field_names)
        if ca != cb:
            return (idx_a, idx_b) if ca > cb else (idx_b, idx_a)
        la = float(working[idx_a].length)
        lb = float(working[idx_b].length)
        if abs(la - lb) > 1e-9:
            return (idx_a, idx_b) if la > lb else (idx_b, idx_a)
    return (idx_a, idx_b) if loaded.fids[idx_a] <= loaded.fids[idx_b] else (idx_b, idx_a)


def fix_line_overlaps(
    source: str | Path | Any,
    config: LineOverlapConfig | None = None,
) -> FixResult:
    """Trim or remove pairwise overlapping line segments respecting elevation exceptions."""
    cfg = config or LineOverlapConfig()
    loaded, ctx, orig_metric, _oid_refs, _curved = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    features_before = len(orig_metric)
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for line overlap repair ({loaded.layer_name})."
        )

    working: list[BaseGeometry] = [extract_linear(g) for g in orig_metric]
    modified_flags = [False] * len(working)
    min_len = max(float(cfg.min_overlap_len_m), 1e-9) if cfg.min_overlap_len_m > 0.0 else 1e-9

    tree = STRtree(working)
    pairs = [
        (i, int(j))
        for i, gi in enumerate(working)
        if not gi.is_empty
        for j in tree.query(gi, predicate="intersects")
        if int(j) > i and not working[int(j)].is_empty
    ]
    fixed_count = 0

    for i, j in pairs:
        gi, gj = working[i], working[j]
        if gi.is_empty or gj.is_empty:
            continue
        inter = extract_linear(safe_intersection(gi, gj))
        if inter.is_empty or float(inter.length) < min_len:
            continue
        if are_different_elevation(
            i,
            j,
            loaded,
            ctx,
            cfg.elevation_mode,
            cfg.elevation_field,
            cfg.z_tolerance_m,
            [inter.representative_point()],
        ):
            continue
        winner_idx, loser_idx = _choose_line_overlap_loser(
            i, j, working, loaded, cfg.fix_rule
        )
        updated = extract_linear(safe_difference(working[loser_idx], working[winner_idx]))
        if not updated.equals_exact(working[loser_idx], 1e-12):
            working[loser_idx] = updated
            modified_flags[loser_idx] = True
            fixed_count += 1

    new_features_metric: list[tuple[BaseGeometry, dict[str, Any]]] = []
    for idx, geom_m in enumerate(working):
        if modified_flags[idx] and not geom_m.is_empty and geom_m.geom_type == "MultiLineString":
            parts = line_parts(geom_m)
            _explode_parts_into_working(
                idx, parts, working, modified_flags, loaded, new_features_metric
            )

    out_path, features_after, area_changed_m2 = commit_metric_geometries(
        loaded=loaded,
        ctx=ctx,
        orig_metric_geoms=orig_metric,
        fixed_metric_geoms=working,
        recalc_attributes=cfg.recalc_attributes,
        modified_flags=modified_flags,
        new_features_metric=new_features_metric or None,
    )
    wrote_mem, fb_name = _fallback_info(loaded)
    rescan_target, rescan_cfg = _rescan_target_and_cfg(loaded, source, cfg)
    rescan = scan_line_overlaps(rescan_target, rescan_cfg)
    logs.append(
        f"Line overlap repair ({cfg.fix_rule}): {fixed_count} overlap pair(s) resolved, "
        f"{rescan.error_count} remaining."
    )
    return FixResult(
        error_type=ERROR_LINE_OVERLAP,
        fixed_count=fixed_count,
        features_before=features_before,
        features_after=features_after,
        remaining_errors=rescan.error_count,
        area_changed_m2=area_changed_m2,
        output_path=out_path,
        logs=logs,
        wrote_to_memory_layer=wrote_mem,
        fallback_layer_name=fb_name,
    )


def _trim_tail_at_point(
    geom: BaseGeometry,
    pt: Point,
    max_trim_len_m: float,
) -> tuple[BaseGeometry, bool]:
    parts = line_parts(geom)
    if len(parts) != 1:
        return geom, False
    split_parts = _split_part_at_points(parts[0], [pt], snap_tol=1e-4)
    if len(split_parts) != 2:
        return geom, False
    l0, l1 = float(split_parts[0].length), float(split_parts[1].length)
    short_len = min(l0, l1)
    if short_len <= max_trim_len_m and max(l0, l1) > short_len + 1e-6:
        kept = split_parts[1] if l0 < l1 else split_parts[0]
        return kept, True
    return geom, False


def fix_line_intersections(
    source: str | Path | Any,
    config: LineIntersectConfig | None = None,
) -> FixResult:
    """Resolve interior line intersections by splitting both or trimming short tails."""
    cfg = config or LineIntersectConfig()
    loaded, ctx, orig_metric, _oid_refs, _curved = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    features_before = len(orig_metric)
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for line intersection repair ({loaded.layer_name})."
        )

    working: list[BaseGeometry] = [extract_linear(g) for g in orig_metric]
    modified_flags = [False] * len(working)
    hits = [
        (i, j, pt)
        for i, j, pt in find_pairwise_interior_intersections(
            working, snap_tolerance_m=0.0, mode="crossing_only"
        )
        if not are_different_elevation(
            i,
            j,
            loaded,
            ctx,
            cfg.elevation_mode,
            cfg.elevation_field,
            cfg.z_tolerance_m,
            [pt],
        )
    ]

    split_map: dict[int, list[Point]] = {}
    fixed_count = 0

    end_tol = 1e-4
    if cfg.fix_rule == "trim_short_tail":
        for i, j, pt in hits:
            trimmed_i, ok_i = _trim_tail_at_point(working[i], pt, cfg.max_trim_length_m)
            if ok_i:
                working[i] = trimmed_i
                modified_flags[i] = True
                if not is_near_endpoint(pt, working[j], tol=end_tol):
                    split_map.setdefault(j, []).append(pt)
                fixed_count += 1
                continue
            trimmed_j, ok_j = _trim_tail_at_point(working[j], pt, cfg.max_trim_length_m)
            if ok_j:
                working[j] = trimmed_j
                modified_flags[j] = True
                if not is_near_endpoint(pt, working[i], tol=end_tol):
                    split_map.setdefault(i, []).append(pt)
                fixed_count += 1
    else:  # split_both
        for i, j, pt in hits:
            did_split = False
            if not is_near_endpoint(pt, working[i], tol=end_tol):
                split_map.setdefault(i, []).append(pt)
                did_split = True
            if not is_near_endpoint(pt, working[j], tol=end_tol):
                split_map.setdefault(j, []).append(pt)
                did_split = True
            if did_split:
                fixed_count += 1

    new_features_metric: list[tuple[BaseGeometry, dict[str, Any]]] = []
    if split_map:
        tree = STRtree(working)
        for idx, pts in split_map.items():
            merge_seam = not _has_connected_closed_seam(idx, working[idx], tree, working, end_tol)
            parts = _split_geom_at_points(
                working[idx], pts, snap_tol=1e-4, merge_closed_seam=merge_seam
            )
            if len(parts) > 1:
                _explode_parts_into_working(
                    idx, parts, working, modified_flags, loaded, new_features_metric
                )

    out_path, features_after, area_changed_m2 = commit_metric_geometries(
        loaded=loaded,
        ctx=ctx,
        orig_metric_geoms=orig_metric,
        fixed_metric_geoms=working,
        recalc_attributes=cfg.recalc_attributes,
        modified_flags=modified_flags,
        new_features_metric=new_features_metric or None,
    )
    wrote_mem, fb_name = _fallback_info(loaded)
    rescan_target, rescan_cfg = _rescan_target_and_cfg(loaded, source, cfg)
    rescan = scan_line_intersections(rescan_target, rescan_cfg)
    logs.append(
        f"Line intersection repair ({cfg.fix_rule}): {fixed_count} crossing(s) resolved, "
        f"{len(new_features_metric)} split segment(s) added, {rescan.error_count} remaining."
    )
    return FixResult(
        error_type=ERROR_LINE_INTERSECT,
        fixed_count=fixed_count,
        features_before=features_before,
        features_after=features_after,
        remaining_errors=rescan.error_count,
        area_changed_m2=area_changed_m2,
        output_path=out_path,
        logs=logs,
        wrote_to_memory_layer=wrote_mem,
        fallback_layer_name=fb_name,
    )


def fix_line_touch_interior(
    source: str | Path | Any,
    config: LineTouchInteriorConfig | None = None,
) -> FixResult:
    """Split target lines at T-junction touch points and interior crossings."""
    cfg = config or LineTouchInteriorConfig()
    loaded, ctx, orig_metric, _oid_refs, _curved = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    features_before = len(orig_metric)
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for touch-interior repair ({loaded.layer_name})."
        )

    working: list[BaseGeometry] = [extract_linear(g) for g in orig_metric]
    modified_flags = [False] * len(working)
    new_features_metric: list[tuple[BaseGeometry, dict[str, Any]]] = []
    end_tol = max(float(cfg.snap_tolerance_m), 1e-4)
    snap_tol = max(float(cfg.snap_tolerance_m), 1e-4)
    fixed_count = 0

    for _pass in range(2):
        combined = list(working) + [g for g, _ in new_features_metric]
        hits = find_pairwise_interior_intersections(
            combined, snap_tolerance_m=cfg.snap_tolerance_m, mode="touch_only"
        )
        if not hits:
            break

        split_map: dict[int, list[Point]] = {}
        pass_fixed = 0
        for i, j, pt in hits:
            did_split = False
            if not is_near_endpoint(pt, combined[i], tol=end_tol):
                split_map.setdefault(i, []).append(pt)
                did_split = True
            if not is_near_endpoint(pt, combined[j], tol=end_tol):
                split_map.setdefault(j, []).append(pt)
                did_split = True
            if did_split:
                pass_fixed += 1

        if not split_map:
            break
        fixed_count += pass_fixed

        tree = STRtree(combined)
        n_orig = len(working)
        extra_splits: list[tuple[BaseGeometry, dict[str, Any]]] = []
        for idx, pts in split_map.items():
            merge_seam = not _has_connected_closed_seam(idx, combined[idx], tree, combined, end_tol)
            parts = _split_geom_at_points(
                combined[idx], pts, snap_tol=snap_tol, merge_closed_seam=merge_seam
            )
            if idx < n_orig:
                if len(parts) > 1 or snap_tol > 0.0:
                    _explode_parts_into_working(
                        idx, parts, working, modified_flags, loaded, extra_splits
                    )
            else:
                extra_idx = idx - n_orig
                _geom_old, base_attrs = new_features_metric[extra_idx]
                new_features_metric[extra_idx] = (parts[0], dict(base_attrs))
                for extra_part in parts[1:]:
                    extra_splits.append((extra_part, dict(base_attrs)))
        new_features_metric.extend(extra_splits)

    out_path, features_after, area_changed_m2 = commit_metric_geometries(
        loaded=loaded,
        ctx=ctx,
        orig_metric_geoms=orig_metric,
        fixed_metric_geoms=working,
        recalc_attributes=cfg.recalc_attributes,
        modified_flags=modified_flags,
        new_features_metric=new_features_metric or None,
    )
    wrote_mem, fb_name = _fallback_info(loaded)
    rescan_target, rescan_cfg = _rescan_target_and_cfg(loaded, source, cfg)
    rescan = scan_line_touch_interior(rescan_target, rescan_cfg)
    logs.append(
        f"Line touch-interior repair: {fixed_count} node(s) split, "
        f"{len(new_features_metric)} segment(s) added, {rescan.error_count} remaining."
    )
    return FixResult(
        error_type=ERROR_LINE_TOUCH_INTERIOR,
        fixed_count=fixed_count,
        features_before=features_before,
        features_after=features_after,
        remaining_errors=rescan.error_count,
        area_changed_m2=area_changed_m2,
        output_path=out_path,
        logs=logs,
        wrote_to_memory_layer=wrote_mem,
        fallback_layer_name=fb_name,
    )


def _trim_overshoot_part(
    part: LineString,
    is_start: bool,
    cross_pt: Point,
) -> LineString:
    proj_d = float(part.project(cross_pt))
    total_len = float(part.length)
    if is_start:
        if proj_d <= 1e-7 or proj_d >= total_len - 1e-6:
            return part
        trimmed = ops.substring(part, proj_d, total_len)
    else:
        if proj_d >= total_len - 1e-7 or proj_d <= 1e-6:
            return part
        trimmed = ops.substring(part, 0.0, proj_d)
    if trimmed is None or trimmed.is_empty or trimmed.geom_type != "LineString":
        return part
    coords = [(float(c[0]), float(c[1])) for c in trimmed.coords]
    if is_start:
        coords[0] = (float(cross_pt.x), float(cross_pt.y))
    else:
        coords[-1] = (float(cross_pt.x), float(cross_pt.y))
    return LineString(coords)


def _extend_undershoot_part(
    part: LineString,
    is_start: bool,
    snap_pt: Point,
    replace_endpoint: bool,
) -> LineString:
    coords = [(float(c[0]), float(c[1])) for c in part.coords]
    sx, sy = float(snap_pt.x), float(snap_pt.y)
    if replace_endpoint:
        if is_start:
            coords[0] = (sx, sy)
        else:
            coords[-1] = (sx, sy)
    else:
        if is_start:
            if math.hypot(sx - coords[0][0], sy - coords[0][1]) > 1e-7:
                coords.insert(0, (sx, sy))
        else:
            if math.hypot(sx - coords[-1][0], sy - coords[-1][1]) > 1e-7:
                coords.append((sx, sy))
    return LineString(coords)


def fix_line_dangles(
    source: str | Path | Any,
    config: LineDangleConfig | None = None,
) -> FixResult:
    """Snap undershoots, trim overshoots, and optionally split target lines at snap points."""
    cfg = config or LineDangleConfig()
    loaded, ctx, orig_metric, _oid_refs, _curved = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    features_before = len(orig_metric)
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for line dangle repair ({loaded.layer_name})."
        )

    working: list[BaseGeometry] = [extract_linear(g) for g in orig_metric]
    modified_flags = [False] * len(working)
    target_splits: dict[int, list[Point]] = {}
    parts_by_feat: list[list[LineString]] = [line_parts(g) for g in working]
    fixed_count = 0

    for _pass in range(2):
        issues = detect_dangle_issues(working, cfg, ctx)
        undershoot_pairs = {
            (iss.feat_idx, iss.target_idx)
            for iss in issues
            if iss.kind == "UNDERSHOOT" and iss.target_idx is not None
        }
        pass_changed = False
        for issue in issues:
            if issue.kind == "FREE_ENDPOINT" or issue.target_point is None:
                continue
            f_idx = issue.feat_idx
            p_idx = issue.part_idx
            if p_idx >= len(parts_by_feat[f_idx]):
                continue
            cur_part = parts_by_feat[f_idx][p_idx]

            if issue.kind == "OVERSHOOT":
                if not cfg.trim_overshoots:
                    continue
                updated_part = _trim_overshoot_part(cur_part, issue.is_start, issue.target_point)
                if not updated_part.equals_exact(cur_part, 1e-12):
                    parts_by_feat[f_idx][p_idx] = updated_part
                    modified_flags[f_idx] = True
                    pass_changed = True
                    fixed_count += 1
                    if (
                        cfg.split_target_at_snap
                        and issue.target_idx is not None
                        and not is_near_endpoint(
                            issue.target_point, working[issue.target_idx], tol=1e-6
                        )
                    ):
                        target_splits.setdefault(issue.target_idx, []).append(issue.target_point)
            elif issue.kind == "UNDERSHOOT":
                # Avoid reciprocal undershoots racing past each other into dual overshoots.
                if (
                    issue.target_idx is not None
                    and (issue.target_idx, f_idx) in undershoot_pairs
                    and f_idx > issue.target_idx
                ):
                    continue
                replace_ep = cfg.undershoot_fix_rule == "ray_extend" or issue.dist_m <= 0.1
                updated_part = _extend_undershoot_part(
                    cur_part, issue.is_start, issue.target_point, replace_ep
                )
                if not updated_part.equals_exact(cur_part, 1e-12):
                    parts_by_feat[f_idx][p_idx] = updated_part
                    modified_flags[f_idx] = True
                    pass_changed = True
                    fixed_count += 1
                    if (
                        cfg.split_target_at_snap
                        and issue.target_idx is not None
                        and not is_near_endpoint(
                            issue.target_point, working[issue.target_idx], tol=1e-6
                        )
                    ):
                        target_splits.setdefault(issue.target_idx, []).append(issue.target_point)

        if not pass_changed:
            break
        for idx in range(len(working)):
            if modified_flags[idx]:
                parts = parts_by_feat[idx]
                working[idx] = parts[0] if len(parts) == 1 else MultiLineString(parts)

    new_features_metric: list[tuple[BaseGeometry, dict[str, Any]]] = []
    for t_idx, pts in target_splits.items():
        split_parts = _split_geom_at_points(working[t_idx], pts, snap_tol=1e-4)
        if len(split_parts) > 1:
            _explode_parts_into_working(
                t_idx, split_parts, working, modified_flags, loaded, new_features_metric
            )

    out_path, features_after, area_changed_m2 = commit_metric_geometries(
        loaded=loaded,
        ctx=ctx,
        orig_metric_geoms=orig_metric,
        fixed_metric_geoms=working,
        recalc_attributes=cfg.recalc_attributes,
        modified_flags=modified_flags,
        new_features_metric=new_features_metric or None,
    )
    wrote_mem, fb_name = _fallback_info(loaded)
    rescan_target, rescan_cfg = _rescan_target_and_cfg(loaded, source, cfg)
    rescan = scan_line_dangles(rescan_target, rescan_cfg)
    logs.append(
        f"Line dangle repair ({cfg.undershoot_fix_rule}): {fixed_count} dangle(s) fixed, "
        f"{len(new_features_metric)} target split(s), {rescan.error_count} remaining."
    )
    return FixResult(
        error_type=ERROR_LINE_DANGLE,
        fixed_count=fixed_count,
        features_before=features_before,
        features_after=features_after,
        remaining_errors=rescan.error_count,
        area_changed_m2=area_changed_m2,
        output_path=out_path,
        logs=logs,
        wrote_to_memory_layer=wrote_mem,
        fallback_layer_name=fb_name,
    )


def _snap_endpoint_to_node(
    part: LineString,
    node_pt: Point,
    tol: float,
) -> LineString:
    coords = [(float(c[0]), float(c[1])) for c in part.coords]
    nx, ny = float(node_pt.x), float(node_pt.y)
    if math.hypot(coords[0][0] - nx, coords[0][1] - ny) <= tol:
        coords[0] = (nx, ny)
    if math.hypot(coords[-1][0] - nx, coords[-1][1] - ny) <= tol:
        coords[-1] = (nx, ny)
    return LineString(coords)


def fix_line_pseudo_nodes(
    source: str | Path | Any,
    config: LinePseudoNodeConfig | None = None,
) -> FixResult:
    """Merge degree-2 pseudo-node chains with matching attributes via ops.linemerge."""
    cfg = config or LinePseudoNodeConfig()
    loaded, ctx, orig_metric, _oid_refs, _curved = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    features_before = len(orig_metric)
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for pseudo-node repair ({loaded.layer_name})."
        )

    working: list[BaseGeometry] = [extract_linear(g) for g in orig_metric]
    matches = detect_pseudo_nodes(loaded, working, cfg)
    modified_flags = [False] * len(working)
    fixed_count = 0

    if matches:
        adj: dict[int, list[int]] = {}
        snap_nodes: dict[int, list[Point]] = {}
        for m in matches:
            adj.setdefault(m.idx_a, []).append(m.idx_b)
            adj.setdefault(m.idx_b, []).append(m.idx_a)
            snap_nodes.setdefault(m.idx_a, []).append(m.node_point)
            snap_nodes.setdefault(m.idx_b, []).append(m.node_point)

        visited: set[int] = set()
        tol = max(float(cfg.snap_tolerance_m), 1e-7)

        for start_idx in sorted(adj.keys(), key=lambda idx: loaded.fids[idx]):
            if start_idx in visited:
                continue
            stack = [start_idx]
            comp: list[int] = []
            while stack:
                cur = stack.pop()
                if cur in visited:
                    continue
                visited.add(cur)
                comp.append(cur)
                for nxt in adj.get(cur, ()):
                    if nxt not in visited:
                        stack.append(nxt)

            if len(comp) < 2:
                continue
            comp_sorted = sorted(comp, key=lambda idx: loaded.fids[idx])
            chain_parts: list[LineString] = []
            for idx in comp_sorted:
                part = line_parts(working[idx])[0]
                for node_pt in snap_nodes.get(idx, ()):
                    part = _snap_endpoint_to_node(part, node_pt, tol)
                chain_parts.append(part)

            merged = safe_linemerge(chain_parts)
            merged_parts = line_parts(merged)
            if len(merged_parts) != 1:
                continue

            kept_idx = comp_sorted[0]
            working[kept_idx] = _orient_like_original(merged_parts[0], orig_metric[kept_idx])
            modified_flags[kept_idx] = True
            for absorbed_idx in comp_sorted[1:]:
                working[absorbed_idx] = LineString()
                modified_flags[absorbed_idx] = True
            fixed_count += len(comp_sorted) - 1

    out_path, features_after, area_changed_m2 = commit_metric_geometries(
        loaded=loaded,
        ctx=ctx,
        orig_metric_geoms=orig_metric,
        fixed_metric_geoms=working,
        recalc_attributes=cfg.recalc_attributes,
        modified_flags=modified_flags,
    )
    wrote_mem, fb_name = _fallback_info(loaded)
    rescan_target, rescan_cfg = _rescan_target_and_cfg(loaded, source, cfg)
    rescan = scan_line_pseudo_nodes(rescan_target, rescan_cfg)
    logs.append(
        f"Line pseudo-node repair ({cfg.match_mode}): {fixed_count} pseudo-node(s) merged, "
        f"{rescan.error_count} remaining."
    )
    return FixResult(
        error_type=ERROR_LINE_PSEUDO_NODE,
        fixed_count=fixed_count,
        features_before=features_before,
        features_after=features_after,
        remaining_errors=rescan.error_count,
        area_changed_m2=area_changed_m2,
        output_path=out_path,
        logs=logs,
        wrote_to_memory_layer=wrote_mem,
        fallback_layer_name=fb_name,
    )
