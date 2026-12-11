# Changelog

All notable changes to **Vector Data Office Boy** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.1.2] - 2026-12-11

### Fixed
- **GEOS Overlay Exception Resilience (`core/geom_backend.py`, `core/detector.py`, `core/fixer_*.py`, `core/detector_line.py`)**: Added `safe_intersection`, `safe_difference`, and `safe_unary_union` wrappers across polygon and line topology scanners/fixers with automatic geometry validity repair, progressive `shapely.set_precision` grid quantization, and `buffer(0)` fallback to recover cleanly from `GEOSException` (`TopologyException: side location conflict`).

### Added
- **Top-Level Window Minimize & Restore (`ui/common.py`, `ui/*_dialog.py`, `plugin.py`)**: Added `configure_non_modal_window` and `restore_and_focus_dialog` so all three non-modal dialogs (Point, Line, Polygon) run as top-level windows with Minimize, Maximize, System Menu, and Close buttons, dedicated taskbar icons, clean disposal on QGIS exit, and automatic un-minimize/focus when reopened from the Plugins menu or toolbar.

## [1.1.1] - 2026-12-02

### Fixed
- **Elevation Attribute Field Mode (`core/detector_line.py`, `ui/line_dialog.py`)**: Updated `are_different_elevation` for `elevation_mode="field"` to compare normalized attribute values for discrete equality (so integer levels like `0` vs `1` are treated as separate grade levels regardless of `z_tolerance_m`, reserving `z_tolerance_m` for 3D Z-coordinates), and clarified Line dialog Help documentation.
- **Line Intersection vs. Touch Interior Separation & Convergence (`core/detector_line.py`, `core/fixer_line.py`, `ui/line_dialog.py`, `processing_provider/algorithms_line.py`)**: Strictly separated `2.2 Must Not Intersect` (interior-to-interior crossings only) from `2.3 Must Not Touch Interior` (endpoint-to-interior T-junctions only), preserved connected closed-loop seams during T-junction splitting, and added 2-pass convergence so `fix_line_touch_interior` converges cleanly to 0 remaining errors.
- **Sharp Corner Fillet & Mutual Undershoot Convergence (`core/fixer_line.py`)**: Added adaptive fillet candidate validation in `fix_line_sharp_corners` (`round_fillet`) and a reciprocal-undershoot guard plus 2-pass convergence in `fix_line_dangles` (`ray_extend`) to prevent reciprocal extensions from overshooting past each other.
- **AOI WKB Buffer Coercion (`core/detector_line.py`)**: Coerced `QByteArray` and buffer objects via `bytes(cfg.aoi_geometry_wkb)` inside `_resolve_aoi_boundary_metric` so Qt/PyQGIS WKB buffers work directly without manual casting.
- **ESRI Shapefile MultiPoint Explosion & WKB Coercion (`core/overwrite_writer.py`, `core/geom_backend.py`)**: Homogenized single/multi geometry types before ESRI Shapefile writes (`_homogenize_gdf_for_driver`) and coerced single/multi WKB types to match layer schema in `qgs_geometry_from_shapely` so `fix_point_multiparts` succeeds in-place on Shapefiles.
- **Multi-Layer FileGDB Staging & Memory-Layer Field Inference (`core/overwrite_writer.py`)**: Replaced `QgsVectorLayer` FileGDB curve probes with `osgeo.ogr` (`_gdb_layer_has_curves_ogr`) to avoid Windows `QgsOgrConnPool` locks during atomic staging, preserved GDAL's global `OGRSetNonLinearGeometriesEnabledFlag` across `pyogrio`/`geopandas` I/O calls so True Curves remain intact throughout a QGIS session, preserved sibling layers on FileGDB URI edits, and added `_sanitize_attr_val` plus full-column string inference in `_infer_field_kind` for GeoDataFrames with leading `NaN` values.
- **Polygon Execution Controls & Curve Preservation (`core/models.py`, `core/detector.py`, `core/fixer_*.py`, `processing_provider/algorithms.py`)**: Wired `selected_only` and `curve_chord_tol_m` into all 4 Polygon configs, scanners, fixers, and all 8 Polygon Processing algorithms, added read-only fallback memory-layer reporting across Polygon fixers, and preserved isolated `CurvePolygon` features in `fixer_overlap.py`.

## [1.1.0] - 2026-12-02

### Added
- **Point Topology Engine, Dialog, and Processing Algorithms (`core/detector_point.py`, `core/fixer_point.py`, `ui/point_dialog.py`, `processing_provider/algorithms_point.py`)**:
  - Added **1. Duplicate Points** (`Error_Point_Duplicate`, Red `#FF2400`) with configurable cluster distance tolerance, three attribute matching modes (`all_non_id`, `ignore_attributes`, and multi-field `match_fields`), and four resolution rules (`delete_keep_most_complete`, `delete_keep_lowest_fid`, `delete_keep_highest_fid`, `offset_radial`) using a 10-column diagnostic schema (`POINT_SCAN_ATTRIBUTE_FIELDS`).
  - Added **2. Multipart Points** (`Error_Point_Multipart`, Orange `#FF8C00`) to detect and explode `MultiPoint` features into single-part `Point` records while duplicating all source attributes.
