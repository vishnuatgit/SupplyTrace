"""The `supplytrace` command: behaviour, safety and packaging metadata."""

import json
import tomllib
from pathlib import Path

import pytest

from src import cli

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "src" / "api" / "samples"


def sample(name: str) -> str:
    return str(SAMPLES / name)


def run(capsys, *args):
    code = cli.main(list(args))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def run_json(capsys, *args):
    code, out, _ = run(capsys, "validate", "--json", *args)
    return code, json.loads(out)


def test_valid_file_exits_zero(capsys):
    code, out, _ = run(capsys, "validate", sample("valid_invoice.xml"))
    assert code == 0
    assert "VALID" in out and "1 valid" in out


def test_invalid_file_exits_nonzero_with_failing_rule_and_line(capsys):
    code, out, _ = run(capsys, "validate", sample("bad_amount.xml"))
    assert code == 1
    assert "INVALID" in out
    assert "amount_not_numeric" in out and "(line 47)" in out


@pytest.mark.parametrize(
    ("name", "rule"),
    [
        ("missing_amount.xml", "missing_amount"),
        ("missing_id.xml", "missing_id"),
        ("negative_amount.xml", "amount_negative"),
    ],
)
def test_each_invalid_sample_names_its_rule(capsys, name, rule):
    code, data = run_json(capsys, sample(name))
    assert code == 1
    assert [f["rule"] for f in data["files"][0]["findings"]] == [rule]
    assert data["files"][0]["findings"][0]["line"]


def test_review_exit_code_and_allow_review_flag(capsys):
    assert run(capsys, "validate", sample("high_value.xml"))[0] == cli.EXIT_REVIEW
    assert run(capsys, "validate", "--allow-review", sample("high_value.xml"))[0] == 0
    # An invalid file is never excused by --allow-review
    assert run(capsys, "validate", "--allow-review", sample("bad_amount.xml"))[0] == 1


def test_json_shape(capsys):
    code, data = run_json(capsys, sample("valid_invoice.xml"), sample("bad_amount.xml"))
    assert code == 1
    assert set(data) == {"version", "summary", "files"}
    assert data["summary"] == {
        "files": 2,
        "valid": 1,
        "invalid": 1,
        "requires_review": 0,
        "rejected": 0,
        "duplicates": 0,
        "exit_code": 1,
    }
    first, second = data["files"]
    assert set(first) == {
        "file",
        "status",
        "id",
        "errors",
        "findings",
        "parse_error",
        "duplicate",
    }
    assert first["status"] == "VALID" and second["status"] == "INVALID"
    assert set(second["findings"][0]) == {
        "rule",
        "field",
        "message",
        "line",
        "end_line",
        "note",
    }
    assert "risk" not in first


def test_quiet_hides_valid_files_and_summary(capsys):
    code, out, _ = run(capsys, "validate", "--quiet", sample("valid_invoice.xml"))
    assert (code, out) == (0, "")
    code, out, _ = run(
        capsys, "validate", "-q", sample("valid_invoice.xml"), sample("bad_amount.xml")
    )
    assert code == 1
    assert "valid_invoice" not in out and "bad_amount.xml: INVALID" in out
    assert "file(s):" not in out


def test_batch_exact_duplicate(capsys, tmp_path):
    copy = tmp_path / "again.xml"
    copy.write_bytes((SAMPLES / "valid_invoice.xml").read_bytes())
    code, data = run_json(capsys, sample("valid_invoice.xml"), str(copy))
    assert code == cli.EXIT_REVIEW
    assert data["files"][0]["duplicate"] is None
    duplicate = data["files"][1]["duplicate"]
    assert duplicate["kind"] == "exact" and duplicate["of"] == sample("valid_invoice.xml")
    assert data["summary"]["duplicates"] == 1


def test_batch_likely_duplicate(capsys):
    code, data = run_json(capsys, sample("valid_invoice.xml"), sample("duplicate_id.xml"))
    assert code == cli.EXIT_REVIEW
    duplicate = data["files"][1]["duplicate"]
    assert duplicate["kind"] == "likely" and "same invoice ID" in duplicate["reason"]
    code, _, _ = run(
        capsys,
        "validate",
        "--allow-review",
        sample("valid_invoice.xml"),
        sample("duplicate_id.xml"),
    )
    assert code == 0


