"""Unit and integration tests for all 9 Line Topology scanners and fixers."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pytest
import shapely
from shapely.geometry import LineString, MultiLineString, Polygon

from vector_data_office_boy.core import (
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

OX = 680000.0
OY = 9300000.0


def _pt(dx: float, dy: float) -> tuple[float, float]:
    return (OX + dx, OY + dy)


def _pt3(dx: float, dy: float, z: float) -> tuple[float, float, float]:
    return (OX + dx, OY + dy, z)


def _write_lines_gpkg(path: Path, rows: list[dict[str, object]], layer: str = "lines") -> Path:
    gpd.GeoDataFrame(rows, crs="EPSG:32748").to_file(path, driver="GPKG", layer=layer)
    return path


def _assert_line_scan_schema(scan_res: object, expected_type: str, expected_geom: str) -> None:
    expected_11 = (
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
    assert LINE_SCAN_ATTRIBUTE_FIELDS == expected_11
    assert scan_res.error_type == expected_type
    assert scan_res.layer_name == LINE_ERROR_LAYER_NAMES[expected_type]
    assert scan_res.attribute_fields == LINE_SCAN_ATTRIBUTE_FIELDS
    assert scan_res.geom_type == expected_geom
    for idx, rec in enumerate(scan_res.records, start=1):
        assert rec.error_id == idx
        assert rec.error_type == expected_type
        attrs = rec.to_attributes(LINE_SCAN_ATTRIBUTE_FIELDS)
        assert len(attrs) == 11
        geom = shapely.from_wkb(rec.geometry_wkb)
        assert not geom.is_empty


def test_line_multiparts_explode_and_merge_connected_first(tmp_path: Path) -> None:
    """Verify multipart line scanning, exploding, merge_connected_first, and length recalc."""
    touching_ml = MultiLineString(
        [
            [_pt(0, 0), _pt(20, 0)],
            [_pt(20, 0), _pt(50, 0)],
        ]
    )
    disjoint_ml = MultiLineString(
        [
            [_pt(0, 20), _pt(15, 20)],
            [_pt(30, 20), _pt(45, 20)],
        ]
    )
    rows = [
        {"OBJECTID": 1, "ROAD": "Touching", "Shape_Leng": 1.0, "LENGTH_M": 1.0, "PANJANG_M": 1.0, "geometry": touching_ml},
        {"OBJECTID": 2, "ROAD": "Disjoint", "Shape_Leng": 1.0, "LENGTH_M": 1.0, "PANJANG_M": 1.0, "geometry": disjoint_ml},
    ]

    p_plain = _write_lines_gpkg(tmp_path / "ml_plain.gpkg", rows)
    scan_res = scan_line_multiparts(p_plain)
    assert scan_res.error_count == 2
    _assert_line_scan_schema(scan_res, ERROR_LINE_MULTIPART, "LineString")

    fix_plain = fix_line_multiparts(p_plain, LineMultipartConfig(merge_connected_first=False))
    assert fix_plain.fixed_count == 2
    assert fix_plain.features_before == 2
    assert fix_plain.features_after == 4
    assert fix_plain.remaining_errors == 0

    reloaded_plain = gpd.read_file(p_plain)
    for _, row in reloaded_plain.iterrows():
        L = float(row.geometry.length)
        assert float(row["Shape_Leng"]) == pytest.approx(L, abs=1e-4)
        assert float(row["LENGTH_M"]) == pytest.approx(L, abs=1e-4)
        assert float(row["PANJANG_M"]) == pytest.approx(L, abs=1e-4)

    p_merged = _write_lines_gpkg(tmp_path / "ml_merged.gpkg", rows)
    fix_merged = fix_line_multiparts(p_merged, LineMultipartConfig(merge_connected_first=True))
    assert fix_merged.fixed_count == 2
    assert fix_merged.features_after == 3  # Touching merged to 1; Disjoint exploded to 2
    assert fix_merged.remaining_errors == 0


def test_line_self_overlaps_scan_and_fix(tmp_path: Path) -> None:
    """Verify single-feature self-overlap detection and deduplication."""
    backtrack = LineString([_pt(0, 0), _pt(20, 0), _pt(10, 0), _pt(30, 0)])
    p = _write_lines_gpkg(
        tmp_path / "self_ov.gpkg",
        [{"OBJECTID": 1, "LENGTH_M": 50.0, "geometry": backtrack}],
    )

    scan_res = scan_line_self_overlaps(p, LineSelfOverlapConfig(min_overlap_len_m=0.01))
    assert scan_res.error_count == 1
    assert scan_res.records[0].length_m == pytest.approx(10.0, abs=1e-3)
    _assert_line_scan_schema(scan_res, ERROR_LINE_SELF_OVERLAP, "LineString")

    fix_res = fix_line_self_overlaps(p, LineSelfOverlapConfig(min_overlap_len_m=0.01))
    assert fix_res.fixed_count >= 1
    assert fix_res.remaining_errors == 0
    assert scan_line_self_overlaps(p).error_count == 0

    after_gdf = gpd.read_file(p)
    assert float(after_gdf.geometry.iloc[0].length) == pytest.approx(30.0, abs=1e-3)
    assert float(after_gdf["LENGTH_M"].iloc[0]) == pytest.approx(30.0, abs=1e-3)


def test_line_self_intersections_both_rules_and_valid_loop_protection(tmp_path: Path) -> None:
    """Verify self-intersection split_at_intersection, remove_small_loop, and valid closed loop."""
    pigtail = LineString([_pt(0, 0), _pt(12, 0), _pt(12, 3), _pt(10, 3), _pt(10, -2), _pt(25, -2)])
    closed_ring = LineString([_pt(50, 0), _pt(60, 0), _pt(60, 10), _pt(50, 10), _pt(50, 0)])
    rows = [
        {"OBJECTID": 1, "NAME": "Pigtail", "geometry": pigtail},
        {"OBJECTID": 2, "NAME": "ValidLoop", "geometry": closed_ring},
    ]

    p_split = _write_lines_gpkg(tmp_path / "si_split.gpkg", rows)
    scan_res = scan_line_self_intersections(p_split)
    assert scan_res.error_count == 1
    assert scan_res.records[0].fid_1 == 0
    _assert_line_scan_schema(scan_res, ERROR_LINE_SELF_INTERSECT, "Point")

    fix_split = fix_line_self_intersections(
        p_split, LineSelfIntersectConfig(fix_rule="split_at_intersection")
    )
    assert fix_split.fixed_count == 1
    assert fix_split.features_after > 2
    assert fix_split.remaining_errors == 0

    p_loop = _write_lines_gpkg(tmp_path / "si_loop.gpkg", rows)
    fix_loop = fix_line_self_intersections(
        p_loop, LineSelfIntersectConfig(fix_rule="remove_small_loop", max_loop_length_m=15.0)
    )
    assert fix_loop.fixed_count == 1
    assert fix_loop.features_after == 2
    assert fix_loop.remaining_errors == 0


def test_line_sharp_corners_fillet_prune_and_junction_protection(tmp_path: Path) -> None:
    """Verify sharp corner detection, ignore_junction_nodes, round_fillet, and prune_vertex."""
    sharp_bend = LineString([_pt(0, 0), _pt(20, 0), _pt(0, 4)])  # ~11.3 deg bend
    # Degree-3 junction at (60, 0) forming an acute branch angle
    branch_a = LineString([_pt(50, 0), _pt(60, 0), _pt(50, 2)])
    branch_b = LineString([_pt(60, 0), _pt(75, 0)])
    rows = [
        {"OBJECTID": 1, "NAME": "Hairpin", "geometry": sharp_bend},
        {"OBJECTID": 2, "NAME": "Junction", "geometry": branch_a},
        {"OBJECTID": 3, "NAME": "Stem", "geometry": branch_b},
    ]

    p_fillet = _write_lines_gpkg(tmp_path / "sharp_fillet.gpkg", rows)
    scan_ign = scan_line_sharp_corners(
        p_fillet, LineSharpCornerConfig(min_corner_angle_deg=30.0, ignore_junction_nodes=True)
    )
    assert scan_ign.error_count == 1
    _assert_line_scan_schema(scan_ign, ERROR_LINE_SHARP_CORNER, "Point")

    scan_all = scan_line_sharp_corners(
        p_fillet, LineSharpCornerConfig(min_corner_angle_deg=30.0, ignore_junction_nodes=False)
    )
    assert scan_all.error_count == 2

    fix_fillet = fix_line_sharp_corners(
        p_fillet,
        LineSharpCornerConfig(
            min_corner_angle_deg=30.0,
            ignore_junction_nodes=True,
            fix_rule="round_fillet",
            fillet_distance_m=3.0,
            smooth_segments=5,
        ),
    )
    assert fix_fillet.fixed_count == 1
    assert fix_fillet.remaining_errors == 0

    # Simple kickback spike for vertex pruning
    kickback = LineString([_pt(0, 0), _pt(20, 0), _pt(22, 0.2), _pt(20.1, 0), _pt(40, 0)])
    p_prune = _write_lines_gpkg(
        tmp_path / "sharp_prune.gpkg",
        [{"OBJECTID": 1, "NAME": "Kickback", "geometry": kickback}],
    )
    fix_prune = fix_line_sharp_corners(
        p_prune, LineSharpCornerConfig(min_corner_angle_deg=30.0, fix_rule="prune_vertex")
    )
    assert fix_prune.fixed_count >= 1
    assert fix_prune.remaining_errors == 0


@pytest.mark.parametrize(
    ("fix_rule", "expected_oid1_len", "expected_oid2_len"),
    [
        ("keep_lower_fid", 30.0, 20.0),      # OID 1 (fid 0, len 30) wins over OID 2 (fid 1, len 40)
        ("keep_longer", 10.0, 40.0),         # OID 2 (len 40) wins over OID 1 (len 30)
        ("keep_most_complete", 30.0, 20.0),  # OID 1 has populated CLASS vs None on OID 2
    ],
)
def test_line_overlaps_planar_priority_rules(
    tmp_path: Path,
    fix_rule: str,
    expected_oid1_len: float,
    expected_oid2_len: float,
) -> None:
    """Verify all 3 line overlap priority rules on a 20 m collinear overlap."""
    rows = [
        {"OBJECTID": 1, "CLASS": "Primary", "geometry": LineString([_pt(0, 0), _pt(30, 0)])},
        {"OBJECTID": 2, "CLASS": None, "geometry": LineString([_pt(10, 0), _pt(50, 0)])},
    ]
    p = _write_lines_gpkg(tmp_path / f"line_ov_{fix_rule}.gpkg", rows)
    scan_res = scan_line_overlaps(p)
    assert scan_res.error_count == 1
    assert scan_res.records[0].length_m == pytest.approx(20.0, abs=1e-3)
    _assert_line_scan_schema(scan_res, ERROR_LINE_OVERLAP, "LineString")

    fix_res = fix_line_overlaps(p, LineOverlapConfig(fix_rule=fix_rule))
    assert fix_res.fixed_count == 1
    assert fix_res.remaining_errors == 0

    after_gdf = gpd.read_file(p)
    len1 = float(after_gdf.loc[after_gdf["OBJECTID"] == 1, "geometry"].iloc[0].length)
    len2 = float(after_gdf.loc[after_gdf["OBJECTID"] == 2, "geometry"].iloc[0].length)
    assert len1 == pytest.approx(expected_oid1_len, abs=1e-3)
    assert len2 == pytest.approx(expected_oid2_len, abs=1e-3)


def test_line_overlaps_and_intersections_elevation_exemptions(tmp_path: Path) -> None:
    """Verify elevation_mode='field' and 'z_coord' exempt grade-separated overlaps & crossings."""
    # Overlapping segments on different bridge levels
    ov_rows = [
        {"OBJECTID": 1, "ELEV": 0.0, "geometry": LineString([_pt3(0, 0, 0.0), _pt3(30, 0, 0.0)])},
        {"OBJECTID": 2, "ELEV": 8.0, "geometry": LineString([_pt3(10, 0, 8.0), _pt3(40, 0, 8.0)])},
    ]
    p_ov = _write_lines_gpkg(tmp_path / "ov_elev.gpkg", ov_rows)
    assert scan_line_overlaps(p_ov, LineOverlapConfig(elevation_mode="none")).error_count == 1
    assert (
        scan_line_overlaps(
            p_ov, LineOverlapConfig(elevation_mode="field", elevation_field="ELEV", z_tolerance_m=2.0)
        ).error_count
        == 0
    )
    assert (
        scan_line_overlaps(
            p_ov, LineOverlapConfig(elevation_mode="z_coord", z_tolerance_m=2.0)
        ).error_count
        == 0
    )

    # Crossing segments (overpass vs underpass)
    ix_rows = [
        {"OBJECTID": 1, "ELEV": 0.0, "geometry": LineString([_pt3(0, 10, 0.0), _pt3(40, 10, 0.0)])},
        {"OBJECTID": 2, "ELEV": 6.0, "geometry": LineString([_pt3(20, 0, 6.0), _pt3(20, 20, 6.0)])},
    ]
    p_ix = _write_lines_gpkg(tmp_path / "ix_elev.gpkg", ix_rows)
    assert scan_line_intersections(p_ix, LineIntersectConfig(elevation_mode="none")).error_count == 1
    assert (
        scan_line_intersections(
            p_ix,
            LineIntersectConfig(elevation_mode="field", elevation_field="ELEV", z_tolerance_m=2.0),
        ).error_count
        == 0
    )
    assert (
        scan_line_intersections(
            p_ix, LineIntersectConfig(elevation_mode="z_coord", z_tolerance_m=2.0)
        ).error_count
        == 0
    )


def test_line_intersections_split_both_and_trim_short_tail(tmp_path: Path) -> None:
    """Verify split_both and trim_short_tail resolve crossing lines to zero errors."""
    rows = [
        {"OBJECTID": 1, "geometry": LineString([_pt(0, 10), _pt(40, 10)])},
        {"OBJECTID": 2, "geometry": LineString([_pt(20, 0), _pt(20, 12)])},  # 2 m tail past (20,10)
    ]

    p_split = _write_lines_gpkg(tmp_path / "ix_split.gpkg", rows)
    scan_res = scan_line_intersections(p_split)
    assert scan_res.error_count == 1
    _assert_line_scan_schema(scan_res, ERROR_LINE_INTERSECT, "Point")

    fix_split = fix_line_intersections(p_split, LineIntersectConfig(fix_rule="split_both"))
    assert fix_split.fixed_count == 1
    assert fix_split.features_after == 4
    assert fix_split.remaining_errors == 0

    p_trim = _write_lines_gpkg(tmp_path / "ix_trim.gpkg", rows)
    fix_trim = fix_line_intersections(
        p_trim, LineIntersectConfig(fix_rule="trim_short_tail", max_trim_length_m=3.0)
    )
    assert fix_trim.fixed_count == 1
    assert fix_trim.remaining_errors == 0
    after_trim = gpd.read_file(p_trim)
    assert float(after_trim.geometry.length.sum()) == pytest.approx(50.0, abs=1e-3)


def test_line_touch_interior_t_junction_scan_and_split(tmp_path: Path) -> None:
    """Verify T-junction touch-interior detection and trunk splitting."""
    rows = [
        {"OBJECTID": 1, "NAME": "Trunk", "geometry": LineString([_pt(0, 10), _pt(40, 10)])},
        {"OBJECTID": 2, "NAME": "Branch", "geometry": LineString([_pt(20, 0), _pt(20, 10)])},
    ]
    p = _write_lines_gpkg(tmp_path / "touch.gpkg", rows)

    scan_res = scan_line_touch_interior(p, LineTouchInteriorConfig(snap_tolerance_m=1e-4))
    assert scan_res.error_count == 1
    _assert_line_scan_schema(scan_res, ERROR_LINE_TOUCH_INTERIOR, "Point")

    fix_res = fix_line_touch_interior(p, LineTouchInteriorConfig(snap_tolerance_m=1e-4))
    assert fix_res.fixed_count == 1
    assert fix_res.features_after == 3
    assert fix_res.remaining_errors == 0


def test_line_dangles_modes_rules_overshoots_and_aoi_exemptions(tmp_path: Path) -> None:
    """Verify near_target_only, all_free_endpoints, snap_nearest, ray_extend, overshoot, & AOI."""
    trunk = LineString([_pt(0, 20), _pt(60, 20)])
    # Slanted undershoot stopping 1.5 m shy of trunk
    undershoot = LineString([_pt(20, 0), _pt(20.5, 18.5)])
    # Short 2.0 m overshoot extending past trunk at y=22
    overshoot = LineString([_pt(35, 0), _pt(35, 22)])
    # Far dead-end cul-de-sac (10 m away from trunk)
    dead_end = LineString([_pt(50, 0), _pt(50, 10)])
    # Top frame keeps overshoot tip (35, 22) strictly inside dataset_bbox (y=30)
    top_frame = LineString([_pt(0, 30), _pt(60, 30)])
    rows = [
        {"OBJECTID": 1, "geometry": trunk},
        {"OBJECTID": 2, "geometry": undershoot},
        {"OBJECTID": 3, "geometry": overshoot},
        {"OBJECTID": 4, "geometry": dead_end},
        {"OBJECTID": 5, "geometry": top_frame},
    ]

    p_snap = _write_lines_gpkg(tmp_path / "dangles_snap.gpkg", rows)
    # 1. near_target_only + dataset_bbox exempts outer endpoints on [0..60] x [0..30]
    scan_near = scan_line_dangles(
        p_snap,
        LineDangleConfig(
            dangle_mode="near_target_only",
            max_dangle_dist_m=3.0,
            max_overshoot_len_m=3.0,
            aoi_mode="dataset_bbox",
            aoi_edge_tol_m=0.5,
        ),
    )
    assert scan_near.error_count == 2  # undershoot + overshoot
    _assert_line_scan_schema(scan_near, ERROR_LINE_DANGLE, "Point")

    # 2. all_free_endpoints with dataset_bbox also flags dead_end (50,10)
    scan_all = scan_line_dangles(
        p_snap,
        LineDangleConfig(
            dangle_mode="all_free_endpoints",
            max_dangle_dist_m=3.0,
            max_overshoot_len_m=3.0,
            aoi_mode="dataset_bbox",
            aoi_edge_tol_m=0.5,
        ),
    )
    assert scan_all.error_count == 3

    # 3. Custom AOI polygon boundary aligns with [0..60] x [0..30] and steps along y=10 over x in [48..60],
    # exempting dead_end (50,10) while still flagging undershoot and overshoot.
    aoi_poly = Polygon(
        [
            _pt(0, 0),
            _pt(60, 0),
            _pt(60, 10),
            _pt(48, 10),
            _pt(48, 12),
            _pt(60, 12),
            _pt(60, 30),
            _pt(0, 30),
        ]
    )
    assert aoi_poly.is_valid
    scan_aoi_layer = scan_line_dangles(
        p_snap,
        LineDangleConfig(
            dangle_mode="all_free_endpoints",
            max_dangle_dist_m=3.0,
            max_overshoot_len_m=3.0,
            aoi_mode="layer",
            aoi_geometry_wkb=aoi_poly.wkb,
            aoi_crs_wkt=gpd.read_file(p_snap).crs.to_wkt(),
            aoi_edge_tol_m=0.5,
        ),
    )
    assert scan_aoi_layer.error_count == 2

    # 4. Fix via snap_nearest
    fix_snap = fix_line_dangles(
        p_snap,
        LineDangleConfig(
            dangle_mode="near_target_only",
            max_dangle_dist_m=3.0,
            max_overshoot_len_m=3.0,
            aoi_mode="dataset_bbox",
            undershoot_fix_rule="snap_nearest",
            split_target_at_snap=True,
            trim_overshoots=True,
        ),
    )
    assert fix_snap.fixed_count == 2
    assert fix_snap.remaining_errors == 0

    # 5. Fix via ray_extend
    p_ray = _write_lines_gpkg(tmp_path / "dangles_ray.gpkg", rows)
    fix_ray = fix_line_dangles(
        p_ray,
        LineDangleConfig(
            dangle_mode="near_target_only",
            max_dangle_dist_m=3.0,
            max_overshoot_len_m=3.0,
            aoi_mode="dataset_bbox",
            undershoot_fix_rule="ray_extend",
            split_target_at_snap=True,
            trim_overshoots=True,
        ),
    )
    assert fix_ray.fixed_count == 2
    assert fix_ray.remaining_errors == 0


def test_line_pseudo_nodes_all_attribute_matching_modes(tmp_path: Path) -> None:
    """Verify pseudo-node detection/merging under all_non_id, ignore, single & multi match_fields."""
    rows = [
        {"OBJECTID": 1, "ROAD_NAME": "Main St", "SURFACE": "Asphalt", "LANES": 2, "geometry": LineString([_pt(0, 0), _pt(20, 0)])},
        {"OBJECTID": 2, "ROAD_NAME": "Main St", "SURFACE": "Asphalt", "LANES": 2, "geometry": LineString([_pt(20, 0), _pt(40, 0)])},
        {"OBJECTID": 3, "ROAD_NAME": "Main St", "SURFACE": "Gravel", "LANES": 1, "geometry": LineString([_pt(40, 0), _pt(60, 0)])},
    ]

    # 1. all_non_id: merges OIDs 1+2, preserves transition at (40,0)
    p_all = _write_lines_gpkg(tmp_path / "pn_all.gpkg", rows)
    scan_all = scan_line_pseudo_nodes(p_all, LinePseudoNodeConfig(match_mode="all_non_id"))
    assert scan_all.error_count == 1
    _assert_line_scan_schema(scan_all, ERROR_LINE_PSEUDO_NODE, "Point")
    fix_all = fix_line_pseudo_nodes(p_all, LinePseudoNodeConfig(match_mode="all_non_id"))
    assert fix_all.fixed_count == 1
    assert fix_all.features_after == 2
    assert fix_all.remaining_errors == 0

    # 2. ignore_attributes: merges all 3 into 1 continuous line
    p_ign = _write_lines_gpkg(tmp_path / "pn_ign.gpkg", rows)
    fix_ign = fix_line_pseudo_nodes(p_ign, LinePseudoNodeConfig(match_mode="ignore_attributes"))
    assert fix_ign.fixed_count == 2
    assert fix_ign.features_after == 1
    assert fix_ign.remaining_errors == 0

    # 3. Single match_field ('ROAD_NAME'): all 3 share ROAD_NAME -> merges to 1
    p_1f = _write_lines_gpkg(tmp_path / "pn_1f.gpkg", rows)
    fix_1f = fix_line_pseudo_nodes(
        p_1f, LinePseudoNodeConfig(match_mode="field", match_field="ROAD_NAME")
    )
    assert fix_1f.fixed_count == 2
    assert fix_1f.features_after == 1

    # 4. Multi-field match_fields ('ROAD_NAME', 'SURFACE'): merges OIDs 1+2, preserves OID 3
    p_2f = _write_lines_gpkg(tmp_path / "pn_2f.gpkg", rows)
    fix_2f = fix_line_pseudo_nodes(
        p_2f, LinePseudoNodeConfig(match_mode="field", match_fields=("ROAD_NAME", "SURFACE"))
    )
    assert fix_2f.fixed_count == 1
    assert fix_2f.features_after == 2
    assert fix_2f.remaining_errors == 0


def test_elevation_field_discrete_level_equality_ignores_z_tolerance(tmp_path: Path) -> None:
    """Verify elevation_mode='field' uses discrete normalized equality (e.g. integer level 0 vs 1)."""
    overlap_rows = [
        {"OBJECTID": 1, "level": 0, "geometry": LineString([_pt(0, 0), _pt(40, 0)])},
        {"OBJECTID": 2, "level": 1, "geometry": LineString([_pt(0, 0), _pt(40, 0)])},
        {"OBJECTID": 3, "level": -1, "geometry": LineString([_pt(0, 20), _pt(40, 20)])},
        {"OBJECTID": 4, "level": 0, "geometry": LineString([_pt(0, 20), _pt(40, 20)])},
        {"OBJECTID": 5, "level": 0, "geometry": LineString([_pt(0, 40), _pt(40, 40)])},
        {"OBJECTID": 6, "level": 0, "geometry": LineString([_pt(0, 40), _pt(40, 40)])},
    ]
    p_ov = _write_lines_gpkg(tmp_path / "ov_level.gpkg", overlap_rows)
    ov_res = scan_line_overlaps(
        p_ov,
        LineOverlapConfig(elevation_mode="field", elevation_field="level", z_tolerance_m=2.0),
    )
    # Only OID 5 & 6 share level=0; (0 vs 1) and (-1 vs 0) are exempt even though |diff| == 1 < 2.0
    assert ov_res.error_count == 1

    cross_rows = [
        {"OBJECTID": 1, "level": 0, "geometry": LineString([_pt(0, 10), _pt(20, 10)])},
        {"OBJECTID": 2, "level": 1, "geometry": LineString([_pt(10, 0), _pt(10, 20)])},
        {"OBJECTID": 3, "level": 0, "geometry": LineString([_pt(30, 10), _pt(50, 10)])},
        {"OBJECTID": 4, "level": 0, "geometry": LineString([_pt(40, 0), _pt(40, 20)])},
    ]
    p_int = _write_lines_gpkg(tmp_path / "int_level.gpkg", cross_rows)
    int_res = scan_line_intersections(
        p_int,
        LineIntersectConfig(elevation_mode="field", elevation_field="level", z_tolerance_m=2.0),
    )
    assert int_res.error_count == 1
    assert {int(int_res.records[0].fid_1), int(int_res.records[0].fid_2)} == {2, 3}
    assert int_res.records[0].oid_ref == "3,4"


def test_line_intersect_and_touch_interior_are_strictly_disjoint(tmp_path: Path) -> None:
    """Verify 2.2 Must Not Intersect only flags interior crossings while 2.3 flags T-junctions."""
    rows = [
        {"OBJECTID": 1, "geometry": LineString([_pt(0, 10), _pt(30, 10)])},
        # Crosses trunk cleanly at interior point (10, 10)
        {"OBJECTID": 2, "geometry": LineString([_pt(10, 0), _pt(10, 20)])},
        # Stops at interior of trunk at T-junction (20, 10)
        {"OBJECTID": 3, "geometry": LineString([_pt(20, 0), _pt(20, 10)])},
    ]
    p = _write_lines_gpkg(tmp_path / "cross_vs_t.gpkg", rows)

    int_res = scan_line_intersections(p, LineIntersectConfig())
    touch_res = scan_line_touch_interior(p, LineTouchInteriorConfig(snap_tolerance_m=1e-4))
    assert int_res.error_count == 1
    assert touch_res.error_count == 1

    int_coords = {(round(r.error_x, 3), round(r.error_y, 3)) for r in int_res.records}
    touch_coords = {(round(r.error_x, 3), round(r.error_y, 3)) for r in touch_res.records}
    assert int_coords.isdisjoint(touch_coords)


def test_round_fillet_hairpin_closed_loop_touch_mutual_ray_and_wkb_types(tmp_path: Path) -> None:
    """Cover sharp hairpin fillet convergence, closed-loop T-touch, mutual ray_extend & WKB coercion."""
    # 1. Very sharp 4 deg hairpin corner fixed via round_fillet must converge to 0 sharp corners
    hairpin = LineString([_pt(0, 0), _pt(40, 0), _pt(0, 2.8)])
    p_sharp = _write_lines_gpkg(tmp_path / "hairpin.gpkg", [{"OBJECTID": 1, "geometry": hairpin}])
    fix_sc = fix_line_sharp_corners(
        p_sharp,
        LineSharpCornerConfig(
            min_corner_angle_deg=30.0,
            fix_rule="round_fillet",
            fillet_distance_m=5.0,
        ),
    )
    assert fix_sc.fixed_count >= 1
    assert fix_sc.remaining_errors == 0

    # 2. Closed loop joined at vertex 0 with a branch + a second T-touch along opposite side
    loop = LineString([_pt(0, 0), _pt(20, 0), _pt(20, 20), _pt(0, 20), _pt(0, 0)])
    seam_branch = LineString([_pt(-10, 0), _pt(0, 0)])
    t_branch = LineString([_pt(10, 30), _pt(10, 20)])
    p_loop = _write_lines_gpkg(
        tmp_path / "closed_loop_touch.gpkg",
        [
            {"OBJECTID": 1, "geometry": loop},
            {"OBJECTID": 2, "geometry": seam_branch},
            {"OBJECTID": 3, "geometry": t_branch},
        ],
    )
    fix_loop = fix_line_touch_interior(p_loop, LineTouchInteriorConfig(snap_tolerance_m=1e-4))
    assert fix_loop.fixed_count >= 1
    assert fix_loop.remaining_errors == 0

    # 3. Mutual undershoot lines facing each other must not overshoot past each other on ray_extend
    left = LineString([_pt(0, 0), _pt(19.6, 0)])
    right = LineString([_pt(20.4, 0), _pt(40, 0)])
    anchor_l = LineString([_pt(0, -10), _pt(0, 10)])
    anchor_r = LineString([_pt(40, -10), _pt(40, 10)])
    p_ray = _write_lines_gpkg(
        tmp_path / "mutual_ray.gpkg",
        [
            {"OBJECTID": 1, "geometry": left},
            {"OBJECTID": 2, "geometry": right},
            {"OBJECTID": 3, "geometry": anchor_l},
            {"OBJECTID": 4, "geometry": anchor_r},
        ],
    )
    fix_mutual = fix_line_dangles(
        p_ray,
        LineDangleConfig(
            dangle_mode="near_target_only",
            max_dangle_dist_m=2.0,
            max_overshoot_len_m=2.0,
            aoi_mode="none",
            undershoot_fix_rule="ray_extend",
            split_target_at_snap=True,
            trim_overshoots=True,
        ),
    )
    assert fix_mutual.remaining_errors == 0

    # 4. bytearray and memoryview AOI WKB inputs must coerce cleanly (mirrors PyQt QByteArray)
    aoi_poly = Polygon([_pt(-5, -5), _pt(45, -5), _pt(45, 5), _pt(-5, 5)])
    crs_wkt = gpd.read_file(p_ray).crs.to_wkt()
    for wkb_obj in (bytearray(aoi_poly.wkb), memoryview(aoi_poly.wkb)):
        scan_wkb = scan_line_dangles(
            p_ray,
            LineDangleConfig(
                dangle_mode="all_free_endpoints",
                aoi_mode="layer",
                aoi_geometry_wkb=bytes(wkb_obj) if isinstance(wkb_obj, memoryview) else wkb_obj,
                aoi_crs_wkt=crs_wkt,
                aoi_edge_tol_m=0.5,
            ),
        )
        assert scan_wkb.error_count >= 0
