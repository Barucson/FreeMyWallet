"""HTTP protections for an app that only ever talks to its own page.

Listening on 127.0.0.1 keeps other computers out, but not other *websites*:
any page open in the user's browser can send requests to localhost. This
middleware closes the holes that leaves:

- **DNS rebinding.** An attacker's domain can be made to resolve to
  127.0.0.1, so their page becomes "same origin" with this server and can read
  its answers. Real requests to this app always carry ``Host: 127.0.0.1`` or
  ``Host: localhost``, so any other host is refused.
- **Cross-site requests (CSRF).** A form or ``fetch(..., {mode: "no-cors"})``
  on another site can still *send* a request, for example a backup that
  replaces all the data. Requests that change something must come from this
  app's own page (``Origin`` / ``Sec-Fetch-Site``) and carry JSON, which
  another site cannot send without the browser asking this server first.
- **Oversized bodies.** A limit keeps one request from filling the memory.
- **Response headers.** A content security policy (only this server's own
  scripts), no framing (clickjacking), no MIME sniffing, no referrer, and no
  caching of API answers that hold financial data.

Written as plain ASGI so it sees every request before FastAPI parses it.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

Scope = dict[str, Any]
Message = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

ALLOWED_HOSTNAMES = frozenset({"127.0.0.1", "localhost"})
MAX_BODY_BYTES = 20 * 1024 * 1024  # a backup with years of entries and reports fits easily
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# Swagger UI (/api/docs) loads its script and style from a CDN, so it gets no
# CSP; it shows the API's shape and never holds data.
_DOCS_PATHS = ("/api/docs", "/openapi.json")

CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        # Bars and colors are set with style attributes in the rendered HTML.
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)

_COMMON_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
]


def hostname(host: str) -> str:
    """``"127.0.0.1:8000"`` -> ``"127.0.0.1"``; ``"[::1]:8000"`` -> ``"::1"``."""
    host = host.strip().lower()
    if host.startswith("["):
        return host[1 : host.find("]")] if "]" in host else host
    return host.rsplit(":", 1)[0] if ":" in host else host


class LocalOnlyMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        allowed_hostnames: Iterable[str] = ALLOWED_HOSTNAMES,
        max_body_bytes: int = MAX_BODY_BYTES,
    ) -> None:
        self.app = app
        self.allowed_hostnames = frozenset(h.lower() for h in allowed_hostnames)
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        problem = self._check(scope, headers)
        if problem:
            status, code = problem
            await _refuse(send, status, code)
            return
        await self.app(scope, receive, self._with_headers(scope["path"], send))

    def _check(self, scope: Scope, headers: dict[str, str]) -> tuple[int, str] | None:
        host = headers.get("host", "")
        if hostname(host) not in self.allowed_hostnames:
            return 421, "host_not_allowed"
        if scope["method"] in SAFE_METHODS:
            return None

        # Only this app's own page may change data.
        origin = headers.get("origin")
        if origin is not None and origin != f"http://{host}":
            return 403, "cross_origin"
        if headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            return 403, "cross_origin"

        if "transfer-encoding" in headers:
            return 411, "length_required"  # browsers always send a length for fetch bodies
        try:
            length = int(headers.get("content-length", "0"))
        except ValueError:
            return 400, "bad_length"
        if length > self.max_body_bytes:
            return 413, "too_large"
        # A body must be JSON: another site cannot send that without a CORS
        # preflight, which this server never approves.
        content_type = headers.get("content-type", "").split(";")[0].strip().lower()
        if length and content_type != "application/json":
            return 415, "json_required"
        return None

    @staticmethod
    def _with_headers(path: str, send: Send) -> Send:
        extra = list(_COMMON_HEADERS)
        if not path.startswith(_DOCS_PATHS):
            extra.append((b"content-security-policy", CONTENT_SECURITY_POLICY.encode()))
        if path.startswith("/api/"):
            extra.append((b"cache-control", b"no-store"))

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                present = {k.lower() for k, _ in message.get("headers", [])}
                message["headers"] = list(message.get("headers", [])) + [(k, v) for k, v in extra if k not in present]
            await send(message)

        return send_with_headers


async def _refuse(send: Send, status: int, code: str) -> None:
    # Same shape as the API's other errors ({"detail": {"code": ...}}).
    body = json.dumps({"detail": {"code": code, "message": code.replace("_", " ")}}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                *_COMMON_HEADERS,
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
