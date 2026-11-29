"""
Regression tests from the application-security review: hostile XML through the whole
path (and through the line locator on its own), forged client addresses, hidden
characters, huge numbers, cache headers and search wildcards.
"""

import hashlib
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from src.api import server
from src.api.analysis import AnalysisError, analyze_document
from src.api.security import RateLimiter, RateLimitMiddleware, client_address
from src.ingestion.locator import index_elements
from src.ingestion.xml_loader import XMLLoader, XMLLoadError
from src.invoices.fields import fold_text, vendor_key
from src.invoices.store import InvoiceStore
from src.prediction.model import RiskPredictor
from src.storage.schema import metadata
from src.validation.rules import MAX_AMOUNT_CHARS, parse_amount
from tests.test_duplicates import invoice_xml

SECRET = "TOP-SECRET-FILE-CONTENT"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(server, "RESULTS_DIR", str(tmp_path / "results"))
    monkeypatch.setattr(server, "AUDIT_DIR", str(tmp_path / "results"))
    monkeypatch.setattr(server, "BOOTSTRAP_DEMO_DATA", False)
    with TestClient(server.app, raise_server_exceptions=False) as c:
        yield c


def upload(client, content, name="a.xml"):
    return client.post("/api/analyze", files={"file": (name, content, "text/xml")})


# ---------- XML: external entities, entity bombs, DTDs ----------


def hostile_documents(tmp_path):
    """Hostile invoices. The 'external' targets are a temp file and a non-routable address."""
    secret = tmp_path / "secret.txt"
    secret.write_text(SECRET)
    uri = secret.as_uri()
    levels = "".join(f'<!ENTITY e{i} "{f"&e{i - 1};" * 10}">' for i in range(1, 9))
    return {
        "external entity": (
            f'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "{uri}">]>'
            "<Invoice><TransactionID>&x;</TransactionID></Invoice>"
        ),
        "parameter entity": (
            f'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY % p SYSTEM "{uri}"> %p;]>'
            "<Invoice><TransactionID>1</TransactionID></Invoice>"
        ),
        "external DTD": (
            '<?xml version="1.0"?><!DOCTYPE r SYSTEM "http://192.0.2.1/evil.dtd">'
            "<Invoice><TransactionID>1</TransactionID></Invoice>"
        ),
        "billion laughs": (
            f'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY e0 "{"x" * 1000}">{levels}]>'
            "<Invoice><TransactionID>&e8;</TransactionID></Invoice>"
        ),
        "bare doctype": "<!DOCTYPE Invoice><Invoice><TransactionID>1</TransactionID></Invoice>",
        "ssrf entity": (
            '<!DOCTYPE r [<!ENTITY x SYSTEM "http://192.0.2.1/latest/meta-data/">]>'
            "<Invoice><TransactionID>&x;</TransactionID></Invoice>"
        ),
    }


def test_hostile_xml_is_refused_by_the_whole_analyze_path(client, tmp_path):
    for name, document in hostile_documents(tmp_path).items():
        started = time.perf_counter()
        res = upload(client, document.encode())
        assert res.status_code == 400, name
        assert res.json()["detail"] == "DTDs and entity declarations are not allowed", name
        assert SECRET not in res.text, name
        assert time.perf_counter() - started < 2, name  # nothing was expanded


def test_the_line_locator_alone_never_reads_files_or_expands_entities(tmp_path):
    for name, document in hostile_documents(tmp_path).items():
        started = time.perf_counter()
        index = index_elements(document.encode())
        assert index.elements == [], name  # refused: not one element was reported
        assert SECRET not in repr(index), name
        assert time.perf_counter() - started < 2, name


def test_locator_refuses_each_dtd_construct_on_its_own():
    for dtd in (
        '<!DOCTYPE r [<!ENTITY x "y">]>',
        '<!DOCTYPE r [<!ENTITY x SYSTEM "file:///nonexistent">]>',
        '<!DOCTYPE r [<!NOTATION n SYSTEM "x">]>',
        '<!DOCTYPE r [<!ENTITY u SYSTEM "x" NDATA n>]>',
        '<!DOCTYPE r SYSTEM "http://192.0.2.1/x.dtd">',
    ):
        assert index_elements(f"{dtd}<r>&x;</r>".encode()).elements == [], dtd


