from __future__ import annotations

from urllib.parse import urlparse

from fastapi import Request
from fastapi.responses import JSONResponse

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self' data:; "
    "img-src 'self' data: blob:; "
    "connect-src 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'"
)


def _host_matches_request(origin_url: str, request: Request) -> bool:
    parsed = urlparse(origin_url)
    if not parsed.hostname:
        return False
    origin_host = parsed.hostname.lower()
    req_host = (request.url.hostname or "").lower()
    if origin_host == req_host:
        return True
    if origin_host in ALLOWED_LOCAL_HOSTS and req_host in ALLOWED_LOCAL_HOSTS:
        req_port = request.url.port
        origin_port = parsed.port
        if origin_port is None or req_port is None or origin_port == req_port:
            return True
    return False


async def local_csrf_and_security_middleware(request: Request, call_next):
    if request.method not in SAFE_METHODS:
        sec_fetch = (request.headers.get("sec-fetch-site") or "").strip().lower()
        if sec_fetch == "cross-site":
            return JSONResponse(
                {"detail": "Requisição bloqueada por proteção CSRF local."},
                status_code=403,
            )
        origin = (request.headers.get("origin") or "").strip()
        if origin:
            if origin.lower() == "null" or not _host_matches_request(origin, request):
                return JSONResponse(
                    {"detail": "Origem não permitida para esta ação."},
                    status_code=403,
                )
        else:
            referer = (request.headers.get("referer") or "").strip()
            if referer and not _host_matches_request(referer, request):
                return JSONResponse(
                    {"detail": "Origem não permitida para esta ação."},
                    status_code=403,
                )

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Content-Security-Policy", CSP_HEADER)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


def sanitize_csv_cell(value: object) -> str:
    text = "" if value is None else str(value)
    if text and text[0] in FORMULA_PREFIXES:
        return "'" + text
    return text
