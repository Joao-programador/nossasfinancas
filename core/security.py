from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import secrets
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from core import config

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}
RFC1918_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)
DANGEROUS_START_CHARS = ("=", "+", "-", "@")
DANGEROUS_LEADING_WS = ("\t", "\r")
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

SESSION_COOKIE_NAME = "nf_session"
PIN_SCRYPT_N = 16384
PIN_SCRYPT_R = 8
PIN_SCRYPT_P = 1
PIN_SALT_BYTES = 16
PIN_DKLEN = 32
PIN_PUBLIC_PATHS = {"/lock", "/unlock", "/health", "/sw.js", "/favicon.ico"}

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


def _allow_lan() -> bool:
    return bool(getattr(config, "ALLOW_LAN", False))


def _is_lan_host(host: str) -> bool:
    cleaned = (host or "").strip().lower().strip("[]")
    if not cleaned:
        return False
    if cleaned.endswith(".local") and len(cleaned) > len(".local"):
        # Evita nomes invalidos com espacos ou barras
        label = cleaned[:-len(".local")]
        if all(ch.isalnum() or ch in ("-", ".") for ch in label) and not label.startswith("."):
            return True
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv4Address):
        return any(addr in net for net in RFC1918_NETWORKS)
    return False


def _is_allowed_host(host: str) -> bool:
    cleaned = (host or "").strip().lower().strip("[]")
    if not cleaned:
        return False
    if cleaned in ALLOWED_LOCAL_HOSTS:
        return True
    if _allow_lan() and _is_lan_host(cleaned):
        return True
    return False


def _effective_port(scheme: str | None, port: int | None) -> int:
    if port is not None:
        return port
    return 443 if (scheme or "").lower() == "https" else 80


def _host_matches_request(origin_url: str, request: Request) -> bool:
    parsed = urlparse(origin_url)
    if not parsed.hostname:
        return False
    try:
        origin_port = _effective_port(parsed.scheme, parsed.port)
        req_port = _effective_port(request.url.scheme, request.url.port)
    except ValueError:
        return False
    origin_host = parsed.hostname.lower().strip("[]")
    req_host = (request.url.hostname or "").lower().strip("[]")
    if origin_port != req_port:
        return False
    if not _is_allowed_host(origin_host) or not _is_allowed_host(req_host):
        return False
    if origin_host == req_host:
        return True
    if origin_host in ALLOWED_LOCAL_HOSTS and req_host in ALLOWED_LOCAL_HOSTS:
        return True
    return False


def hash_pin(pin: str) -> tuple[str, str]:
    salt = secrets.token_bytes(PIN_SALT_BYTES)
    dk = hashlib.scrypt(
        str(pin).encode("utf-8"),
        salt=salt,
        n=PIN_SCRYPT_N,
        r=PIN_SCRYPT_R,
        p=PIN_SCRYPT_P,
        dklen=PIN_DKLEN,
    )
    return dk.hex(), salt.hex()


def verify_pin(pin: str, stored_hash: str, stored_salt: str) -> bool:
    if not pin or not stored_hash or not stored_salt:
        return False
    try:
        salt = bytes.fromhex(str(stored_salt).strip())
        expected = str(stored_hash).strip().lower()
    except ValueError:
        return False
    if not salt or not expected:
        return False
    try:
        dk = hashlib.scrypt(
            str(pin).encode("utf-8"),
            salt=salt,
            n=PIN_SCRYPT_N,
            r=PIN_SCRYPT_R,
            p=PIN_SCRYPT_P,
            dklen=PIN_DKLEN,
        )
    except (ValueError, MemoryError):
        return False
    return hmac.compare_digest(dk.hex(), expected)


def get_session_secret_path() -> Path:
    return Path(config.DB_PATH).resolve().parent / ".session_secret"


def _read_session_secret() -> bytes | None:
    path = get_session_secret_path()
    if not path.exists() or not path.is_file():
        return None
    try:
        raw = path.read_text(encoding="ascii").strip()
        if len(raw) < 32:
            return None
        return bytes.fromhex(raw)
    except (OSError, ValueError):
        return None


def _get_or_create_session_secret() -> bytes:
    existing = _read_session_secret()
    if existing is not None:
        return existing
    path = get_session_secret_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    secret_hex = secrets.token_hex(32)
    path.write_text(secret_hex, encoding="ascii")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return bytes.fromhex(secret_hex)


