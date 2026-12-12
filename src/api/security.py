"""
Rate limiting and response headers for the public demo.

RateLimiter keeps, in memory, the times of each client's recent requests and refuses
a request when the client has used up its allowance for that kind of route within the
window. Nothing is stored on disk and nothing leaves the process, so the counts are
per server process and reset on restart (fine for a single-instance demo; several
instances would need a shared store).

Who the client is: the address of the connection. Behind a proxy that is the proxy,
so SUPPLYTRACE_TRUSTED_PROXIES says how many proxies in front of the app each add
the address they received the request from to X-Forwarded-For; the client is then
that many entries from the right. Entries further left are written by the client
and are never trusted. With 0 (the default) the header is ignored.
"""

import time
from collections import deque

from fastapi.responses import JSONResponse

WINDOW_SECONDS = 60
# Requests per client per window. Batches are the expensive calls, so they get less.
SINGLE_LIMIT = 30
BATCH_LIMIT = 6
BATCH_PATHS = ("/api/analyze/batch", "/api/analyze/batch/stream")
WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
MAX_TRACKED_CLIENTS = 10_000  # bounds memory when many addresses show up

HSTS = "max-age=31536000; includeSubDomains"
# The health check says only that the app is up, so other sites (the portfolio) may ping it.
OPEN_TO_OTHER_SITES = ("/healthz",)

# Pages set their own policy (server.py). JSON never needs to load anything, so it gets none.
API_CSP = "default-src 'none'; frame-ancestors 'none'"
# FastAPI's /docs and /redoc load their UI from jsDelivr and start it with an inline script.
CDN = "https://cdn.jsdelivr.net"
DOCS_CSP = "; ".join(
    [
        "default-src 'self'",
        f"script-src 'self' 'unsafe-inline' {CDN}",
        f"style-src 'self' 'unsafe-inline' {CDN} https://fonts.googleapis.com",
        "font-src https://fonts.gstatic.com",
        "img-src 'self' data: https://fastapi.tiangolo.com https://cdn.redoc.ly",
        "worker-src blob:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        "frame-ancestors 'none'",
    ]
)
DOCS_PATHS = ("/docs", "/redoc")


def client_address(scope, trusted_proxies: int = 0) -> str:
    """The client's address: the connection's, or the entry the trusted proxies vouch for."""
    peer = (scope.get("client") or ("unknown", 0))[0]
    if trusted_proxies <= 0:
        return peer
    # A header sent on several lines means the same as one comma-joined line (RFC 9110
    # 5.3), so every line counts; reading only one could let a client hide behind it.
    forwarded = ",".join(
        value.decode("latin-1") for name, value in scope["headers"] if name == b"x-forwarded-for"
    )
    hops = [h.strip() for h in forwarded.split(",") if h.strip()]
    if len(hops) < trusted_proxies:
        return peer  # fewer proxies than expected: do not guess
    return hops[-trusted_proxies]


def route_group(method: str, path: str) -> tuple[str, int] | None:
    """(group name, limit) for a write route, or None for a route that is not limited."""
    if method not in WRITE_METHODS or not path.startswith("/api/"):
        return None
    if path in BATCH_PATHS:
        return "batch", BATCH_LIMIT
    return "write", SINGLE_LIMIT


class RateLimiter:
    def __init__(self, window: float = WINDOW_SECONDS, clock=time.monotonic):
        self.window = window
        self.clock = clock
        self.hits: dict[tuple[str, str], deque] = {}

    def reset(self):
        self.hits.clear()

    def check(self, group: str, client: str, limit: int) -> float | None:
        """Counts a request. Returns None when allowed, else the seconds until it would be."""
        now = self.clock()
        key = (group, client)
        times = self.hits.get(key)
        if times is None:
            if len(self.hits) >= MAX_TRACKED_CLIENTS:
                self._forget_idle(now)
            times = self.hits[key] = deque()
        while times and now - times[0] >= self.window:
            times.popleft()
        if len(times) >= limit:
            return max(self.window - (now - times[0]), 1)
        times.append(now)
        return None

    def _forget_idle(self, now: float):
        idle = [k for k, t in self.hits.items() if not t or now - t[-1] >= self.window]
        for key in idle:
            del self.hits[key]
        if len(self.hits) >= MAX_TRACKED_CLIENTS:  # all busy: drop the oldest half
            for key in sorted(self.hits, key=lambda k: self.hits[k][-1])[: len(self.hits) // 2]:
                del self.hits[key]


class RateLimitMiddleware:
    """Answers 429 (with Retry-After) before the request body is read."""

    def __init__(self, app, limiter: RateLimiter, trusted_proxies: int = 0, enabled: bool = True):
        self.app = app
        self.limiter = limiter
        self.trusted_proxies = trusted_proxies
        self.enabled = enabled

    async def __call__(self, scope, receive, send):
        group = route_group(scope["method"], scope["path"]) if scope["type"] == "http" else None
        if group and self.enabled:
            name, limit = group
            wait = self.limiter.check(name, client_address(scope, self.trusted_proxies), limit)
            if wait is not None:
                seconds = int(wait) + (wait % 1 > 0)
                what = "batch checks" if name == "batch" else "requests"
                response = JSONResponse(
                    {
                        "detail": (
                            f"Too many {what}. The demo allows {limit} per minute from one "
                            f"address; try again in {seconds} seconds."
                        )
                    },
                    status_code=429,
                    headers={"Retry-After": str(seconds)},
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    """
    The browser security headers on every response, unless the route set its own;
    Strict-Transport-Security on HTTPS requests (directly, or via X-Forwarded-Proto);
    and on API responses `Cache-Control: no-store` (they hold per-visitor data, and a
    shared cache must never serve one visitor's result or review to another).
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        forwarded = headers.get(b"x-forwarded-proto", b"").decode("latin-1").split(",")[0]
        secure = scope.get("scheme") == "https" or forwarded.strip().lower() == "https"

        path = scope["path"]
        extra = {
            b"content-security-policy": (DOCS_CSP if path in DOCS_PATHS else API_CSP).encode(),
            b"x-content-type-options": b"nosniff",
            b"x-frame-options": b"DENY",
            b"referrer-policy": b"strict-origin-when-cross-origin",
            b"permissions-policy": b"camera=(), microphone=(), geolocation=(), payment=(), usb=()",
            b"cross-origin-opener-policy": b"same-origin",
            b"cross-origin-resource-policy": (
                b"cross-origin" if path in OPEN_TO_OTHER_SITES else b"same-origin"
            ),
            b"x-permitted-cross-domain-policies": b"none",
        }
        if secure:
            extra[b"strict-transport-security"] = HSTS.encode()
        if path.startswith("/api/"):
            extra[b"cache-control"] = b"no-store"

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                response_headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in response_headers}
                message["headers"] = response_headers + [
                    (name, value) for name, value in extra.items() if name not in present
                ]
            await send(message)

        await self.app(scope, receive, send_with_headers)
