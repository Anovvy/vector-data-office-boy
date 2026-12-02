# Vector Data Office Boy

![Vector Data Office Boy Hero Banner](docs/assets/hero_banner.png)

[![CI Pipeline](https://github.com/Anovvy/vector-data-office-boy/actions/workflows/ci.yml/badge.svg)](https://github.com/Anovvy/vector-data-office-boy/actions/workflows/ci.yml)
[![QGIS Plugin Repository](https://img.shields.io/badge/QGIS%20Plugin%20Repo-Vector%20Data%20Office%20Boy-589632.svg)](https://plugins.qgis.org/plugins/vector_data_office_boy/)
[![QGIS Minimum Version](https://img.shields.io/badge/QGIS-%3E%3D%203.22-589632.svg)](https://qgis.org/)
[![Plugin Version](https://img.shields.io/badge/Version-1.1.0-blue.svg)](https://github.com/Anovvy/vector-data-office-boy/releases)
[![License: GPL-2.0-or-later](https://img.shields.io/badge/License-GPL--2.0--or--later-orange.svg)](LICENSE)

## Overview

**Vector Data Office Boy** is a QGIS plugin (`>= 3.22`, Qt5 and Qt6) that finds (**Scan**) and fixes (**Fix It**) **Point**, **Line**, and **Polygon** topology errors automatically.

- **Point, Line, and Polygon Topology**: Covers 15 common geometry and network topology checks with non-destructive scan previews and in-place repair.
- **True Curve and Multi-Format Support**: Works with Shapefile (`.shp`), GeoPackage (`.gpkg`), FileGDB (`.gdb`), GeoJSON, and live QGIS layers—preserving circular arcs/true curves (`CircularString`, `CompoundCurve`, `CurvePolygon`) and falling back cleanly to a temporary memory layer (`<LayerName>_Cleaned`) when a file is read-only or locked.
- **Automatic Metric Processing**: Converts geographic layers (e.g., `EPSG:4326`) to local UTM internally so meter and square-meter tolerances stay consistent while preserving Z values.
- **Zero Extra Dependencies**: Runs with QGIS's built-in PyQGIS and Shapely/GEOS.

---

## Supported Topology Tools

### Point Topology (2 Tools)

| Tool | What It Finds (Scan) | What It Fixes (Fix It) |
|---|---|---|
| Duplicate Points | Coincident or clustered points within tolerance (matching all non-ID attributes, ignoring attributes, or matching 1 or more selected fields) | Keeps the most complete, lowest-FID, or highest-FID point, or nudges stacked duplicates radially |
| Multipart Points | `MultiPoint` features containing multiple point parts | Explodes each `MultiPoint` into single-part `Point` features while duplicating attributes |

### Line Topology (9 Tools)

| Tool | What It Finds (Scan) | What It Fixes (Fix It) |
|---|---|---|
| Must Be Single Part | Multi-part `MultiLineString` features | Optionally welds touching segments, then explodes into single-part `LineString` features |
| Must Not Self-Overlap | Single lines that double back over themselves | Removes duplicated overlapping sub-segments inside a feature |
| Must Not Self-Intersect | Self-crossing line interiors (allowing valid closed loops) | Splits at the crossing point or removes small accidental loops |
| Sharp Road Cornering | Acute bends and vertex kickbacks below an angle threshold (optionally protecting junctions) | Rounds corners smoothly or prunes sharp kickback vertices |
| Must Not Overlap | Overlapping segments shared by different lines (with optional Z or elevation field separation) | Subtracts overlaps using lower FID, longer line, or most complete attributes |
| Must Not Intersect | Un-noded line crossings (with optional Z or elevation field exemption) | Splits both lines at crossings or trims short crossing tails |
| Must Not Touch Interior | T-junction endpoints meeting another line's interior without a node | Splits the target line at the touching point so connectivity is properly noded |
| Must Not Have Dangles | Undershoots, overshoots, and optional free endpoints (with dataset bounding-box or AOI polygon exemptions) | Snaps or ray-extends undershoots to nearby lines and trims short overshoots |
| Must Not Have Pseudo Nodes | Unnecessary degree-2 nodes where attributes match (all non-ID fields, ignore attributes, or 1 or more selected fields) | Merges compatible chains into continuous lines while preserving intersections |

### Polygon Topology (4 Tools)

| Tool | What It Finds (Scan) | What It Fixes (Fix It) |
|---|---|---|
| Ring Self-Intersection | Invalid self-crossing polygon rings and extreme acute boundary spikes | Repairs invalid rings into valid polygons and optionally prunes boundary spikes |
| Overlap Polygon | Partial boundary overlaps and polygons 100% contained inside a host polygon | Cuts interior holes for contained enclaves, subtracts overlaps by host/FID priority, or removes micro-overlaps |
| Internal Gap | Interior voids enclosed between adjacent polygons | Merges each internal gap into an adjacent neighbor while strictly preserving outer dataset boundaries |
| Sliver Polygon | Micro-slivers, thin elongated polygons, and tiny disconnected sub-parts | Removes tiny multipart fragments and merges slivers into touching neighbors by boundary, area, or attribute |

All **30 Scan and Fix algorithms** are also registered in **QGIS Processing Toolbox -> Vector Data Office Boy** for batch processing and Graphical Modeler workflows.

---

## Installation

1. **QGIS Plugin Manager (Recommended)**: Open **Plugins -> Manage and Install Plugins... -> All**, search **Vector Data Office Boy**, and click **Install Plugin**.
2. **GitHub Releases ZIP**: Download `vector_data_office_boy.zip` and `SHA256SUMS.txt` from [GitHub Releases](https://github.com/Anovvy/vector-data-office-boy/releases), optionally verify with `sha256sum -c SHA256SUMS.txt`, and install via **Plugins -> Manage and Install Plugins... -> Install from ZIP**.
3. **Local Profile Install (Developers)**: From a cloned repository, run `scripts/install_to_local_qgis.py --verify` using QGIS Python (on Windows QGIS LTR: `& "C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat" scripts\install_to_local_qgis.py --verify`).

---

## Development & Verification

Install development dependencies in a virtual environment with `pip install -r requirements-dev.txt`, then run the verification suite:

```bash
ruff check .
bandit -c pyproject.toml -r scripts vector_data_office_boy
pytest -v
python scripts/package_plugin.py --validate --check-tag v1.1.0
```

Automated tests copy sample datasets from `data_test/` (such as `data_test/demo_data_polygon.shp`) into isolated temporary directories so source fixtures are never mutated; GitHub Actions handles CI checks, PR QA review, weekly dependency maintenance, and tagged releases.

---

## License & Author

- **License**: GNU General Public License v2.0 or later (`GPL-2.0-or-later`) — see [LICENSE](LICENSE) and [vector_data_office_boy/LICENSE](vector_data_office_boy/LICENSE).
- **Author**: Bayu Nabiil (`bayunabiil1365@gmail.com`)
- **Repository**: [https://github.com/Anovvy/vector-data-office-boy](https://github.com/Anovvy/vector-data-office-boy)
