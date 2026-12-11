"""Baseline repository, automation script, packaging, and benchmark smoke tests."""

from __future__ import annotations

import hashlib
import json
import py_compile
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import geopandas as gpd
import pytest
import tomllib

from scripts.agy_auto_maintainer import (
    _normalize_qgis_tag_version,
    parse_pip_audit_json,
)
from scripts.install_to_local_qgis import install_plugin_to_directory
from scripts.package_plugin import (
    build_plugin_archive,
    validate_plugin_archive,
    validate_plugin_source,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_TEST_DIR = REPO_ROOT / "data_test"
VECTOR_DATA_TEST_SHP = DATA_TEST_DIR / "demo_data_polygon.shp"

EMOJI_PATTERN = re.compile(
    "["
    "\U0001f300-\U0001f5ff"
    "\U0001f600-\U0001f64f"
    "\U0001f680-\U0001f6ff"
    "\U0001f900-\U0001f9ff"
    "\U0001fa70-\U0001faff"
    "\u2600-\u26ff"
    "\u2700-\u27bf"
    "]+",
    flags=re.UNICODE,
)

EXPECTED_VERSION = "1.1.1"

EXPECTED_DIAGRAM_FILES: tuple[str, ...] = (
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


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def test_required_governance_files_exist_and_have_no_emojis() -> None:
    """Verify required governance, sub-agent, and doc files exist and contain zero emojis."""
    required_files = [
        REPO_ROOT / "AGENTS.md",
        REPO_ROOT / ".agents" / "agents" / "core-topology-engineer.md",
        REPO_ROOT / ".agents" / "agents" / "qgis-ui-processing-engineer.md",
        REPO_ROOT / ".agents" / "agents" / "qa-devops-engineer.md",
        REPO_ROOT / ".github" / "templates" / "changelog_preview.html.tmpl",
        REPO_ROOT / "README.md",
        REPO_ROOT / "CHANGELOG.md",
        REPO_ROOT / "LICENSE",
        REPO_ROOT / "pyproject.toml",
        REPO_ROOT / "requirements-dev.txt",
        REPO_ROOT / ".gitignore",
    ]
    for file_path in required_files:
        assert file_path.exists(), f"Missing required file: {file_path}"
        text = file_path.read_text(encoding="utf-8")
        assert len(text.strip()) > 0, f"Required file is empty: {file_path.name}"
        assert not EMOJI_PATTERN.search(text), f"Emoji detected in {file_path.name}"
        if file_path.name == "AGENTS.md" or ".agents" in file_path.parts:
            assert "harness-template-version: 2.0.0" in text, (
                f"Missing harness-template-version: 2.0.0 in {file_path.name}"
            )


def test_version_consistency_across_repo_manifests() -> None:
    """Verify metadata.txt, __init__.py, and pyproject.toml all declare version 1.1.1."""
    meta = validate_plugin_source(expected_tag=f"v{EXPECTED_VERSION}")
    assert meta["version"] == EXPECTED_VERSION

    import vector_data_office_boy

    assert vector_data_office_boy.__version__ == EXPECTED_VERSION

    pyproject_data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject_data["project"]["version"] == EXPECTED_VERSION


def test_no_temporary_lock_files_in_data_test() -> None:
    """Ensure no ArcGIS lock files remain inside data_test."""
    lock_files = list(DATA_TEST_DIR.rglob("*.sr.lock")) + list(DATA_TEST_DIR.rglob("*.lck"))
    assert lock_files == [], f"Unexpected shapefile lock files found: {lock_files}"


def test_benchmark_shapefile_loads_cleanly_and_is_unmodified() -> None:
    """Verify data_test/demo_data_polygon.shp loads expected schema without mutation."""
    required_sidecars = [".shp", ".shx", ".dbf", ".prj", ".cpg"]
    for ext in required_sidecars:
        sidecar = VECTOR_DATA_TEST_SHP.with_suffix(ext)
        assert sidecar.exists(), f"Missing benchmark shapefile sidecar: {sidecar.name}"

    before_hash = _sha256(VECTOR_DATA_TEST_SHP)
    gdf = gpd.read_file(VECTOR_DATA_TEST_SHP)

    assert len(gdf) == 996
    assert gdf.crs is not None
    assert gdf.crs.to_epsg() == 32748
    assert "OBJECTID" in gdf.columns
    assert "geometry" in gdf.columns
    assert _sha256(VECTOR_DATA_TEST_SHP) == before_hash


@pytest.mark.parametrize(
    "script_rel_path",
    [
        "scripts/agy_pr_reviewer.py",
        "scripts/package_plugin.py",
        "scripts/install_to_local_qgis.py",
        "scripts/agy_auto_maintainer.py",
        ".github/scripts/changelog_builder.py",
    ],
)
def test_scripts_compile_cleanly_and_have_no_emojis(script_rel_path: str) -> None:
    """Verify all automation Python scripts compile cleanly and contain zero emojis."""
    target = REPO_ROOT / script_rel_path
    assert target.exists(), f"Missing script: {target}"
    py_compile.compile(str(target), doraise=True)
    text = target.read_text(encoding="utf-8")
    assert not EMOJI_PATTERN.search(text), f"Emoji detected in {script_rel_path}"


def test_package_plugin_builds_clean_zip_and_checksum(tmp_path: Path) -> None:
    """Verify package_plugin packages icons, all 15 help diagrams, and valid checksum."""
    meta = validate_plugin_source(expected_tag=f"v{EXPECTED_VERSION}")
    assert meta["version"] == EXPECTED_VERSION

    archive_path, checksum_path = build_plugin_archive(output_dir=tmp_path)
    validate_plugin_archive(archive_path)

    checksum_line = checksum_path.read_text(encoding="utf-8").strip()
    assert checksum_line.endswith("  vector_data_office_boy.zip")
    digest_hex = checksum_line.split()[0]
    assert digest_hex == _sha256(archive_path)

    with zipfile.ZipFile(archive_path, "r") as zf:
        entries = set(zf.namelist())
    assert all(entry.startswith("vector_data_office_boy/") for entry in entries)
    assert not any("__pycache__" in entry or entry.endswith(".pyc") for entry in entries)

    for icon_name in ("icon.png", "icon_point.png", "icon_line.png", "icon_polygon.png"):
        assert f"vector_data_office_boy/resources/{icon_name}" in entries
    for diag_name in EXPECTED_DIAGRAM_FILES:
        assert f"vector_data_office_boy/resources/help_diagrams/{diag_name}" in entries


def test_install_to_local_qgis_copies_without_pycache(tmp_path: Path) -> None:
    """Verify install_plugin_to_directory copies plugin cleanly into target directory."""
    dest_dir = tmp_path / "profiles" / "default" / "python" / "plugins" / "vector_data_office_boy"
    installed = install_plugin_to_directory(target_dir=dest_dir)
    assert installed.is_dir()
    assert (installed / "metadata.txt").is_file()
    assert (installed / "__init__.py").is_file()
    assert (installed / "resources" / "icon_point.png").is_file()
    assert (installed / "resources" / "icon_line.png").is_file()
    assert (installed / "resources" / "icon_polygon.png").is_file()
    for diag_name in EXPECTED_DIAGRAM_FILES:
        assert (installed / "resources" / "help_diagrams" / diag_name).is_file()
    assert not list(installed.rglob("__pycache__"))
    assert not list(installed.rglob("*.pyc"))


def test_auto_maintainer_helpers(tmp_path: Path) -> None:
    """Verify pip-audit JSON parsing and QGIS tag normalization helpers."""
    assert _normalize_qgis_tag_version("final-3_44_15") == "3.44.15"
    assert _normalize_qgis_tag_version("final-3_40_0") == "3.40.0"

    audit_file = tmp_path / "pip_audit.json"
    audit_file.write_text(
        json.dumps(
            {
                "dependencies": [
                    {"name": "requests", "version": "2.31.0", "vulns": [{"id": "CVE-2024-0001"}]},
                    {"name": "shapely", "version": "2.1.0", "vulns": []},
                ]
            }
        ),
        encoding="utf-8",
    )
    summary = parse_pip_audit_json(audit_file)
    assert summary["status"] == "ok"
    assert summary["total_vulns"] == 1
    assert len(summary["vulnerable_packages"]) == 1
    assert summary["vulnerable_packages"][0]["name"] == "requests"


def test_changelog_builder_generates_json_and_html_preview(tmp_path: Path) -> None:
    """Verify changelog_builder creates changelog.json and standalone index.html cleanly."""
    out_json = tmp_path / "changelog" / "changelog.json"
    out_html = tmp_path / "changelog" / "index.html"
    subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(REPO_ROOT / ".github" / "scripts" / "changelog_builder.py"),
            "--input",
            str(REPO_ROOT / "CHANGELOG.md"),
            "--template",
            str(REPO_ROOT / ".github" / "templates" / "changelog_preview.html.tmpl"),
            "--out-json",
            str(out_json),
            "--out-html",
            str(out_html),
            "--project-name",
            "Vector Data Office Boy",
        ],
        check=True,
    )

    assert out_json.is_file()
    assert out_html.is_file()
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    versions = {rel["version"] for rel in payload.get("releases", [])}
    assert "v1.1.1" in versions
    assert "v1.1.0" in versions

    html_text = out_html.read_text(encoding="utf-8")
    assert "Vector Data Office Boy" in html_text
    assert 'id="changelog-data"' in html_text
    assert "{{CHANGELOG_JSON_SCRIPT}}" not in html_text

    # Verify HTML/XSS edge-cases, em-dash headings, ordered bullets, Removed vs Reverts, and determinism
    edge_md = tmp_path / "EDGE_CHANGELOG.md"
    edge_md.write_text(
        "# Changelog\n\n"
        "## [2.0.0+build1] \u2014 2026-12-20\n\n"
        "### Removed\n"
        "1. Removed legacy endpoint <!-- secret comment --> and </script> tag.\n\n"
        "### Reverts\n"
        "- Reverted experimental [flag](https://example.com) cleanly.\n",
        encoding="utf-8",
    )
    j1 = tmp_path / "run1" / "changelog.json"
    h1 = tmp_path / "run1" / "index.html"
    j2 = tmp_path / "run2" / "changelog.json"
    h2 = tmp_path / "run2" / "index.html"
    for out_j, out_h in ((j1, h1), (j2, h2)):
        subprocess.run(  # noqa: S603
            [
                sys.executable,
                str(REPO_ROOT / ".github" / "scripts" / "changelog_builder.py"),
                "--input",
                str(edge_md),
                "--template",
                str(REPO_ROOT / ".github" / "templates" / "changelog_preview.html.tmpl"),
                "--out-json",
                str(out_j),
                "--out-html",
                str(out_h),
                "--project-name",
                "Vector Data Office Boy",
            ],
            check=True,
        )

    assert j1.read_text(encoding="utf-8") == j2.read_text(encoding="utf-8")
    assert h1.read_text(encoding="utf-8") == h2.read_text(encoding="utf-8")

    edge_html = h1.read_text(encoding="utf-8")
    embedded_raw = edge_html.split('<script id="changelog-data" type="application/json">', 1)[1].split(
        "</script>", 1
    )[0]
    assert "<!-- secret comment -->" not in embedded_raw
    embedded_payload = json.loads(embedded_raw)
    rel = embedded_payload["releases"][0]
    assert rel["version"] == "v2.0.0+build1"
    sec_types = {sec["type"]: sec["items"] for sec in rel["sections"]}
    assert sec_types["Removed"] == ["Removed legacy endpoint <!-- secret comment --> and </script> tag."]
    assert sec_types["Reverts"] == ["Reverted experimental flag cleanly."]

    # Missing input or template must fail cleanly with nonzero exit code
    missing_proc = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(REPO_ROOT / ".github" / "scripts" / "changelog_builder.py"),
            "--input",
            str(tmp_path / "does_not_exist.md"),
            "--out-json",
            str(tmp_path / "bad.json"),
            "--out-html",
            "",
        ],
        capture_output=True,
        text=True,
    )
    assert missing_proc.returncode != 0
    assert not (tmp_path / "bad.json").exists()

    missing_tmpl_proc = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(REPO_ROOT / ".github" / "scripts" / "changelog_builder.py"),
            "--input",
            str(edge_md),
            "--template",
            str(tmp_path / "missing_template.html.tmpl"),
            "--out-json",
            str(tmp_path / "bad2.json"),
            "--out-html",
            str(tmp_path / "bad2.html"),
        ],
        capture_output=True,
        text=True,
    )
    assert missing_tmpl_proc.returncode != 0
    assert not (tmp_path / "bad2.json").exists()
    assert not (tmp_path / "bad2.html").exists()
