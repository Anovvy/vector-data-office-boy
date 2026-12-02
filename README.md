# Vector Data Office Boy

![Vector Data Office Boy Hero Banner](docs/assets/hero_banner.png)

[![CI Pipeline](https://github.com/Anovvy/vector-data-office-boy/actions/workflows/ci.yml/badge.svg)](https://github.com/Anovvy/vector-data-office-boy/actions/workflows/ci.yml)
[![QGIS Plugin Repository](https://img.shields.io/badge/QGIS%20Plugin%20Repo-Vector%20Data%20Office%20Boy-589632.svg)](https://plugins.qgis.org/plugins/vector_data_office_boy/)
[![QGIS Minimum Version](https://img.shields.io/badge/QGIS-%3E%3D%203.22-589632.svg)](https://qgis.org/)
[![Plugin Version](https://img.shields.io/badge/Version-1.1.0-blue.svg)](https://github.com/Anovvy/vector-data-office-boy/releases)
[![License: GPL-2.0-or-later](https://img.shields.io/badge/License-GPL--2.0--or--later-orange.svg)](LICENSE)

## Overview and Problem Statement

Vector spatial datasets across utility networks, road networks, land-use zoning maps, and cadastral coverages routinely accumulate geometric and topological errors during multi-editor digitizing, CAD/GIS imports, and overlay workflows. Resolving stacked points, multipart geometries, self-intersecting loops, un-noded crossings, dangles, pseudo-nodes, overlapping polygons, interior gaps, and micro-slivers manually is slow and prone to introducing secondary conflicts.

**Vector Data Office Boy** is an all-in-one QGIS 3.x plugin (`qgisMinimumVersion=3.22`, Qt5 and Qt6 compatible) engineered to automate **Point**, **Line**, and **Polygon** topology auditing and geometry cleaning from a dedicated **Plugins -> Vector Data Office Boy** submenu, toolbar dropdown button, and **30 QGIS Processing Toolbox algorithms**:

- **Zero External Runtime Dependencies**: Uses standard PyQGIS and Shapely/GEOS libraries bundled with QGIS so end users can install directly from the QGIS Plugin Manager or a release ZIP without running `pip install`.
- **True Curve and Multi-Format Support**: Supports Shapefiles (`.shp`), GeoPackages (`.gpkg`), GeoJSON, FileGDB (`.gdb`), and live QGIS layers, including curved `CircularString`, `CompoundCurve`, and `CurvePolygon` features (segmentized at configurable `Curve Chord Tolerance` while leaving untouched curved features intact).
- **Automatic Read-Only Memory Fallback**: When a source layer is read-only or locked (such as CSV, KML, GPX, read-only permissions, or `.sr.lock` files), **Fix It** automatically writes repaired geometries into a new `<LayerName>_Cleaned` temporary memory layer added to the QGIS project.
- **Automatic Metric CRS Normalization**: Layers stored in geographic coordinates (such as `EPSG:4326` degrees) or non-metric projections are transparently projected to an appropriate local UTM metric CRS for accurate meter and square-meter calculations, then converted back to the source CRS with 3D Z-dimension preservation.
- **Interactive Help Panel with Visual Diagrams**: Every dialog includes a right-hand **Help** panel (`QTextBrowser`), 15 `?` tool help buttons, and 15 vertical topology diagrams explaining each rule, parameter trade-off, and repair strategy.

---

## Core Topology Tools and Scan Output Colors

Vector Data Office Boy covers **15 topology rules** across **Point**, **Line**, and **Polygon** workflows. Every **Scan** button creates or replaces a styled temporary memory layer without closing the dialog, and every **Fix It** button repairs geometries in place (or writes `<LayerName>_Cleaned` on read-only sources) and refreshes the map canvas immediately.

### Point Topology (2 Tools)

| Order | Rule | Error Type Key | Temporary Memory Layer Name | Color | Scan Output | Fix It Behavior |
|---|---|---|---|---|---|---|
| 1 | Duplicate Points | `POINT_DUPLICATE` | `Error_Point_Duplicate` | Red (`#FF2400`, white outline) | Point markers at duplicate/clustered centroids within distance tolerance and attribute rules | Keeps most complete, lowest FID, or highest FID feature, or nudges stacked points radially |
| 2 | Multipart Points | `POINT_MULTIPART` | `Error_Point_Multipart` | Orange (`#FF8C00`, white outline) | Point markers locating `MultiPoint` features with > 1 part | Explodes `MultiPoint` records into single-part `Point` features with duplicated attributes |

### Line Topology (9 Tools Across 4 Sub-Tabs)

| Sub-Tab | Rule | Error Type Key | Temporary Memory Layer Name | Color & Geometry | Scan Output & Fix It Behavior |
|---|---|---|---|---|---|
| 1. Geometry & Shape | 1.1 Must Be Single Part | `LINE_MULTIPART` | `Error_Line_Multipart` | Orange (`#FF8C00`), `3.0 mm` LineString | Detects `MultiLineString` features; optionally welds touching parts first, then explodes to single-part `LineString` records |
| 1. Geometry & Shape | 1.2 Must Not Self-Overlap | `LINE_SELF_OVERLAP` | `Error_Line_Self_Overlap` | Deep Orange (`#FF5500`), `3.5 mm` LineString | Detects single-feature doubled-back segments; deduplicates overlapping sub-segments |
| 1. Geometry & Shape | 1.3 Must Not Self-Intersect | `LINE_SELF_INTERSECT` | `Error_Line_Self_Intersection` | Magenta (`#E6007A`), `4.5 mm` Point | Detects interior self-crossings (allowing valid closed loops); splits at crossings or prunes small accidental loops |
| 1. Geometry & Shape | 1.4 Sharp Road Cornering | `LINE_SHARP_CORNER` | `Error_Line_Sharp_Corner` | Blue (`#0077FF`), `4.5 mm` Point | Detects acute bends below threshold (optionally protecting degree >= 3 junctions); rounds corners with quadratic Bezier fillets or prunes spike vertices |
| 2. Inter-Line | 2.1 Must Not Overlap | `LINE_OVERLAP` | `Error_Line_Overlap` | Red (`#FF2400`), `3.5 mm` LineString | Detects pairwise collinear overlaps (with optional 3D Z or elevation field separation); subtracts overlaps using FID, length, or completeness priority |
| 2. Inter-Line | 2.2 Must Not Intersect | `LINE_INTERSECT` | `Error_Line_Intersection` | Crimson (`#D90429`), `4.5 mm` Point | Detects un-noded pairwise crossings (with optional 3D Z or elevation field exemption); splits both lines or trims short crossing tails |
| 2. Inter-Line | 2.3 Must Not Touch Interior | `LINE_TOUCH_INTERIOR` | `Error_Line_Touch_Interior` | Cyan (`#00B4D8`), `4.5 mm` Point | Detects T-junction endpoints touching the interior of another line; splits target lines at touching nodes |
| 3. Connectivity | 3.1 Must Not Have Dangles | `LINE_DANGLE` | `Error_Line_Dangle` | Purple (`#9B30FF`), `4.5 mm` Point | Detects undershoots, overshoots, and optional free endpoints (with dataset bbox or custom polygon AOI perimeter exemption); snaps/ray-extends undershoots and trims overshoots |
| 4. Simplification | 4.1 Must Not Have Pseudo Nodes | `LINE_PSEUDO_NODE` | `Error_Line_Pseudo_Node` | Yellow (`#FFD700`), `4.5 mm` Point | Detects degree-2 pseudo-nodes matching attributes; merges compatible chains while preserving degree >= 3 junctions |

### Polygon Topology (4 Tools)

| Order | Section | Error Type Key | Temporary Memory Layer Name | Fill & Stroke Color | Scan Output | Fix It Behavior |
|---|---|---|---|---|---|---|
| 1 | Ring Self-Intersection | `RING_SELF_INTERSECTION` | `Error_Ring_Self_Intersection` | Orange (`#FF8C00`, `5.0 mm`) | Circular `5 m` marker polygons at invalid ring crossings and acute boundary spikes | Repairs invalid rings via structure-preserving `make_valid` + polygonal filtering, and optionally prunes acute boundary spikes |
| 2 | Overlap Polygon | `OVERLAP` | `Error_Overlap_Polygon` | Red (`#FF2400`, `1.5 mm`) | Exact polygonal footprint of pairwise intersections and 100% contained overlaps | Cuts interior holes in host polygons for contained enclaves (Option A default) and eliminates partial/micro overlaps via precision coverage noding |
| 3 | Internal Gap | `GAP` | `Error_Internal_Gap` | Purple (`#9B30FF`, `5.0 mm`) | Exact geometry of interior voids extracted strictly from `unary_union.interiors` | Merges every internal gap into an adjacent polygon while strictly preserving outer dataset boundaries (`exterior`) |
| 4 | Sliver Polygon | `SLIVER_POLYGON` | `Error_Sliver_Polygon` | Yellow (`#FFD700`, `5.0 mm`) | Standalone micro/thin slivers and tiny disconnected `MultiPolygon` sub-parts | Prunes micro `MultiPolygon` fragments and merges standalone slivers into touching neighbors |

### Diagnostic Scan Attribute Schemas

Each geometry family writes a canonical attribute schema onto temporary error layers (omitting verbose `details` and `fix_method` columns):

- **Point Scan Schema (10 Columns)**: `error_id`, `error_type`, `severity`, `fid_1`, `fid_2`, `oid_ref`, `dist_m`, `cluster_sz`, `error_x`, `error_y`
- **Line Scan Schema (11 Columns)**: `error_id`, `error_type`, `severity`, `fid_1`, `fid_2`, `oid_ref`, `length_m`, `dist_m`, `angle_deg`, `error_x`, `error_y`
- **Polygon Scan Schema (11 Columns)**: `error_id`, `error_type`, `severity`, `fid_1`, `fid_2`, `oid_ref`, `area_m2`, `perim_m`, `pp_index`, `error_x`, `error_y`

### QGIS Processing Toolbox Integration (30 Algorithms)

All **15 Scan** and **15 Fix** operations are registered under **Processing Toolbox -> Vector Data Office Boy**:

- **Point Topology (Scan & Fix - 4 Algorithms)**: `scan_point_duplicates`, `scan_point_multiparts`, `fix_point_duplicates`, `fix_point_multiparts`
- **Line Topology (Scan & Fix - 18 Algorithms)**: `scan_line_multiparts`, `scan_line_self_overlaps`, `scan_line_self_intersections`, `scan_line_sharp_corners`, `scan_line_overlaps`, `scan_line_intersections`, `scan_line_touch_interior`, `scan_line_dangles`, `scan_line_pseudo_nodes`, plus corresponding `fix_line_*` algorithms
- **Topology Audit & Geometry Cleaning - Polygon (8 Algorithms)**: `scan_ring_self_intersections`, `scan_overlaps`, `scan_internal_gaps`, `scan_slivers`, `fix_ring_self_intersections`, `fix_overlaps`, `fix_internal_gaps`, `fix_slivers`

---

## Installation Guide

### Option 1: Official QGIS Plugin Repository (Recommended for End Users)

1. Open **QGIS Desktop** (3.22 or newer).
2. Navigate to **Plugins -> Manage and Install Plugins...**.
3. Open the **All** tab and search for **Vector Data Office Boy**.
4. Click **Install Plugin**, then launch **Point Topology**, **Line Topology**, or **Polygon Topology** from **Plugins -> Vector Data Office Boy** or the toolbar dropdown button.

### Option 2: Install from GitHub Releases ZIP

1. Download `vector_data_office_boy.zip` and `SHA256SUMS.txt` from the [GitHub Releases](https://github.com/Anovvy/vector-data-office-boy/releases) page.
2. Optionally verify the archive checksum:
   ```bash
   sha256sum -c SHA256SUMS.txt
   ```
3. In QGIS, open **Plugins -> Manage and Install Plugins... -> Install from ZIP**.
4. Browse to `vector_data_office_boy.zip` and click **Install Plugin**.

### Option 3: Local Developer Installation and PyQGIS Verification

Developers working from a cloned repository can install the plugin directly into the active QGIS profile (`default` by default) and run an offscreen PyQGIS smoke check across all 3 dialogs, 15 help diagrams, and 30 Processing algorithms:

```powershell
# Windows (using QGIS LTR Python)
& "C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat" scripts\install_to_local_qgis.py --verify
```

```bash
# Linux / macOS
python3 scripts/install_to_local_qgis.py --verify
```

---

## User Guide and Parameter Reference

Each dialog (**Point Topology**, **Line Topology**, and **Polygon Topology**) is structured with **Parameters** and **Log** tabs, a shared progress bar, a **Close** button, and a right-hand **Help** panel (`QTextBrowser`). Hovering, focusing, or clicking any widget—or clicking any section's **`?`** button—displays detailed guidance and vertical topology diagrams.

### Shared Execution Controls

- **Input Vector Layer (`cmbInputLayer`) & Refresh (`btnRefreshLayers`)**: Selects eligible layers of the matching geometry family (automatically excluding plugin diagnostic error layers).
- **Process selected features only (`chkSelectedOnly`, Point/Line/Polygon)**: Limits scanning and repair strictly to selected features on the active layer (also protecting unselected curved features).
- **Curve Chord Tolerance (`spinCurveChordTol`, default `0.0050 m`)**: Controls segmentization precision when evaluating `CircularString`, `CompoundCurve`, and `CurvePolygon` geometries.
- **Recalculate geometry attribute fields (`chkRecalcAttrs`, Line/Polygon, default `Checked`)**: Updates existing area/perimeter columns (`LUAS_HA`, `Shape_Area`, `Shape_Le_1`) on Polygon layers or length columns (`Shape_Leng`, `Shape_Le_1`, `PANJANG_M`, `LENGTH_M`) on Line layers after **Fix It**.

### Multi-Field Attribute Matching Mode (Point Duplicates & Line Pseudo-Nodes)

Both **1. Duplicate Points** and **4.1 Must Not Have Pseudo Nodes** support three flexible attribute comparison modes via **Attribute Matching Mode**:

1. **`(All Non-ID Attributes)`** *(Default)*: Compares all non-identifier attribute fields (excluding `FID`, `OID`, `OBJECTID`, `GlobalID`, `UUID`, `Shape_*`, and length/area fields), protecting stacked multi-floor POIs or distinct road classifications.
2. **`(Ignore Attributes)`**: Evaluates spatial coincidence or endpoint connectivity regardless of attribute values.
3. **`Select Specific Fields (1 or more)...`**: Reveals an interactive checkable field list with **Select All**, **Clear**, and a live counter so you can require exact agreement across 1, 2, or N specific attribute columns (e.g., `NAME` + `FLOOR` or `ROAD_NAME` + `SURFACE`).

### Point Topology Parameters

| Section | Parameter | Default | Options / Range |
|---|---|---|---|
| 1. Duplicate Points | Cluster Distance Tolerance (m) | `0.0010 m` | `0.0000` - `1000.0000 m` |
| 1. Duplicate Points | Attribute Matching Mode | `(All Non-ID Attributes)` | All Non-ID, Ignore Attributes, Selected Specific Fields (1 or more) |
| 1. Duplicate Points | Resolution Rule | `Delete Duplicate (Keep Most Complete Attributes)` | Keep Most Complete, Keep Lowest FID, Keep Highest FID, Offset / Nudge Duplicates Radially |
| 1. Duplicate Points | Radial Offset Distance (m) | `1.00 m` | `0.01` - `1000.00 m` (active when Radial Offset rule is selected) |
| 2. Multipart Points | Scan / Fix It | - | Explodes `MultiPoint` features into single-part `Point` features |

### Line Topology Parameters

| Sub-Tab & Section | Key Parameters & Defaults | Strategies / Options |
|---|---|---|
| 1.1 Must Be Single Part | `Merge contiguous segments before exploding` (`False`) | Welds connected segments via `linemerge` or directly explodes `MultiLineString` parts |
| 1.2 Must Not Self-Overlap | `Minimum Self-Overlap Length (m)` (`0.0100 m`) | Deduplicates retraced sub-segments within single lines |
| 1.3 Must Not Self-Intersect | `Self-Intersection Fix Rule` (`Split at Self-Intersection Point`), `Max Loop Length to Remove (m)` (`5.00 m`) | `Split at Self-Intersection Point`, `Remove Small Self-Intersecting Loop` |
| 1.4 Sharp Road Cornering | `Minimum Corner Angle` (`30.0 deg`), `Max Adjacent Leg Length` (`0.00 m` = off), `Ignore Junctions` (`True`), `Fillet Distance` (`3.00 m`), `Smoothing Segments` (`5`) | `Round Corner with Bezier Fillet`, `Prune Sharp Kickback Vertex` |
| 2.1 Must Not Overlap | `Min Overlap Length` (`0.0100 m`), `Elevation / Grade Mode` (`None`), `Z Tolerance` (`2.00 m`) | `Keep Lower FID`, `Keep Longer Feature`, `Keep Most Complete Attributes`; supports 3D `z_coord` or elevation attribute field |
| 2.2 Must Not Intersect | `Elevation / Grade Mode` (`None`), `Z Tolerance` (`2.00 m`), `Max Tail Length to Trim` (`3.00 m`) | `Split Both Lines at Crossing`, `Trim Short Tail`; supports 3D `z_coord` or elevation attribute field |
| 2.3 Must Not Touch Interior | `Endpoint Snap Tolerance` (`0.00010 m`) | Splits target lines at touching T-junction nodes |
| 3.1 Must Not Have Dangles | `Dangle Mode` (`Near Target Undershoot / Short Overshoot Only`), `Max Undershoot Snap Dist` (`3.00 m`), `Max Overshoot Len` (`3.00 m`), `AOI Boundary` (`None`), `AOI Edge Tolerance` (`1.00 m`), `Split Target at Snap` (`True`), `Trim Overshoots` (`True`) | Dangle modes: Near Target Only, Flag All Free Endpoints; AOI modes: None, Dataset Bounding Box, AOI Polygon Layer; Undershoot rules: `Snap to Nearest Point on Target`, `Ray-Extend Straight Along End Segment` |
| 4.1 Must Not Have Pseudo Nodes | `Attribute Matching Mode` (`All Non-ID Attributes`), `Endpoint Snap Tolerance` (`0.00010 m`) | All Non-ID, Ignore Attributes, Selected Specific Fields (1 or more) |

### Polygon Topology Parameters

| Section | Parameter | Default | Strategies / Options |
|---|---|---|---|
| 1. Ring Self-Intersection | `Prune extreme boundary spikes` (`True`), `Minimum Spike Vertex Angle` (`1.00 deg`, `0.05` - `45.00 deg`) | Repairs GEOS invalid rings and prunes acute boundary kickbacks |
| 2. Overlap Polygon | `Overlap Resolution Rule`, `Minimum Overlap Area` (`0.000100 m2`), `Include micro-overlaps` (`False`) | `Cut Hole in Host Polygon` (Option A default), `Subtract Overlap from Larger Polygon`, `Keep Lower FID` |
| 3. Internal Gap | `Gap Merge Rule` | `Longest Shared Boundary`, `Largest Neighbor Area`, `Smallest Neighbor Area` (outer dataset boundary strictly preserved) |
| 4. Sliver Polygon | `Absolute Sliver Area` (`10.0000 m2`), `Polsby-Popper Threshold` (`0.0550`), `Max Area for Compactness` (`150.00 m2`), `Min MultiPolygon Part Area` (`1.0000 m2`), `Sliver Merge Rule` | `Longest Shared Boundary`, `Largest Neighbor Area`, `Same Attribute Class` |

---

## Development, Testing, Security, and CI/CD

### Local Development Setup

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux / macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
```

### Benchmark Dataset Immutability

The repository includes a real-world polygon shapefile at `data_test/vector_data_test.shp` (996 polygon features in `EPSG:32748`). Automated tests **never** mutate `data_test/vector_data_test.shp` in place; `tests/conftest.py` copies all shapefile sidecars into isolated temporary directories (`tmp_path`) and verifies the SHA-256 digest of the original benchmark file remains unchanged.

### Verification Commands

```bash
# Lint checks
ruff check .

# Security SAST audit
bandit -c pyproject.toml -r scripts vector_data_office_boy

# Full test suite (PyQGIS tests run automatically when executed inside QGIS Python)
pytest -v

# Package and validate plugin ZIP + SHA256SUMS.txt
python scripts/package_plugin.py --validate --check-tag v1.1.0

# Install locally and verify inside headless PyQGIS (example on Windows QGIS LTR)
& "C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat" scripts\install_to_local_qgis.py --verify
```

### CI/CD and Automated Governance Workflows

1. **CI Pipeline (`.github/workflows/ci.yml`)**: Runs Ruff linting, Bandit SAST, Pytest, and `package_plugin.py --validate` on every branch push and Pull Request targeting `main`.
2. **Antigravity PR QA Reviewer (`.github/workflows/pr_qa_review.yml` + `scripts/agy_pr_reviewer.py`)**: Uses Google Antigravity SDK (`LocalAgentConfig` with `policy.deny_all()`, `gemini-3.5-flash-lite` primary and `google-genai` fallback) to audit PR diffs against `AGENT.md` (zero-emoji policy, test immutability, Qt5/Qt6 `.ui` compliance, and spatial edge-case safety).
3. **Weekly Auto-Maintainer (`.github/workflows/auto_maintenance_agent.yml` + `scripts/agy_auto_maintainer.py`)**: Runs every Monday at `02:00 UTC` (`pip-audit`, upstream QGIS release tag check via GitHub API, Pytest, and Antigravity SDK analysis). Opens a review Pull Request if `needs_action=true`; never auto-merges into `main`.
4. **Release CD Pipeline (`.github/workflows/release.yml`)**: Triggers on `v*.*.*` tag pushes, `workflow_dispatch`, or `main` pushes that bump `version=` in `vector_data_office_boy/metadata.txt` (automatically creating and pushing the corresponding `v<version>` tag if absent). Runs the full validation gate (`ruff`, `bandit`, `pytest`, `package_plugin.py --validate --check-tag`) and publishes a GitHub Release with `dist/vector_data_office_boy.zip` and `dist/SHA256SUMS.txt`.

---

## License and Author

- **License**: GNU General Public License v2.0 or later (`GPL-2.0-or-later`). See [LICENSE](LICENSE) and [vector_data_office_boy/LICENSE](vector_data_office_boy/LICENSE).
- **Author**: Bayu Nabiil (`bayunabiil1365@gmail.com`)
- **Repository**: [https://github.com/Anovvy/vector-data-office-boy](https://github.com/Anovvy/vector-data-office-boy)
