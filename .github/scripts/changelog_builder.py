# harness-template-version: 2.0.0
"""Deterministic, zero-dependency CHANGELOG.md -> changelog.json + standalone HTML preview builder."""

from __future__ import annotations

import argparse
import datetime
import html
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

RELEASE_HEADING_RE = re.compile(
    r"^##\s+(?:\[?v?([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?)\]?(?:\([^)]*\))?)"
    r"(?:\s*(?:-|\u2014|\|)?\s*\(?(\d{4}-\d{2}-\d{2})\)?)?\s*$"
)
SUBSECTION_RE = re.compile(r"^###\s+(.+?)\s*$")
BULLET_RE = re.compile(r"^\s*(?:[-*]|\d+\.)\s+(.+?)\s*$")
MARKDOWN_LINK_RE = re.compile(r"\[([^\[\]]+)\]\([^)]+\)")
COMMIT_HASH_PARENS_RE = re.compile(r"\s*\(\s*(?:closes\s+|fixes\s+)?(?:[0-9a-f]{7,40}|#\d+)(?:\s*,\s*(?:[0-9a-f]{7,40}|#\d+))*\s*\)", re.IGNORECASE)
TRAILING_HASH_RE = re.compile(r"\s+[0-9a-f]{7,40}\s*$", re.IGNORECASE)

SECTION_ORDER = ["Breaking Changes", "Features", "Improvements", "Fixes", "Removed", "Reverts"]


def _normalize_section(raw_heading: str) -> str:
    clean = re.sub(r"[^\w\s-]", "", raw_heading).strip().lower()
    if "breaking" in clean:
        return "Breaking Changes"
    if clean in ("features", "feature", "added"):
        return "Features"
    if clean in ("improvements", "improvement", "changed", "performance improvements", "performance", "code refactoring", "refactoring"):
        return "Improvements"
    if clean in ("bug fixes", "fixes", "fix", "fixed"):
        return "Fixes"
    if clean == "removed":
        return "Removed"
    if clean in ("reverts", "revert"):
        return "Reverts"
    return raw_heading.strip()


