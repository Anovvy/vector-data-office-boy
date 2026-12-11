<!-- harness-template-version: 2.0.0 -->
# Vector Data Office Boy — Engineering & Agent Rules

> **Global Language Standard:** All repository artifacts pushed to GitHub (source code, comments, agent files, CI/CD YAML, JSON, HTML/CSS/JS, UI templates, commits, PRs, docs, and `CHANGELOG.md`) must be written strictly in English with zero emojis. Chat responses follow the Project Owner's language.

## Project Context
- **Tech Stack:** QGIS 3.22+ Desktop Plugin (Python >=3.10, PyQGIS, Shapely/GEOS, PyQt5/PyQt6 dual-compatible, zero external runtime `pip` dependencies).
- **Default Protected Branch:** `main`
- **Deployment Topology:** Package / Binary Release Only (validated QGIS plugin ZIP + SHA-256 checksums via GitHub Releases, plus optional Standalone Static HTML Changelog Preview via GitHub Pages).
- **Local Verification Commands:**
  - Lint: `ruff check .`
  - Security SAST: `bandit -c pyproject.toml -r scripts vector_data_office_boy .github/scripts`
  - Test: `pytest -v` (plus PyQGIS check under QGIS LTR Python when UI/Processing/core geometry changes)
  - Build: `python scripts/package_plugin.py --validate`

---

## Lead Agent Protocol & Plugin Consent
- **Single Point of Contact:** Only the Lead Agent communicates directly with the Project Owner. Sub-agents report exclusively to the Lead Agent.
- **Explicit Plugin Consent (ACC):** Before calling any external plugin, MCP server, or plugin skill (`egm-*`, `CodeRabbit`, `Context7`, `Chrome DevTools`, etc.), pause and ask the Project Owner for ACC specifying **(1)** the plugin + skill/tool name and **(2)** its exact purpose.
- **3-Option Plugin Fallback:** If a plugin is missing, disabled, unauthenticated, or fails to connect, report the error and ask the Owner to choose: **(1) Setup/Reconnect first**, **(2) Native fallback** (`read_file`, built-in `browser`, local scripts, `search_web`), or **(3) Skip step**.

---

## Hybrid Execution Mode ("Smart Escalation")
- **Single Agent (Lead directly):** Small tweaks or targeted bugfixes (1–2 files).
- **Project Sub-Agents (`.agents/agents/*.md` — Daily Default):** Standard features and scoped PRs. Reuse `.agents/agents/core-topology-engineer.md`, `.agents/agents/qgis-ui-processing-engineer.md`, or `.agents/agents/qa-devops-engineer.md` first; create a new `.agents/agents/<role>.md` file only when no existing role covers the domain.
- **Recommend `/boost` *(Owner-invoked, Paid Antigravity plan)*:** Suggest when facing elusive GEOS/Qt bugs, race conditions, complex topology algorithms, or sensitive core refactors requiring multi-perspective verification loops.
- **Recommend `/swarm` *(Owner-invoked)*:** Suggest **only** when work **(a)** splits cleanly into non-overlapping files/modules AND **(b)** spans 2–3+ independent parallel tracks. When proposing `/swarm`, explain clearly to the Owner which parallel tracks trigger it, their exact owned paths, and why parallel execution is warranted. Never invoke `swarm` without Owner activation.
- **Recommend `/teamwork` *(Owner-invoked, Paid Antigravity plan)*:** Suggest for multi-day, multi-milestone initiatives requiring specialized teams and milestone audit gates (e.g., cross-layer topology suites, architectural rewrites, or multi-milestone QA initiatives).

### 6 Mandatory `/swarm` Guardrails
1. **Owner Quota & Track Approval:** Obtain Owner approval for the parallel track breakdown before starting.
2. **Explicit File Ownership:** Every board brief must state owned files/directories and off-limits areas.
3. **Isolated Workspaces & Commit-Before-Kill:** Use `workspace: "share"` (or `"branch"`) for concurrent writers, and commit + integrate worker changes to feature branches **before** calling `swarm(action="kill")`.
4. **Anti Mega-PR:** Package each track into focused PRs (~400–600 lines) with Atomic Conventional Commits.
5. **Explicit `@verifier` & Multi-Model:** Spawn `verifier` explicitly (`swarm(action="add", name="verifier", workspace="inherit", ...)`) and pair strong reasoning models for Coordinator/`verifier` with fast models for implementation workers.
6. **Safety Hooks Active:** Global repository safety guardrails remain enforced across all workers.

---

## Domain & Technical Guardrails (QGIS Plugin)
- **Test Data Immutability:** Never mutate fixture files inside `data_test/` in place; always copy datasets to `tmp_path` or a temporary workspace before running fixes, and never commit personal scratch/check datasets under `data_test/`.
- **Qt Designer & Qt6 Compatibility:** `.ui` XML files in `vector_data_office_boy/ui/` must strictly use standard Qt widgets (no custom `Qgs*` widget classes), keep Help panels titled `"Help"`, and use Qt6-compatible scoped enums in Python controllers and Processing algorithms.
- **Non-Closing Workflows & Topology Guarantees:** Non-modal Point, Line, and Polygon dialogs run per-section `Scan` (`memory:` single-symbol layers) and `Fix It` (atomic overwrite or `<LayerName>_Cleaned` fallback when read-only/locked) without closing; Polygon internal gap filling preserves outer dataset boundaries; True Curves are segmentized cleanly while untouched curved features stay intact during subset edits.
- **Zero External Runtime Dependencies:** Keep `vector_data_office_boy/` free of external runtime `pip` dependencies so QGIS Plugin Manager users can install directly.

---

## Security, Git & Release Discipline
- **Security Boundary:** Never read, print, or modify secrets, API keys, or auth credentials, and never merge PRs into `main`; pause and request Owner action in chat.
- **Branching:** Work on descriptive branches (`feat/*`, `fix/*`, `chore/*`, `refactor/*`, `docs/*`). Never push directly to `main`.
- **Atomic Conventional Commits:** One logical change per commit (`feat:`, `fix:`, `chore:`, `refactor:`, `test:`, `docs:`, `ci:`, `perf:`) with a concise summary line and clear `- ` bullet points in the body.
- **PR Sizing & Advisory Review:** Keep PRs focused (~400–600 lines). CI AI review is advisory; only the Project Owner decides and merges.
- **Versioning:** Follow Semantic Versioning (`vMAJOR.MINOR.PATCH`) synchronized across `vector_data_office_boy/metadata.txt`, `vector_data_office_boy/__init__.py`, `pyproject.toml`, `CHANGELOG.md`, `README.md`, and smoke tests.
- **Pre-PR Verification:** Always run `ruff check .`, `bandit -c pyproject.toml -r scripts vector_data_office_boy .github/scripts`, `pytest -v`, and `python scripts/package_plugin.py --validate` locally before opening a PR.
