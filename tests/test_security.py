import pytest
from fastapi.testclient import TestClient

from src.api import server
from src.api.security import (
    BATCH_LIMIT,
    HSTS,
    SINGLE_LIMIT,
    WINDOW_SECONDS,
    RateLimiter,
    client_address,
    route_group,
)

XML = b"<Invoice><TransactionID>T1</TransactionID><PayableAmount>5.00</PayableAmount></Invoice>"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(server, "RESULTS_DIR", str(tmp_path / "results"))
    monkeypatch.setattr(server, "AUDIT_DIR", str(tmp_path / "results"))
    monkeypatch.setattr(server, "BOOTSTRAP_DEMO_DATA", False)
    with TestClient(server.app) as c:
        yield c


def analyze(client, **kwargs):
    return client.post("/api/analyze", files={"file": ("a.xml", XML, "text/xml")}, **kwargs)


def batch(client, path="/api/analyze/batch", **kwargs):
    return client.post(path, files=[("files", ("a.xml", XML, "text/xml"))], **kwargs)


# ---------- The limiter ----------


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def test_limiter_allows_up_to_the_limit_then_refuses_until_the_window_passes():
    clock = Clock()
    limiter = RateLimiter(window=60, clock=clock)
    assert [limiter.check("g", "ip", 3) for _ in range(3)] == [None, None, None]
    wait = limiter.check("g", "ip", 3)
    assert wait == 60
    clock.now += 45
    assert limiter.check("g", "ip", 3) == 15
    clock.now += 15
    assert limiter.check("g", "ip", 3) is None


def test_limiter_counts_each_client_and_group_separately():
    limiter = RateLimiter(window=60, clock=Clock())
    assert limiter.check("g", "a", 1) is None
    assert limiter.check("g", "a", 1) is not None
    assert limiter.check("g", "b", 1) is None
    assert limiter.check("other", "a", 1) is None


def test_limiter_forgets_idle_clients_when_full(monkeypatch):
    monkeypatch.setattr("src.api.security.MAX_TRACKED_CLIENTS", 3)
    clock = Clock()
    limiter = RateLimiter(window=60, clock=clock)
    for ip in ("a", "b", "c"):
        limiter.check("g", ip, 5)
    clock.now += 61
    limiter.check("g", "d", 5)
    assert list(limiter.hits) == [("g", "d")]


def test_only_write_routes_are_limited():
    assert route_group("GET", "/api/audit") is None
    assert route_group("GET", "/api/analyze/batch") is None
    assert route_group("POST", "/healthz") is None
    assert route_group("POST", "/api/analyze") == ("write", SINGLE_LIMIT)
    assert route_group("POST", "/api/reviews/3/approve") == ("write", SINGLE_LIMIT)
    assert route_group("PUT", "/api/vendors/x") == ("write", SINGLE_LIMIT)
    assert route_group("POST", "/api/analyze/batch") == ("batch", BATCH_LIMIT)
    assert route_group("POST", "/api/analyze/batch/stream") == ("batch", BATCH_LIMIT)


def scope(peer="10.0.0.1", forwarded=None):
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return {"client": (peer, 1234), "headers": headers}


def test_forwarded_header_is_ignored_unless_proxies_are_trusted():
    assert client_address(scope(forwarded="1.2.3.4"), 0) == "10.0.0.1"
    assert client_address(scope(), 1) == "10.0.0.1"


def test_client_is_read_from_the_right_so_spoofed_entries_do_not_count():
    # The client wrote "6.6.6.6"; the one trusted proxy appended the real address.
    assert client_address(scope(forwarded="6.6.6.6, 203.0.113.9"), 1) == "203.0.113.9"
    assert client_address(scope(forwarded="6.6.6.6, 203.0.113.9, 198.51.100.2"), 2) == "203.0.113.9"
    # Fewer entries than trusted proxies: do not guess.
    assert client_address(scope(forwarded="203.0.113.9"), 2) == "10.0.0.1"


# ---------- Through the API ----------


