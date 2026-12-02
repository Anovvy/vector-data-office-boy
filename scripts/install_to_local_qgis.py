"""Install and verify Vector Data Office Boy in the local QGIS user profile."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_DIR_NAME = "vector_data_office_boy"
PLUGIN_SRC_DIR = REPO_ROOT / PLUGIN_DIR_NAME

EXPECTED_ALGORITHM_NAMES: tuple[str, ...] = (
    # Polygon (8)
    "scan_ring_self_intersections",
    "scan_overlaps",
    "scan_internal_gaps",
    "scan_slivers",
    "fix_ring_self_intersections",
    "fix_overlaps",
    "fix_internal_gaps",
    "fix_slivers",
    # Point (4)
    "scan_point_duplicates",
    "scan_point_multiparts",
    "fix_point_duplicates",
    "fix_point_multiparts",
    # Line (18)
    "scan_line_multiparts",
    "scan_line_self_overlaps",
    "scan_line_self_intersections",
    "scan_line_sharp_corners",
    "scan_line_overlaps",
    "scan_line_intersections",
    "scan_line_touch_interior",
    "scan_line_dangles",
    "scan_line_pseudo_nodes",
    "fix_line_multiparts",
    "fix_line_self_overlaps",
    "fix_line_self_intersections",
    "fix_line_sharp_corners",
    "fix_line_overlaps",
    "fix_line_intersections",
    "fix_line_touch_interior",
    "fix_line_dangles",
    "fix_line_pseudo_nodes",
)

EXPECTED_HELP_DIAGRAMS: tuple[str, ...] = (
    "poly_self_intersection.png",
    "poly_overlap.png",
    "poly_gap.png",
    "poly_sliver.png",
    "point_duplicate.png",
    "point_multipart.png",
    "line_multipart.png",
    "line_self_overlap.png",
    "line_self_intersect.png",
    "line_sharp_corner.png",
    "line_overlap.png",
    "line_intersect.png",
    "line_touch_interior.png",
    "line_dangle.png",
    "line_pseudo_node.png",
)


def get_qgis_plugins_dir(profile: str = "default") -> Path:
    """Resolve the local QGIS3 profile python/plugins directory for the current OS."""
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA", "").strip()
        base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
        return base / "QGIS" / "QGIS3" / "profiles" / profile / "python" / "plugins"

    if sys.platform == "darwin":
        return (
            Path.home()
            / "Library"
            / "Application Support"
            / "QGIS"
            / "QGIS3"
            / "profiles"
            / profile
            / "python"
            / "plugins"
        )

    xdg_data_home = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg_data_home) if xdg_data_home else (Path.home() / ".local" / "share")
    return base / "QGIS" / "QGIS3" / "profiles" / profile / "python" / "plugins"


def _copy_ignore(_directory: str, names: list[str]) -> set[str]:
    ignored: set[str] = set()
    for name in names:
        lowered = name.lower()
        if name in {"__pycache__", ".DS_Store", "Thumbs.db", ".pytest_cache", ".ruff_cache"}:
            ignored.add(name)
        elif lowered.endswith((".pyc", ".pyo", ".sr.lock", ".lck")):
            ignored.add(name)
    return ignored


def install_plugin_to_directory(
    source_dir: Path = PLUGIN_SRC_DIR,
    target_dir: Path | None = None,
    profile: str = "default",
) -> Path:
    """Copy the plugin package cleanly into the target QGIS plugins directory."""
    if not source_dir.is_dir():
        raise FileNotFoundError(f"Plugin source directory not found: {source_dir}")

    dest_dir = target_dir if target_dir is not None else (get_qgis_plugins_dir(profile) / PLUGIN_DIR_NAME)
    dest_dir = dest_dir.resolve()
    if dest_dir == source_dir.resolve():
        raise ValueError("Destination plugin directory cannot be the repository source folder.")

    dest_dir.parent.mkdir(parents=True, exist_ok=True)
    if dest_dir.exists():
        shutil.rmtree(dest_dir)

    shutil.copytree(source_dir, dest_dir, ignore=_copy_ignore)
    return dest_dir


def verify_installed_plugin(installed_dir: Path) -> None:
    """Import and verify the installed plugin, 3 dialogs, diagrams, and 30 Processing tools."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from qgis.core import QgsApplication
    from qgis.PyQt.QtGui import QPixmap

    # Ensure imports resolve from the installed QGIS profile directory rather than repo root.
    repo_str = str(REPO_ROOT.resolve())
    sys.path = [p for p in sys.path if Path(p or ".").resolve() != Path(repo_str)]
    plugins_parent = str(installed_dir.parent.resolve())
    if plugins_parent not in sys.path:
        sys.path.insert(0, plugins_parent)

    for mod_name in list(sys.modules):
        if mod_name == PLUGIN_DIR_NAME or mod_name.startswith(f"{PLUGIN_DIR_NAME}."):
            del sys.modules[mod_name]

    import vector_data_office_boy  # noqa: E402
    from vector_data_office_boy import classFactory  # noqa: E402
    from vector_data_office_boy.processing_provider import VectorDataOfficeBoyProvider  # noqa: E402
    from vector_data_office_boy.ui import (  # noqa: E402
        LineTopologyDialog,
        OfficeBoyDialog,
        PointTopologyDialog,
    )
    from vector_data_office_boy.ui.line_dialog import (  # noqa: E402
        PARAMETER_HELP_DOCS as LINE_HELP_DOCS,
    )
    from vector_data_office_boy.ui.office_boy_dialog import (  # noqa: E402
        PARAMETER_HELP_DOCS as POLY_HELP_DOCS,
    )
    from vector_data_office_boy.ui.point_dialog import (  # noqa: E402
        PARAMETER_HELP_DOCS as POINT_HELP_DOCS,
    )

    imported_file = Path(vector_data_office_boy.__file__).resolve()
    if not imported_file.is_relative_to(installed_dir.resolve()):
        raise RuntimeError(
            f"Plugin imported from unexpected location {imported_file}; expected under {installed_dir}"
        )

    diagrams_dir = installed_dir / "resources" / "help_diagrams"
    for diagram_name in EXPECTED_HELP_DIAGRAMS:
        diagram_path = diagrams_dir / diagram_name
        if not diagram_path.is_file():
            raise RuntimeError(f"Missing help diagram in installed plugin: {diagram_path}")

    qgs = QgsApplication([], False)
    qgs.initQgis()
    plugin = None
    poly_dialog = None
    point_dialog = None
    line_dialog = None
    try:
        for diagram_name in EXPECTED_HELP_DIAGRAMS:
            pix = QPixmap(str(diagrams_dir / diagram_name))
            if pix.isNull() or pix.height() <= pix.width():
                raise RuntimeError(
                    f"Help diagram '{diagram_name}' failed QPixmap/vertical validation "
                    f"({pix.width()}x{pix.height()})."
                )

        plugin = classFactory(None)
        plugin.initGui()

        if plugin.menu is None or plugin.menu.icon().isNull():
            raise RuntimeError("Plugin menu or menu icon failed to initialize in initGui().")
        if len(plugin.actions) != 3 or any(act.icon().isNull() for act in plugin.actions):
            raise RuntimeError("Expected 3 iconed submenu actions (Point, Line, Polygon).")
        if plugin.tool_button is None:
            raise RuntimeError("Plugin toolbar QToolButton was not created in initGui().")

        registry = QgsApplication.processingRegistry()
        provider = (
            registry.providerById("vector_data_office_boy")
            if registry is not None
            else None
        )
        if provider is None:
            provider = VectorDataOfficeBoyProvider()
            provider.loadAlgorithms()

        alg_names = [alg.name() for alg in provider.algorithms()]
        if len(alg_names) != len(EXPECTED_ALGORITHM_NAMES):
            raise RuntimeError(
                f"Expected {len(EXPECTED_ALGORITHM_NAMES)} Processing algorithms, found {len(alg_names)}: {alg_names}"
            )
        missing_algs = [name for name in EXPECTED_ALGORITHM_NAMES if name not in alg_names]
        if missing_algs:
            raise RuntimeError(f"Missing expected Processing algorithms: {missing_algs}")

        poly_dialog = OfficeBoyDialog(iface=None)
        point_dialog = PointTopologyDialog(iface=None)
        line_dialog = LineTopologyDialog(iface=None)

        for dlg, docs, label in (
            (poly_dialog, POLY_HELP_DOCS, "OfficeBoyDialog"),
            (point_dialog, POINT_HELP_DOCS, "PointTopologyDialog"),
            (line_dialog, LINE_HELP_DOCS, "LineTopologyDialog"),
        ):
            for widget_name in ("tabMain", "cmbInputLayer", "txtParameterHelp", "tblSummary", "txtLog", "progressBar", "btnClose"):
                if not hasattr(dlg, widget_name):
                    raise RuntimeError(f"{label} missing expected widget '{widget_name}'.")
            if len(docs) < 10:
                raise RuntimeError(f"Unexpected help doc count in {label}: {len(docs)}")

        total_help = len(POLY_HELP_DOCS) + len(POINT_HELP_DOCS) + len(LINE_HELP_DOCS)
        print(
            f"Verified QGIS plugin at '{installed_dir}': "
            f"classFactory & initGui/unload OK, 3 dialogs OK ({total_help} help pages, "
            f"{len(EXPECTED_HELP_DIAGRAMS)} vertical diagrams), "
            f"Processing provider OK ({len(alg_names)} algorithms)."
        )
    finally:
        for dlg in (poly_dialog, point_dialog, line_dialog):
            if dlg is not None:
                dlg.cleanup()
                dlg.close()
                dlg.deleteLater()
        if plugin is not None:
            plugin.unload()
        qgs.exitQgis()


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for installing and optionally verifying the QGIS plugin."""
    parser = argparse.ArgumentParser(
        description="Install Vector Data Office Boy into the local QGIS profile plugins directory."
    )
    parser.add_argument(
        "--profile",
        default="default",
        help="QGIS user profile name (default: 'default').",
    )
    parser.add_argument(
        "--target-dir",
        type=Path,
        default=None,
        help="Optional explicit destination directory for vector_data_office_boy.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify the installed plugin inside an offscreen PyQGIS session.",
    )
    args = parser.parse_args(argv)

    try:
        installed_dir = install_plugin_to_directory(
            source_dir=PLUGIN_SRC_DIR,
            target_dir=args.target_dir,
            profile=args.profile,
        )
        print(f"Installed plugin to: {installed_dir}")
        if args.verify:
            verify_installed_plugin(installed_dir)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
