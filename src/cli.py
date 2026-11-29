"""
The `supplytrace` command: validate supplier XML invoices offline.

    supplytrace validate invoice.xml [more.xml ...] [--json] [--risk] [--quiet]

Everything here reuses the application's own pipeline (analyze_document in the api.analysis
module and InvoiceStore in invoices.store), so a file gets the same verdict, the same failing
rules and line numbers, and the same duplicate flags as in the web app. Untrusted XML is only
ever parsed by XMLLoader (defusedxml with DTDs forbidden, a nesting-depth limit); this module
also applies the web app's 1 MB size cap before parsing.

Exit codes: 0 every file is VALID (or REQUIRES_REVIEW with --allow-review), 1 at least one
file is INVALID or could not be read, 3 nothing is invalid but a file needs review or is a
duplicate, 2 a usage error.
"""

import argparse
import glob
import hashlib
import importlib
import json
import logging
import sys
import tempfile
from importlib import metadata
from pathlib import Path

ROOT = __package__ or "src"  # "src" in a checkout, "supplytrace" when installed
MAX_FILE_BYTES = 1_000_000  # the same cap as the web app's upload limit
EXIT_OK, EXIT_INVALID, EXIT_USAGE, EXIT_REVIEW = 0, 1, 2, 3

RISK_CAVEAT = (
    "Experimental: a Random Forest trained on synthetic invoices. It shows how the rules "
    "feed a model, it is not calibrated on real data. Do not use it to approve or block payments."
)
RISK_MISSING = "--risk needs the risk extra: pip install 'supplytrace[risk]'"


class Untrained:
    """Stands in for the risk model when --risk is not asked for."""

    is_trained = False


def package_version() -> str:
    try:
        return metadata.version("supplytrace")
    except metadata.PackageNotFoundError:
        return "0+unknown"  # running from a checkout that was not installed


def load_analysis():
    """
    The web app's analysis module. It imports the risk model, which needs numpy, pandas and
    scikit-learn. A base install does not have them, so the model module is then replaced by
    an untrained stand-in (the real model is required, and checked, only for --risk).
    """
    try:
        importlib.import_module(f"{ROOT}.prediction.model")
    except ImportError:
        stand_in = type(sys)(f"{ROOT}.prediction.model")
        stand_in.RiskPredictor = Untrained
        sys.modules[stand_in.__name__] = stand_in
    return importlib.import_module(f"{ROOT}.api.analysis")


def trained_predictor():
    """The risk model, trained on the synthetic batch (the same one the demo uses)."""
    try:
        import numpy  # noqa: F401
        import pandas  # noqa: F401
        import sklearn  # noqa: F401
    except ImportError as e:
        print(f"supplytrace: {RISK_MISSING}", file=sys.stderr)
        raise SystemExit(EXIT_USAGE) from e
    orchestrator = importlib.import_module(f"{ROOT}.pipeline.orchestrator")
    synthetic = importlib.import_module(f"{ROOT}.pipeline.synthetic")
    with tempfile.TemporaryDirectory(prefix="supplytrace-risk-") as work:
        raw, results = str(Path(work) / "raw"), str(Path(work) / "results" / "results.csv")
        synthetic.generate_dataset(raw)
        pipeline = orchestrator.PipelineOrchestrator(raw, results)
        pipeline.run()
    return pipeline.predictor


def expand(paths: list[str]) -> list[str]:
    """Paths as given; a wildcard that matches no file is expanded (cmd.exe does not)."""
    expanded = []
    for path in paths:
        if any(c in path for c in "*?[") and not Path(path).exists():
            expanded.extend(sorted(glob.glob(path)) or [path])
        else:
            expanded.append(path)
    return expanded


def read_limited(path: str) -> bytes:
    """The file's bytes, refusing anything over the size cap without reading it all."""
    with open(path, "rb") as f:
        content = f.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise ValueError(f"File is too large (the limit is {MAX_FILE_BYTES / 1_000_000:g} MB)")
    return content


def duplicate_store():
    """An in-memory InvoiceStore: the web app's duplicate detection, with nothing on disk."""
    from sqlalchemy import create_engine

    store = importlib.import_module(f"{ROOT}.invoices.store")
    schema = importlib.import_module(f"{ROOT}.storage.schema")
    engine = create_engine("sqlite://")
    schema.metadata.create_all(engine)
    return store.InvoiceStore(engine)


def check_files(paths: list[str], risk: bool) -> list[dict]:
    """One report per file, in order. Duplicates are found against the files before it."""
    analysis = load_analysis()
    predictor = trained_predictor() if risk else Untrained()
    store = duplicate_store()
    reports = []
    for path in paths:
        content = None
        try:
            content = read_limited(path)
            result = analysis.analyze_document(path, content, predictor)
        except analysis.AnalysisError as e:
            result = analysis.rejected_result(path, e)
            content = None
        except (OSError, ValueError) as e:
            result = analysis.rejected_result(
                path, analysis.AnalysisError(400, f"Cannot read the file: {e}")
            )
            content = None
        duplicate = None
        if content is not None:
            flag = store.record(result, hashlib.sha256(content).hexdigest(), "cli")
            if flag:
                duplicate = {
                    "kind": flag["kind"],
                    "reason": flag["reason"],
                    "of": flag["of"]["filename"],
                }
        reports.append(to_report(path, result, duplicate, risk))
    return reports