- **Line Topology Engine, 4-Sub-Tab Dialog, and Processing Algorithms (`core/detector_line.py`, `core/fixer_line.py`, `ui/line_dialog.py`, `processing_provider/algorithms_line.py`)**:
  - Added 9 line topology scanners and fixers organized across 4 sub-tabs:
    1. *Geometry & Shape*: **1.1 Must Be Single Part** (with optional `merge_connected_first`), **1.2 Must Not Self-Overlap**, **1.3 Must Not Self-Intersect** (`split_at_intersection`, `remove_small_loop`), and **1.4 Sharp Road Cornering** (`round_fillet` quadratic Bezier rounding, `prune_vertex`, and degree >= 3 junction protection).
    2. *Inter-Line*: **2.1 Must Not Overlap** (`keep_lower_fid`, `keep_longer`, `keep_most_complete`), **2.2 Must Not Intersect** (`split_both`, `trim_short_tail`), and **2.3 Must Not Touch Interior** (T-junction splitting), with optional 3D `z_coord` or elevation attribute field separation.
    3. *Connectivity*: **3.1 Must Not Have Dangles** supporting `near_target_only` vs `all_free_endpoints`, `snap_nearest` vs `ray_extend` undershoot extension, target splitting, overshoot trimming, and dataset bounding-box or custom polygon AOI perimeter exemptions.
    4. *Simplification*: **4.1 Must Not Have Pseudo Nodes** merging degree-2 chains with `all_non_id`, `ignore_attributes`, or multi-field `match_fields` filtering while preserving junctions.
  - Added automatic line length recalculation for `Shape_Leng`, `Shape_Le_1`, `PANJANG_M`, and `LENGTH_M` alongside an 11-column line diagnostic schema (`LINE_SCAN_ATTRIBUTE_FIELDS`).
- **True Curves, Read-Only Fallback, and Multi-Field Attribute Pickers (`core/geom_backend.py`, `core/overwrite_writer.py`, `ui/common.py`)**:
  - Added `is_curved_qgs_geometry`, `segmentize_qgs_geometry`, and `qgs_geometry_from_shapely` supporting `CircularString`, `CompoundCurve`, and `CurvePolygon` features across `.gpkg` and `.gdb` datasets, preserving untouched curved features when fixing subsets (`selected_only=True`).
  - Added automatic fallback to a `<LayerName>_Cleaned` temporary memory layer when the source vector dataset is read-only or locked.
  - Added multi-field checkable `QListWidget` pickers (`Select All` / `Clear` + live counter) in Point and Line dialogs plus multi-field `QgsProcessingParameterField` support in Processing algorithms.
- **Navigation, Visual Help Diagrams, and Expanded Processing Registry (`plugin.py`, `resources/help_diagrams/`, `processing_provider/provider.py`)**:
  - Upgraded the QGIS menu and toolbar into an iconed **Plugins -> Vector Data Office Boy** submenu (`Point Topology`, `Line Topology`, `Polygon Topology`) and `InstantPopup` dropdown `QToolButton`.
  - Renamed the right-hand contextual panel to **Help** and added 15 `?` tool help buttons linked to 15 vertical topology diagram PNGs (`resources/help_diagrams/`).
  - Registered all **30 Processing Toolbox algorithms** (`4` Point + `18` Line + `8` Polygon).
- **QA Test Suite and Tooling**:
  - Added `tests/test_true_curves_and_gdb.py`, `tests/test_point_topology.py`, and `tests/test_line_topology.py`, expanded `tests/test_symbology_and_plugin.py` and `tests/test_smoke.py`, and updated `scripts/install_to_local_qgis.py` to verify all 3 dialogs, 15 diagrams, and 30 Processing algorithms.

### Changed
- Standardized repository metadata, URLs (`https://github.com/Anovvy/vector-data-office-boy`), and UI/documentation copy to universal GIS terminology and bumped version to `1.1.0`.

## [1.0.3] - 2026-11-18

### Fixed
- Replaced `QVariant.Type.LongLong`, `QVariant.Type.Double`, `QVariant.Type.String`, and `QVariant.Type.Int` in `core/symbology.py` and `processing_provider/algorithms.py` fallback paths with `QVariant.LongLong`, `QVariant.Double`, `QVariant.String`, and `QVariant.Int` so the plugin passes all QGIS Plugin Repository Qt6 compatibility checks cleanly while keeping `QMetaType.Type` as primary Qt6 field constructor.