def test_single_writes_get_a_friendly_429_after_the_limit(client):
    for _ in range(SINGLE_LIMIT):
        assert analyze(client).status_code == 200
    res = analyze(client)
    assert res.status_code == 429
    assert res.json()["detail"].startswith("Too many requests")
    assert 1 <= int(res.headers["Retry-After"]) <= WINDOW_SECONDS


def test_batch_is_limited_more_strictly(client):
    for _ in range(BATCH_LIMIT):
        assert batch(client).status_code == 200
    assert batch(client).status_code == 429
    assert "batch checks" in batch(client, path="/api/analyze/batch/stream").json()["detail"]
    # Single checks have their own allowance.
    assert analyze(client).status_code == 200


def test_reads_are_not_limited(client):
    for _ in range(SINGLE_LIMIT + 5):
        assert client.get("/api/rules").status_code == 200


def test_other_write_routes_share_the_write_allowance(client):
    for _ in range(SINGLE_LIMIT):
        client.put("/api/vendors/none", json={"actor": "a", "notes": "x"})
    assert client.put("/api/vendors/none", json={"actor": "a", "notes": "x"}).status_code == 429
    assert client.post("/api/reviews/1/approve", json={"actor": "a"}).status_code == 429


def test_each_forwarded_client_has_its_own_allowance():
    from fastapi import FastAPI

    from src.api.security import RateLimitMiddleware

    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, limiter=RateLimiter(), trusted_proxies=1)

    @app.post("/api/ping")
    def ping():
        return {"ok": True}

    def send(real, spoofed="9.9.9.9"):
        return TestClient(app).post("/api/ping", headers={"X-Forwarded-For": f"{spoofed}, {real}"})

    for _ in range(SINGLE_LIMIT):
        assert send("1.1.1.1").status_code == 200
    assert send("1.1.1.1").status_code == 429
    assert send("1.1.1.1", spoofed="8.8.8.8").status_code == 429  # a new fake entry changes nothing
    assert send("2.2.2.2").status_code == 200


def test_limit_can_be_switched_off(client, monkeypatch):
    middleware = client.app.middleware_stack
    while middleware is not None and not hasattr(middleware, "limiter"):
        middleware = getattr(middleware, "app", None)
    assert middleware is not None
    monkeypatch.setattr(middleware, "enabled", False)
    for _ in range(SINGLE_LIMIT + 3):
        assert analyze(client).status_code == 200


# ---------- Headers ----------


def test_hsts_only_on_https(client):
    assert "strict-transport-security" not in client.get("/healthz").headers
    forwarded = client.get("/healthz", headers={"X-Forwarded-Proto": "https"})
    assert forwarded.headers["strict-transport-security"] == HSTS
    secure = TestClient(server.app, base_url="https://testserver")
    assert secure.get("/healthz").headers["strict-transport-security"] == HSTS
    http = client.get("/healthz", headers={"X-Forwarded-Proto": "http"})
    assert "strict-transport-security" not in http.headers


def test_hsts_is_also_sent_with_a_429(client):
    for _ in range(SINGLE_LIMIT):
        analyze(client)
    res = analyze(client, headers={"X-Forwarded-Proto": "https"})
    assert res.status_code == 429 and "strict-transport-security" in res.headers


@pytest.mark.parametrize("path", ["/", "/app.js", "/docs", "/healthz", "/api/samples", "/nope"])
def test_every_response_has_the_security_headers(client, path):
    headers = client.get(path).headers
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert headers["cross-origin-opener-policy"] == "same-origin"
    assert "camera=()" in headers["permissions-policy"]
    public = "cross-origin" if path == "/healthz" else "same-origin"
    assert headers["cross-origin-resource-policy"] == public
    # Sent once each: a doubled policy would be combined by the browser.
    assert len(headers.get_list("content-security-policy")) == 1


def test_json_may_not_load_anything(client):
    for path in ("/api/samples", "/healthz", "/openapi.json"):
        assert client.get(path).headers["content-security-policy"].startswith("default-src 'none'")


def test_csp_forbids_framing(client):
    csp = client.get("/").headers["content-security-policy"]
    assert "frame-ancestors 'none'" in csp
    assert client.get("/").headers["x-content-type-options"] == "nosniff"