def to_report(path: str, result: dict, duplicate: dict | None, risk: bool) -> dict:
    report = {
        "file": path,
        "status": result["status"],
        "id": result["id"],
        "errors": result["errors"],
        "findings": [
            {k: f[k] for k in ("rule", "field", "message", "line", "end_line", "note")}
            for f in result["findings"]
        ],
        "parse_error": result.get("parse_error"),
        "duplicate": duplicate,
    }
    if risk:
        prediction = result["prediction"]
        report["risk"] = {"score": prediction["risk_score"], "flag": prediction["risk_flag"]}
    return report


def exit_code(reports: list[dict], allow_review: bool) -> int:
    statuses = {r["status"] for r in reports}
    if statuses & {"INVALID", "REJECTED"}:
        return EXIT_INVALID
    needs_review = "REQUIRES_REVIEW" in statuses or any(r["duplicate"] for r in reports)
    return EXIT_REVIEW if needs_review and not allow_review else EXIT_OK


def summarize(reports: list[dict]) -> dict:
    def count(status: str) -> int:
        return sum(r["status"] == status for r in reports)

    return {
        "files": len(reports),
        "valid": count("VALID"),
        "invalid": count("INVALID"),
        "requires_review": count("REQUIRES_REVIEW"),
        "rejected": count("REJECTED"),
        "duplicates": sum(bool(r["duplicate"]) for r in reports),
    }


def render_text(reports: list[dict], risk: bool, quiet: bool) -> str:
    lines = []
    for r in reports:
        if quiet and r["status"] == "VALID" and not r["duplicate"]:
            continue
        label = f"{r['file']}: {r['status']}" + (f" (ID {r['id']})" if r["id"] else "")
        if risk and r.get("risk", {}).get("score") not in (None, "N/A"):
            label += f"  risk {r['risk']['score']}% {r['risk']['flag']}"
        lines.append(label)
        if r["status"] == "REJECTED":
            lines.extend(f"  - {message}" for message in r["errors"])
        if r["parse_error"]:
            p = r["parse_error"]
            lines.append(f"    at line {p['line']}, column {p['column']}: {p['reason']}")
        for f in r["findings"]:
            where = f" (line {f['line']})" if f["line"] else ""
            lines.append(f"  - {f['rule']}: {f['message']}{where}")
        if r["duplicate"]:
            d = r["duplicate"]
            lines.append(f"  - {d['kind']} duplicate of {d['of']}: {d['reason']}")
    if not quiet:
        s = summarize(reports)
        lines.append(
            f"{s['files']} file(s): {s['valid']} valid, {s['invalid']} invalid, "
            f"{s['requires_review']} need review, {s['rejected']} unreadable, "
            f"{s['duplicates']} duplicate(s)."
        )
        if risk:
            lines.append(f"Risk score: {RISK_CAVEAT}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="supplytrace",
        description="Validate supplier XML invoices offline with SupplyTrace's deterministic rules.",
        epilog=(
            "Exit codes: 0 all files VALID; 1 an INVALID or unreadable file; "
            "3 only REQUIRES_REVIEW files or duplicates (0 with --allow-review); 2 usage error."
        ),
    )
    parser.add_argument("--version", action="version", version=f"supplytrace {package_version()}")
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser(
        "validate",
        help="validate one or more invoice XML files",
        description=(
            "Reports the verdict (VALID, INVALID, REQUIRES_REVIEW) of each file, the failing "
            "rules with line numbers, and exact and likely duplicates across the files given. "
            "Files are parsed with defusedxml (DTDs refused) and must be under 1 MB."
        ),
    )
    validate.add_argument("files", nargs="+", metavar="FILE")
    validate.add_argument("--json", action="store_true", help="machine-readable output")
    validate.add_argument("--risk", action="store_true", help="add the experimental risk score")
    validate.add_argument("--quiet", "-q", action="store_true", help="only report problems")
    validate.add_argument(
        "--allow-review",
        action="store_true",
        help="exit 0 when files only need review or are duplicates",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.disable(logging.CRITICAL)  # the pipeline's log lines are for the server, not the shell
    reports = check_files(expand(args.files), args.risk)
    code = exit_code(reports, args.allow_review)
    if args.json:
        document = {
            "version": package_version(),
            "summary": summarize(reports) | {"exit_code": code},
            "files": reports,
        }
        if args.risk:
            document["risk_caveat"] = RISK_CAVEAT
        print(json.dumps(document, indent=2))
    else:
        text = render_text(reports, args.risk, args.quiet)
        if text:
            print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