def _clean_bullet_text(raw_item: str) -> str:
    text = raw_item.strip()
    text = MARKDOWN_LINK_RE.sub(r"\1", text)
    text = COMMIT_HASH_PARENS_RE.sub("", text)
    text = TRAILING_HASH_RE.sub("", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text


def _synthesize_headline_and_summary(version: str, sections: list[dict[str, Any]]) -> tuple[str, str]:
    lead_item = ""
    counts: dict[str, int] = {}
    for sec in sections:
        sec_type = sec["type"]
        items = sec["items"]
        if items:
            counts[sec_type] = len(items)
            if not lead_item:
                lead_item = items[0]

    if lead_item:
        clean_lead = re.sub(r"^\*\*([^*]+)\*\*:?\s*", r"\1: ", lead_item).strip()
        headline = clean_lead if len(clean_lead) <= 88 else clean_lead[:85].rstrip() + "..."
    else:
        headline = f"Release {version}"

    parts: list[str] = []
    label_map = [
        ("Breaking Changes", "breaking change", "breaking changes"),
        ("Features", "feature", "features"),
        ("Improvements", "improvement", "improvements"),
        ("Fixes", "fix", "fixes"),
        ("Removed", "removal", "removals"),
        ("Reverts", "revert", "reverts"),
    ]
    for sec_name, singular, plural in label_map:
        c = counts.get(sec_name, 0)
        if c > 0:
            parts.append(f"{c} {singular if c == 1 else plural}")

    if parts:
        if len(parts) == 1:
            joined = parts[0]
        elif len(parts) == 2:
            joined = f"{parts[0]} and {parts[1]}"
        else:
            joined = ", ".join(parts[:-1]) + f", and {parts[-1]}"
        summary = f"Release {version} ships {joined}."
    else:
        summary = f"Maintenance release {version}."

    return headline, summary


def parse_changelog_markdown(markdown_text: str, surface: str) -> list[dict[str, Any]]:
    lines = markdown_text.splitlines()
    blocks: list[tuple[str, str, list[str]]] = []

    current_ver: str | None = None
    current_date = ""
    current_lines: list[str] = []

    for line in lines:
        m = RELEASE_HEADING_RE.match(line.strip())
        if m:
            if current_ver is not None:
                blocks.append((current_ver, current_date, current_lines))
            current_ver = f"v{m.group(1)}"
            current_date = m.group(2) or ""
            current_lines = [line]
        elif current_ver is not None:
            current_lines.append(line)

    if current_ver is not None:
        blocks.append((current_ver, current_date, current_lines))

    releases: list[dict[str, Any]] = []
    for idx, (version, date_str, raw_lines) in enumerate(blocks):
        section_map: dict[str, list[str]] = {}
        active_section = "Improvements"

        for raw_line in raw_lines[1:]:
            sub_m = SUBSECTION_RE.match(raw_line.strip())
            if sub_m:
                active_section = _normalize_section(sub_m.group(1))
                section_map.setdefault(active_section, [])
                continue
            bul_m = BULLET_RE.match(raw_line)
            if bul_m:
                cleaned = _clean_bullet_text(bul_m.group(1))
                if cleaned:
                    section_map.setdefault(active_section, []).append(cleaned)

        ordered_sections: list[dict[str, Any]] = []
        seen: set[str] = set()
        for sec_name in SECTION_ORDER:
            items = section_map.get(sec_name, [])
            ordered_sections.append({"type": sec_name, "count": len(items), "items": items})
            seen.add(sec_name)
        for sec_name, items in section_map.items():
            if sec_name not in seen and items:
                ordered_sections.append({"type": sec_name, "count": len(items), "items": items})

        headline, summary = _synthesize_headline_and_summary(version, ordered_sections)
        raw_md = "\n".join(raw_lines).strip()
        releases.append(
            {
                "version": version,
                "surface": surface,
                "isLatest": idx == 0,
                "date": date_str,
                "headline": headline,
                "summary": summary,
                "sections": ordered_sections,
                "rawMarkdown": raw_md,
            }
        )

    return releases


def _resolve_surfaces(args: argparse.Namespace) -> list[tuple[str, Path]]:
    if args.surface_input:
        pairs: list[tuple[str, Path]] = []
        for spec in args.surface_input:
            if "=" not in spec:
                raise ValueError(f"Invalid --surface-input '{spec}'. Expected format: <surface>=<path>")
            name, path_str = spec.split("=", 1)
            name = name.strip()
            if not name:
                raise ValueError(f"Empty surface name in --surface-input '{spec}'.")
            pairs.append((name, Path(path_str.strip())))
        return pairs

    if args.release_please_config and Path(args.release_please_config).is_file():
        cfg = json.loads(Path(args.release_please_config).read_text(encoding="utf-8"))
        packages = cfg.get("packages") or {}
        if isinstance(packages, dict) and packages:
            pairs = []
            for pkg_path, pkg_cfg in packages.items():
                if not isinstance(pkg_cfg, dict):
                    pkg_cfg = {}
                cl_rel = pkg_cfg.get("changelog-path") or "CHANGELOG.md"
                if pkg_path in (".", "./", ""):
                    surface_name = str(pkg_cfg.get("package-name") or "app")
                    cl_path = Path(cl_rel)
                else:
                    surface_name = str(pkg_cfg.get("package-name") or Path(pkg_path).name)
                    cl_path = Path(pkg_path) / cl_rel
                pairs.append((surface_name, cl_path))
            if pairs:
                return pairs

    return [("app", Path(args.input))]


def _serialize_json_for_html(data: dict[str, Any]) -> str:
    raw = json.dumps(data, ensure_ascii=False)
    return (
        raw.replace("<", "\\u003c")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _resolve_generated_at(args: argparse.Namespace, releases: list[dict[str, Any]]) -> str:
    explicit = str(getattr(args, "generated_at", "") or "").strip()
    if explicit:
        return explicit

    epoch_raw = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    if epoch_raw:
        dt = datetime.datetime.fromtimestamp(int(epoch_raw), tz=datetime.timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    latest_date = max((str(rel.get("date") or "").strip() for rel in releases), default="")
    if latest_date:
        return f"{latest_date}T00:00:00Z"
    return "1970-01-01T00:00:00Z"


def build_changelog(args: argparse.Namespace) -> int:
    surfaces_spec = _resolve_surfaces(args)
    missing_inputs = [str(p) for _, p in surfaces_spec if not p.is_file()]
    if missing_inputs:
        raise FileNotFoundError(
            f"Requested changelog input file(s) not found: {', '.join(missing_inputs)}"
        )

    out_html_arg = str(args.out_html or "").strip()
    template_path = Path(args.template)
    if out_html_arg and not template_path.is_file():
        raise FileNotFoundError(f"HTML changelog template not found: {template_path}")

    surface_names: list[str] = []
    all_releases: list[dict[str, Any]] = []

    for surface_name, changelog_path in surfaces_spec:
        if surface_name not in surface_names:
            surface_names.append(surface_name)
        md_text = changelog_path.read_text(encoding="utf-8")
        all_releases.extend(parse_changelog_markdown(md_text, surface_name))

    project_name = args.project_name.strip() if args.project_name else Path.cwd().name or "Project"
    payload = {
        "project": project_name,
        "generatedAt": _resolve_generated_at(args, all_releases),
        "surfaces": surface_names,
        "releases": all_releases,
    }

    out_json = Path(args.out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if out_html_arg:
        tmpl = template_path.read_text(encoding="utf-8")
        safe_json = _serialize_json_for_html(payload)
        safe_project = html.escape(project_name, quote=True)
        rendered = tmpl.replace("{{PROJECT_NAME_HTML}}", safe_project).replace("{{CHANGELOG_JSON_SCRIPT}}", safe_json)
        out_html = Path(out_html_arg)
        out_html.parent.mkdir(parents=True, exist_ok=True)
        out_html.write_text(rendered, encoding="utf-8")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Build deterministic changelog.json and standalone HTML preview.")
    parser.add_argument("--input", default="CHANGELOG.md", help="Input CHANGELOG.md for single-surface repos.")
    parser.add_argument(
        "--surface-input",
        action="append",
        default=[],
        help="Repeatable monorepo mapping <surface>=<path-to-CHANGELOG.md>.",
    )
    parser.add_argument(
        "--release-please-config",
        default="",
        help="Optional release-please-config.json path for automatic monorepo surface discovery.",
    )
    parser.add_argument(
        "--template",
        default=".github/templates/changelog_preview.html.tmpl",
        help="Path to standalone HTML preview template.",
    )
    parser.add_argument("--out-json", default="dist/changelog/changelog.json", help="Output changelog.json path.")
    parser.add_argument("--out-html", default="dist/changelog/index.html", help="Output index.html preview path (pass empty string for JSON-only).")
    parser.add_argument("--project-name", default="", help="Display name of the project.")
    parser.add_argument("--generated-at", default="", help="Optional ISO-8601 timestamp override for deterministic metadata.")

    args = parser.parse_args()
    try:
        return build_changelog(args)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
