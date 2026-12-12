# Changelog

All notable changes to SupplyTrace are documented in this file.

## [Unreleased]

## [0.1.1] - 2026-12-12

### Docs
- README links are absolute, so the PyPI project page renders its images and links.

### Security
- **Security headers on every response**, not only the pages: a Content-Security-Policy (JSON may load nothing at all, and `/docs` has its own), `X-Frame-Options`, `Permissions-Policy`, and same-origin opener and resource policies. `/healthz` stays loadable from other sites.
- **Hash-locked dependencies:** `requirements.in` lists the packages and `requirements.txt` locks every one, including indirect ones, by hash. The Docker base image is pinned by digest.
- CI actions are pinned to commit SHAs; dependency review and OpenSSF Scorecard run on the repository.

### Changed
- Dependency updates: fastapi 0.168.0, uvicorn 0.56.0, sqlalchemy 2.1.10, pandas 3.1.2; httpx 0.29.0 and ruff 0.17.7 (dev).

## [0.1.0]

### Added
- **`supplytrace` command-line tool**, installable from PyPI (`pipx install supplytrace`). `supplytrace validate FILE [FILE ...]` validates invoice XML files offline and reports each file's verdict (`VALID`, `INVALID`, `REQUIRES_REVIEW`), the failing rules with line numbers, and the exact and likely duplicates across the files given. Options: `--json`, `--risk` (the experimental risk score, with its caveat), `--quiet`, `--allow-review`; `--version` and `--help`. Exit codes: 0 all valid, 1 an invalid or unreadable file, 3 only files needing review or duplicates, 2 usage error.
- It reuses the web app's own pipeline and parses untrusted XML only through the same `defusedxml` path (DTDs refused, depth limit) with the same 1 MB size cap.
- Packaging: `pyproject.toml` (distribution `supplytrace`), a build hook that ships only the command-line subset of `src/` as the `supplytrace` package (no tests, frontend, scripts or web server in the wheel), extras `supplytrace[risk]` (numpy, pandas, scikit-learn) and `supplytrace[server]` (the web app's dependencies, for running from a checkout).
- `.github/workflows/release.yml`: builds once, attests SLSA build provenance, publishes to PyPI with Trusted Publishing from a separate job in the `pypi` environment, with every action pinned to a commit SHA. Owner-only steps are in `docs/releasing.md`.
