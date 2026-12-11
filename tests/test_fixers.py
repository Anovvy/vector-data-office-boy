"""Unit and integration tests for automated topology repair and in-place overwriting."""

from __future__ import annotations

import shutil
from pathlib import Path

import geopandas as gpd
import pytest
from shapely import ops
from shapely.errors import GEOSException
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon, box

import vector_data_office_boy.core.geom_backend as geom_backend_mod
from tests.conftest import BENCHMARK_SHP, compute_sha256, temp_vector_data_test_shp
from vector_data_office_boy.core import (
    GapConfig,
    OverlapConfig,
    SelfIntersectionConfig,
    SliverConfig,
    fix_internal_gaps,
    fix_overlaps,
    fix_ring_self_intersections,
    fix_slivers,
    safe_difference,
    safe_intersection,
    safe_make_valid,
    safe_unary_union,
    scan_internal_gaps,
    scan_overlaps,
    scan_ring_self_intersections,
    scan_slivers,
)


def _copy_shp_set(src_shp: Path, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    stem = src_shp.stem
    for file_path in sorted(src_shp.parent.glob(f"{stem}.*")):
        if file_path.name.lower().endswith((".sr.lock", ".lck")):
            continue
        shutil.copy2(file_path, dest_dir / file_path.name)
    return dest_dir / src_shp.name


def _union_exterior_polygons(gdf: gpd.GeoDataFrame) -> list[Polygon]:
    valid_geoms = [
        g if g.is_valid else safe_make_valid(g)
        for g in gdf.geometry
        if g is not None and not g.is_empty
    ]
    union_geom = ops.unary_union([g for g in valid_geoms if not g.is_empty])
    if union_geom.geom_type == "Polygon":
        return [Polygon(union_geom.exterior)]
    if union_geom.geom_type == "MultiPolygon":
        return [Polygon(p.exterior) for p in union_geom.geoms]
    return [
        Polygon(sub.exterior)
        for sub in union_geom.geoms
        if sub.geom_type == "Polygon"
    ]


def test_fix_ring_self_intersections_repairs_bowtie_and_spikes(
    synthetic_topology_shp: Path,
    tmp_path: Path,
) -> None:
    """Verify ring self-intersections and spikes are repaired and spike toggle works."""
    shp_with_spikes = _copy_shp_set(synthetic_topology_shp, tmp_path / "si_with_spikes")
    res = fix_ring_self_intersections(shp_with_spikes, SelfIntersectionConfig(detect_spikes=True))
    assert res.fixed_count == 2
    assert res.remaining_errors == 0
    assert res.features_before == 15
    assert res.features_after == 15

    gdf_fixed = gpd.read_file(shp_with_spikes)
    assert bool(gdf_fixed.geometry.iloc[0].is_valid)
    assert float(gdf_fixed.geometry.iloc[1].area) == pytest.approx(3600.0, abs=1e-2)

    shp_no_spikes = _copy_shp_set(synthetic_topology_shp, tmp_path / "si_no_spikes")
    res_no_spikes = fix_ring_self_intersections(
        shp_no_spikes,
        SelfIntersectionConfig(detect_spikes=False),
    )
    assert res_no_spikes.fixed_count == 1
    assert res_no_spikes.remaining_errors == 0
    assert scan_ring_self_intersections(shp_no_spikes, SelfIntersectionConfig(detect_spikes=True)).error_count == 1


def test_fix_overlaps_all_three_rules(synthetic_topology_shp: Path, tmp_path: Path) -> None:
    """Verify cut_hole_in_host, subtract_from_larger, and keep_lower_fid behaviors."""
    # 1. Option A default: cut_hole_in_host keeps all 15 features and carves hole in host
    shp_hole = _copy_shp_set(synthetic_topology_shp, tmp_path / "ov_hole")
    res_hole = fix_overlaps(shp_hole, OverlapConfig(overlap_rule="cut_hole_in_host"))
    assert res_hole.remaining_errors == 0
    assert res_hole.features_before == 15
    assert res_hole.features_after == 15

    gdf_hole = gpd.read_file(shp_hole)
    host_geom = gdf_hole.loc[gdf_hole["OBJECTID"] == 5, "geometry"].iloc[0]
    enclave_geom = gdf_hole.loc[gdf_hole["OBJECTID"] == 6, "geometry"].iloc[0]
    assert len(host_geom.interiors) == 1
    assert float(host_geom.area) == pytest.approx(10000.0 - 625.0, abs=1e-2)
    assert float(enclave_geom.area) == pytest.approx(625.0, abs=1e-2)

    # 2. subtract_from_larger trims larger partial polygon (OID 3: 2500 -> 2000) and host
    shp_larger = _copy_shp_set(synthetic_topology_shp, tmp_path / "ov_larger")
    res_larger = fix_overlaps(shp_larger, OverlapConfig(overlap_rule="subtract_from_larger"))
    assert res_larger.remaining_errors == 0
    assert res_larger.features_after == 15

    gdf_larger = gpd.read_file(shp_larger)
    oid3_area = float(gdf_larger.loc[gdf_larger["OBJECTID"] == 3, "geometry"].iloc[0].area)
    oid4_area = float(gdf_larger.loc[gdf_larger["OBJECTID"] == 4, "geometry"].iloc[0].area)
    assert oid3_area == pytest.approx(2000.0, abs=1e-2)
    assert oid4_area == pytest.approx(2000.0, abs=1e-2)

    # 3. keep_lower_fid keeps OID 3 (2500 m2), trims OID 4 (1500 m2), and deletes contained OID 6
    shp_lower = _copy_shp_set(synthetic_topology_shp, tmp_path / "ov_lower")
    res_lower = fix_overlaps(shp_lower, OverlapConfig(overlap_rule="keep_lower_fid"))
    assert res_lower.remaining_errors == 0
    assert res_lower.features_after == 14

    gdf_lower = gpd.read_file(shp_lower)
    assert 6 not in set(gdf_lower["OBJECTID"])
    oid3_low_area = float(gdf_lower.loc[gdf_lower["OBJECTID"] == 3, "geometry"].iloc[0].area)
    oid4_low_area = float(gdf_lower.loc[gdf_lower["OBJECTID"] == 4, "geometry"].iloc[0].area)
    assert oid3_low_area == pytest.approx(2500.0, abs=1e-2)
    assert oid4_low_area == pytest.approx(1500.0, abs=1e-2)


@pytest.mark.parametrize(
    ("merge_rule", "expected_grown_oid", "expected_area"),
    [
        ("longest_shared_boundary", 7, 6800.0),
        ("largest_neighbor_area", 7, 6800.0),
        ("smallest_neighbor_area", 9, 1600.0),
    ],
)
def test_fix_internal_gaps_rules_and_outer_boundary_preservation(
    synthetic_topology_shp: Path,
    tmp_path: Path,
    merge_rule: str,
    expected_grown_oid: int,
    expected_area: float,
) -> None:
    """Verify gap merge rules and strict outer dataset boundary preservation."""
    shp_gap = _copy_shp_set(synthetic_topology_shp, tmp_path / f"gap_{merge_rule}")
    before_gdf = gpd.read_file(shp_gap)
    before_exteriors = ops.unary_union(_union_exterior_polygons(before_gdf))

    res = fix_internal_gaps(shp_gap, GapConfig(merge_rule=merge_rule))
    assert res.fixed_count == 1
    assert res.remaining_errors == 0
    assert res.features_before == 15
    assert res.features_after == 15

    after_gdf = gpd.read_file(shp_gap)
    after_exteriors = ops.unary_union(_union_exterior_polygons(after_gdf))
    assert before_exteriors.symmetric_difference(after_exteriors).area < 1e-6

    grown_area = float(
        after_gdf.loc[after_gdf["OBJECTID"] == expected_grown_oid, "geometry"].iloc[0].area
    )
    assert grown_area == pytest.approx(expected_area, abs=1e-2)


@pytest.mark.parametrize(
    ("merge_rule", "expected_winner_oid"),
    [
        ("longest_shared_boundary", 2),  # 4 m shared edge with Pertanian (3000 m2)
        ("largest_neighbor_area", 1),    # 10,000 m2 Hutan (2 m shared edge)
        ("same_attribute_class", 3),     # Matching TEMA=Permukiman, JENIS=Perkotaan (1000 m2)
    ],
)
def test_fix_slivers_merge_rules_differentiation(
    tmp_path: Path,
    merge_rule: str,
    expected_winner_oid: int,
) -> None:
    """Verify longest_shared_boundary, largest_neighbor_area, and same_attribute_class rules."""
    sliver_shp = tmp_path / f"sliver_rules_{merge_rule}.shp"
    # Central 8 m2 sliver [10..12] x [10..14] (width=2, height=4 -> top/bottom=2m, left=4m, right=1m)
    rows = [
        {
            "OBJECTID": 1,
            "TEMA": "Hutan",
            "JENIS": "Hutan Lindung",
            "geometry": box(680010.0, 9300014.0, 680110.0, 9300114.0),  # 10,000 m2, shares 2m bottom
        },
        {
            "OBJECTID": 2,
            "TEMA": "Pertanian",
            "JENIS": "Sawah",
            "geometry": box(679960.0, 9300010.0, 680010.0, 9300070.0),  # 3,000 m2, shares 4m left
        },
        {
            "OBJECTID": 3,
            "TEMA": "Permukiman",
            "JENIS": "Perkotaan",
            "geometry": box(680012.0, 9300013.0, 680037.0, 9300053.0),  # 1,000 m2, shares 1m right
        },
        {
            "OBJECTID": 4,
            "TEMA": "Permukiman",
            "JENIS": "Perkotaan",
            "geometry": box(680010.0, 9300010.0, 680012.0, 9300014.0),  # 8 m2 micro-sliver
        },
    ]
    gpd.GeoDataFrame(rows, crs="EPSG:32748").to_file(sliver_shp, driver="ESRI Shapefile")

    before_areas = {
        row["OBJECTID"]: float(row["geometry"].area)
        for row in rows
    }
    res = fix_slivers(sliver_shp, SliverConfig(merge_rule=merge_rule))
    assert res.fixed_count == 1
    assert res.remaining_errors == 0
    assert res.features_after == 3

    after_gdf = gpd.read_file(sliver_shp)
    winner_area = float(
        after_gdf.loc[after_gdf["OBJECTID"] == expected_winner_oid, "geometry"].iloc[0].area
    )
    assert winner_area == pytest.approx(before_areas[expected_winner_oid] + 8.0, abs=1e-2)


def test_full_sequential_workflow_on_synthetic_and_benchmark_copy(
    synthetic_topology_shp: Path,
    tmp_path: Path,
) -> None:
    """Run SI -> OV -> GAP -> SLIV on synthetic data and isolated benchmark copy."""
    # Part 1: Synthetic dataset end-to-end
    syn_copy = _copy_shp_set(synthetic_topology_shp, tmp_path / "syn_full")
    for fix_fn in (
        fix_ring_self_intersections,
        fix_overlaps,
        fix_internal_gaps,
        fix_slivers,
    ):
        fix_res = fix_fn(syn_copy)
        assert fix_res.remaining_errors == 0

    assert scan_ring_self_intersections(syn_copy).error_count == 0
    assert scan_overlaps(syn_copy).error_count == 0
    assert scan_internal_gaps(syn_copy).error_count == 0
    assert scan_slivers(syn_copy).error_count == 0

    # Part 2: Benchmark dataset copy end-to-end + outer boundary + attribute recalculation
    before_hash = compute_sha256(BENCHMARK_SHP)
    bench_copy = temp_vector_data_test_shp(tmp_path / "bench_full")

    res_si = fix_ring_self_intersections(bench_copy)
    assert res_si.remaining_errors == 0
    assert res_si.features_before == 996
    assert res_si.features_after == 996

    res_ov = fix_overlaps(bench_copy)
    assert res_ov.remaining_errors == 0
    assert res_ov.features_after == 996

    before_gap_gdf = gpd.read_file(bench_copy)
    before_gap_ext = ops.unary_union(_union_exterior_polygons(before_gap_gdf))
    res_gap = fix_internal_gaps(bench_copy)
    assert res_gap.remaining_errors == 0
    after_gap_gdf = gpd.read_file(bench_copy)
    after_gap_ext = ops.unary_union(_union_exterior_polygons(after_gap_gdf))
    assert before_gap_ext.symmetric_difference(after_gap_ext).area < 1e-4

    res_sliv = fix_slivers(bench_copy)
    assert res_sliv.remaining_errors == 0
    assert res_sliv.features_after == 984

    assert scan_ring_self_intersections(bench_copy).error_count == 0
    assert scan_overlaps(bench_copy).error_count == 0
    assert scan_internal_gaps(bench_copy).error_count == 0
    assert scan_slivers(bench_copy).error_count == 0

    final_gdf = gpd.read_file(bench_copy)
    assert len(final_gdf) == 984
    for _, row in final_gdf.head(50).iterrows():
        geom_area = float(row.geometry.area)
        geom_len = float(row.geometry.length)
        assert float(row["Shape_Area"]) == pytest.approx(geom_area, rel=1e-4, abs=1e-3)
        assert float(row["Shape_Le_1"]) == pytest.approx(geom_len, rel=1e-4, abs=1e-3)
        assert float(row["LUAS_HA"]) == pytest.approx(round(geom_area / 10000.0, 4), abs=1e-4)

    assert compute_sha256(BENCHMARK_SHP) == before_hash


def test_recalc_attributes_false_preserves_original_values(
    synthetic_topology_shp: Path,
    tmp_path: Path,
) -> None:
    """Verify recalc_attributes=False leaves LUAS_HA, Shape_Area, and Shape_Le_1 unchanged."""
    syn_copy = _copy_shp_set(synthetic_topology_shp, tmp_path / "no_recalc")
    before_gdf = gpd.read_file(syn_copy)
    orig_oid7_area = float(before_gdf.loc[before_gdf["OBJECTID"] == 7, "Shape_Area"].iloc[0])

    fix_internal_gaps(syn_copy, GapConfig(recalc_attributes=False))
    after_gdf = gpd.read_file(syn_copy)
    after_oid7 = after_gdf.loc[after_gdf["OBJECTID"] == 7].iloc[0]

    assert float(after_oid7.geometry.area) == pytest.approx(6800.0, abs=1e-2)
    assert float(after_oid7["Shape_Area"]) == pytest.approx(orig_oid7_area, abs=1e-6)


def test_safe_overlay_helpers_recover_from_geos_exceptions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify safe_intersection, safe_difference, and safe_unary_union survive GEOSException."""
    poly_a = box(0.0, 0.0, 10.0, 10.0)
    poly_b = box(5.0, 0.0, 15.0, 10.0)
    assert safe_intersection(poly_a, poly_b).area == pytest.approx(50.0, abs=1e-6)
    assert safe_difference(poly_a, poly_b).area == pytest.approx(50.0, abs=1e-6)
    assert safe_unary_union([poly_a, poly_b]).area == pytest.approx(150.0, abs=1e-6)

    # Linear family preservation during repair and overlay
    line_a = LineString([(0.0, 0.0), (10.0, 0.0)])
    line_b = LineString([(4.0, 0.0), (12.0, 0.0)])
    line_inter = safe_intersection(line_a, line_b)
    assert line_inter.length == pytest.approx(6.0, abs=1e-6)

    # Bowtie self-intersecting polygon repaired cleanly by overlay helpers
    bowtie = Polygon([(0.0, 0.0), (10.0, 10.0), (10.0, 0.0), (0.0, 10.0), (0.0, 0.0)])
    assert not bowtie.is_valid
    assert safe_intersection(bowtie, box(0.0, 0.0, 10.0, 10.0)).area == pytest.approx(50.0, abs=1e-6)
    assert safe_difference(box(0.0, 0.0, 10.0, 10.0), bowtie).area == pytest.approx(50.0, abs=1e-6)

    # Pairwise recovery stages: raw fail -> repair fail -> set_precision grid recovery
    attempts = {"count": 0}

    def flaky_intersection(a, b):
        attempts["count"] += 1
        if attempts["count"] <= 2:
            raise GEOSException("TopologyException: side location conflict at 612345.12 9334567.89")
        return a.intersection(b)

    recovered_pair = geom_backend_mod._run_pairwise_overlay(
        op_fn=flaky_intersection,
        geom_a=poly_a,
        geom_b=poly_b,
        grid_sizes=(1e-6, 1e-4),
    )
    assert attempts["count"] == 3
    assert recovered_pair.area == pytest.approx(50.0, abs=1e-4)

    # safe_unary_union fallback when initial unary_union raises GEOSException
    real_unary_union = ops.unary_union
    union_calls = {"count": 0}

    def flaky_union(geoms):
        union_calls["count"] += 1
        if union_calls["count"] <= 2:
            raise GEOSException("TopologyException: side location conflict during union")
        return real_unary_union(geoms)

    monkeypatch.setattr(geom_backend_mod.ops, "unary_union", flaky_union)
    merged = safe_unary_union([poly_a, poly_b])
    assert union_calls["count"] == 3
    assert merged.area == pytest.approx(150.0, abs=1e-4)

    # End-to-end fix_overlaps on an overlapping shapefile with an invalid ring
    monkeypatch.undo()
    overlap_shp = tmp_path / "bowtie_overlap.shp"
    gdf = gpd.GeoDataFrame(
        {"OBJECTID": [1, 2]},
        geometry=[bowtie, box(2.0, 0.0, 12.0, 10.0)],
        crs="EPSG:32748",
    )
    gdf.to_file(overlap_shp)
    res = fix_overlaps(overlap_shp, OverlapConfig())
    assert res.remaining_errors == 0


def test_safe_overlay_helpers_propagate_exhausted_geos_exceptions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify overlay helpers stay fail-closed on exhausted GEOSException and keep empty checks."""
    poly_a = box(0.0, 0.0, 10.0, 10.0)
    poly_b = box(5.0, 0.0, 15.0, 10.0)
    empty_poly = Polygon()

    # Genuine empty operands preserve exact empty / left semantics
    assert safe_intersection(poly_a, empty_poly).is_empty
    diff_unchanged = safe_difference(poly_a, empty_poly)
    assert diff_unchanged.equals(poly_a)

    # Pairwise overlay must raise GEOSException when all recovery stages are exhausted
    def always_fail_overlay(_a, _b):
        raise GEOSException("TopologyException: side location conflict unrecoverable")

    with pytest.raises(GEOSException, match="side location conflict"):
        geom_backend_mod._run_pairwise_overlay(
            op_fn=always_fail_overlay,
            geom_a=poly_a,
            geom_b=poly_b,
            grid_sizes=(1e-6, 1e-4),
        )

    # Unary union must raise GEOSException rather than returning a partial or skipped union
    def always_fail_union(_geoms):
        raise GEOSException("TopologyException: side location conflict in unary_union")

    monkeypatch.setattr(geom_backend_mod.ops, "unary_union", always_fail_union)
    with pytest.raises(GEOSException, match="unary_union"):
        safe_unary_union([poly_a, poly_b])
    with pytest.raises(GEOSException, match="unary_union"):
        safe_unary_union([poly_a])


def test_component_preservation_repair_rejection_and_bounded_balanced_union(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify multipart survival, repair-emptiness rejection, 3-input failure, and balanced cap."""
    # 1. Multipart component collapse guard: 4e-7 segment collapses at 1e-6 but survives at 1e-8
    short_seg = LineString([(0.0, 0.0), (4e-7, 0.0)])
    long_seg = LineString([(1.0, 0.0), (2.0, 0.0)])
    multi_line = MultiLineString([short_seg, long_seg])

    assert geom_backend_mod._quantize_preserving_components(multi_line, 1e-6) is None
    kept = geom_backend_mod._quantize_preserving_components(multi_line, 1e-8)
    assert kept is not None
    assert len(geom_backend_mod._iter_atomic_parts(kept)) == 2

    # When an accumulator holds an earlier union (short_seg + long_seg), coarse 1e-6 must be skipped
    observed_parts: list[int] = []

    def track_preserving(a, _b):
        if len(observed_parts) < 2:
            observed_parts.append(len(geom_backend_mod._iter_atomic_parts(a)))
            raise GEOSException("TopologyException: need precision retry")
        observed_parts.append(len(geom_backend_mod._iter_atomic_parts(a)))
        return a.intersection(LineString([(0.0, 0.0), (3.0, 0.0)]))

    out_multi = geom_backend_mod._run_pairwise_overlay(
        op_fn=track_preserving,
        geom_a=multi_line,
        geom_b=LineString([(0.0, 0.0), (3.0, 0.0)]),
        grid_sizes=(1e-6, 1e-8),
    )
    assert observed_parts[-1] == 2
    assert out_multi.length == pytest.approx(1.0 + 4e-7, abs=1e-9)

    # 2. Repair-induced emptiness must not return left operand unchanged or drop union operand
    poly_a = box(0.0, 0.0, 10.0, 10.0)
    poly_b = box(2.0, 2.0, 8.0, 8.0)
    real_repair = geom_backend_mod._repair_for_overlay

    monkeypatch.setattr(
        geom_backend_mod,
        "_repair_for_overlay",
        lambda g: Polygon() if g.equals(poly_b) else real_repair(g),
    )
    with pytest.raises(GEOSException, match="difference repair empty"):
        geom_backend_mod._run_pairwise_overlay(
            op_fn=lambda _a, _b: (_ for _ in ()).throw(GEOSException("difference repair empty")),
            geom_a=poly_a,
            geom_b=poly_b,
            grid_sizes=(1e-6,),
        )

    real_unary_union = ops.unary_union

    def drop_test_union(geoms):
        items = list(geoms)
        # Fail if both operands are present so repair/grid paths are exercised; fail if B dropped
        if len(items) == 1:
            raise AssertionError("safe_unary_union dropped an operand after repair emptied it")
        raise GEOSException("TopologyException: cannot merge invalid polygon")

    monkeypatch.setattr(geom_backend_mod.ops, "unary_union", drop_test_union)
    with pytest.raises(GEOSException, match="cannot merge"):
        safe_unary_union([poly_a, poly_b])
    monkeypatch.undo()

    # 3. Three disjoint inputs: [C, A, B] splits to [C] + [A, B], A+B merges, final C+(A+B) fails
    box_a = box(0.0, 0.0, 1.0, 1.0)
    box_b = box(5.0, 0.0, 6.0, 1.0)
    box_c = box(10.0, 0.0, 11.0, 1.0)
    ab_merged = {"ok": False}
    final_merge_attempted = {"ok": False}

    def fail_on_c_union(geoms):
        items = list(geoms)
        if len(items) >= 3:
            raise GEOSException("TopologyException: bulk union failed")
        if len(items) == 2 and all(float(g.bounds[2]) < 9.5 for g in items):
            ab_merged["ok"] = True
            return real_unary_union(items)
        if len(items) == 2 and any(float(g.bounds[2]) > 9.5 for g in items):
            if ab_merged["ok"]:
                final_merge_attempted["ok"] = True
            raise GEOSException("TopologyException: third component failed")
        return real_unary_union(items)

    monkeypatch.setattr(geom_backend_mod.ops, "unary_union", fail_on_c_union)
    with pytest.raises(GEOSException, match="third component failed"):
        safe_unary_union([box_c, box_a, box_b], grid_sizes=(1e-6,))
    assert ab_merged["ok"]
    assert final_merge_attempted["ok"]

    # Also verify accumulator formed by (short_seg + long_seg) rejects coarse 1e-6 when merging box_c
    acc_pair = safe_unary_union([short_seg, long_seg])

    def fail_first_pair_union(geoms):
        items = list(geoms)
        if any(len(geom_backend_mod._iter_atomic_parts(g)) == 2 for g in items) and len(items) == 2:
            # First call is unquantized accumulator -> raise; coarse 1e-6 would drop short_seg
            if min(g.length for g in items) > 0.0 and any(
                min(p.length for p in geom_backend_mod._iter_atomic_parts(g)) < 1e-6
                for g in items
            ):
                if getattr(fail_first_pair_union, "calls", 0) == 0:
                    fail_first_pair_union.calls = 1
                    raise GEOSException("TopologyException: retry pair")
        return real_unary_union(items)

    fail_first_pair_union.calls = 0
    monkeypatch.setattr(geom_backend_mod.ops, "unary_union", fail_first_pair_union)
    merged_acc = geom_backend_mod._union_pair_with_grid(
        acc_pair, LineString([(5.0, 0.0), (6.0, 0.0)]), grid_sizes=(1e-6, 1e-8)
    )
    assert len(geom_backend_mod._iter_atomic_parts(merged_acc)) == 3
    monkeypatch.undo()

    # 4. Bounded balanced divide-and-conquer fallback succeeds when bulk >32 fails, and enforces cap
    boxes_64 = [box(float(i * 2), 0.0, float(i * 2 + 1), 1.0) for i in range(64)]
    slice_calls = {"count": 0}

    def fail_large_bulk_union(geoms):
        items = list(geoms)
        slice_calls["count"] += 1
        if len(items) > 32:
            raise GEOSException("TopologyException: bulk batch too large")
        return real_unary_union(items)

    monkeypatch.setattr(geom_backend_mod.ops, "unary_union", fail_large_bulk_union)
    bal_result = safe_unary_union(boxes_64, grid_sizes=(1e-6,))
    assert bal_result.area == pytest.approx(64.0, abs=1e-6)
    assert slice_calls["count"] < 20  # O(log N) splits instead of O(N^2) fold

    with pytest.raises(GEOSException, match="cap"):
        geom_backend_mod._balanced_unary_union(
            boxes_64,
            grid_sizes=(1e-6,),
            last_exc=GEOSException("TopologyException: cap exceeded"),
            max_ops=2,
        )

    # 5. Buffer(0) whole-geometry island erasure rejection & multipart NaN repair rejection
    bad_hole_poly = Polygon(
        [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (0.0, 0.0)],
        [[(8.0, -4.0), (15.0, -4.0), (15.0, 7.0), (8.0, 7.0), (8.0, -4.0)]],
    )
    island_poly = box(11.0, 1.0, 12.0, 2.0)
    mp_island = MultiPolygon([bad_hole_poly, island_poly])
    assert geom_backend_mod._buffer_zero_preserving_components(mp_island) is None

    nan_ring_poly = Polygon(
        [(10.0, 0.0), (11.0, 0.0), (12.0, float("nan")), (12.0, 0.0), (10.0, 0.0)]
    )
    mp_nan = MultiPolygon([box(0.0, 0.0, 1.0, 1.0), nan_ring_poly])
    assert geom_backend_mod._repair_preserving_components(mp_nan) is None

    # 6. Difference gate rejects snapped erasure of disjoint part & uncovered host polygon
    winner_line = LineString([(0.0, 0.0), (2.0, 0.0)])
    loser_multi = MultiLineString(
        [
            [(0.0, 0.0), (1.0, 0.0)],
            [(0.0, 4e-9), (2.0, 4e-9)],
        ]
    )
    diff_calls = {"count": 0}

    def flaky_snappable_diff(a, b):
        diff_calls["count"] += 1
        if diff_calls["count"] <= 2:
            raise GEOSException("TopologyException: side location conflict in diff")
        return a.difference(b)

    with pytest.raises(GEOSException, match="side location conflict"):
        geom_backend_mod._run_pairwise_overlay(
            op_fn=flaky_snappable_diff,
            geom_a=loser_multi,
            geom_b=winner_line,
            grid_sizes=(1e-8,),
            approx_validator=lambda cand, tol: geom_backend_mod._difference_preserves_uncovered(
                loser_multi, winner_line, cand, tol
            ),
        )

    # Genuine complete duplicate accepts empty difference even under approx_validator
    dup_a = LineString([(0.0, 0.0), (2.0, 0.0)])
    dup_b = LineString([(0.0, 0.0), (2.0, 0.0)])
    dup_calls = {"count": 0}

    def flaky_dup_diff(a, b):
        dup_calls["count"] += 1
        if dup_calls["count"] <= 2:
            raise GEOSException("TopologyException: side location conflict on duplicate")
        return a.difference(b)

    dup_out = geom_backend_mod._run_pairwise_overlay(
        op_fn=flaky_dup_diff,
        geom_a=dup_a,
        geom_b=dup_b,
        grid_sizes=(1e-8,),
        approx_validator=lambda cand, tol: geom_backend_mod._difference_preserves_uncovered(
            dup_a, dup_b, cand, tol
        ),
    )
    assert dup_out.is_empty

    # Contained polygon host with narrow uncovered strip (not covered by contained poly) must reject empty
    host_poly = box(0.0, 0.0, 10.0, 10.0)
    inner_poly = box(0.0, 0.0, 10.0 - 4e-9, 10.0)
    assert not geom_backend_mod._difference_preserves_uncovered(
        host_poly, inner_poly, Polygon(), 1e-8
    )

    # 7. Partial island truncation under buffer(0), Shapely 2.0 make_valid fallback, and valid fast path
    island_tall = box(11.0, 1.0, 12.0, 8.0)
    assert (
        geom_backend_mod._buffer_zero_preserving_components(
            MultiPolygon([bad_hole_poly, island_tall])
        )
        is None
    )

    valid_mp = MultiPolygon([box(0.0, 0.0, 1.0, 1.0), box(5.0, 0.0, 6.0, 1.0)])
    with monkeypatch.context() as mp_ctx:
        mp_ctx.setattr(
            geom_backend_mod,
            "_preserves_member_coverage",
            lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("fast path bypassed")),
        )
        assert geom_backend_mod._repair_preserving_components(valid_mp).equals(valid_mp)

    def compat_failing_make_valid(geom_in, **kwargs):
        if "method" in kwargs:
            raise TypeError("unexpected keyword argument 'method'")
        raise GEOSException("TopologyException: compat make_valid failed")

    with monkeypatch.context() as mp_ctx:
        mp_ctx.setattr(geom_backend_mod.shapely, "make_valid", compat_failing_make_valid)
        assert geom_backend_mod._repair_preserving_components(nan_ring_poly) is None
        bad_line = LineString([(0.0, 0.0), (1.0, float("nan")), (2.0, 0.0)])
        assert geom_backend_mod._repair_preserving_components(bad_line) is None