## [1.0.2] - 2026-11-17

### Fixed
- Replaced all 25 unscoped Qt5 and QGIS enums in `ui/office_boy_dialog.py` and `processing_provider/algorithms.py` with Qt6/PyQt6-compatible scoped enums (`Qt.WindowType`, `QEvent.Type`, `Qt.AlignmentFlag`, `QHeaderView.ResizeMode`, `QgsWkbTypes.GeometryType`, `QgsWkbTypes.Type`, `QgsProcessing.SourceType`, `QgsProcessingAlgorithm.Flag`, `QgsProcessingParameterNumber.Type`, `QMetaType.Type`, and `QVariant.Type`) so the plugin passes the official QGIS Plugin Repository Qt6 compatibility check while remaining backwards-compatible with QGIS 3.22+.
- Declared `supportsQt6=True` in `vector_data_office_boy/metadata.txt`.

## [1.0.1] - 2026-11-17

### Changed
- Matched temporary error layer stroke colors directly to each category fill color (`#FF8C00`, `#FF2400`, `#9B30FF`, and `#FFD700`) in `ERROR_COLORS`.
- Increased temporary error layer outline widths in millimeters via `outline_width_unit="MM"` (`5.0 mm` for Ring Self-Intersection, Internal Gap, and Sliver Polygon; `1.5 mm` for Overlap Polygon).

## [1.0.0] - 2026-11-17

### Added
- **Core Spatial Topology Engine (`vector_data_office_boy/core/`)**:
  - Ring self-intersection scanner and repairer (`make_valid` + polygonal extraction + configurable acute boundary spike detection and pruning).
  - Overlap polygon scanner and resolver supporting `cut_hole_in_host` (Option A non-destructive hole carving for 100% contained enclaves), `subtract_from_larger`, `keep_lower_fid`, micro-overlap toggle, and precision coverage noding.
  - Internal gap scanner and filler operating strictly on `unary_union.interiors` so outer dataset boundaries (`exterior`) are never altered, with `longest_shared_boundary`, `largest_neighbor_area`, and `smallest_neighbor_area` merge rules.
  - Sliver polygon and multipart fragment scanner and cleaner supporting absolute area threshold, Polsby-Popper compactness threshold capped by maximum area, minimum `MultiPolygon` part area pruning, and `same_attribute_class` (`TEMA`/`JENIS`) merging.
  - Automatic metric UTM CRS normalization for geographic (`EPSG:4326`) or non-meter datasets, `PolygonZ` Z-dimension preservation, atomic staged file overwriting, and automatic recalculation of `LUAS_HA`, `Shape_Area`, and `Shape_Le_1`.
  - Temporary memory layer creation (`Error_Ring_Self_Intersection`, `Error_Overlap_Polygon`, `Error_Internal_Gap`, `Error_Sliver_Polygon`) with single-symbol fill renderers (`#FF8C00`, `#FF2400`, `#9B30FF`, `#FFD700`) and strict 11-column attribute schema.
- **Qt Designer UI, PyQGIS Controller, and Processing Provider**:
  - Standard Qt5 `.ui` dialog (`office_boy_dialog_base.ui`) compatible with standalone Qt Designer (zero `Qgs*` custom widgets).
  - Non-modal `OfficeBoyDialog` with `Parameters` and `Log` tabs, live HTML **Parameter Help** panel (`PARAMETER_HELP_DOCS`), non-closing per-section **Scan** and **Fix It** buttons, summary table, console log, and layer reload/repaint hooks.
  - QGIS Processing provider (`VectorDataOfficeBoyProvider`) registering 4 Scan algorithms and 4 Fix algorithms.
- **QA Test Suite, Packaging, Installer, CI/CD, and Documentation**:
  - Comprehensive Pytest suite (`tests/conftest.py`, `tests/test_detector.py`, `tests/test_fixers.py`, `tests/test_symbology_and_plugin.py`, `tests/test_smoke.py`) validating synthetic topology fixtures, isolated temporary copies of `data_test/vector_data_test.shp` with SHA-256 immutability assertions, and PyQGIS integration.
  - Plugin packager (`scripts/package_plugin.py`) generating `dist/vector_data_office_boy.zip` and `dist/SHA256SUMS.txt` with `--validate` and `--check-tag` gates.
  - Cross-platform local QGIS profile installer (`scripts/install_to_local_qgis.py`) with `--verify` offscreen PyQGIS smoke check.
  - Antigravity SDK PR QA Reviewer (`.github/workflows/pr_qa_review.yml`), weekly Auto-Maintainer cron workflow (`.github/workflows/auto_maintenance_agent.yml`), and automated GitHub Release CD workflow (`.github/workflows/release.yml`).
  - Complete English documentation in `README.md` and governance rules in `AGENT.md`.
