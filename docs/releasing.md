# Releasing

Owner-only steps for the first release (v0.1.0), which publishes the PyPI package `supplytrace` (the `supplytrace` command). Releases after that need only step 3.

The workflow `.github/workflows/release.yml` does the rest when a release is published: it checks that the tag matches the version in `pyproject.toml`, builds the sdist and wheel, checks that the wheel holds only the command-line package, attests SLSA build provenance and publishes to PyPI with Trusted Publishing (no token is stored anywhere).

1. **PyPI, once.** On pypi.org, sign in, then Your projects > Publishing > "Add a new pending publisher": project name `supplytrace`, owner `vishnuatgit`, repository `SupplyTrace`, workflow `release.yml`, environment `pypi`.
2. **GitHub, once.** Repository Settings > Environments > New environment, named `pypi`, with yourself as a required reviewer: nothing is published until you approve. Restrict deployments to `v*` tags (Deployment branches and tags > Selected branches and tags > add tag rule `v*`).
3. **Release.** Update `version` in `pyproject.toml` and move the changelog entry from Unreleased, merge that, then Releases > Draft a new release: new tag `v0.1.0` on `main` (the tag must equal `v` plus the version in `pyproject.toml`), then Publish release. Approve the `pypi` environment when the `publish-pypi` job asks.
4. **Verify.** The Release workflow run is green; https://pypi.org/project/supplytrace/ shows 0.1.0; in a clean shell `pipx install supplytrace && supplytrace --version` prints `supplytrace 0.1.0`, and `supplytrace validate` on a sample invoice works. Only after that, remove "available after the first release" from the README.
5. **Verify provenance (optional, for anyone).** Download the files from the GitHub release or PyPI, then `gh attestation verify <file> --repo vishnuatgit/SupplyTrace`. PyPI also shows the PEP 740 attestation on each file's page.

Builds use pinned `build` and `twine` versions; bump them in `release.yml` through a normal pull request. Dependabot already covers the `github-actions` ecosystem, so the pinned action SHAs get update pull requests.

Build locally without publishing: `python -m build && twine check dist/*`.
