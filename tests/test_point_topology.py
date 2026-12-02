"""Unit and integration tests for Point Topology scanning and repair."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import geopandas as gpd
import pytest
import shapely
from shapely.geometry import MultiPoint, Point

from vector_data_office_boy.core import (
    ERROR_POINT_DUPLICATE,
    ERROR_POINT_MULTIPART,
    POINT_ERROR_LAYER_NAMES,
    POINT_SCAN_ATTRIBUTE_FIELDS,
    PointDuplicateConfig,
    PointMultipartConfig,
    fix_point_duplicates,
    fix_point_multiparts,
    scan_point_duplicates,
    scan_point_multiparts,
)
from vector_data_office_boy.core.geom_backend import HAS_QGIS


@pytest.fixture(scope="module")
def qgis_app() -> Iterator[object]:
    """Initialize a headless QgsApplication once per module when PyQGIS is available."""
    if not HAS_QGIS:
        yield None
        return

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from qgis.core import QgsApplication

    existing = QgsApplication.instance()
    if existing is not None:
        yield existing
        return

    app = QgsApplication([], False)
    app.initQgis()
    yield app
    app.exitQgis()


def _create_mall_poi_gpkg(path: Path) -> Path:
    """Create stacked multi-story POI dataset in EPSG:32748 for matching-mode tests."""
    p_mall = Point(680000.0, 9300000.0)
    p_other = Point(680100.0, 9300000.0)
    rows = [
        # Exact duplicate pair on Floor 1, Unit A
        {"OBJECTID": 1, "NAME": "CoffeeHub", "FLOOR": "1", "UNIT": "A", "CATEGORY": "Cafe", "geometry": p_mall},
        {"OBJECTID": 2, "NAME": "CoffeeHub", "FLOOR": "1", "UNIT": "A", "CATEGORY": "Cafe", "geometry": p_mall},
        # Same NAME, different FLOOR and UNIT
        {"OBJECTID": 3, "NAME": "CoffeeHub", "FLOOR": "2", "UNIT": "B", "CATEGORY": "Cafe", "geometry": p_mall},
        # Same NAME & FLOOR, different UNIT
        {"OBJECTID": 4, "NAME": "CoffeeHub", "FLOOR": "2", "UNIT": "C", "CATEGORY": "Cafe", "geometry": p_mall},
        # Completely different POI stacked in same mall footprint
        {"OBJECTID": 5, "NAME": "BookCorner", "FLOOR": "3", "UNIT": "D", "CATEGORY": "Retail", "geometry": p_mall},
        # Distant non-duplicate point
        {"OBJECTID": 6, "NAME": "CoffeeHub", "FLOOR": "1", "UNIT": "A", "CATEGORY": "Cafe", "geometry": p_other},
    ]
    gpd.GeoDataFrame(rows, crs="EPSG:32748").to_file(path, driver="GPKG", layer="mall_pois")
    return path


def _assert_point_scan_schema(records: list[object], expected_type: str) -> None:
    expected_10 = (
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
    assert POINT_SCAN_ATTRIBUTE_FIELDS == expected_10
    for idx, rec in enumerate(records, start=1):
        assert rec.error_id == idx
        assert rec.error_type == expected_type
        assert rec.cluster_sz >= 2
        attrs = rec.to_attributes(POINT_SCAN_ATTRIBUTE_FIELDS)
        assert len(attrs) == 10
        geom = shapely.from_wkb(rec.geometry_wkb)
        assert geom.geom_type == "Point"


def test_scan_point_duplicates_attribute_matching_modes(tmp_path: Path) -> None:
    """Verify all_non_id, ignore_attributes, single match_field, and 1/2/3 match_fields."""
    gpkg_path = _create_mall_poi_gpkg(tmp_path / "mall.gpkg")

    # 1. Default all_non_id protects stacked POIs with distinct FLOOR/UNIT/NAME
    res_all = scan_point_duplicates(gpkg_path, PointDuplicateConfig(match_mode="all_non_id"))
    assert res_all.error_type == ERROR_POINT_DUPLICATE
    assert res_all.layer_name == POINT_ERROR_LAYER_NAMES[ERROR_POINT_DUPLICATE]
    assert res_all.attribute_fields == POINT_SCAN_ATTRIBUTE_FIELDS
    assert res_all.error_count == 1
    assert res_all.records[0].cluster_sz == 2
    _assert_point_scan_schema(res_all.records, ERROR_POINT_DUPLICATE)

    # 2. ignore_attributes collapses all 5 stacked mall POIs into 1 spatial cluster
    res_ignore = scan_point_duplicates(
        gpkg_path, PointDuplicateConfig(match_mode="ignore_attributes")
    )
    assert res_ignore.error_count == 1
    assert res_ignore.records[0].cluster_sz == 5

    # 3. Single match_field ('NAME') groups all 4 CoffeeHub records
    res_single = scan_point_duplicates(
        gpkg_path, PointDuplicateConfig(match_mode="field", match_field="NAME")
    )
    assert res_single.error_count == 1
    assert res_single.records[0].cluster_sz == 4

    # 4. Multi-field match_fields: 1 field vs 2 fields vs 3 fields
    res_1f = scan_point_duplicates(
        gpkg_path, PointDuplicateConfig(match_mode="field", match_fields=("NAME",))
    )
    assert res_1f.error_count == 1
    assert res_1f.records[0].cluster_sz == 4

    # 2 fields (NAME, FLOOR): Floor 1 has 2 (OIDs 1,2), Floor 2 has 2 (OIDs 3,4) -> 2 clusters
    res_2f = scan_point_duplicates(
        gpkg_path, PointDuplicateConfig(match_mode="field", match_fields=("NAME", "FLOOR"))
    )
    assert res_2f.error_count == 2
    assert sorted(r.cluster_sz for r in res_2f.records) == [2, 2]

    # 3 fields (NAME, FLOOR, UNIT): only OIDs 1 and 2 share all 3 fields -> 1 cluster
    res_3f = scan_point_duplicates(
        gpkg_path,
        PointDuplicateConfig(match_mode="field", match_fields=("NAME", "FLOOR", "UNIT")),
    )
    assert res_3f.error_count == 1
    assert res_3f.records[0].cluster_sz == 2


def test_scan_point_duplicates_tolerance_and_geographic_crs(tmp_path: Path) -> None:
    """Verify distance tolerance clustering and automatic UTM projection on EPSG:4326 points."""
    gdf_utm = gpd.GeoDataFrame(
        [
            {"OBJECTID": 1, "NAME": "Sensor_1", "geometry": Point(680000.0, 9300000.0)},
            {"OBJECTID": 2, "NAME": "Sensor_1", "geometry": Point(680000.4, 9300000.0)},
        ],
        crs="EPSG:32748",
    )
    gdf_4326 = gdf_utm.to_crs("EPSG:4326")
    shp_4326 = tmp_path / "sensors_4326.shp"
    gdf_4326.to_file(shp_4326, driver="ESRI Shapefile")

    res_tight = scan_point_duplicates(shp_4326, PointDuplicateConfig(tolerance_m=0.1))
    assert res_tight.error_count == 0

    res_wide = scan_point_duplicates(shp_4326, PointDuplicateConfig(tolerance_m=1.0))
    assert res_wide.error_count == 1
    assert res_wide.records[0].dist_m == pytest.approx(0.4, rel=2e-2)
    assert 100.0 <= res_wide.records[0].error_x <= 115.0


@pytest.mark.parametrize(
    ("fix_rule", "expected_count", "expected_kept_note"),
    [
        ("delete_keep_most_complete", 1, "COMPLETE"),
        ("delete_keep_lowest_fid", 1, "LOWEST"),
        ("delete_keep_highest_fid", 1, "HIGHEST"),
        ("offset_radial", 3, None),
    ],
)
def test_fix_point_duplicates_all_four_rules(
    tmp_path: Path,
    fix_rule: str,
    expected_count: int,
    expected_kept_note: str | None,
) -> None:
    """Verify all 4 duplicate point fix rules resolve clusters to 0 remaining errors."""
    gpkg_path = tmp_path / f"pts_{fix_rule}.gpkg"
    pt = Point(680000.0, 9300000.0)
    rows = [
        {"OBJECTID": 1, "TAG": "A", "NOTE": "LOWEST", "EXTRA": None, "geometry": pt},
        {"OBJECTID": 2, "TAG": "A", "NOTE": "COMPLETE", "EXTRA": "Populated", "geometry": pt},
        {"OBJECTID": 3, "TAG": "A", "NOTE": "HIGHEST", "EXTRA": None, "geometry": pt},
    ]
    gpd.GeoDataFrame(rows, crs="EPSG:32748").to_file(gpkg_path, driver="GPKG", layer="pts")

    cfg = PointDuplicateConfig(
        tolerance_m=0.05,
        match_mode="field",
        match_fields=("TAG",),
        fix_rule=fix_rule,
        offset_distance_m=1.5,
    )
    res = fix_point_duplicates(gpkg_path, cfg)
    assert res.fixed_count == 1
    assert res.features_before == 3
    assert res.features_after == expected_count
    assert res.remaining_errors == 0
    assert scan_point_duplicates(gpkg_path, cfg).error_count == 0

    after_gdf = gpd.read_file(gpkg_path)
    assert len(after_gdf) == expected_count
    if expected_kept_note is not None:
        assert after_gdf["NOTE"].iloc[0] == expected_kept_note
    else:
        geoms = list(after_gdf.geometry)
        for i in range(len(geoms)):
            for j in range(i + 1, len(geoms)):
                assert geoms[i].distance(geoms[j]) > 1.0


def test_scan_and_fix_point_multiparts_explodes_with_attributes(tmp_path: Path) -> None:
    """Verify multipart point scan and explosion into single-part Point features."""
    gpkg_path = tmp_path / "multipoints.gpkg"
    mp = MultiPoint([(680000.0, 9300000.0), (680010.0, 9300000.0), (680020.0, 9300000.0)])
    sp = Point(680100.0, 9300000.0)
    rows = [
        {"OBJECTID": 10, "SITE": "Cluster_A", "TYPE": "Pole", "geometry": mp},
        {"OBJECTID": 11, "SITE": "Single_B", "TYPE": "Valve", "geometry": sp},
    ]
    gpd.GeoDataFrame(rows, crs="EPSG:32748").to_file(gpkg_path, driver="GPKG", layer="mp_pts")

    scan_res = scan_point_multiparts(gpkg_path, PointMultipartConfig())
    assert scan_res.error_type == ERROR_POINT_MULTIPART
    assert scan_res.layer_name == POINT_ERROR_LAYER_NAMES[ERROR_POINT_MULTIPART]
    assert scan_res.error_count == 1
    assert scan_res.records[0].cluster_sz == 3
    assert scan_res.records[0].dist_m == pytest.approx(20.0, abs=1e-4)
    _assert_point_scan_schema(scan_res.records, ERROR_POINT_MULTIPART)

    fix_res = fix_point_multiparts(gpkg_path, PointMultipartConfig())
    assert fix_res.fixed_count == 1
    assert fix_res.features_before == 2
    assert fix_res.features_after == 4
    assert fix_res.remaining_errors == 0
    assert scan_point_multiparts(gpkg_path).error_count == 0

    after_gdf = gpd.read_file(gpkg_path)
    assert len(after_gdf) == 4
    # GPKG layers originally typed as MultiPoint wrap single Point parts in 1-element MultiPoint containers.
    assert all(
        (geom.geom_type == "Point") or (geom.geom_type == "MultiPoint" and len(geom.geoms) == 1)
        for geom in after_gdf.geometry
    )
    exploded = after_gdf.loc[after_gdf["SITE"] == "Cluster_A"]
    assert len(exploded) == 3
    assert set(exploded["TYPE"]) == {"Pole"}
    exploded_xs = {
        round(float(g.x if g.geom_type == "Point" else g.geoms[0].x), 3)
        for g in exploded.geometry
    }
    assert exploded_xs == {680000.0, 680010.0, 680020.0}


@pytest.mark.skipif(not HAS_QGIS, reason="PyQGIS is not available in this Python environment.")
def test_pyqgis_point_selected_only_filtering(qgis_app: object) -> None:
    """Verify selected_only=True restricts duplicate point scanning/fixing to selection."""
    _ = qgis_app
    from qgis.core import QgsFeature, QgsField, QgsGeometry, QgsPointXY, QgsVectorLayer
    from qgis.PyQt.QtCore import QMetaType

    layer = QgsVectorLayer("Point?crs=EPSG:32748", "pts_sel", "memory")
    pr = layer.dataProvider()
    pr.addAttributes([QgsField("NAME", QMetaType.Type.QString)])
    layer.updateFields()

    feats = []
    for name, x in [("A", 680000.0), ("A", 680000.0), ("B", 680050.0), ("B", 680050.0)]:
        feat = QgsFeature(layer.fields())
        feat.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, 9300000.0)))
        feat.setAttributes([name])
        feats.append(feat)
    pr.addFeatures(feats)
    layer.updateExtents()

    fids = [f.id() for f in layer.getFeatures()]
    layer.selectByIds([fids[0], fids[1]])

    scan_sel = scan_point_duplicates(layer, PointDuplicateConfig(selected_only=True))
    assert scan_sel.error_count == 1

    fix_sel = fix_point_duplicates(layer, PointDuplicateConfig(selected_only=True))
    assert fix_sel.fixed_count == 1
    assert layer.featureCount() == 3

    # Unselected duplicate cluster ("B") must remain untouched
    scan_all = scan_point_duplicates(layer, PointDuplicateConfig(selected_only=False))
    assert scan_all.error_count == 1


def test_fix_point_multiparts_esri_shapefile_explodes_cleanly(tmp_path: Path) -> None:
    """Verify MultiPoint explosion succeeds in-place on ESRI Shapefile sources."""
    shp_path = tmp_path / "multipoints_shp.shp"
    mp = MultiPoint([(680000.0, 9300000.0), (680015.0, 9300000.0), (680030.0, 9300000.0)])
    sp = MultiPoint([(680100.0, 9300000.0)])
    gdf = gpd.GeoDataFrame(
        [
            {"OID_TAG": 1, "NAME": "Cluster", "geometry": mp},
            {"OID_TAG": 2, "NAME": "Single", "geometry": sp},
        ],
        crs="EPSG:32748",
    )
    gdf.to_file(shp_path, driver="ESRI Shapefile")

    res = fix_point_multiparts(shp_path, PointMultipartConfig())
    assert res.wrote_to_memory_layer is False
    assert res.fixed_count == 1
    assert res.features_before == 2
    assert res.features_after == 4
    assert res.remaining_errors == 0
    assert scan_point_multiparts(shp_path, PointMultipartConfig()).error_count == 0