def test_duplicates_are_only_found_within_one_run(capsys):
    assert run(capsys, "validate", sample("valid_invoice.xml"))[0] == 0
    assert run(capsys, "validate", sample("valid_invoice.xml"))[0] == 0


def test_risk_output_has_the_caveat(capsys):
    code, data = run_json(capsys, "--risk", sample("valid_invoice.xml"), sample("bad_amount.xml"))
    assert code == 1
    valid, invalid = (f["risk"] for f in data["files"])
    assert valid["flag"] == "LOW" and valid["score"] < invalid["score"]
    assert "Experimental" in data["risk_caveat"]
    code, out, _ = run(capsys, "validate", "--risk", sample("valid_invoice.xml"))
    assert code == 0 and "risk " in out and "Experimental" in out


def test_risk_without_the_extra_is_a_usage_error(capsys, monkeypatch):
    import builtins

    real_import = builtins.__import__

    def no_numpy(name, *args, **kwargs):
        if name == "numpy":
            raise ImportError("no numpy")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_numpy)
    with pytest.raises(SystemExit) as stopped:
        cli.main(["validate", "--risk", sample("valid_invoice.xml")])
    assert stopped.value.code == cli.EXIT_USAGE
    assert "supplytrace[risk]" in capsys.readouterr().err