def create_session_token() -> str:
    secret = _get_or_create_session_secret()
    issued_at = int(time.time())
    nonce = secrets.token_hex(16)
    payload = f"{issued_at}.{nonce}"
    sig = hmac.new(secret, payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_session_token(token: str | None, max_age_seconds: int | None = None) -> bool:
    if not token or not isinstance(token, str):
        return False
    parts = token.split(".")
    if len(parts) != 3:
        return False
    issued_str, nonce, sig = parts
    if not issued_str.isdigit() or not nonce or not sig:
        return False
    secret = _read_session_secret()
    if secret is None:
        return False
    issued_at = int(issued_str)
    now = int(time.time())
    if issued_at > now + 300:
        return False
    if max_age_seconds is not None and max_age_seconds > 0 and (now - issued_at) > max_age_seconds:
        return False
    payload = f"{issued_str}.{nonce}"
    expected = hmac.new(secret, payload.encode("ascii"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig.lower(), expected.lower())


def set_session_cookie(
    response: Response,
    request: Request | None = None,
    token: str | None = None,
    max_age: int | None = None,
) -> str:
    tok = token or create_session_token()
    is_secure = bool(request is not None and request.url.scheme == "https")
    kwargs: dict = {
        "key": SESSION_COOKIE_NAME,
        "value": tok,
        "httponly": True,
        "samesite": "strict",
        "path": "/",
        "secure": is_secure,
    }
    if max_age is not None and max_age > 0:
        kwargs["max_age"] = int(max_age)
    response.set_cookie(**kwargs)
    return tok


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="strict",
    )


def get_pin_config() -> tuple[str, str, int]:
    db_path = Path(config.DB_PATH)
    if not db_path.exists() or db_path.stat().st_size == 0:
        return "", "", 0
    conn: sqlite3.Connection | None = None
    try:
        uri = f"{db_path.resolve().as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'"
        ).fetchone()
        if not has_table:
            return "", "", 0
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(settings)").fetchall()}
        if "pin_hash" not in cols or "pin_salt" not in cols:
            return "", "", 0
        timeout_col = "pin_timeout_min" if "pin_timeout_min" in cols else "0 AS pin_timeout_min"
        row = conn.execute(
            f"SELECT pin_hash, pin_salt, {timeout_col} FROM settings WHERE id = 1"
        ).fetchone()
        if not row:
            return "", "", 0
        pin_hash = str(row["pin_hash"] or "").strip()
        pin_salt = str(row["pin_salt"] or "").strip()
        try:
            timeout_min = max(0, int(row["pin_timeout_min"] or 0))
        except (TypeError, ValueError):
            timeout_min = 0
        return pin_hash, pin_salt, timeout_min
    except (sqlite3.Error, OSError, ValueError):
        return "", "", 0
    finally:
        if conn is not None:
            conn.close()


def is_pin_enabled() -> bool:
    pin_hash, pin_salt, _ = get_pin_config()
    return bool(pin_hash and pin_salt)


def _apply_security_headers(request: Request, response: Response) -> Response:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Content-Security-Policy", CSP_HEADER)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


def _wants_json_response(request: Request) -> bool:
    path = request.url.path
    if path.startswith("/api/") or path in ("/backup.json", "/backup.zip", "/export.csv"):
        return True
    accept = (request.headers.get("accept") or "").lower()
    if "application/json" in accept and "text/html" not in accept:
        return True
    return False


async def local_csrf_and_security_middleware(request: Request, call_next):
    req_host = (request.url.hostname or "").lower().strip("[]")
    if req_host and not _is_allowed_host(req_host):
        resp = JSONResponse({"detail": "Host não permitido."}, status_code=403)
        return _apply_security_headers(request, resp)

    if request.method not in SAFE_METHODS:
        sec_fetch = (request.headers.get("sec-fetch-site") or "").strip().lower()
        if sec_fetch == "cross-site":
            resp = JSONResponse(
                {"detail": "Requisição bloqueada por proteção CSRF local."},
                status_code=403,
            )
            return _apply_security_headers(request, resp)
        origin = (request.headers.get("origin") or "").strip()
        if origin:
            if origin.lower() == "null" or not _host_matches_request(origin, request):
                resp = JSONResponse(
                    {"detail": "Origem não permitida para esta ação."},
                    status_code=403,
                )
                return _apply_security_headers(request, resp)
        else:
            referer = (request.headers.get("referer") or "").strip()
            if referer and not _host_matches_request(referer, request):
                resp = JSONResponse(
                    {"detail": "Origem não permitida para esta ação."},
                    status_code=403,
                )
                return _apply_security_headers(request, resp)

    path = request.url.path
    if path not in PIN_PUBLIC_PATHS and not path.startswith("/static/"):
        pin_hash, pin_salt, timeout_min = get_pin_config()
        if pin_hash and pin_salt:
            max_age = timeout_min * 60 if timeout_min > 0 else None
            token = request.cookies.get(SESSION_COOKIE_NAME)
            if not verify_session_token(token, max_age_seconds=max_age):
                if (request.headers.get("hx-request") or "").lower() == "true":
                    resp = Response(status_code=401, headers={"HX-Redirect": "/lock"})
                elif _wants_json_response(request):
                    resp = JSONResponse(
                        {"detail": "Sessão bloqueada. Informe o PIN para continuar."},
                        status_code=401,
                    )
                else:
                    resp = RedirectResponse(url="/lock", status_code=303)
                return _apply_security_headers(request, resp)

    response = await call_next(request)
    return _apply_security_headers(request, response)


def sanitize_csv_cell(value: object) -> str:
    text = "" if value is None else str(value)
    if not text:
        return text
    if text[0] in DANGEROUS_LEADING_WS:
        return "'" + text
    stripped = text.lstrip()
    if stripped and stripped[0] in DANGEROUS_START_CHARS:
        return "'" + text
    return text
