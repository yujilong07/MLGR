"""HTTP-level protection: the real client address behind the proxy, security headers with a
Content-Security-Policy, request size limits, and e-mail masking for logs."""
import os
import re

from fastapi import HTTPException, Request
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

# ── client address ───────────────────────────────────────────────────────────
# Render puts Cloudflare in front of every service. Its proxy only appends to X-Forwarded-For,
# so the first address there is whatever the client wrote: with --forwarded-allow-ips='*'
# anyone could pose as a new IP on every request and walk around the per-IP rate limits.
# Cloudflare sets True-Client-IP itself (a client cannot forge it), so on Render
# CLIENT_IP_HEADER=True-Client-IP. Unset: the socket address (local runs, docker compose).
CLIENT_IP_HEADER = os.getenv("CLIENT_IP_HEADER", "").strip()


def client_ip(request: Request) -> str:
    if CLIENT_IP_HEADER:
        value = request.headers.get(CLIENT_IP_HEADER, "").split(",")[0].strip()
        if value:
            return value
    return request.client.host if request.client else "unknown"


# ── security headers ─────────────────────────────────────────────────────────
# Scripts only from this site and cdnjs (KaTeX, pdf.js; loaded with integrity hashes), no
# inline scripts or eval: an injected <script> or onclick="" would not run, so even an XSS
# could not read the token from localStorage. Inline styles stay allowed (KaTeX, the
# document preview). pdf.js runs its worker from a blob: wrapper around the cdnjs file.
# Google Fonts: the Onest / JetBrains Mono faces imported by style.css.
CDN = "https://cdnjs.cloudflare.com"
CSP = "; ".join([
    "default-src 'self'",
    f"script-src 'self' {CDN}",
    f"style-src 'self' 'unsafe-inline' {CDN} https://fonts.googleapis.com",
    f"font-src 'self' data: {CDN} https://fonts.gstatic.com",
    "img-src 'self' data: blob:",
    f"worker-src 'self' blob: {CDN}",
    f"connect-src 'self' {CDN}",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])

_HEADERS = [
    (b"content-security-policy", CSP.encode()),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=()"),
    (b"cross-origin-opener-policy", b"same-origin"),
]
_HSTS = (b"strict-transport-security", b"max-age=31536000; includeSubDomains")


# Swagger UI / ReDoc (development only) load their own scripts from another CDN
_NO_CSP_PATHS = ("/docs", "/redoc", "/api/docs", "/api/redoc")


class SecurityHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = _HEADERS
        if scope["path"].startswith(_NO_CSP_PATHS):
            headers = [h for h in _HEADERS if h[0] != b"content-security-policy"]

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                present = {name.lower() for name, _ in message.get("headers", [])}
                extra = [h for h in headers if h[0] not in present]
                # Only over HTTPS (Render, Caddy): it tells browsers never to use plain HTTP again
                if scope.get("scheme") == "https":
                    extra.append(_HSTS)
                message = {**message, "headers": list(message.get("headers", [])) + extra}
            await send(message)

        await self.app(scope, receive, send_with_headers)


# ── request size ─────────────────────────────────────────────────────────────
MAX_BODY_BYTES = int(os.getenv("MAX_BODY_MB", "5")) * 1024 * 1024
# image uploads: 15 MB files (image_store.MAX_UPLOAD_BYTES) plus the multipart wrapping
MAX_UPLOAD_BODY_BYTES = 16 * 1024 * 1024
_UPLOAD_PATH = re.compile(r"^(/api)?(/reports/\d+/images|/upload/image)/?$")
_TOO_LARGE = "Запит завеликий"


class BodySizeLimit:
    """Refuses oversized requests before they are read into memory: by Content-Length at once,
    and by counting the bytes for requests sent without one (chunked)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = MAX_UPLOAD_BODY_BYTES if _UPLOAD_PATH.match(scope["path"]) else MAX_BODY_BYTES

        declared = Headers(scope=scope).get("content-length")
        if declared is not None:
            try:
                too_large = int(declared) > limit
            except ValueError:
                too_large = True
            if too_large:
                return await JSONResponse({"detail": _TOO_LARGE}, status_code=413)(scope, receive, send)

        received = 0

        async def counted_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    # FastAPI passes an HTTPException raised while reading the body straight on
                    raise HTTPException(status_code=413, detail=_TOO_LARGE)
            return message

        await self.app(scope, counted_receive, send)


# ── logs ─────────────────────────────────────────────────────────────────────

def mask_email(value: str) -> str:
    """'ivan.petrenko@gmail.com' -> 'iv***@gmail.com': enough to recognise a user in the logs.
    Whatever was typed into a login form is never logged in full (it may be a password)."""
    value = (value or "").strip()
    local, at, domain = value.partition("@")
    if not at:
        return f"{value[:2]}***" if value else ""
    return f"{local[:2]}***@{domain[:60]}"