def test_version(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--version"])
    assert stopped.value.code == 0
    assert capsys.readouterr().out.startswith("supplytrace ")


def test_help_documents_exit_codes(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["validate", "--help"])
    assert stopped.value.code == 0
    out = capsys.readouterr().out
    for flag in ("--json", "--risk", "--quiet", "--allow-review"):
        assert flag in out


def test_no_command_is_a_usage_error(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main([])
    assert stopped.value.code == cli.EXIT_USAGE


def test_missing_file_is_reported_not_raised(capsys, tmp_path):
    code, data = run_json(capsys, str(tmp_path / "nope.xml"))
    assert code == 1
    assert data["files"][0]["status"] == "REJECTED"
    assert "Cannot read" in data["files"][0]["errors"][0]


def test_malformed_xml_points_at_the_break(capsys, tmp_path):
    broken = tmp_path / "broken.xml"
    broken.write_text("<Invoice>\n<ID>1</Invoice>\n", encoding="utf-8")
    code, out, _ = run(capsys, "validate", str(broken))
    assert code == 1
    assert "REJECTED" in out and "line 2" in out


def test_oversized_file_is_refused_before_parsing(capsys, tmp_path):
    big = tmp_path / "big.xml"
    big.write_text("<Invoice>" + " " * cli.MAX_FILE_BYTES + "</Invoice>", encoding="utf-8")
    code, data = run_json(capsys, str(big))
    assert code == 1
    assert "too large" in data["files"][0]["errors"][0]


def test_external_entity_is_rejected(capsys, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET-CONTENT", encoding="utf-8")
    xxe = tmp_path / "xxe.xml"
    xxe.write_text(
        f'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x SYSTEM "{secret.as_uri()}">]>'
        "<Invoice><ID>&x;</ID><PayableAmount>5</PayableAmount></Invoice>",
        encoding="utf-8",
    )
    code, out, _ = run(capsys, "validate", str(xxe))
    assert code == 1
    assert "REJECTED" in out and "DTDs and entity declarations are not allowed" in out
    assert "TOP-SECRET-CONTENT" not in out


def test_billion_laughs_is_rejected_quickly(capsys, tmp_path):
    entities = "".join(
        f'<!ENTITY l{i} "&l{i - 1};&l{i - 1};&l{i - 1};&l{i - 1};&l{i - 1};">' for i in range(1, 12)
    )
    bomb = tmp_path / "bomb.xml"
    bomb.write_text(
        f'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY l0 "ha">{entities}]><Invoice>&l11;</Invoice>',
        encoding="utf-8",
    )
    code, out, _ = run(capsys, "validate", str(bomb))
    assert code == 1
    assert "REJECTED" in out and "DTDs and entity declarations are not allowed" in out


def test_deeply_nested_document_is_rejected(capsys, tmp_path):
    deep = tmp_path / "deep.xml"
    deep.write_text("<a>" * 150 + "x" + "</a>" * 150, encoding="utf-8")
    code, out, _ = run(capsys, "validate", str(deep))
    assert code == 1
    assert "too deep" in out


def test_wildcards_are_expanded_for_shells_that_do_not(capsys):
    code, data = run_json(capsys, str(SAMPLES / "*_amount.xml"))
    assert code == 1
    assert len(data["files"]) == 3  # bad_amount, missing_amount, negative_amount


# Packaging metadata


@pytest.fixture(scope="module")
def pyproject():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_package_metadata(pyproject):
    project = pyproject["project"]
    assert project["name"] == "supplytrace"
    assert pyproject["project"]["scripts"] == {"supplytrace": "supplytrace.cli:main"}
    assert project["license"] == "MIT"
    assert project["requires-python"] == ">=3.11"
    assert project["version"] and project["readme"] == "README.md"


def test_base_install_stays_small_and_extras_hold_the_rest(pyproject):
    project = pyproject["project"]
    base = {d.split(">")[0].split("=")[0].lower() for d in project["dependencies"]}
    assert base == {"defusedxml", "sqlalchemy"}
    extras = project["optional-dependencies"]
    assert {"numpy", "pandas", "scikit-learn"} <= {d.split(">")[0] for d in extras["risk"]}
    assert {"fastapi", "uvicorn", "python-multipart"} <= {d.split(">")[0] for d in extras["server"]}


def test_setup_hook_drops_web_modules_and_rewrites_imports(monkeypatch):
    import importlib.util
    import sys
    import types

    # setup.py imports setuptools, which a test environment need not have: use stand-ins
    fake = types.ModuleType("setuptools")
    fake.setup = lambda **kwargs: None
    command = types.ModuleType("setuptools.command")
    build_py = types.ModuleType("setuptools.command.build_py")
    build_py.build_py = type("build_py", (), {})
    monkeypatch.setitem(sys.modules, "setuptools", fake)
    monkeypatch.setitem(sys.modules, "setuptools.command", command)
    monkeypatch.setitem(sys.modules, "setuptools.command.build_py", build_py)

    spec = importlib.util.spec_from_file_location("supplytrace_setup", ROOT / "setup.py")
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)

    text = "from src.x import y\n    import src.z\nfrom src import w\nsrc_dir = 'src.json'\n"
    assert hook.rewrite_imports(text) == (
        "from supplytrace.x import y\n    import supplytrace.z\nfrom supplytrace import w\n"
        "src_dir = 'src.json'\n"
    )
    assert ("supplytrace.api", "server") in hook.WEB_ONLY_MODULES
    assert ("supplytrace.api", "analysis") not in hook.WEB_ONLY_MODULES


def test_every_module_the_cli_imports_is_in_the_wheel(pyproject):
    """The CLI's imports, followed from src/cli.py, must all be shipped (not web-only)."""
    import re

    web_only = {"server", "security", "upload_limit", "bootstrap", "demo", "database"}
    seen, todo = set(), ["cli", "api.analysis", "invoices.store", "storage.schema"]
    todo += ["pipeline.orchestrator", "pipeline.synthetic", "prediction.model"]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        path = ROOT / "src" / (name.replace(".", "/") + ".py")
        assert path.name.removesuffix(".py") not in web_only, name
        text = path.read_text(encoding="utf-8")
        todo += re.findall(r"^\s*from src\.([\w.]+) import", text, re.MULTILINE)
    shipped = set(pyproject["tool"]["setuptools"]["packages"])
    for name in seen - {"cli"}:
        package = "supplytrace" + ("." + name.rsplit(".", 1)[0] if "." in name else "")
        assert package in shipped, name
