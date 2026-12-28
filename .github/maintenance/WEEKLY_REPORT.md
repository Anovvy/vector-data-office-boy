## Weekly Automated Maintenance Report

- **Status:** `ACTION REQUIRED`
- **Analysis Engine:** `Gemini Interactions API (gemini-3.5-flash-lite fallback)`
- **Plugin Version:** `1.1.2` (qgisMinimumVersion `3.22`)
- **Latest Upstream QGIS Release:** `3.44.17` (tag `final-3_44_17`)
- **pip-audit Vulnerabilities Found:** `1`

### Summary
pip-audit identified a vulnerability in pillow (CVE-2026-137940), and requirements-dev.txt pins pillow>=11.0.0 which allowed version 13.0.0 to be installed without a backported fix version available yet. A pin restriction or constraint in requirements-dev.txt is recommended to mitigate the build warning.

### Target Files
- `requirements-dev.txt`

### Recommended Patches
1. Pin pillow to a safe version range or apply package constraint in requirements-dev.txt to exclude affected releases.
