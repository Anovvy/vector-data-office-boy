"""PyQGIS controller for the Line Topology auditing and cleaning dialog."""

from __future__ import annotations

import traceback
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from qgis.core import QgsProject, QgsVectorLayer, QgsWkbTypes
from qgis.PyQt import QtCore, QtWidgets, uic
from qgis.PyQt.QtCore import QEvent, Qt

from vector_data_office_boy.processing_provider.core_bridge import (
    ERROR_LINE_DANGLE,
    ERROR_LINE_INTERSECT,
    ERROR_LINE_MULTIPART,
    ERROR_LINE_OVERLAP,
    ERROR_LINE_PSEUDO_NODE,
    ERROR_LINE_SELF_INTERSECT,
    ERROR_LINE_SELF_OVERLAP,
    ERROR_LINE_SHARP_CORNER,
    ERROR_LINE_TOUCH_INTERIOR,
    build_line_dangle_config,
    build_line_intersect_config,
    build_line_multipart_config,
    build_line_overlap_config,
    build_line_pseudo_node_config,
    build_line_self_intersect_config,
    build_line_self_overlap_config,
    build_line_sharp_corner_config,
    build_line_touch_interior_config,
    ensure_core_available,
    extract_aoi_wkb_from_layer,
    extract_operation_summary,
    fix_line_dangles,
    fix_line_intersections,
    fix_line_multiparts,
    fix_line_overlaps,
    fix_line_pseudo_nodes,
    fix_line_self_intersections,
    fix_line_self_overlaps,
    fix_line_sharp_corners,
    fix_line_touch_interior,
    invoke_core_operation,
    register_error_layer,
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
from vector_data_office_boy.ui.common import (
    build_help_html,
    configure_help_browser_resources,
    configure_split_dialog_layout,
    get_validated_layer,
    install_help_event_filters,
    notify_memory_fallback,
    populate_attr_match_mode_combo,
    populate_checkable_field_list,
    populate_vector_layer_combo,
    set_all_checkable_fields,
    update_checked_fields_label,
    upsert_summary_row,
    validate_attr_match_fields,
)

_UI_PATH = Path(__file__).resolve().parent / "line_dialog_base.ui"
FORM_CLASS, _ = uic.loadUiType(str(_UI_PATH))

PARAMETER_HELP_DOCS: dict[str, str] = {
    "cmbInputLayer": build_help_html(
        "Input Line Layer",
        "Vector Layer Selector (LineString / MultiLineString) | Default: Active Line Layer",
        "Selects the target line network layer in the current QGIS project for <b>Scan</b> or "
        "in-place <b>Fix It</b> execution. Plugin diagnostic layers are excluded automatically.",
        [
            (
                "Supported Sources:",
                "<ul>"
                "<li><b>Shapefiles, GeoPackage, GeoJSON, FileGDB:</b> Full scan and atomic overwrite "
                "support, including true curved geometries (CircularString / CompoundCurve).</li>"
                "<li><b>Geographic CRS Layers (e.g., EPSG:4326):</b> Metric tolerances (meters) are "
                "evaluated internally in a local UTM projection and transformed back cleanly.</li>"
                "</ul>",
            ),
        ],
    ),
    "btnRefreshLayers": build_help_html(
        "Refresh Layer List",
        "Action Button | Non-Closing",
        "Synchronizes the input line layer, attribute field dropdowns, and AOI polygon layer list "
        "with the active QGIS project.",
        [],
    ),
    "chkRecalcAttrs": build_help_html(
        "Recalculate Line Length Attribute Fields",
        "Boolean Checkbox | Default: Checked (True)",
        "Updates existing length columns (<code>Shape_Leng</code>, <code>LEN_M</code>, "
        "<code>LENGTH_M</code>) from repaired line geometries after Fix It.",
        [],
    ),
    "chkSelectedOnly": build_help_html(
        "Process Selected Features Only",
        "Boolean Checkbox | Default: Unchecked (False)",
        "Restricts Scan and Fix It operations to currently selected line features rather than the "
        "entire layer.",
        [],
    ),
    "spinCurveChordTol": build_help_html(
        "Curve Chord Tolerance (m)",
        "DoubleSpinBox (0.0001 to 5.0000 m) | Default: 0.0050 m",
        "Controls how closely curved lines (such as CircularString or CompoundCurve in "
        "GeoPackage/FileGDB layers) are traced when checking topology.",
        [
            (
                "When to Increase:",
                "Increase to <code>0.0200 - 0.1000 m</code> to speed up checks on large layers "
                "with many long road or river curves. "
                "<span class='example'>Example: On a regional highway dataset with thousands of "
                "curved arcs, setting 0.0500 m cuts vertex count and speeds up scanning.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.0010 m</code> for detailed engineering or utility plans where "
                "arcs must match their exact radius. "
                "<span class='example'>Example: Tight roundabout exit curves near parcel lines "
                "stay faithful to CAD radii when lowered to 0.0010 m.</span>",
            ),
        ],
    ),
    "grpLineMultipart": build_help_html(
        "1.1 Must Be Single Part",
        "Line Topology Tool",
        "A multipart line stores disconnected line segments under a single feature row. Exploding "
        "multipart records into separate single-part lines keeps network routing, linear "
        "referencing, and per-segment attributes clean and unambiguous.",
        [
            (
                "What This Tool Does:",
                "<ul>"
                "<li><b>Scan:</b> Flags every MultiLineString feature with multiple disconnected "
                "parts in a temporary Orange error layer.</li>"
                "<li><b>Fix It:</b> Optionally welds touching parts first, then explodes multipart "
                "records into single-part LineString features with copied attributes.</li>"
                "</ul>",
            ),
        ],
        accent_color="#FF8C00",
        badge_text="Orange #FF8C00",
        diagram_file="line_multipart.png",
        diagram_width=270,
    ),
    "chkMergeConnectedFirst": build_help_html(
        "Merge Contiguous Segments Before Exploding",
        "Boolean Checkbox | Default: Unchecked (False)",
        "When enabled, attempts to weld connected segments inside a <code>MultiLineString</code> "
        "feature with identical attributes using <code>linemerge</code> before exploding disjoint "
        "parts into separate single-part features.",
        [],
        accent_color="#FF8C00",
        badge_text="Orange #FF8C00",
    ),
    "btnScanLineMultipart": build_help_html(
        "Scan - 1.1 Must Be Single Part",
        "Diagnostic Action Button | Non-Closing",
        "Flags every <code>MultiLineString</code> feature with more than one disconnected part "
        "and generates a styled diagnostic line layer in <b>Orange (#FF8C00)</b>.",
        [],
        accent_color="#FF8C00",
        badge_text="Orange #FF8C00",
    ),
    "btnFixLineMultipart": build_help_html(
        "Fix It - 1.1 Must Be Single Part",
        "In-Place Repair Action Button | Non-Closing",
        "Explodes multi-part line features into single-part <code>LineString</code> records while "
        "duplicating original attributes onto each emitted segment.",
        [],
        accent_color="#FF8C00",
        badge_text="Orange #FF8C00",
    ),
    "grpLineSelfOverlap": build_help_html(
        "1.2 Must Not Self-Overlap",
        "Line Topology Tool",
        "A self-overlap occurs when a single line feature doubles back and retraces part of its "
        "own geometry. Self-overlapping segments inflate measured line length and create ambiguous "
        "loops during network topology construction.",
        [
            (
                "What This Tool Does:",
                "<ul>"
                "<li><b>Scan:</b> Detects single-feature retraced segments above the minimum "
                "overlap length in a temporary Deep Orange error layer.</li>"
                "<li><b>Fix It:</b> Strips redundant doubled-back sub-segments while preserving "
                "the valid primary path.</li>"
                "</ul>",
            ),
        ],
        accent_color="#FF5500",
        badge_text="Deep Orange #FF5500",
        diagram_file="line_self_overlap.png",
        diagram_width=270,
    ),
    "spinSelfOverlapMinLen": build_help_html(
        "Minimum Self-Overlap Length (m)",
        "DoubleSpinBox (0.0000 to 1000.0000 m) | Default: 0.0100 m",
        "Shortest doubled-back overlap (in meters) inside a single line required to flag and "
        "remove a self-overlap.",
        [
            (
                "When to Increase:",
                "Increase to <code>0.5000 - 2.0000 m</code> to focus on noticeable retraced lines "
                "first and skip tiny GPS or digitizing folds. "
                "<span class='example'>Example: Raising this to 1.0000 m catches long accidental "
                "backtracks along a road while ignoring 5 cm vertex jitter.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.0010 m</code> or <code>0.0000 m</code> for strict cleanup so "
                "even tiny backtracked spikes are removed. "
                "<span class='example'>Example: Before building a network topology graph, set "
                "0.0000 m to remove every duplicate sub-segment.</span>",
            ),
        ],
        accent_color="#FF5500",
        badge_text="Deep Orange #FF5500",
    ),
    "btnScanLineSelfOverlap": build_help_html(
        "Scan - 1.2 Must Not Self-Overlap",
        "Diagnostic Action Button | Non-Closing",
        "Detects single-feature line segments that retrace or overlap themselves and outputs a "
        "styled line error layer.",
        [],
        accent_color="#FF5500",
        badge_text="Deep Orange #FF5500",
    ),
    "btnFixLineSelfOverlap": build_help_html(
        "Fix It - 1.2 Must Not Self-Overlap",
        "In-Place Repair Action Button | Non-Closing",
        "Removes redundant doubled-back sub-segments while preserving non-overlapping geometry.",
        [],
        accent_color="#FF5500",
        badge_text="Deep Orange #FF5500",
    ),
    "grpLineSelfIntersect": build_help_html(
        "1.3 Must Not Self-Intersect",
        "Line Topology Tool",
        "A line self-intersection occurs when a single line crosses over itself (such as a figure-8 "
        "twist or accidental pigtail loop). Planar network rules require splitting crossings or "
        "pruning unintended loops so routing edges remain topologically simple.",
        [
            (
                "What This Tool Does:",
                "<ul>"
                "<li><b>Scan:</b> Locates interior self-crossing points within individual lines and "
                "outputs a temporary Magenta point error layer.</li>"
                "<li><b>Fix It:</b> Splits the line cleanly at self-intersections or removes short "
                "closed loops below the configured length threshold.</li>"
                "</ul>",
            ),
        ],
        accent_color="#E6007A",
        badge_text="Magenta #E6007A",
        diagram_file="line_self_intersect.png",
        diagram_width=270,
    ),
    "cmbSelfIntersectRule": build_help_html(
        "Self-Intersection Fix Rule",
        "ComboBox | Default: Split at Self-Intersection Point",
        "Selects how interior self-intersections (figure-8 or crossing loops inside one feature) "
        "are resolved during <b>Fix It</b>.",
        [
            (
                "Strategies:",
                "<ul>"
                "<li><b>Split at Self-Intersection Point:</b> Nodes and splits the feature at "
                "every crossing into clean simple segments.</li>"
                "<li><b>Remove Small Self-Intersecting Loop:</b> Prunes closed accidental loops "
                "shorter than <b>Max Loop Length to Remove</b> (splitting larger loops).</li>"
                "</ul>",
            ),
        ],
        accent_color="#E6007A",
        badge_text="Magenta #E6007A",
    ),
    "spinMaxLoopLen": build_help_html(
        "Max Loop Length to Remove (m)",
        "DoubleSpinBox (0.00 to 10000.00 m) | Default: 5.00 m",
        "Maximum perimeter (in meters) for a closed self-intersecting loop to be deleted when "
        "<b>Remove Small Self-Intersecting Loop</b> is selected. Loops longer than this are split "
        "instead.",
        [
            (
                "When to Increase:",
                "Increase to <code>15.00 - 30.00 m</code> when cleaning messy GPS tracks or rough "
                "digitizing that left larger accidental pigtails. "
                "<span class='example'>Example: A 12 m GPS drift loop from pausing at a junction "
                "gets removed automatically when set to 15.00 m.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.50 - 2.00 m</code> to protect real cul-de-sac loops or small "
                "roundabouts so they are split cleanly instead of deleted. "
                "<span class='example'>Example: Keep at 1.00 m in urban street data so only tiny "
                "digitizing twists are removed.</span>",
            ),
        ],
        accent_color="#E6007A",
        badge_text="Magenta #E6007A",
    ),
    "btnScanLineSelfIntersect": build_help_html(
        "Scan - 1.3 Must Not Self-Intersect",
        "Diagnostic Action Button | Non-Closing",
        "Detects interior self-crossing points within individual line features and creates a "
        "point error layer.",
        [],
        accent_color="#E6007A",
        badge_text="Magenta #E6007A",
    ),
    "btnFixLineSelfIntersect": build_help_html(
        "Fix It - 1.3 Must Not Self-Intersect",
        "In-Place Repair Action Button | Non-Closing",
        "Repairs self-intersecting lines using the selected split or small-loop removal strategy.",
        [],
        accent_color="#E6007A",
        badge_text="Magenta #E6007A",
    ),
    "grpLineSharpCorner": build_help_html(
        "1.4 Sharp Road Cornering",
        "Line Topology Tool",
        "Sharp line corners are abrupt acute vertex bends or digitizing kickbacks along roads, "
        "paths, or contours. Smoothing tight bends or pruning sharp spike vertices improves "
        "cartographic legibility and vehicle-path geometry quality.",
        [
            (
                "What This Tool Does:",
                "<ul>"
                "<li><b>Scan:</b> Detects acute interior vertices sharper than the minimum corner "
                "angle (optionally skipping intersections) in a temporary Blue point error layer.</li>"
                "<li><b>Fix It:</b> Rounds sharp corners using a Bezier fillet curve or prunes "
                "errant kickback vertices directly.</li>"
                "</ul>",
            ),
        ],
        accent_color="#0077FF",
        badge_text="Blue #0077FF",
        diagram_file="line_sharp_corner.png",
        diagram_width=270,
    ),
    "spinMinCornerAngle": build_help_html(
        "Minimum Corner Angle (deg)",
        "DoubleSpinBox (1.0 to 179.0 deg) | Default: 30.0 deg",
        "Any interior corner sharper than this angle (in degrees) is flagged as a sharp bend or "
        "digitizing spike.",
        [
            (
                "When to Increase:",
                "Increase to <code>45.0 - 70.0 deg</code> to catch more moderately sharp turns on "
                "high-speed roads, rails, or generalized contours that should look smoother. "
                "<span class='example'>Example: Highway routing lines with jerky 50-degree kinks "
                "get flagged and rounded when set to 60.0 deg.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>5.0 - 15.0 deg</code> to catch only extreme hairpin spikes while "
                "leaving valid tight switchbacks or city corners alone. "
                "<span class='example'>Example: Mountain switchback roads with real 25-degree "
                "turns stay intact when set to 15.0 deg.</span>",
            ),
        ],
        accent_color="#0077FF",
        badge_text="Blue #0077FF",
    ),
    "spinMaxLegLen": build_help_html(
        "Max Adjacent Leg Length (m)",
        "DoubleSpinBox (0.00 to 10000.00 m) | Default: 0.00 m",
        "Limits detection to corners whose shorter neighboring segment is within this length (in "
        "meters). Set to <code>0.00 m</code> to check all sharp corners regardless of length.",
        [
            (
                "When to Increase:",
                "Increase from <code>0.00 m</code> to a specific limit like <code>5.00 - 20.00 m</code> "
                "to catch wider digitizing zigzags while ignoring real long hairpin turns. "
                "<span class='example'>Example: Setting 10.00 m catches accidental 4 m spikes near "
                "intersections without touching real 100 m hairpin bends.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.50 - 2.00 m</code> (above zero) to clean only micro-glitches "
                "caused by accidental double-clicks, or set <code>0.00 m</code> to turn the length "
                "filter off completely. <span class='example'>Example: Set to 1.50 m to fix only "
                "short vertex kickbacks under 1.5 meters.</span>",
            ),
        ],
        accent_color="#0077FF",
        badge_text="Blue #0077FF",
    ),
    "chkIgnoreJunctions": build_help_html(
        "Ignore Sharp Angles at Network Junctions",
        "Boolean Checkbox | Default: Checked (True)",
        "Exempts vertices located at road network intersections (degree &gt;= 3) so legitimate "
        "acute highway ramp merges or Y-junctions are preserved.",
        [],
        accent_color="#0077FF",
        badge_text="Blue #0077FF",
    ),
    "cmbSharpCornerRule": build_help_html(
        "Sharp Corner Fix Rule",
        "ComboBox | Default: Round Corner with Bezier Fillet",
        "Chooses how acute corners are repaired during <b>Fix It</b>.",
        [
            (
                "Strategies:",
                "<ul>"
                "<li><b>Round Corner with Bezier Fillet:</b> Replaces the sharp apex with a smooth "
                "quadratic Bezier curve set back by <b>Fillet Distance</b>.</li>"
                "<li><b>Prune Sharp Kickback Vertex:</b> Removes the errant spike vertex directly "
                "when cleaning accidental overshoot zigzags.</li>"
                "</ul>",
            ),
        ],
        accent_color="#0077FF",
        badge_text="Blue #0077FF",
    ),
    "spinFilletDist": build_help_html(
        "Fillet Distance (m)",
        "DoubleSpinBox (0.10 to 1000.00 m) | Default: 3.00 m",
        "Distance (in meters) stepped back from the corner tip along both lines to start and end "
        "the rounded Bezier curve.",
        [
            (
                "When to Increase:",
                "Increase to <code>5.00 - 15.00 m</code> to create wider, gentler curves on fast "
                "roads, rivers, or coarse regional maps. "
                "<span class='example'>Example: Arterial roads or railways look much smoother on "
                "a 1:25,000 map when using a 10.00 m fillet.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.50 - 1.50 m</code> in tight urban alleys or narrow corridors "
                "so the curve does not cut across nearby buildings or sidewalks. "
                "<span class='example'>Example: Small residential footpaths near parcel walls "
                "stay inside the path corridor when using 1.00 m.</span>",
            ),
        ],
        accent_color="#0077FF",
        badge_text="Blue #0077FF",
    ),
    "spinSmoothSegments": build_help_html(
        "Bezier Smoothing Segments",
        "SpinBox (1 to 32) | Default: 5",
        "Number of straight steps used to draw each rounded corner curve.",
        [
            (
                "When to Increase:",
                "Increase to <code>8 - 16</code> for very smooth, circular-looking curves on "
                "large-scale maps or big fillet radii. "
                "<span class='example'>Example: Using 10 segments with a 15 m fillet produces a "
                "clean, natural highway bend without visible kinks.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>2 - 4</code> to keep node counts low on small corner trims or "
                "lightweight web maps. <span class='example'>Example: A 1 m corner fillet looks "
                "smooth enough with just 3 segments and keeps file size small.</span>",
            ),
        ],
        accent_color="#0077FF",
        badge_text="Blue #0077FF",
    ),
    "btnScanLineSharpCorner": build_help_html(
        "Scan - 1.4 Sharp Road Cornering",
        "Diagnostic Action Button | Non-Closing",
        "Detects acute interior vertices below <b>Minimum Corner Angle</b> and outputs a point "
        "error layer styled in <b>Blue (#0077FF)</b>.",
        [],
        accent_color="#0077FF",
        badge_text="Blue #0077FF",
    ),
    "btnFixLineSharpCorner": build_help_html(
        "Fix It - 1.4 Sharp Road Cornering",
        "In-Place Repair Action Button | Non-Closing",
        "Smooths sharp corners with Bezier fillets or prunes spike vertices in place.",
        [],
        accent_color="#0077FF",
        badge_text="Blue #0077FF",
    ),
    "grpLineOverlap": build_help_html(
        "2.1 Must Not Overlap",
        "Line Topology Tool",
        "A line overlap occurs when two distinct line features share a collinear segment on the "
        "same grade level. Overlapping lines double-count network distances and cause ambiguous "
        "edge selection in routing graphs.",
        [
            (
                "What This Tool Does:",
                "<ul>"
                "<li><b>Scan:</b> Detects shared overlapping line segments (with optional 3D or "
                "grade-level exemption) in a temporary Red line error layer.</li>"
                "<li><b>Fix It:</b> Subtracts duplicate overlapping segments from lower-priority "
                "features according to the chosen resolution rule.</li>"
                "</ul>",
            ),
        ],
        accent_color="#FF2400",
        badge_text="Red #FF2400",
        diagram_file="line_overlap.png",
        diagram_width=270,
    ),
    "spinLineOverlapMinLen": build_help_html(
        "Minimum Line Overlap Length (m)",
        "DoubleSpinBox (0.0000 to 1000.0000 m) | Default: 0.0100 m",
        "Shortest shared overlap length (in meters) between two different lines required to flag "
        "an overlap error.",
        [
            (
                "When to Increase:",
                "Increase to <code>0.5000 - 2.0000 m</code> to review major duplicate road or "
                "pipeline segments first without listing tiny endpoint rubs. "
                "<span class='example'>Example: Set to 1.0000 m when auditing a city network to "
                "spot whole overlapping blocks first.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.0000 - 0.0010 m</code> for strict network cleaning so even "
                "millimeter overlaps from coordinate rounding are caught. "
                "<span class='example'>Example: Lower to 0.0001 m before exporting to a routing "
                "engine or enterprise database.</span>",
            ),
        ],
        accent_color="#FF2400",
        badge_text="Red #FF2400",
    ),
    "cmbOverlapElevField": build_help_html(
        "Elevation / Grade Mode (Line Overlap)",
        "Dynamic ComboBox | Default: (None - 2D Planar Mode)",
        "Enables grade-separated bridge/tunnel exemptions when checking pairwise line overlaps.",
        [
            (
                "Modes:",
                "<ul>"
                "<li><b>(None - 2D Planar Mode):</b> Treats all overlapping lines as conflicts.</li>"
                "<li><b>(Use 3D Geometry Z-Coordinate):</b> Ignores overlaps whose 3D Z difference "
                "exceeds <b>Elevation / Z Tolerance (m)</b>.</li>"
                "<li><b>Attribute Field:</b> Compares normalized field values for discrete equality "
                "(e.g., OSM <code>level</code> values <code>0</code>, <code>1</code>, "
                "<code>-1</code>, <code>2</code> or string labels like <code>LAYER</code> / "
                "<code>Z_ORDER</code>). Different non-empty levels are exempt regardless of "
                "<b>Elevation / Z Tolerance (m)</b>.</li>"
                "</ul>",
            ),
        ],
        accent_color="#FF2400",
        badge_text="Red #FF2400",
    ),
    "spinOverlapZTol": build_help_html(
        "Elevation / Z Tolerance (m)",
        "DoubleSpinBox (0.00 to 1000.00 m) | Default: 2.00 m",
        "Minimum 3D vertical Z-coordinate difference (in meters) used in "
        "<b>3D Geometry Z-Coordinate</b> mode to treat two overlapping lines as "
        "separate levels (like a bridge over a road) instead of a conflict.",
        [
            (
                "When to Increase:",
                "Increase to <code>4.00 - 8.00 m</code> when stacked roads or pipes have noisy Z "
                "elevation values so minor height wobble is not treated as separate decks. "
                "<span class='example'>Example: DEM-draped road lines with 3 m height inaccuracy "
                "need 5.00 m so true duplicate lines on the same ground level are still caught.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.50 - 1.50 m</code> for tightly stacked underground pipes or "
                "low pedestrian bridges with accurate vertical surveys. "
                "<span class='example'>Example: Water and fiber ducts buried 1.0 m apart vertically "
                "stay safely separated when set to 0.80 m.</span>",
            ),
        ],
        accent_color="#FF2400",
        badge_text="Red #FF2400",
    ),
    "cmbLineOverlapRule": build_help_html(
        "Line Overlap Resolution Rule",
        "ComboBox (3 Strategies) | Default: Keep Lower FID",
        "Determines which feature keeps the contested shared segment while the other feature has "
        "the overlapping portion subtracted.",
        [],
        accent_color="#FF2400",
        badge_text="Red #FF2400",
    ),
    "btnScanLineOverlap": build_help_html(
        "Scan - 2.1 Must Not Overlap",
        "Diagnostic Action Button | Non-Closing",
        "Detects pairwise collinear overlaps across the line layer and outputs a styled line "
        "error layer in <b>Red (#FF2400)</b>.",
        [],
        accent_color="#FF2400",
        badge_text="Red #FF2400",
    ),
    "btnFixLineOverlap": build_help_html(
        "Fix It - 2.1 Must Not Overlap",
        "In-Place Repair Action Button | Non-Closing",
        "Subtracts redundant overlapping line segments from lower-priority features according to "
        "the selected resolution rule.",
        [],
        accent_color="#FF2400",
        badge_text="Red #FF2400",
    ),
    "grpLineIntersect": build_help_html(
        "2.2 Must Not Intersect",
        "Line Topology Tool",
        "An un-noded intersection occurs when two lines cross through each other's interiors without "
        "sharing a topological vertex or endpoint split. Endpoint-to-interior T-junction touches are "
        "handled separately by <b>2.3 Must Not Touch Interior</b>.",
        [
            (
                "What This Tool Does:",
                "<ul>"
                "<li><b>Scan:</b> Locates un-noded interior-to-interior crossings between distinct features "
                "(respecting optional Z/grade separation) in a temporary Crimson point error layer.</li>"
                "<li><b>Fix It:</b> Splits both crossing lines into clean graph segments or trims "
                "short overshoot tails before splitting.</li>"
                "</ul>",
            ),
        ],
        accent_color="#D90429",
        badge_text="Crimson #D90429",
        diagram_file="line_intersect.png",
        diagram_width=270,
    ),
    "cmbIntersectElevField": build_help_html(
        "Elevation / Grade Mode (Line Intersect)",
        "Dynamic ComboBox | Default: (None - 2D Planar Mode)",
        "Exempts true grade-separated crossings (such as overpasses/underpasses) from planar "
        "intersection splitting.",
        [
            (
                "Modes:",
                "<ul>"
                "<li><b>(None - 2D Planar Mode):</b> Treats all interior crossings as conflicts.</li>"
                "<li><b>(Use 3D Geometry Z-Coordinate):</b> Ignores crossings whose 3D Z difference "
                "exceeds <b>Elevation / Z Tolerance (m)</b>.</li>"
                "<li><b>Attribute Field:</b> Compares normalized field values for discrete equality "
                "(e.g., OSM <code>level</code> values <code>0</code>, <code>1</code>, "
                "<code>-1</code>, <code>2</code> or string labels like <code>LAYER</code> / "
                "<code>Z_ORDER</code>). Different non-empty levels are exempt regardless of "
                "<b>Elevation / Z Tolerance (m)</b>.</li>"
                "</ul>",
            ),
        ],
        accent_color="#D90429",
        badge_text="Crimson #D90429",
    ),
    "spinIntersectZTol": build_help_html(
        "Elevation / Z Tolerance (m)",
        "DoubleSpinBox (0.00 to 1000.00 m) | Default: 2.00 m",
        "Minimum 3D vertical Z-coordinate clearance (in meters) used in "
        "<b>3D Geometry Z-Coordinate</b> mode to treat two crossing lines "
        "as a bridge/tunnel crossing instead of an intersection error.",
        [
            (
                "When to Increase:",
                "Increase to <code>4.00 - 8.00 m</code> when height values are approximate so "
                "normal flat ground crossings are not falsely treated as overpasses. "
                "<span class='example'>Example: Two surface roads draped on rough terrain with a "
                "2.5 m Z offset still split at the junction when set to 4.00 m.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.50 - 1.50 m</code> when surveyed pipes or shallow underpasses "
                "cross with small vertical spacing. <span class='example'>Example: Two utility "
                "lines separated by 1.2 m vertically stay unsplit when set to 1.00 m.</span>",
            ),
        ],
        accent_color="#D90429",
        badge_text="Crimson #D90429",
    ),
    "cmbLineIntersectRule": build_help_html(
        "Intersection Resolution Rule",
        "ComboBox | Default: Split Both Lines at Crossing",
        "Selects how un-noded line crossings are resolved during <b>Fix It</b>.",
        [
            (
                "Strategies:",
                "<ul>"
                "<li><b>Split Both Lines at Crossing:</b> Splits both crossing lines at the "
                "intersection point to enforce planar graph topology.</li>"
                "<li><b>Trim Short Tail:</b> Trims accidental short overshoot tails up to "
                "<b>Max Tail Length to Trim</b> and splits remaining crossings.</li>"
                "</ul>",
            ),
        ],
        accent_color="#D90429",
        badge_text="Crimson #D90429",
    ),
    "spinMaxTrimLen": build_help_html(
        "Max Tail Length to Trim (m)",
        "DoubleSpinBox (0.00 to 10000.00 m) | Default: 3.00 m",
        "Maximum crossing overshoot tail (in meters) trimmed off when <b>Trim Short Tail</b> is "
        "active. Longer crossings are split cleanly instead.",
        [
            (
                "When to Increase:",
                "Increase to <code>5.00 - 15.00 m</code> when rough digitizing left long side-road "
                "tails poking past main arterial lines. <span class='example'>Example: A 6 m "
                "overshoot at a T-intersection is trimmed cleanly instead of creating a tiny stub "
                "when set to 8.00 m.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.50 - 1.50 m</code> to protect short real street stubs, cul-de-sacs, "
                "or spur lines from being deleted. <span class='example'>Example: Short 2.5 m lane "
                "connectors remain split rather than trimmed when lowered to 1.00 m.</span>",
            ),
        ],
        accent_color="#D90429",
        badge_text="Crimson #D90429",
    ),
    "btnScanLineIntersect": build_help_html(
        "Scan - 2.2 Must Not Intersect",
        "Diagnostic Action Button | Non-Closing",
        "Detects un-noded interior crossings between different line features and creates a point "
        "diagnostic layer.",
        [],
        accent_color="#D90429",
        badge_text="Crimson #D90429",
    ),
    "btnFixLineIntersect": build_help_html(
        "Fix It - 2.2 Must Not Intersect",
        "In-Place Repair Action Button | Non-Closing",
        "Splits crossing lines into clean graph edges (or trims short overshoot tails) in place.",
        [],
        accent_color="#D90429",
        badge_text="Crimson #D90429",
    ),
    "grpLineTouchInterior": build_help_html(
        "2.3 Must Not Touch Interior",
        "Line Topology Tool",
        "A T-junction interior touch occurs when one line's endpoint terminates against the "
        "interior of another continuous line without splitting that target line. Interior-to-interior "
        "crossings are handled separately by <b>2.2 Must Not Intersect</b>.",
        [
            (
                "What This Tool Does:",
                "<ul>"
                "<li><b>Scan:</b> Flags endpoints touching the interior of another line (excluding "
                "interior-to-interior crossings) within snap tolerance in a temporary Cyan point error layer.</li>"
                "<li><b>Fix It:</b> Splits each target line at the touching junction point so all "
                "meeting segments connect at a proper topological node.</li>"
                "</ul>",
            ),
        ],
        accent_color="#00B4D8",
        badge_text="Cyan #00B4D8",
        diagram_file="line_touch_interior.png",
        diagram_width=270,
    ),
    "spinTouchInteriorTol": build_help_html(
        "Endpoint Snap Tolerance (m)",
        "DoubleSpinBox (0.00000 to 10.00000 m) | Default: 0.00010 m",
        "Maximum distance (in meters) from a line endpoint to the middle of another line to be "
        "flagged and split as an un-noded T-junction.",
        [
            (
                "When to Increase:",
                "Increase to <code>0.01000 - 0.10000 m</code> when vertices suffer from coordinate "
                "rounding or shapefile precision shift so nearly-touching T-junctions still split. "
                "<span class='example'>Example: Imported CAD lines stopping 2 cm short of a road "
                "centerline get snapped and split when set to 0.05000 m.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.00000 - 0.00010 m</code> for high-precision data where only "
                "exact touching T-junctions should split target lines. "
                "<span class='example'>Example: Dense utility lines running 5 cm beside a main "
                "trench stay separate when left at 0.00010 m.</span>",
            ),
        ],
        accent_color="#00B4D8",
        badge_text="Cyan #00B4D8",
    ),
    "btnScanLineTouchInterior": build_help_html(
        "Scan - 2.3 Must Not Touch Interior",
        "Diagnostic Action Button | Non-Closing",
        "Flags endpoints that land on the middle of another line segment without a topological "
        "node split.",
        [],
        accent_color="#00B4D8",
        badge_text="Cyan #00B4D8",
    ),
    "btnFixLineTouchInterior": build_help_html(
        "Fix It - 2.3 Must Not Touch Interior",
        "In-Place Repair Action Button | Non-Closing",
        "Splits the target line at each T-junction touch point so both segments share a proper "
        "topological node.",
        [],
        accent_color="#00B4D8",
        badge_text="Cyan #00B4D8",
    ),
    "grpLineDangle": build_help_html(
        "3.1 Must Not Have Dangles",
        "Line Topology Tool",
        "Dangles are disconnected line endpoints representing either undershoots (lines stopping "
        "short of a target line) or overshoots (short stray tails extending past an intersection). "
        "Resolving dangles closes network gaps and prepares clean connected line graphs.",
        [
            (
                "What This Tool Does:",
                "<ul>"
                "<li><b>Scan:</b> Detects undershoots, overshoots, and optional dead ends (respecting "
                "exempt AOI boundaries) in a temporary Purple point error layer.</li>"
                "<li><b>Fix It:</b> Snaps undershoots onto nearby target lines, optionally splits "
                "targets at snap junctions, and trims short overshoot tails.</li>"
                "</ul>",
            ),
        ],
        accent_color="#9B30FF",
        badge_text="Purple #9B30FF",
        diagram_file="line_dangle.png",
        diagram_width=270,
    ),
    "cmbDangleMode": build_help_html(
        "Dangle Detection Mode",
        "ComboBox | Default: Near Target Undershoot / Short Overshoot Only",
        "Controls whether Scan flags only repairable undershoots/overshoots or all disconnected "
        "endpoints across the network.",
        [
            (
                "Modes:",
                "<ul>"
                "<li><b>Near Target Undershoot / Short Overshoot Only:</b> Flags free endpoints "
                "within snap distance of a target line and short overshoot tails.</li>"
                "<li><b>Flag All Free Endpoints (Strict Closed Network):</b> Also flags isolated "
                "cul-de-sac dead ends (except endpoints touching an active AOI boundary).</li>"
                "</ul>",
            ),
        ],
        accent_color="#9B30FF",
        badge_text="Purple #9B30FF",
    ),
    "spinMaxDangleDist": build_help_html(
        "Max Undershoot Snap Distance (m)",
        "DoubleSpinBox (0.01 to 1000.00 m) | Default: 3.00 m",
        "Maximum gap (in meters) between a dangling endpoint and a nearby line for it to be "
        "flagged and snapped during Fix It.",
        [
            (
                "When to Increase:",
                "Increase to <code>5.00 - 15.00 m</code> to reconnect bigger digitizing gaps or "
                "disconnected survey batches. <span class='example'>Example: Road ends stopping 6 m "
                "short of a highway centerline get snapped cleanly when set to 8.00 m.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.30 - 1.00 m</code> in dense urban blocks so dead-end alleys "
                "do not accidentally snap onto a nearby parallel street. "
                "<span class='example'>Example: A real cul-de-sac 2 m away from a neighboring "
                "street stays untouched when set to 0.50 m.</span>",
            ),
        ],
        accent_color="#9B30FF",
        badge_text="Purple #9B30FF",
    ),
    "spinMaxOvershootLen": build_help_html(
        "Max Overshoot Length (m)",
        "DoubleSpinBox (0.00 to 1000.00 m) | Default: 3.00 m",
        "Maximum short tail length (in meters) extending past an intersection to treat as an "
        "accidental overshoot and trim away.",
        [
            (
                "When to Increase:",
                "Increase to <code>5.00 - 12.00 m</code> when coarse digitizing or CAD imports left "
                "longer crossing tails poking out past roads or contour lines. "
                "<span class='example'>Example: A 7 m contour tail sticking past a watershed ridge "
                "is trimmed automatically when set to 10.00 m.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.50 - 1.50 m</code> to protect short real dead-end driveways or "
                "stub pipes connected near a junction. <span class='example'>Example: Real 2.5 m "
                "service stubs keep their geometry when lowered to 1.00 m.</span>",
            ),
        ],
        accent_color="#9B30FF",
        badge_text="Purple #9B30FF",
    ),
    "cmbAoiLayer": build_help_html(
        "AOI Boundary (Exempt Perimeter)",
        "Dynamic ComboBox | Default: (None)",
        "Exempts network endpoints lying within <b>AOI Edge Tolerance</b> of a study-area "
        "boundary so lines exiting the map sheet are not falsely flagged as dangles.",
        [
            (
                "Options:",
                "<ul>"
                "<li><b>(None):</b> No perimeter exemption.</li>"
                "<li><b>(Auto: Dataset Bounding Box):</b> Uses the bounding box of the line dataset.</li>"
                "<li><b>Polygon Layer:</b> Unions all polygons from the selected QGIS layer as the "
                "exempt AOI boundary.</li>"
                "</ul>",
            ),
        ],
        accent_color="#9B30FF",
        badge_text="Purple #9B30FF",
    ),
    "spinAoiEdgeTol": build_help_html(
        "AOI Edge Tolerance (m)",
        "DoubleSpinBox (0.00 to 1000.00 m) | Default: 1.00 m",
        "Distance buffer (in meters) around the AOI boundary within which free endpoints are "
        "ignored as valid map-edge exits.",
        [
            (
                "When to Increase:",
                "Increase to <code>3.00 - 10.00 m</code> when road or river lines were clipped "
                "roughly against a coarse administrative boundary and stop slightly inside it. "
                "<span class='example'>Example: Roads ending 4 m shy of a district boundary polygon "
                "are safely ignored when set to 5.00 m.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.05 - 0.50 m</code> when lines were clipped cleanly to an exact "
                "polygon border so real interior dangles near the edge still get checked. "
                "<span class='example'>Example: A dangling street 0.8 m inside an exact survey "
                "tile border still flags for snap when set to 0.20 m.</span>",
            ),
        ],
        accent_color="#9B30FF",
        badge_text="Purple #9B30FF",
    ),
    "cmbUndershootRule": build_help_html(
        "Undershoot Repair Rule",
        "ComboBox | Default: Snap to Nearest Point on Target",
        "Determines how short undershoots are extended to meet their target line.",
        [
            (
                "Rules:",
                "<ul>"
                "<li><b>Snap to Nearest Point on Target:</b> Extends the endpoint to the closest "
                "point on the target line.</li>"
                "<li><b>Ray-Extend Straight Along End Segment:</b> Projects straight forward along "
                "the final segment bearing until hitting the target line (falling back to nearest).</li>"
                "</ul>",
            ),
        ],
        accent_color="#9B30FF",
        badge_text="Purple #9B30FF",
    ),
    "chkSplitTargetAtSnap": build_help_html(
        "Split Target Line at Snap Junction",
        "Boolean Checkbox | Default: Checked (True)",
        "Splits the target line at the newly snapped intersection point so snapping an undershoot "
        "does not create a new T-junction error.",
        [],
        accent_color="#9B30FF",
        badge_text="Purple #9B30FF",
    ),
    "chkTrimOvershoots": build_help_html(
        "Trim Detected Overshoots During Fix It",
        "Boolean Checkbox | Default: Checked (True)",
        "Removes short overshoot tails beyond intersections during dangle repair.",
        [],
        accent_color="#9B30FF",
        badge_text="Purple #9B30FF",
    ),
    "btnScanLineDangle": build_help_html(
        "Scan - 3.1 Must Not Have Dangles",
        "Diagnostic Action Button | Non-Closing",
        "Detects undershoots, overshoots, and optional free endpoints, outputting a styled point "
        "error layer in <b>Purple (#9B30FF)</b>.",
        [],
        accent_color="#9B30FF",
        badge_text="Purple #9B30FF",
    ),
    "btnFixLineDangle": build_help_html(
        "Fix It - 3.1 Must Not Have Dangles",
        "In-Place Repair Action Button | Non-Closing",
        "Extends undershoots, optionally splits target lines at snap nodes, and trims overshoots "
        "in place.",
        [],
        accent_color="#9B30FF",
        badge_text="Purple #9B30FF",
    ),
    "grpLinePseudoNode": build_help_html(
        "4.1 Must Not Have Pseudo Nodes",
        "Line Topology Tool",
        "A pseudo-node is an unnecessary split vertex where exactly two compatible line segments "
        "meet end-to-end without any branching junction. Dissolving pseudo-nodes simplifies feature "
        "counts and improves labeling continuity along continuous corridors.",
        [
            (
                "What This Tool Does:",
                "<ul>"
                "<li><b>Scan:</b> Identifies unnecessary degree-2 pseudo-nodes between attribute-compatible "
                "segments in a temporary Yellow point error layer.</li>"
                "<li><b>Fix It:</b> Merges degree-2 line chains into continuous features while "
                "preserving true junctions (degree &gt;= 3) and attribute boundaries.</li>"
                "</ul>",
            ),
        ],
        accent_color="#FFD700",
        badge_text="Yellow #FFD700",
        diagram_file="line_pseudo_node.png",
        diagram_width=270,
    ),
    "cmbPseudoAttrField": build_help_html(
        "Attribute Matching Mode (Pseudo-Nodes)",
        "Mode Selector + Multi-Field Checklist | Default: (All Non-ID Attributes)",
        "Controls attribute comparison before merging two lines meeting at a degree-2 pseudo-node.",
        [
            (
                "Modes:",
                "<ul>"
                "<li><b>(All Non-ID Attributes):</b> Merges degree-2 chains only when all non-ID "
                "attributes match (preserves road name or class changes).</li>"
                "<li><b>(Ignore Attributes - Merge All Degree-2):</b> Merges every degree-2 "
                "pseudo-node regardless of attributes.</li>"
                "<li><b>Select Specific Fields (1 or more)...:</b> Reveals a checkable field list "
                "so you can select 1, 2, N, or all attribute fields (using Select All / Clear) "
                "that must match across connected segments before merging.</li>"
                "</ul>",
            ),
        ],
        accent_color="#FFD700",
        badge_text="Yellow #FFD700",
    ),
    "spinPseudoSnapTol": build_help_html(
        "Endpoint Snap Tolerance (m)",
        "DoubleSpinBox (0.00000 to 10.00000 m) | Default: 0.00010 m",
        "Maximum distance (in meters) between two connected segment endpoints for them to be "
        "paired at a degree-2 pseudo-node and merged.",
        [
            (
                "When to Increase:",
                "Increase to <code>0.00500 - 0.05000 m</code> when adjacent segments drifted apart "
                "slightly due to projection shifts or shapefile rounding. "
                "<span class='example'>Example: Reprojected contour lines with 1 cm gaps between "
                "equal-elevation pieces still merge cleanly when set to 0.02000 m.</span>",
            ),
            (
                "When to Decrease:",
                "Decrease to <code>0.00000 - 0.00010 m</code> on cleanly snapped CAD or topological "
                "networks so only truly touching endpoints are welded. "
                "<span class='example'>Example: Separate parallel cables 2 cm apart stay distinct "
                "when kept at 0.00010 m.</span>",
            ),
        ],
        accent_color="#FFD700",
        badge_text="Yellow #FFD700",
    ),
    "btnScanLinePseudoNode": build_help_html(
        "Scan - 4.1 Must Not Have Pseudo Nodes",
        "Diagnostic Action Button | Non-Closing",
        "Detects unnecessary degree-2 split vertices between compatible line segments and outputs "
        "a point error layer in <b>Yellow (#FFD700)</b>.",
        [],
        accent_color="#FFD700",
        badge_text="Yellow #FFD700",
    ),
    "btnFixLinePseudoNode": build_help_html(
        "Fix It - 4.1 Must Not Have Pseudo Nodes",
        "In-Place Repair Action Button | Non-Closing",
        "Dissolves unnecessary degree-2 pseudo-nodes into continuous <code>LineString</code> "
        "chains while preserving junctions (degree &gt;= 3) and attribute transitions.",
        [],
        accent_color="#FFD700",
        badge_text="Yellow #FFD700",
    ),
}


class LineTopologyDialog(QtWidgets.QDialog, FORM_CLASS):
    """Non-modal dialog for Line Topology auditing and repair across 4 sub-tabs."""

    def __init__(self, iface: Any = None, parent: QtWidgets.QWidget | None = None) -> None:
        """Initialize Line Topology UI controls, sub-tabs, dynamic combos, and help."""
        super().__init__(parent)
        self.setupUi(self)
        self.iface = iface
        self._summary_rows: dict[tuple[str, str], int] = {}
        self._help_widget_map: dict[QtCore.QObject, str] = {}
        self._signals_connected = False

        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setModal(False)
        populate_attr_match_mode_combo(
            self.cmbPseudoAttrField, "(Ignore Attributes - Merge All Degree-2)"
        )
        self._configure_initial_layout()
        self._install_help_filters()
        self._connect_signals()
        self.refresh_layers()
        self._update_pseudo_fields_visibility()
        self._update_elevation_tolerances()
        self._show_help_for("cmbInputLayer")

    def _configure_initial_layout(self) -> None:
        """Configure splitter proportions, help browser resources, and summary table."""
        configure_help_browser_resources(self.txtParameterHelp)
        configure_split_dialog_layout(self.splitterParameters, self.tblSummary, self.progressBar)

    def _install_help_filters(self) -> None:
        """Attach contextual help event filters to every interactive Line widget."""
        interactive_widgets: list[tuple[str, QtWidgets.QWidget]] = [
            ("cmbInputLayer", self.cmbInputLayer),
            ("btnRefreshLayers", self.btnRefreshLayers),
            ("chkRecalcAttrs", self.chkRecalcAttrs),
            ("chkSelectedOnly", self.chkSelectedOnly),
            ("spinCurveChordTol", self.spinCurveChordTol),
            ("chkMergeConnectedFirst", self.chkMergeConnectedFirst),
            ("btnScanLineMultipart", self.btnScanLineMultipart),
            ("btnFixLineMultipart", self.btnFixLineMultipart),
            ("grpLineMultipart", self.grpLineMultipart),
            ("grpLineMultipart", self.btnHelpLineMultipart),
            ("spinSelfOverlapMinLen", self.spinSelfOverlapMinLen),
            ("btnScanLineSelfOverlap", self.btnScanLineSelfOverlap),
            ("btnFixLineSelfOverlap", self.btnFixLineSelfOverlap),
            ("grpLineSelfOverlap", self.grpLineSelfOverlap),
            ("grpLineSelfOverlap", self.btnHelpLineSelfOverlap),
            ("cmbSelfIntersectRule", self.cmbSelfIntersectRule),
            ("spinMaxLoopLen", self.spinMaxLoopLen),
            ("btnScanLineSelfIntersect", self.btnScanLineSelfIntersect),
            ("btnFixLineSelfIntersect", self.btnFixLineSelfIntersect),
            ("grpLineSelfIntersect", self.grpLineSelfIntersect),
            ("grpLineSelfIntersect", self.btnHelpLineSelfIntersect),
            ("spinMinCornerAngle", self.spinMinCornerAngle),
            ("spinMaxLegLen", self.spinMaxLegLen),
            ("chkIgnoreJunctions", self.chkIgnoreJunctions),
            ("cmbSharpCornerRule", self.cmbSharpCornerRule),
            ("spinFilletDist", self.spinFilletDist),
            ("spinSmoothSegments", self.spinSmoothSegments),
            ("btnScanLineSharpCorner", self.btnScanLineSharpCorner),
            ("btnFixLineSharpCorner", self.btnFixLineSharpCorner),
            ("grpLineSharpCorner", self.grpLineSharpCorner),
            ("grpLineSharpCorner", self.btnHelpLineSharpCorner),
            ("spinLineOverlapMinLen", self.spinLineOverlapMinLen),
            ("cmbOverlapElevField", self.cmbOverlapElevField),
            ("spinOverlapZTol", self.spinOverlapZTol),
            ("cmbLineOverlapRule", self.cmbLineOverlapRule),
            ("btnScanLineOverlap", self.btnScanLineOverlap),
            ("btnFixLineOverlap", self.btnFixLineOverlap),
            ("grpLineOverlap", self.grpLineOverlap),
            ("grpLineOverlap", self.btnHelpLineOverlap),
            ("cmbIntersectElevField", self.cmbIntersectElevField),
            ("spinIntersectZTol", self.spinIntersectZTol),
            ("cmbLineIntersectRule", self.cmbLineIntersectRule),
            ("spinMaxTrimLen", self.spinMaxTrimLen),
            ("btnScanLineIntersect", self.btnScanLineIntersect),
            ("btnFixLineIntersect", self.btnFixLineIntersect),
            ("grpLineIntersect", self.grpLineIntersect),
            ("grpLineIntersect", self.btnHelpLineIntersect),
            ("spinTouchInteriorTol", self.spinTouchInteriorTol),
            ("btnScanLineTouchInterior", self.btnScanLineTouchInterior),
            ("btnFixLineTouchInterior", self.btnFixLineTouchInterior),
            ("grpLineTouchInterior", self.grpLineTouchInterior),
            ("grpLineTouchInterior", self.btnHelpLineTouchInterior),
            ("cmbDangleMode", self.cmbDangleMode),
            ("spinMaxDangleDist", self.spinMaxDangleDist),
            ("spinMaxOvershootLen", self.spinMaxOvershootLen),
            ("cmbAoiLayer", self.cmbAoiLayer),
            ("spinAoiEdgeTol", self.spinAoiEdgeTol),
            ("cmbUndershootRule", self.cmbUndershootRule),
            ("chkSplitTargetAtSnap", self.chkSplitTargetAtSnap),
            ("chkTrimOvershoots", self.chkTrimOvershoots),
            ("btnScanLineDangle", self.btnScanLineDangle),
            ("btnFixLineDangle", self.btnFixLineDangle),
            ("grpLineDangle", self.grpLineDangle),
            ("grpLineDangle", self.btnHelpLineDangle),
            ("cmbPseudoAttrField", self.cmbPseudoAttrField),
            ("cmbPseudoAttrField", self.lstPseudoAttrFields),
            ("cmbPseudoAttrField", self.btnPseudoFieldsAll),
            ("cmbPseudoAttrField", self.btnPseudoFieldsClear),
            ("spinPseudoSnapTol", self.spinPseudoSnapTol),
            ("btnScanLinePseudoNode", self.btnScanLinePseudoNode),
            ("btnFixLinePseudoNode", self.btnFixLinePseudoNode),
            ("grpLinePseudoNode", self.grpLinePseudoNode),
            ("grpLinePseudoNode", self.btnHelpLinePseudoNode),
        ]
        install_help_event_filters(
            self,
            self._help_widget_map,
            interactive_widgets,
            self._show_help_for,
        )

    def _connect_signals(self) -> None:
        """Bind all Line Topology actions and project synchronization events."""
        self.btnRefreshLayers.clicked.connect(self.refresh_layers)
        self.btnClearLog.clicked.connect(self._clear_log)
        self.btnClose.clicked.connect(self.close)
        self.cmbInputLayer.currentIndexChanged.connect(self._refresh_field_combos)
        self.cmbOverlapElevField.currentIndexChanged.connect(self._update_elevation_tolerances)
        self.cmbIntersectElevField.currentIndexChanged.connect(self._update_elevation_tolerances)
        self.cmbPseudoAttrField.currentIndexChanged.connect(self._update_pseudo_fields_visibility)
        self.lstPseudoAttrFields.itemChanged.connect(self._on_pseudo_field_item_changed)
        self.btnPseudoFieldsAll.clicked.connect(
            lambda _checked=False: set_all_checkable_fields(
                self.lstPseudoAttrFields, True, self.lblPseudoFieldsCount
            )
        )
        self.btnPseudoFieldsClear.clicked.connect(
            lambda _checked=False: set_all_checkable_fields(
                self.lstPseudoAttrFields, False, self.lblPseudoFieldsCount
            )
        )

        self.btnHelpLineMultipart.clicked.connect(
            lambda _checked=False: self._show_help_for("grpLineMultipart")
        )
        self.btnHelpLineSelfOverlap.clicked.connect(
            lambda _checked=False: self._show_help_for("grpLineSelfOverlap")
        )
        self.btnHelpLineSelfIntersect.clicked.connect(
            lambda _checked=False: self._show_help_for("grpLineSelfIntersect")
        )
        self.btnHelpLineSharpCorner.clicked.connect(
            lambda _checked=False: self._show_help_for("grpLineSharpCorner")
        )
        self.btnHelpLineOverlap.clicked.connect(
            lambda _checked=False: self._show_help_for("grpLineOverlap")
        )
        self.btnHelpLineIntersect.clicked.connect(
            lambda _checked=False: self._show_help_for("grpLineIntersect")
        )
        self.btnHelpLineTouchInterior.clicked.connect(
            lambda _checked=False: self._show_help_for("grpLineTouchInterior")
        )
        self.btnHelpLineDangle.clicked.connect(
            lambda _checked=False: self._show_help_for("grpLineDangle")
        )
        self.btnHelpLinePseudoNode.clicked.connect(
            lambda _checked=False: self._show_help_for("grpLinePseudoNode")
        )

        self.btnScanLineMultipart.clicked.connect(self._on_scan_multipart)
        self.btnFixLineMultipart.clicked.connect(self._on_fix_multipart)
        self.btnScanLineSelfOverlap.clicked.connect(self._on_scan_self_overlap)
        self.btnFixLineSelfOverlap.clicked.connect(self._on_fix_self_overlap)
        self.btnScanLineSelfIntersect.clicked.connect(self._on_scan_self_intersect)
        self.btnFixLineSelfIntersect.clicked.connect(self._on_fix_self_intersect)
        self.btnScanLineSharpCorner.clicked.connect(self._on_scan_sharp_corner)
        self.btnFixLineSharpCorner.clicked.connect(self._on_fix_sharp_corner)
        self.btnScanLineOverlap.clicked.connect(self._on_scan_overlap)
        self.btnFixLineOverlap.clicked.connect(self._on_fix_overlap)
        self.btnScanLineIntersect.clicked.connect(self._on_scan_intersect)
        self.btnFixLineIntersect.clicked.connect(self._on_fix_intersect)
        self.btnScanLineTouchInterior.clicked.connect(self._on_scan_touch_interior)
        self.btnFixLineTouchInterior.clicked.connect(self._on_fix_touch_interior)
        self.btnScanLineDangle.clicked.connect(self._on_scan_dangle)
        self.btnFixLineDangle.clicked.connect(self._on_fix_dangle)
        self.btnScanLinePseudoNode.clicked.connect(self._on_scan_pseudo_node)
        self.btnFixLinePseudoNode.clicked.connect(self._on_fix_pseudo_node)

        project = QgsProject.instance()
        if project is not None and not self._signals_connected:
            project.layersAdded.connect(self._on_project_layers_changed)
            project.layersRemoved.connect(self._on_project_layers_changed)
            self._signals_connected = True

    def cleanup(self) -> None:
        """Disconnect QGIS project signals cleanly on plugin unload."""
        project = QgsProject.instance()
        if project is not None and self._signals_connected:
            try:
                project.layersAdded.disconnect(self._on_project_layers_changed)
                project.layersRemoved.disconnect(self._on_project_layers_changed)
            except (TypeError, RuntimeError):
                pass
            self._signals_connected = False

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        """Display contextual HTML documentation when hovering or focusing controls."""
        if event.type() in (
            QEvent.Type.FocusIn,
            QEvent.Type.Enter,
            QEvent.Type.MouseButtonPress,
        ):
            key = self._help_widget_map.get(watched)
            if key is not None:
                self._show_help_for(key)
        return super().eventFilter(watched, event)

    def _show_help_for(self, key: str) -> None:
        """Render the HTML help page for the requested control key."""
        html_doc = PARAMETER_HELP_DOCS.get(key)
        if html_doc is not None:
            self.txtParameterHelp.setHtml(html_doc)

    def _on_project_layers_changed(self, *_args: Any) -> None:
        """Refresh line input layers, AOI polygon layers, and attribute fields."""
        self.refresh_layers()

    def _update_elevation_tolerances(self) -> None:
        """Enable Z tolerance spinboxes whenever an elevation mode is active."""
        ov_data = self.cmbOverlapElevField.currentData()
        ov_mode = ov_data[0] if isinstance(ov_data, tuple) and ov_data else "none"
        self.spinOverlapZTol.setEnabled(ov_mode != "none")

        ix_data = self.cmbIntersectElevField.currentData()
        ix_mode = ix_data[0] if isinstance(ix_data, tuple) and ix_data else "none"
        self.spinIntersectZTol.setEnabled(ix_mode != "none")

    def refresh_layers(self) -> None:
        """Populate Line input layer combo, AOI Polygon layer combo, and field combos."""
        populate_vector_layer_combo(
            self.cmbInputLayer,
            QgsWkbTypes.GeometryType.LineGeometry,
            self.iface,
        )
        populate_vector_layer_combo(
            self.cmbAoiLayer,
            QgsWkbTypes.GeometryType.PolygonGeometry,
            None,
            leading_items=(
                ("(None)", "__none__"),
                ("(Auto: Dataset Bounding Box)", "__dataset_bbox__"),
            ),
        )
        self._refresh_field_combos()

    def _populate_elev_combo(
        self,
        combo: QtWidgets.QComboBox,
        field_names: list[str],
    ) -> None:
        """Populate an elevation field combo preserving the prior selection."""
        prev = combo.currentData()
        combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItem("(None - 2D Planar Mode)", ("none", ""))
            combo.addItem("(Use 3D Geometry Z-Coordinate)", ("z_coord", ""))
            for fname in field_names:
                combo.addItem(fname, ("field", fname))
            if prev is not None:
                idx = combo.findData(prev)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
        finally:
            combo.blockSignals(False)

    def _refresh_field_combos(self) -> None:
        """Populate elevation and pseudo-node field combos from the active line layer."""
        layer_id = self.cmbInputLayer.currentData()
        project = QgsProject.instance()
        layer = project.mapLayer(layer_id) if (project is not None and layer_id) else None
        field_names = (
            [str(f.name()) for f in layer.fields()]
            if isinstance(layer, QgsVectorLayer) and layer.isValid()
            else []
        )

        self._populate_elev_combo(self.cmbOverlapElevField, field_names)
        self._populate_elev_combo(self.cmbIntersectElevField, field_names)

        populate_checkable_field_list(
            self.lstPseudoAttrFields,
            layer,
            self.lblPseudoFieldsCount,
        )
        self._update_pseudo_fields_visibility()
        self._update_elevation_tolerances()

    def _update_pseudo_fields_visibility(self) -> None:
        """Show the multi-field checklist only when field-based matching is selected."""
        is_field_mode = str(self.cmbPseudoAttrField.currentData() or "") == "field"
        self.widgetPseudoAttrFields.setVisible(is_field_mode)

    def _on_pseudo_field_item_changed(self, _item: QtWidgets.QListWidgetItem) -> None:
        """Update the selected pseudo-node attribute fields summary label."""
        update_checked_fields_label(self.lstPseudoAttrFields, self.lblPseudoFieldsCount)

    def _set_busy(self, busy: bool) -> None:
        """Enable or disable all Line action buttons during active execution."""
        buttons = (
            self.btnRefreshLayers,
            self.btnScanLineMultipart,
            self.btnFixLineMultipart,
            self.btnScanLineSelfOverlap,
            self.btnFixLineSelfOverlap,
            self.btnScanLineSelfIntersect,
            self.btnFixLineSelfIntersect,
            self.btnScanLineSharpCorner,
            self.btnFixLineSharpCorner,
            self.btnScanLineOverlap,
            self.btnFixLineOverlap,
            self.btnScanLineIntersect,
            self.btnFixLineIntersect,
            self.btnScanLineTouchInterior,
            self.btnFixLineTouchInterior,
            self.btnScanLineDangle,
            self.btnFixLineDangle,
            self.btnScanLinePseudoNode,
            self.btnFixLinePseudoNode,
        )
        for btn in buttons:
            btn.setEnabled(not busy)
        self.progressBar.setValue(15 if busy else 100)
        QtWidgets.QApplication.processEvents()

    def _append_log(self, message: str) -> None:
        """Append a timestamped log line to txtLog."""
        stamp = datetime.now().strftime("%H:%M:%S")
        self.txtLog.appendPlainText(f"[{stamp}] {message}")

    def _clear_log(self) -> None:
        """Clear summary table rows and console log text."""
        self.tblSummary.setRowCount(0)
        self._summary_rows.clear()
        self.txtLog.clear()
        self.progressBar.setValue(0)

    @staticmethod
    def _read_mode_and_field(combo: QtWidgets.QComboBox, default_mode: str) -> tuple[str, str]:
        data = combo.currentData()
        if isinstance(data, tuple) and len(data) == 2:
            return str(data[0]), str(data[1])
        return default_mode, ""

    def _resolve_aoi_options(self) -> tuple[str, bytes, str]:
        """Resolve AOI mode, unioned WKB bytes, and CRS WKT from cmbAoiLayer."""
        aoi_data = self.cmbAoiLayer.currentData()
        if not aoi_data or aoi_data == "__none__":
            return "none", b"", ""
        if aoi_data == "__dataset_bbox__":
            return "dataset_bbox", b"", ""

        project = QgsProject.instance()
        aoi_layer = project.mapLayer(str(aoi_data)) if project is not None else None
        if not isinstance(aoi_layer, QgsVectorLayer) or not aoi_layer.isValid():
            return "none", b"", ""
        wkb, crs_wkt = extract_aoi_wkb_from_layer(
            aoi_layer,
            curve_chord_tol_m=self.spinCurveChordTol.value(),
        )
        if not wkb:
            return "none", b"", ""
        return "layer", wkb, crs_wkt

    def _build_multipart_cfg(self) -> Any:
        return build_line_multipart_config(
            merge_connected_first=self.chkMergeConnectedFirst.isChecked(),
            selected_only=self.chkSelectedOnly.isChecked(),
            curve_chord_tol_m=self.spinCurveChordTol.value(),
            recalc_attrs=self.chkRecalcAttrs.isChecked(),
        )

    def _build_self_overlap_cfg(self) -> Any:
        return build_line_self_overlap_config(
            min_overlap_len_m=self.spinSelfOverlapMinLen.value(),
            selected_only=self.chkSelectedOnly.isChecked(),
            curve_chord_tol_m=self.spinCurveChordTol.value(),
            recalc_attrs=self.chkRecalcAttrs.isChecked(),
        )

    def _build_self_intersect_cfg(self) -> Any:
        return build_line_self_intersect_config(
            rule_index=self.cmbSelfIntersectRule.currentIndex(),
            max_loop_length_m=self.spinMaxLoopLen.value(),
            selected_only=self.chkSelectedOnly.isChecked(),
            curve_chord_tol_m=self.spinCurveChordTol.value(),
            recalc_attrs=self.chkRecalcAttrs.isChecked(),
        )

    def _build_sharp_corner_cfg(self) -> Any:
        return build_line_sharp_corner_config(
            min_corner_angle_deg=self.spinMinCornerAngle.value(),
            max_leg_length_m=self.spinMaxLegLen.value(),
            ignore_junction_nodes=self.chkIgnoreJunctions.isChecked(),
            rule_index=self.cmbSharpCornerRule.currentIndex(),
            fillet_distance_m=self.spinFilletDist.value(),
            smooth_segments=self.spinSmoothSegments.value(),
            selected_only=self.chkSelectedOnly.isChecked(),
            curve_chord_tol_m=self.spinCurveChordTol.value(),
            recalc_attrs=self.chkRecalcAttrs.isChecked(),
        )

    def _build_overlap_cfg(self) -> Any:
        elev_mode, elev_field = self._read_mode_and_field(self.cmbOverlapElevField, "none")
        return build_line_overlap_config(
            min_overlap_len_m=self.spinLineOverlapMinLen.value(),
            elevation_mode=elev_mode,
            elevation_field=elev_field,
            z_tolerance_m=self.spinOverlapZTol.value(),
            rule_index=self.cmbLineOverlapRule.currentIndex(),
            selected_only=self.chkSelectedOnly.isChecked(),
            curve_chord_tol_m=self.spinCurveChordTol.value(),
            recalc_attrs=self.chkRecalcAttrs.isChecked(),
        )

    def _build_intersect_cfg(self) -> Any:
        elev_mode, elev_field = self._read_mode_and_field(self.cmbIntersectElevField, "none")
        return build_line_intersect_config(
            elevation_mode=elev_mode,
            elevation_field=elev_field,
            z_tolerance_m=self.spinIntersectZTol.value(),
            rule_index=self.cmbLineIntersectRule.currentIndex(),
            max_trim_length_m=self.spinMaxTrimLen.value(),
            selected_only=self.chkSelectedOnly.isChecked(),
            curve_chord_tol_m=self.spinCurveChordTol.value(),
            recalc_attrs=self.chkRecalcAttrs.isChecked(),
        )

    def _build_touch_interior_cfg(self) -> Any:
        return build_line_touch_interior_config(
            snap_tolerance_m=self.spinTouchInteriorTol.value(),
            selected_only=self.chkSelectedOnly.isChecked(),
            curve_chord_tol_m=self.spinCurveChordTol.value(),
            recalc_attrs=self.chkRecalcAttrs.isChecked(),
        )

    def _build_dangle_cfg(self) -> Any:
        aoi_mode, aoi_wkb, aoi_crs_wkt = self._resolve_aoi_options()
        return build_line_dangle_config(
            dangle_mode_index=self.cmbDangleMode.currentIndex(),
            max_dangle_dist_m=self.spinMaxDangleDist.value(),
            max_overshoot_len_m=self.spinMaxOvershootLen.value(),
            aoi_mode=aoi_mode,
            aoi_geometry_wkb=aoi_wkb,
            aoi_crs_wkt=aoi_crs_wkt,
            aoi_edge_tol_m=self.spinAoiEdgeTol.value(),
            undershoot_rule_index=self.cmbUndershootRule.currentIndex(),
            split_target_at_snap=self.chkSplitTargetAtSnap.isChecked(),
            trim_overshoots=self.chkTrimOvershoots.isChecked(),
            selected_only=self.chkSelectedOnly.isChecked(),
            curve_chord_tol_m=self.spinCurveChordTol.value(),
            recalc_attrs=self.chkRecalcAttrs.isChecked(),
        )

    def _build_pseudo_node_cfg(self) -> Any:
        match_mode = str(self.cmbPseudoAttrField.currentData() or "all_non_id")
        valid, selected_fields = validate_attr_match_fields(
            self,
            match_mode,
            self.lstPseudoAttrFields,
        )
        if not valid:
            return None
        return build_line_pseudo_node_config(
            match_mode=match_mode,
            match_field=selected_fields[0] if selected_fields else "",
            match_fields=selected_fields,
            snap_tolerance_m=self.spinPseudoSnapTol.value(),
            selected_only=self.chkSelectedOnly.isChecked(),
            curve_chord_tol_m=self.spinCurveChordTol.value(),
            recalc_attrs=self.chkRecalcAttrs.isChecked(),
        )

    def _execute_scan(
        self,
        section_label: str,
        error_type: str,
        scan_fn: Callable[..., Any],
        config_factory: Callable[[], Any],
    ) -> None:
        """Run a diagnostic Line Scan operation without closing the dialog."""
        layer = get_validated_layer(self, self.cmbInputLayer, "line", require_non_editable=False)
        if layer is None:
            return

        busy_started = False
        try:
            ensure_core_available()
            config = config_factory()
            if config is None:
                return

            self._set_busy(True)
            busy_started = True
            self._append_log(
                f"Starting Scan [{section_label}] ({error_type}) on '{layer.name()}'..."
            )
            scan_result = invoke_core_operation(
                scan_fn,
                layer,
                config,
                progress_callback=self.progressBar.setValue,
            )
            project = QgsProject.instance()
            if project is not None:
                register_error_layer(scan_result, project, self.iface)

            summary = extract_operation_summary(
                scan_result,
                section=section_label,
                action="Scan",
            )
            upsert_summary_row(
                self.tblSummary,
                self._summary_rows,
                summary.section,
                summary.action,
                summary.count,
                summary.total_length_m,
                summary.status,
            )
            self._append_log(
                f"Scan [{section_label}] finished: {summary.count} error(s), "
                f"total length {summary.total_length_m:.4f} m - {summary.status}"
            )
            for msg in summary.messages:
                self._append_log(f"  {msg}")

            if self.iface is not None and self.iface.mapCanvas() is not None:
                self.iface.mapCanvas().refreshAllLayers()
        except Exception as exc:
            self.progressBar.setValue(0)
            upsert_summary_row(
                self.tblSummary,
                self._summary_rows,
                section_label,
                "Scan",
                "-",
                "-",
                f"Error: {exc}",
            )
            self._append_log(f"Scan [{section_label}] failed: {exc}")
            self._append_log(traceback.format_exc().rstrip())
            QtWidgets.QMessageBox.warning(self, f"Scan Failed - {section_label}", str(exc))
        finally:
            if busy_started:
                self._set_busy(False)

    def _execute_fix(
        self,
        section_label: str,
        error_type: str,
        fix_fn: Callable[..., Any],
        config_factory: Callable[[], Any],
    ) -> None:
        """Run an in-place Line Fix It operation without closing the dialog."""
        layer = get_validated_layer(self, self.cmbInputLayer, "line", require_non_editable=True)
        if layer is None:
            return

        recalc_attrs = self.chkRecalcAttrs.isChecked()
        busy_started = False
        try:
            ensure_core_available()
            config = config_factory()
            if config is None:
                return

            self._set_busy(True)
            busy_started = True
            self._append_log(
                f"Starting Fix It [{section_label}] ({error_type}) on '{layer.name()}' "
                f"(recalc_attrs={recalc_attrs})..."
            )
            fix_result = invoke_core_operation(
                fix_fn,
                layer,
                config,
                recalc_attrs=recalc_attrs,
                progress_callback=self.progressBar.setValue,
            )
            summary = extract_operation_summary(
                fix_result,
                section=section_label,
                action="Fix It",
            )

            layer.reload()
            layer.triggerRepaint()
            if self.iface is not None and self.iface.mapCanvas() is not None:
                self.iface.mapCanvas().refreshAllLayers()
            self.refresh_layers()

            upsert_summary_row(
                self.tblSummary,
                self._summary_rows,
                summary.section,
                summary.action,
                summary.count,
                0.0,
                summary.status,
            )
            self._append_log(
                f"Fix It [{section_label}] finished: {summary.count} item(s) - {summary.status}"
            )
            for msg in summary.messages:
                self._append_log(f"  {msg}")

            notify_memory_fallback(self, layer.name(), summary, self._append_log)
        except Exception as exc:
            self.progressBar.setValue(0)
            upsert_summary_row(
                self.tblSummary,
                self._summary_rows,
                section_label,
                "Fix It",
                "-",
                "-",
                f"Error: {exc}",
            )
            self._append_log(f"Fix It [{section_label}] failed: {exc}")
            self._append_log(traceback.format_exc().rstrip())
            QtWidgets.QMessageBox.warning(self, f"Fix Failed - {section_label}", str(exc))
        finally:
            if busy_started:
                self._set_busy(False)

    def _on_scan_multipart(self) -> None:
        self._execute_scan(
            "1.1 Must Be Single Part",
            ERROR_LINE_MULTIPART,
            scan_line_multiparts,
            self._build_multipart_cfg,
        )

    def _on_fix_multipart(self) -> None:
        self._execute_fix(
            "1.1 Must Be Single Part",
            ERROR_LINE_MULTIPART,
            fix_line_multiparts,
            self._build_multipart_cfg,
        )

    def _on_scan_self_overlap(self) -> None:
        self._execute_scan(
            "1.2 Must Not Self-Overlap",
            ERROR_LINE_SELF_OVERLAP,
            scan_line_self_overlaps,
            self._build_self_overlap_cfg,
        )

    def _on_fix_self_overlap(self) -> None:
        self._execute_fix(
            "1.2 Must Not Self-Overlap",
            ERROR_LINE_SELF_OVERLAP,
            fix_line_self_overlaps,
            self._build_self_overlap_cfg,
        )

    def _on_scan_self_intersect(self) -> None:
        self._execute_scan(
            "1.3 Must Not Self-Intersect",
            ERROR_LINE_SELF_INTERSECT,
            scan_line_self_intersections,
            self._build_self_intersect_cfg,
        )

    def _on_fix_self_intersect(self) -> None:
        self._execute_fix(
            "1.3 Must Not Self-Intersect",
            ERROR_LINE_SELF_INTERSECT,
            fix_line_self_intersections,
            self._build_self_intersect_cfg,
        )

    def _on_scan_sharp_corner(self) -> None:
        self._execute_scan(
            "1.4 Sharp Road Cornering",
            ERROR_LINE_SHARP_CORNER,
            scan_line_sharp_corners,
            self._build_sharp_corner_cfg,
        )

    def _on_fix_sharp_corner(self) -> None:
        self._execute_fix(
            "1.4 Sharp Road Cornering",
            ERROR_LINE_SHARP_CORNER,
            fix_line_sharp_corners,
            self._build_sharp_corner_cfg,
        )

    def _on_scan_overlap(self) -> None:
        self._execute_scan(
            "2.1 Must Not Overlap",
            ERROR_LINE_OVERLAP,
            scan_line_overlaps,
            self._build_overlap_cfg,
        )

    def _on_fix_overlap(self) -> None:
        self._execute_fix(
            "2.1 Must Not Overlap",
            ERROR_LINE_OVERLAP,
            fix_line_overlaps,
            self._build_overlap_cfg,
        )

    def _on_scan_intersect(self) -> None:
        self._execute_scan(
            "2.2 Must Not Intersect",
            ERROR_LINE_INTERSECT,
            scan_line_intersections,
            self._build_intersect_cfg,
        )

    def _on_fix_intersect(self) -> None:
        self._execute_fix(
            "2.2 Must Not Intersect",
            ERROR_LINE_INTERSECT,
            fix_line_intersections,
            self._build_intersect_cfg,
        )

    def _on_scan_touch_interior(self) -> None:
        self._execute_scan(
            "2.3 Must Not Touch Interior",
            ERROR_LINE_TOUCH_INTERIOR,
            scan_line_touch_interior,
            self._build_touch_interior_cfg,
        )

    def _on_fix_touch_interior(self) -> None:
        self._execute_fix(
            "2.3 Must Not Touch Interior",
            ERROR_LINE_TOUCH_INTERIOR,
            fix_line_touch_interior,
            self._build_touch_interior_cfg,
        )

    def _on_scan_dangle(self) -> None:
        self._execute_scan(
            "3.1 Must Not Have Dangles",
            ERROR_LINE_DANGLE,
            scan_line_dangles,
            self._build_dangle_cfg,
        )

    def _on_fix_dangle(self) -> None:
        self._execute_fix(
            "3.1 Must Not Have Dangles",
            ERROR_LINE_DANGLE,
            fix_line_dangles,
            self._build_dangle_cfg,
        )

    def _on_scan_pseudo_node(self) -> None:
        self._execute_scan(
            "4.1 Must Not Have Pseudo Nodes",
            ERROR_LINE_PSEUDO_NODE,
            scan_line_pseudo_nodes,
            self._build_pseudo_node_cfg,
        )

    def _on_fix_pseudo_node(self) -> None:
        self._execute_fix(
            "4.1 Must Not Have Pseudo Nodes",
            ERROR_LINE_PSEUDO_NODE,
            fix_line_pseudo_nodes,
            self._build_pseudo_node_cfg,
        )


__all__ = ["LineTopologyDialog", "PARAMETER_HELP_DOCS"]
