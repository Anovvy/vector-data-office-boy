"""Tests for Z preservation, True Curves, GeoPackage/FileGDB I/O, and read-only fallbacks."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import geopandas as gpd
import pyogrio
import pytest
from shapely.geometry import (
    LineString,
    MultiLineString,
    MultiPoint,
    MultiPolygon,
    Point,
    Polygon,
    box,
)

from vector_data_office_boy.core import (
    GapConfig,
    LinePseudoNodeConfig,
    LineSharpCornerConfig,
    OverlapConfig,
    PointDuplicateConfig,
    PointMultipartConfig,
    SelfIntersectionConfig,
    SliverConfig,
    fix_line_pseudo_nodes,
    fix_line_sharp_corners,
    fix_overlaps,
    fix_point_duplicates,
    fix_point_multiparts,
    fix_ring_self_intersections,
    load_vector_source,
    restore_z,
    scan_overlaps,
    to_2d,
)
from vector_data_office_boy.core.geom_backend import (
    HAS_QGIS,
    is_curved_qgs_geometry,
    qgs_geometry_from_shapely,
    segmentize_qgs_geometry,
)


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


def test_to_2d_and_restore_z_across_all_geometry_families() -> None:
    """Verify Z stripping and Z restoration for PointZ, LineStringZ, PolygonZ, and Multis."""
    samples = [
        Point(680000.0, 9300000.0, 12.5),
        MultiPoint([(680000.0, 9300000.0, 12.5), (680010.0, 9300010.0, 18.25)]),
        LineString([(680000.0, 9300000.0, 5.0), (680050.0, 9300000.0, 9.0)]),
        MultiLineString(
            [
                [(680000.0, 9300000.0, 3.0), (680020.0, 9300000.0, 4.0)],
                [(680030.0, 9300000.0, 6.0), (680050.0, 9300000.0, 7.0)],
            ]
        ),
        Polygon(
            [
                (680000.0, 9300000.0, 10.0),
                (680020.0, 9300000.0, 10.0),
                (680020.0, 930020.0, 14.0),
                (680000.0, 9300000.0, 10.0),
            ]
        ),
        MultiPolygon(
            [
                Polygon(
                    [
                        (680100.0, 9300000.0, 2.5),
                        (680110.0, 9300000.0, 2.5),
                        (680110.0, 930010.0, 2.5),
                        (680100.0, 9300000.0, 2.5),
                    ]
                )
            ]
        ),
    ]

    for geom_3d in samples:
        geom_2d = to_2d(geom_3d)
        assert not geom_2d.has_z
        assert geom_2d.geom_type == geom_3d.geom_type

        restored = restore_z(geom_2d, has_z=True, reference_geom=geom_3d)
        assert restored.has_z
        assert restored.geom_type == geom_3d.geom_type
        assert restored.equals_exact(geom_3d, 1e-6)

    empty_point = restore_z(Point(), has_z=True, default_z=0.0, empty_fallback="Point")
    assert empty_point.is_empty
    assert empty_point.geom_type == "Point"


def test_gpkg_load_and_atomic_overwrite(tmp_path: Path) -> None:
    """Verify GeoPackage (.gpkg) multi-layer URI loading and in-place overlap repair."""
    gpkg_path = tmp_path / "parcels.gpkg"
    gdf = gpd.GeoDataFrame(
        [
            {"OBJECTID": 1, "CLASS": "A", "geometry": box(680000.0, 9300000.0, 680050.0, 9300050.0)},
            {"OBJECTID": 2, "CLASS": "B", "geometry": box(680040.0, 9300000.0, 680080.0, 9300050.0)},
        ],
        crs="EPSG:32748",
    )
    gdf.to_file(gpkg_path, driver="GPKG", layer="zones")

    uri = f"{gpkg_path}|layername=zones"
    loaded = load_vector_source(uri)
    assert loaded.driver == "GPKG"
    assert loaded.layer_uri_layername == "zones"
    assert len(loaded.fids) == 2

    scan_res = scan_overlaps(uri)
    assert scan_res.error_count == 1
    assert scan_res.total_area_m2 == pytest.approx(500.0, abs=1e-2)

    fix_res = fix_overlaps(uri)
    assert fix_res.remaining_errors == 0
    assert scan_overlaps(uri).error_count == 0


def test_filegdb_load_and_point_repair(tmp_path: Path) -> None:
    """Verify OpenFileGDB (.gdb) loading and in-place repair when writable driver is present."""
    drivers = pyogrio.list_drivers()
    if "OpenFileGDB" not in drivers or "w" not in str(drivers["OpenFileGDB"]).lower():
        pytest.skip("Writable OpenFileGDB driver is unavailable in this environment.")

    gdb_path = tmp_path / "utilities.gdb"
    gdf = gpd.GeoDataFrame(
        [
            {"NAME": "Hydrant_1", "STATUS": "Active", "geometry": Point(680000.0, 9300000.0)},
            {"NAME": "Hydrant_1", "STATUS": "Active", "geometry": Point(680000.0, 9300000.0)},
            {"NAME": "Hydrant_2", "STATUS": "Active", "geometry": Point(680050.0, 9300000.0)},
        ],
        crs="EPSG:32748",
    )
    gdf.to_file(gdb_path, driver="OpenFileGDB", layer="hydrants")

    uri = f"{gdb_path}|layername=hydrants"
    res = fix_point_duplicates(uri, PointDuplicateConfig())
    assert res.fixed_count == 1
    assert res.features_before == 3
    assert res.features_after == 2
    assert res.remaining_errors == 0

    reloaded = gpd.read_file(gdb_path, layer="hydrants")
    assert len(reloaded) == 2


def test_locked_source_raises_permission_error_without_qgis(tmp_path: Path) -> None:
    """Verify locked .shp source fails safely outside PyQGIS when fallback layer cannot be created."""
    if HAS_QGIS:
        pytest.skip("Fallback memory layer behavior is tested under PyQGIS tests.")

    shp_path = tmp_path / "locked_pts.shp"
    gdf = gpd.GeoDataFrame(
        [
            {"NAME": "A", "geometry": Point(680000.0, 9300000.0)},
            {"NAME": "A", "geometry": Point(680000.0, 9300000.0)},
        ],
        crs="EPSG:32748",
    )
    gdf.to_file(shp_path, driver="ESRI Shapefile")
    (tmp_path / "locked_pts.shp.sr.lock").write_text("LOCKED", encoding="utf-8")

    with pytest.raises(PermissionError):
        fix_point_duplicates(shp_path)


@pytest.mark.skipif(not HAS_QGIS, reason="PyQGIS is not available in this Python environment.")
def test_pyqgis_true_curve_detection_segmentization_and_roundtrip(qgis_app: object) -> None:
    """Verify is_curved_qgs_geometry, segmentize_qgs_geometry, and qgs_geometry_from_shapely."""
    _ = qgis_app
    from qgis.core import QgsGeometry, QgsWkbTypes

    circular = QgsGeometry.fromWkt("CircularString (0 0, 5 5, 10 0)")
    compound = QgsGeometry.fromWkt(
        "CompoundCurve (CircularString (0 0, 5 5, 10 0), (10 0, 20 0))"
    )
    curve_poly = QgsGeometry.fromWkt(
        "CurvePolygon (CompoundCurve (CircularString (0 0, 5 5, 10 0), (10 0, 0 0)))"
    )
    straight = QgsGeometry.fromWkt("LineString (0 0, 10 0)")

    assert is_curved_qgs_geometry(circular) is True
    assert is_curved_qgs_geometry(compound) is True
    assert is_curved_qgs_geometry(curve_poly) is True
    assert is_curved_qgs_geometry(straight) is False

    seg_line = segmentize_qgs_geometry(circular, chord_tol_m=0.005)
    assert seg_line.geom_type == "LineString"
    assert len(seg_line.coords) > 10
    assert seg_line.length == pytest.approx(5.0 * 3.141592653589793, rel=1e-3)

    seg_poly = segmentize_qgs_geometry(curve_poly, chord_tol_m=0.005)
    assert seg_poly.geom_type == "Polygon"
    assert seg_poly.is_valid
    assert seg_poly.area > 35.0

    rebuilt_curved = qgs_geometry_from_shapely(
        seg_line,
        target_wkb_type=int(QgsWkbTypes.Type.CompoundCurve),
        preserve_curve_type=True,
    )
    assert not rebuilt_curved.isNull() and not rebuilt_curved.isEmpty()
    assert QgsWkbTypes.isCurvedType(rebuilt_curved.wkbType())


@pytest.mark.skipif(not HAS_QGIS, reason="PyQGIS is not available in this Python environment.")
def test_pyqgis_preserves_untouched_curved_features_and_selected_only(
    qgis_app: object,
    tmp_path: Path,
) -> None:
    """Verify fixing selected/non-curved line features leaves untouched curved features intact."""
    _ = qgis_app
    from qgis.core import (
        QgsCoordinateReferenceSystem,
        QgsFeature,
        QgsField,
        QgsGeometry,
        QgsVectorLayer,
        QgsWkbTypes,
    )
    from qgis.PyQt.QtCore import QMetaType

    layer = QgsVectorLayer("CompoundCurve?crs=EPSG:32748", "roads_curved", "memory")
    assert layer.isValid()
    pr = layer.dataProvider()
    pr.addAttributes([QgsField("NAME", QMetaType.Type.QString)])
    layer.updateFields()

    feat_curve = QgsFeature(layer.fields())
    feat_curve.setGeometry(
        QgsGeometry.fromWkt("CompoundCurve (CircularString (680000 9300000, 680010 930010, 680020 9300000))")
    )
    feat_curve.setAttributes(["Curved_Arc"])

    # Sharp 10 deg bend on straight line (leg ~11 m)
    feat_sharp = QgsFeature(layer.fields())
    feat_sharp.setGeometry(
        QgsGeometry.fromWkt("LineString (680100 9300000, 680120 9300000, 680100 9300004)")
    )
    feat_sharp.setAttributes(["Sharp_Bend"])

    pr.addFeatures([feat_curve, feat_sharp])
    layer.updateExtents()
    assert layer.featureCount() == 2

    # Fix only selected sharp line feature; curved feature must remain a true curve untouched
    fids = [f.id() for f in layer.getFeatures()]
    layer.selectByIds([fids[1]])

    res = fix_line_sharp_corners(
        layer,
        LineSharpCornerConfig(
            min_corner_angle_deg=30.0,
            fix_rule="round_fillet",
            fillet_distance_m=2.0,
            selected_only=True,
        ),
    )
    assert res.fixed_count == 1
    assert res.remaining_errors == 0

    reloaded_feats = {f["NAME"]: f.geometry() for f in layer.getFeatures()}
    assert QgsWkbTypes.isCurvedType(reloaded_feats["Curved_Arc"].wkbType())
    _ = (QgsCoordinateReferenceSystem, tmp_path)


@pytest.mark.skipif(not HAS_QGIS, reason="PyQGIS is not available in this Python environment.")
def test_pyqgis_readonly_source_fallback_to_memory_layer(
    qgis_app: object,
    tmp_path: Path,
) -> None:
    """Verify read-only source automatically creates <LayerName>_Cleaned memory layer."""
    _ = qgis_app
    from qgis.core import QgsProject, QgsVectorLayer

    csv_path = tmp_path / "stations.csv"
    csv_path.write_text(
        "x,y,NAME\n"
        "680000,9300000,Station_A\n"
        "680000,9300000,Station_A\n"
        "680050,9300000,Station_B\n",
        encoding="utf-8",
    )
    uri = f"file:///{csv_path.as_posix()}?type=csv&xField=x&yField=y&crs=EPSG:32748"
    csv_layer = QgsVectorLayer(uri, "stations_ro", "delimitedtext")
    assert csv_layer.isValid()

    project = QgsProject.instance()
    project.addMapLayer(csv_layer)
    try:
        res = fix_point_duplicates(csv_layer, PointDuplicateConfig())
        assert res.wrote_to_memory_layer is True
        assert res.fallback_layer_name == "stations_ro_Cleaned"
        assert res.features_before == 3
        assert res.features_after == 2
        assert res.remaining_errors == 0
        assert len(project.mapLayersByName("stations_ro_Cleaned")) == 1
    finally:
        for lyr in list(project.mapLayersByName("stations_ro_Cleaned")):
            project.removeMapLayer(lyr.id())
        project.removeMapLayer(csv_layer.id())


def test_polygon_configs_expose_selected_only_and_curve_chord_tol_m() -> None:
    """Verify all 4 Polygon topology configs accept selected_only and curve_chord_tol_m."""
    for cfg_cls in (SelfIntersectionConfig, OverlapConfig, GapConfig, SliverConfig):
        cfg = cfg_cls(selected_only=True, curve_chord_tol_m=0.01)
        assert cfg.selected_only is True
        assert cfg.curve_chord_tol_m == pytest.approx(0.01)
        with pytest.raises(ValueError):
            cfg_cls(curve_chord_tol_m=0.0)


def test_multilayer_filegdb_uri_edits_preserve_sibling_layers(tmp_path: Path) -> None:
    """Verify FileGDB URI edits across Point/Line/Polygon layers keep sibling layers intact."""
    drivers = pyogrio.list_drivers()
    if "w" not in drivers.get("OpenFileGDB", ""):
        pytest.skip("OpenFileGDB write support not available in this GDAL build.")

    gdb_path = tmp_path / "multi.gdb"
    pts_gdf = gpd.GeoDataFrame(
        [
            {"TAG": "A", "geometry": MultiPoint([(680000.0, 9300000.0), (680005.0, 9300000.0)])},
            {"TAG": "B", "geometry": MultiPoint([(680020.0, 9300000.0)])},
        ],
        crs="EPSG:32748",
    )
    lines_gdf = gpd.GeoDataFrame(
        [
            {"ROAD": "R1", "geometry": LineString([(680000.0, 9300010.0), (680020.0, 9300010.0)])},
            {"ROAD": "R1", "geometry": LineString([(680020.0, 9300010.0), (680040.0, 9300010.0)])},
        ],
        crs="EPSG:32748",
    )
    bowtie = Polygon(
        [
            (680100.0, 9300100.0),
            (680120.0, 9300120.0),
            (680120.0, 9300100.0),
            (680100.0, 9300120.0),
            (680100.0, 9300100.0),
        ]
    )
    polys_gdf = gpd.GeoDataFrame(
        [{"NAME": "Bowtie", "geometry": bowtie}],
        crs="EPSG:32748",
    )

    pts_gdf.to_file(gdb_path, driver="OpenFileGDB", layer="pts")
    lines_gdf.to_file(gdb_path, driver="OpenFileGDB", layer="lines")
    polys_gdf.to_file(gdb_path, driver="OpenFileGDB", layer="polys")

    res_pt = fix_point_multiparts(f"{gdb_path}|layername=pts", PointMultipartConfig())
    assert res_pt.fixed_count == 1
    assert res_pt.remaining_errors == 0
    assert res_pt.wrote_to_memory_layer is False

    res_ln = fix_line_pseudo_nodes(
        f"{gdb_path}|layername=lines", LinePseudoNodeConfig(match_mode="ignore_attributes")
    )
    assert res_ln.fixed_count == 1
    assert res_ln.remaining_errors == 0
    assert res_ln.wrote_to_memory_layer is False

    res_poly = fix_ring_self_intersections(
        f"{gdb_path}|layername=polys", SelfIntersectionConfig()
    )
    assert res_poly.fixed_count == 1
    assert res_poly.remaining_errors == 0
    assert res_poly.wrote_to_memory_layer is False

    layer_names = {str(name) for name, _ in pyogrio.list_layers(str(gdb_path))}
    assert layer_names == {"pts", "lines", "polys"}
    assert len(gpd.read_file(gdb_path, layer="pts")) == 3
    assert len(gpd.read_file(gdb_path, layer="lines")) == 1
    assert len(gpd.read_file(gdb_path, layer="polys")) >= 1


@pytest.mark.skipif(not HAS_QGIS, reason="PyQGIS is not available in this Python environment.")
def test_pyqgis_polygon_selected_only_and_nan_string_fallback_memory_layer(
    qgis_app: object,
    tmp_path: Path,
) -> None:
    """Verify Polygon selected_only filtering and NaN-leading string columns in fallback layers."""
    _ = qgis_app
    from qgis.core import QgsFeature, QgsField, QgsGeometry, QgsProject, QgsVectorLayer
    from qgis.PyQt.QtCore import QMetaType

    # 1. Polygon selected_only=True must repair only selected bow-tie features
    poly_layer = QgsVectorLayer("Polygon?crs=EPSG:32748", "poly_sel", "memory")
    pr = poly_layer.dataProvider()
    pr.addAttributes([QgsField("NAME", QMetaType.Type.QString)])
    poly_layer.updateFields()

    wkt_bowtie_1 = (
        "POLYGON ((680000 9300000, 680020 9300020, 680020 9300000, 680000 9300020, 680000 9300000))"
    )
    wkt_bowtie_2 = (
        "POLYGON ((680100 9300000, 680120 9300020, 680120 9300000, 680100 9300020, 680100 9300000))"
    )
    f1 = QgsFeature(poly_layer.fields())
    f1.setGeometry(QgsGeometry.fromWkt(wkt_bowtie_1))
    f1.setAttributes(["Sel_Bowtie"])
    f2 = QgsFeature(poly_layer.fields())
    f2.setGeometry(QgsGeometry.fromWkt(wkt_bowtie_2))
    f2.setAttributes(["Unsel_Bowtie"])
    pr.addFeatures([f1, f2])
    poly_layer.updateExtents()

    fids = [feat.id() for feat in poly_layer.getFeatures()]
    poly_layer.selectByIds([fids[0]])

    res_sel = fix_ring_self_intersections(poly_layer, SelfIntersectionConfig(selected_only=True))
    assert res_sel.fixed_count == 1
    assert res_sel.wrote_to_memory_layer is False

    # Confirm unselected bow-tie remains invalid/unfixed until scanned without selection filter
    res_all = fix_ring_self_intersections(poly_layer, SelfIntersectionConfig(selected_only=False))
    assert res_all.fixed_count >= 1
    assert res_all.remaining_errors == 0

    # 2. Read-only CSV Point source with early NaN/empty string column values followed by 'bus_stop'
    csv_path = tmp_path / "nan_strings.csv"
    csv_path.write_text(
        "x,y,TAG\n"
        "680000,9300000,\n"
        "680000,9300000,\n"
        "680050,9300000,bus_stop\n",
        encoding="utf-8",
    )
    uri = f"file:///{csv_path.as_posix()}?type=csv&xField=x&yField=y&crs=EPSG:32748"
    csv_layer = QgsVectorLayer(uri, "nan_pts_ro", "delimitedtext")
    assert csv_layer.isValid()

    project = QgsProject.instance()
    project.addMapLayer(csv_layer)
    try:
        res_mem = fix_point_duplicates(csv_layer, PointDuplicateConfig())
        assert res_mem.wrote_to_memory_layer is True
        assert res_mem.fallback_layer_name == "nan_pts_ro_Cleaned"
        assert res_mem.remaining_errors == 0
        mem_layers = project.mapLayersByName("nan_pts_ro_Cleaned")
        assert len(mem_layers) == 1
        tag_vals = {feat["TAG"] for feat in mem_layers[0].getFeatures()}
        assert "bus_stop" in tag_vals
    finally:
        for lyr in list(project.mapLayersByName("nan_pts_ro_Cleaned")):
            project.removeMapLayer(lyr.id())
        project.removeMapLayer(csv_layer.id())


@pytest.mark.skipif(not HAS_QGIS, reason="PyQGIS is not available in this Python environment.")
def test_pyqgis_pyogrio_io_preserves_ogr_nonlinear_curves_flag(
    qgis_app: object,
    tmp_path: Path,
) -> None:
    """Verify pyogrio/geopandas file I/O restores GDAL's OGR non-linear geometry flag."""
    _ = qgis_app
    from osgeo import ogr

    ogr.SetNonLinearGeometriesEnabledFlag(True)
    assert ogr.GetNonLinearGeometriesEnabledFlag() == 1

    gpkg_path = tmp_path / "pts_curve_flag.gpkg"
    gdf = gpd.GeoDataFrame(
        [
            {"TAG": "A", "geometry": Point(680000.0, 9300000.0)},
            {"TAG": "A", "geometry": Point(680000.0, 9300000.0)},
        ],
        crs="EPSG:32748",
    )
    gdf.to_file(gpkg_path, driver="GPKG", layer="pts")
    ogr.SetNonLinearGeometriesEnabledFlag(True)

    res = fix_point_duplicates(gpkg_path, PointDuplicateConfig())
    assert res.fixed_count == 1
    assert res.remaining_errors == 0
    assert ogr.GetNonLinearGeometriesEnabledFlag() == 1