def test_a_bad_text_encoding_is_a_400_not_a_crash(client):
    for declared in ("utf-7", "bogus-encoding"):
        document = f"<?xml version='1.0' encoding='{declared}'?><Invoice/>".encode()
        assert upload(client, document).status_code == 400, declared
    utf7 = b"<?xml version='1.0' encoding='utf-7'?><Invoice/>"
    with pytest.raises(XMLLoadError):
        XMLLoader.parse_bytes(utf7)
    assert index_elements(utf7).elements == []


def test_size_and_depth_limits_apply_before_the_locator_runs(client):
    limit = server.MAX_UPLOAD_BYTES
    too_big = b"<Invoice><!--" + b"x" * limit + b"--></Invoice>"
    assert upload(client, too_big).status_code == 413
    deep = b"<a>" * 150 + b"</a>" * 150
    assert upload(client, deep).status_code == 400
    # analyze_document stops at the loader, so the locator never sees a too-deep document.
    with pytest.raises(AnalysisError, match="too deep"):
        analyze_document("a.xml", deep, RiskPredictor())


# ---------- Amounts ----------


def test_a_huge_amount_is_invalid_not_infinity(client):
    assert parse_amount("9" * (MAX_AMOUNT_CHARS + 1)) == ("invalid", None)
    assert parse_amount("9" * 400) == ("invalid", None)
    assert parse_amount("1" * MAX_AMOUNT_CHARS)[0] == "ok"
    xml = f"<Invoice><TransactionID>1</TransactionID><PayableAmount>{'9' * 400}</PayableAmount></Invoice>"
    res = upload(client, xml.encode())
    assert res.status_code == 200
    assert res.json()["status"] == "INVALID"
    # The pages that add amounts up still work afterwards.
    assert client.get("/api/vendors").status_code == 200


def test_number_pattern_is_linear_on_hostile_input():
    for text in ("9" * 900_000 + "x", "." * 900_000, "-" * 900_000, "1" + "." * 5000 + "1"):
        started = time.perf_counter()
        parse_amount(text)
        assert time.perf_counter() - started < 1


@pytest.mark.parametrize(
    "text",
    ["１２３", "12​3", "1۲3", "1e5", "0x10", "1_000", "NaN", "Infinity", "12\n3"],
)
def test_unicode_digits_and_odd_numbers_are_rejected_never_misread(text):
    assert parse_amount(text) == ("invalid", None)


def test_surrounding_unicode_white_space_is_stripped_not_misread():
    assert parse_amount(" 123.50　") == ("ok", 123.5)


# ---------- Hidden characters in duplicate keys ----------


def test_fold_text_removes_invisible_characters_and_compatibility_forms():
    assert fold_text("Acme​ Corp") == fold_text("ACME  corp") == "acme corp"
    assert fold_text("ＡＣＭＥ") == "acme"  # full-width letters
    assert fold_text("A‮cme⁠") == "acme"  # bidi override, word joiner
    assert fold_text("TXN️-1") == "txn-1"  # variation selector
    assert vendor_key("", "Acme‍Corp") == vendor_key("", "AcmeCorp")


@pytest.fixture
def store():
    engine = create_engine("sqlite://")
    metadata.create_all(engine)
    return InvoiceStore(engine)


def record(store, name, **kwargs):
    content = invoice_xml(**kwargs)
    result = analyze_document(name, content, RiskPredictor())
    return store.record(result, hashlib.sha256(content).hexdigest(), "web")


def test_invisible_characters_cannot_split_the_supplier_or_the_invoice_id(store):
    assert record(store, "first.xml", txn="INV-100", supplier="Acme Corp") is None
    variants = [
        ("INV-100", "Acme​ Corp"),  # zero-width space in the supplier
        ("INV‍-100", "Acme Corp"),  # zero-width joiner in the ID
        ("inv-100", "ACME CORP"),  # case
        ("ＩＮＶ－１００", "Acme Corp"),  # full-width ID
    ]
    for index, (txn, supplier) in enumerate(variants):
        flag = record(store, f"again-{index}.xml", txn=txn, supplier=supplier, amount="250.00")
        assert flag and flag["kind"] == "likely", (txn, supplier)
        assert flag["of"]["filename"] == "first.xml"


