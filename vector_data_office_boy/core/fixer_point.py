"""Automated repair for duplicate point clusters and multipart point features."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path
from typing import Any

from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry

from vector_data_office_boy.core.detector_point import (
    attribute_completeness,
    find_duplicate_point_clusters,
    prepare_metric_features,
    scan_point_duplicates,
    scan_point_multiparts,
)
from vector_data_office_boy.core.geom_backend import extract_points
from vector_data_office_boy.core.models import (
    ERROR_POINT_DUPLICATE,
    ERROR_POINT_MULTIPART,
    FixResult,
    PointDuplicateConfig,
    PointMultipartConfig,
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


def fix_point_duplicates(
    source: str | Path | Any,
    config: PointDuplicateConfig | None = None,
) -> FixResult:
    """Resolve duplicate point clusters by deleting duplicates or offsetting radially."""
    cfg = config or PointDuplicateConfig()
    loaded, ctx, orig_metric, _oid_refs, _curved = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    features_before = len(orig_metric)
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for duplicate point repair ({loaded.layer_name})."
        )

    clusters = find_duplicate_point_clusters(loaded, orig_metric, cfg)
    working: list[BaseGeometry] = list(orig_metric)
    modified_flags = [False] * len(working)
    fixed_count = 0

    for members in clusters:
        if cfg.fix_rule == "offset_radial":
            pts = [
                extract_points(orig_metric[idx]).representative_point()
                for idx in members
            ]
            cx = sum(float(p.x) for p in pts) / len(pts)
            cy = sum(float(p.y) for p in pts) / len(pts)
            k = len(members)
            radius = float(cfg.offset_distance_m)
            for pos, idx in enumerate(members):
                theta = (2.0 * math.pi * pos) / float(k)
                nx = cx + radius * math.cos(theta)
                ny = cy + radius * math.sin(theta)
                working[idx] = Point(nx, ny)
                modified_flags[idx] = True
            fixed_count += 1
            continue

        if cfg.fix_rule == "delete_keep_most_complete":
            ordered = sorted(
                members,
                key=lambda idx: (
                    -attribute_completeness(loaded.attributes[idx], loaded.field_names),
                    loaded.fids[idx],
                ),
            )
        elif cfg.fix_rule == "delete_keep_highest_fid":
            ordered = sorted(members, key=lambda idx: -loaded.fids[idx])
        else:  # delete_keep_lowest_fid
            ordered = sorted(members, key=lambda idx: loaded.fids[idx])

        for loser_idx in ordered[1:]:
            working[loser_idx] = Point()
            modified_flags[loser_idx] = True
        fixed_count += 1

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
    rescan = scan_point_duplicates(rescan_target, rescan_cfg)
    logs.append(
        f"Point duplicate repair ({cfg.fix_rule}): {fixed_count} cluster(s) resolved, "
        f"{rescan.error_count} cluster(s) remaining."
    )
    return FixResult(
        error_type=ERROR_POINT_DUPLICATE,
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


def fix_point_multiparts(
    source: str | Path | Any,
    config: PointMultipartConfig | None = None,
) -> FixResult:
    """Explode MultiPoint features (>1 part) into individual single-part Point features."""
    cfg = config or PointMultipartConfig()
    loaded, ctx, orig_metric, _oid_refs, _curved = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    features_before = len(orig_metric)
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for multipart point repair ({loaded.layer_name})."
        )

    working: list[BaseGeometry] = list(orig_metric)
    modified_flags = [False] * len(working)
    new_features_metric: list[tuple[BaseGeometry, dict[str, Any]]] = []
    fixed_count = 0

    for idx, geom_m in enumerate(orig_metric):
        if geom_m is None or geom_m.is_empty:
            continue
        pts = extract_points(geom_m)
        if pts.geom_type != "MultiPoint" or len(pts.geoms) <= 1:
            continue
        parts = list(pts.geoms)
        working[idx] = parts[0]
        modified_flags[idx] = True
        base_attrs = dict(loaded.attributes[idx])
        for extra_pt in parts[1:]:
            new_features_metric.append((extra_pt, dict(base_attrs)))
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
    rescan = scan_point_multiparts(rescan_target, rescan_cfg)
    logs.append(
        f"Point multipart repair: {fixed_count} feature(s) exploded, "
        f"{len(new_features_metric)} new part(s) emitted, {rescan.error_count} remaining."
    )
    return FixResult(
        error_type=ERROR_POINT_MULTIPART,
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
