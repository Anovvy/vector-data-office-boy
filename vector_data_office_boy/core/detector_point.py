"""Topology error scanners for point duplicates and multipart point features."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from shapely import STRtree
from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry

from vector_data_office_boy.core.geom_backend import (
    MetricCrsContext,
    build_metric_context,
    extract_points,
    is_curved_qgs_geometry,
    resolve_oid_ref,
)
from vector_data_office_boy.core.models import (
    ERROR_POINT_DUPLICATE,
    ERROR_POINT_MULTIPART,
    POINT_ERROR_LAYER_NAMES,
    POINT_SCAN_ATTRIBUTE_FIELDS,
    PointDuplicateConfig,
    PointMultipartConfig,
    ScanResult,
    TopologyErrorRecord,
)
from vector_data_office_boy.core.overwrite_writer import LoadedLayerData, load_vector_source

_EXCLUDED_NON_ID_FIELDS: frozenset[str] = frozenset(
    {
        "fid",
        "oid",
        "objectid",
        "objectid_1",
        "id",
        "gid",
        "ogc_fid",
        "globalid",
        "uuid",
        "shape_leng",
        "shape_le_1",
        "shape_length",
        "shape_area",
        "panjang_m",
        "length_m",
        "luas_ha",
    }
)


def normalize_attr_value(val: Any) -> Any:
    """Normalize an attribute value for stable equality and completeness checks."""
    if val is None:
        return ""
    if isinstance(val, bool):
        return ("bool", val)
    if isinstance(val, int):
        return ("num", float(val))
    if isinstance(val, float):
        if math.isnan(val) or not math.isfinite(val):
            return ""
        return ("num", float(val))
    text = str(val).strip()
    if not text or text.lower() in ("nan", "none", "null"):
        return ""
    return ("str", text)


def attribute_completeness(attrs: dict[str, Any], field_names: list[str]) -> int:
    """Count populated non-null/non-empty attribute fields for a feature."""
    return sum(1 for name in field_names if normalize_attr_value(attrs.get(name)) != "")


def resolve_match_fields(
    match_field: str = "",
    match_fields: tuple[str, ...] | list[str] = (),
) -> tuple[str, ...]:
    """Resolve ordered, deduplicated field names for 'field' attribute matching."""
    if isinstance(match_fields, str):
        raw_items = [match_fields]
    else:
        raw_items = list(match_fields or ())
    cleaned = list(dict.fromkeys(str(f).strip() for f in raw_items if str(f).strip()))
    if cleaned:
        return tuple(cleaned)
    single = (match_field or "").strip()
    return (single,) if single else ()


def attribute_signature(
    attrs: dict[str, Any],
    field_names: list[str],
    match_mode: str,
    match_field: str = "",
    match_fields: tuple[str, ...] | list[str] = (),
) -> tuple[Any, ...]:
    """Compute a comparable attribute key according to the configured match_mode."""
    if match_mode == "ignore_attributes":
        return ()
    if match_mode == "field":
        targets = resolve_match_fields(match_field, match_fields)
        if not targets:
            raise ValueError(
                "At least one attribute field must be provided when match_mode is 'field'."
            )
        return tuple(normalize_attr_value(attrs.get(t)) for t in targets)
    # all_non_id
    return tuple(
        normalize_attr_value(attrs.get(name))
        for name in field_names
        if name.strip().lower() not in _EXCLUDED_NON_ID_FIELDS
    )


def attributes_match(
    attrs_a: dict[str, Any],
    attrs_b: dict[str, Any],
    field_names: list[str],
    match_mode: str,
    match_field: str = "",
    match_fields: tuple[str, ...] | list[str] = (),
) -> bool:
    """Return True if two features match under the requested attribute matching mode."""
    if match_mode == "ignore_attributes":
        return True
    sig_a = attribute_signature(
        attrs_a, field_names, match_mode, match_field, match_fields=match_fields
    )
    sig_b = attribute_signature(
        attrs_b, field_names, match_mode, match_field, match_fields=match_fields
    )
    return sig_a == sig_b


def prepare_metric_features(
    source: str | Path | Any,
    *,
    selected_only: bool = False,
    curve_chord_tol_m: float = 0.005,
) -> tuple[LoadedLayerData, MetricCrsContext, list[BaseGeometry], list[str], int]:
    """Load vector source, normalize to metric CRS, and count curved features."""
    loaded = load_vector_source(
        source,
        selected_only=selected_only,
        curve_chord_tol_m=curve_chord_tol_m,
    )
    ctx = build_metric_context(loaded.crs_wkt, loaded.geometries_2d)
    metric_geoms = [ctx.to_metric(g) for g in loaded.geometries_2d]
    oid_refs = [
        resolve_oid_ref(attrs, fid)
        for attrs, fid in zip(loaded.attributes, loaded.fids, strict=False)
    ]
    curved_count = sum(1 for qg in loaded.qgs_geoms_orig if is_curved_qgs_geometry(qg))
    return loaded, ctx, metric_geoms, oid_refs, curved_count


def make_point_record(
    *,
    error_id: int,
    error_type: str,
    severity: str,
    fid_1: int,
    fid_2: str,
    oid_ref: str,
    point_metric: Point,
    ctx: MetricCrsContext,
    dist_m: float = 0.0,
    cluster_sz: int = 0,
) -> TopologyErrorRecord:
    """Build a Point-family TopologyErrorRecord in source CRS."""
    mx, my = float(point_metric.x), float(point_metric.y)
    err_x, err_y = ctx.transform_point_to_source(mx, my)
    geom_src = ctx.to_source(point_metric)
    return TopologyErrorRecord(
        error_id=error_id,
        error_type=error_type,
        severity=severity,
        fid_1=int(fid_1),
        fid_2=str(fid_2),
        oid_ref=str(oid_ref),
        area_m2=0.0,
        perim_m=0.0,
        pp_index=0.0,
        error_x=float(err_x),
        error_y=float(err_y),
        geometry_wkb=geom_src.wkb,
        dist_m=float(dist_m),
        cluster_sz=int(cluster_sz),
    )


def find_duplicate_point_clusters(
    loaded: LoadedLayerData,
    metric_geoms: list[BaseGeometry],
    cfg: PointDuplicateConfig,
) -> list[list[int]]:
    """Cluster duplicate/near-duplicate points respecting attribute matching rules."""
    if cfg.match_mode == "field" and not resolve_match_fields(
        cfg.match_field, cfg.match_fields
    ):
        raise ValueError(
            "At least one attribute field must be provided when match_mode is 'field'."
        )

    n = len(metric_geoms)
    if n < 2:
        return []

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

    rep_geoms: list[BaseGeometry] = []
    for geom_m in metric_geoms:
        pts = extract_points(geom_m)
        rep_geoms.append(pts if not pts.is_empty else Point())

    parent = list(range(n))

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

    tree = STRtree(rep_geoms)
    search_pad = max(float(cfg.tolerance_m), 1e-9)

    for i, gi in enumerate(rep_geoms):
        if gi.is_empty:
            continue
        query_geom = gi.buffer(search_pad)
        for j_raw in tree.query(query_geom, predicate="intersects"):
            j = int(j_raw)
            if j <= i:
                continue
            gj = rep_geoms[j]
            if gj.is_empty:
                continue
            if signatures[i] != signatures[j]:
                continue
            if float(gi.distance(gj)) <= float(cfg.tolerance_m) + 1e-12:
                _union(i, j)

    groups: dict[int, list[int]] = {}
    for idx, gi in enumerate(rep_geoms):
        if gi.is_empty:
            continue
        groups.setdefault(_find(idx), []).append(idx)

    clusters = [
        sorted(members, key=lambda idx: loaded.fids[idx])
        for members in groups.values()
        if len(members) >= 2
    ]
    clusters.sort(key=lambda members: loaded.fids[members[0]])
    return clusters


def scan_point_duplicates(
    source: str | Path | Any,
    config: PointDuplicateConfig | None = None,
) -> ScanResult:
    """Detect exact and near-duplicate point clusters with attribute-aware filtering."""
    cfg = config or PointDuplicateConfig()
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
            f"Normalized CRS to metric UTM for duplicate point scan ({loaded.layer_name})."
        )

    clusters = find_duplicate_point_clusters(loaded, metric_geoms, cfg)
    records: list[TopologyErrorRecord] = []

    for members in clusters:
        coords: list[tuple[float, float]] = []
        pts: list[Point] = []
        for idx in members:
            pt = extract_points(metric_geoms[idx]).representative_point()
            pts.append(pt)
            coords.append((float(pt.x), float(pt.y)))

        cx = sum(c[0] for c in coords) / len(coords)
        cy = sum(c[1] for c in coords) / len(coords)
        center = Point(cx, cy)

        max_dist = 0.0
        for a_idx in range(len(pts)):
            for b_idx in range(a_idx + 1, len(pts)):
                d = float(pts[a_idx].distance(pts[b_idx]))
                if d > max_dist:
                    max_dist = d

        severity = "HIGH" if max_dist <= 1e-6 else "MEDIUM"
        fid_2_str = ",".join(str(loaded.fids[idx]) for idx in members)
        oid_str = ",".join(oid_refs[idx] for idx in members)
        records.append(
            make_point_record(
                error_id=len(records) + 1,
                error_type=ERROR_POINT_DUPLICATE,
                severity=severity,
                fid_1=loaded.fids[members[0]],
                fid_2=fid_2_str,
                oid_ref=oid_str,
                point_metric=center,
                ctx=ctx,
                dist_m=max_dist,
                cluster_sz=len(members),
            )
        )

    logs.append(
        f"Point duplicate scan completed on {len(metric_geoms)} features "
        f"(mode={cfg.match_mode}, tol={cfg.tolerance_m}m): {len(records)} cluster(s) found."
    )
    return ScanResult(
        error_type=ERROR_POINT_DUPLICATE,
        layer_name=POINT_ERROR_LAYER_NAMES[ERROR_POINT_DUPLICATE],
        crs_wkt=loaded.crs_wkt,
        error_count=len(records),
        total_area_m2=0.0,
        records=records,
        logs=logs,
        geom_type="Point",
        attribute_fields=POINT_SCAN_ATTRIBUTE_FIELDS,
        curved_feature_count=curved_count,
    )


def scan_point_multiparts(
    source: str | Path | Any,
    config: PointMultipartConfig | None = None,
) -> ScanResult:
    """Detect MultiPoint features containing more than one part."""
    cfg = config or PointMultipartConfig()
    loaded, ctx, metric_geoms, oid_refs, curved_count = prepare_metric_features(
        source,
        selected_only=cfg.selected_only,
        curve_chord_tol_m=cfg.curve_chord_tol_m,
    )
    logs: list[str] = []
    if ctx.was_reprojected:
        logs.append(
            f"Normalized CRS to metric UTM for multipart point scan ({loaded.layer_name})."
        )

    records: list[TopologyErrorRecord] = []
    for fid, oid_ref, geom_m in zip(loaded.fids, oid_refs, metric_geoms, strict=False):
        if geom_m is None or geom_m.is_empty:
            continue
        pts = extract_points(geom_m)
        if pts.geom_type != "MultiPoint" or len(pts.geoms) <= 1:
            continue

        parts = list(pts.geoms)
        max_spread = 0.0
        for a_idx in range(len(parts)):
            for b_idx in range(a_idx + 1, len(parts)):
                d = float(parts[a_idx].distance(parts[b_idx]))
                if d > max_spread:
                    max_spread = d

        records.append(
            make_point_record(
                error_id=len(records) + 1,
                error_type=ERROR_POINT_MULTIPART,
                severity="HIGH",
                fid_1=fid,
                fid_2=f"parts:{len(parts)}",
                oid_ref=oid_ref,
                point_metric=parts[0],
                ctx=ctx,
                dist_m=max_spread,
                cluster_sz=len(parts),
            )
        )

    logs.append(
        f"Point multipart scan completed on {len(metric_geoms)} features: "
        f"{len(records)} multipart feature(s) found."
    )
    return ScanResult(
        error_type=ERROR_POINT_MULTIPART,
        layer_name=POINT_ERROR_LAYER_NAMES[ERROR_POINT_MULTIPART],
        crs_wkt=loaded.crs_wkt,
        error_count=len(records),
        total_area_m2=0.0,
        records=records,
        logs=logs,
        geom_type="Point",
        attribute_fields=POINT_SCAN_ATTRIBUTE_FIELDS,
        curved_feature_count=curved_count,
    )