# ---------- Client address ----------


def scope(peer="10.0.0.1", lines=()):
    return {"client": (peer, 1), "headers": [(b"x-forwarded-for", v.encode()) for v in lines]}


def test_every_forwarded_for_line_counts_so_a_second_line_cannot_hide_the_real_hop():
    # The client sent two lines; the trusted proxy appended its own hop to the last one.
    assert client_address(scope(lines=["6.6.6.6", "7.7.7.7, 203.0.113.9"]), 1) == "203.0.113.9"
    # The proxy added a line of its own.
    assert client_address(scope(lines=["6.6.6.6", "7.7.7.7", "203.0.113.9"]), 1) == "203.0.113.9"
    assert client_address(scope(lines=["6.6.6.6", "7.7.7.7", "203.0.113.9"]), 2) == "7.7.7.7"
    # Too few entries: the socket peer, never a guess.
    assert client_address(scope(lines=["6.6.6.6"]), 2) == "10.0.0.1"
    # No trusted proxy: the header is ignored entirely.
    assert client_address(scope(lines=["6.6.6.6", "7.7.7.7"]), 0) == "10.0.0.1"


def ping_app(trusted_proxies):
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, limiter=RateLimiter(), trusted_proxies=trusted_proxies)

    @app.post("/api/ping")
    def ping():
        return {"ok": True}

    return TestClient(app)


def test_forged_forwarded_for_entries_never_get_a_fresh_bucket():
    http = ping_app(trusted_proxies=1)
    codes = [
        # a new forged left-hand entry on every request; the proxy-written one is the same
        http.post("/api/ping", headers={"X-Forwarded-For": f"10.{i}.0.1, 203.0.113.9"}).status_code
        for i in range(40)
    ]
    assert codes.count(200) == 30 and codes.count(429) == 10


def test_without_trusted_proxies_a_forged_header_is_ignored():
    http = ping_app(trusted_proxies=0)
    codes = [
        http.post("/api/ping", headers={"X-Forwarded-For": f"10.{i}.0.1"}).status_code
        for i in range(40)
    ]
    assert codes.count(200) == 30 and codes.count(429) == 10


# ---------- Response headers ----------


def test_api_responses_are_never_cached_and_not_sniffed(client):
    for path in ("/api/rules", "/api/reviews", "/api/vendors", "/api/audit", "/api/overview"):
        res = client.get(path)
        assert res.headers["cache-control"] == "no-store", path
        assert res.headers["x-content-type-options"] == "nosniff", path
    res = upload(client, b"<Invoice/>")
    assert res.headers["cache-control"] == "no-store"
    assert "location" not in res.headers and "set-cookie" not in res.headers


# ---------- Names and search ----------


def test_names_cannot_hide_behind_invisible_or_direction_characters(client):
    body = {"actor": "adm‮in", "reviewer": "bob"}
    assert client.post("/api/reviews/1/assign", json=body).status_code == 422
    assert client.put("/api/vendors/x", json={"actor": "a​b", "notes": "n"}).status_code == 422
    xml = b"<Invoice><TransactionID>1</TransactionID></Invoice>"
    res = client.post(
        "/api/reviews", files={"file": ("a.xml", xml, "text/xml")}, data={"actor": "a‮b"}
    )
    assert res.status_code == 422


def test_review_search_treats_percent_and_underscore_as_plain_text(client):
    # Two INVALID invoices (no amount) that are different files.
    for tag, name in (("A1", "one.xml"), ("B2", "t_o.xml")):
        xml = f"<Invoice><TransactionID>{tag}</TransactionID></Invoice>".encode()
        client.post("/api/reviews", files={"file": (name, xml, "text/xml")})
    assert client.get("/api/reviews").json()["matching"] == 2
    assert client.get("/api/reviews", params={"q": "%"}).json()["matching"] == 0
    assert client.get("/api/reviews", params={"q": "t_o"}).json()["matching"] == 1
    assert client.get("/api/reviews", params={"q": "t.o"}).json()["matching"] == 0
