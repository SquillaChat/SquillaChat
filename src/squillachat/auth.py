"""JWT (OAuth2-style password bearer) auth middleware for SquillaChat."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from typing import Optional

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .config import SETTINGS

JWT_ALG = "HS256"
TOKEN_TTL_SEC = 30 * 24 * 3600  # 30 days


def _b64url(data: bytes) -> str:
    import base64

    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _b64url_decode(s: str) -> bytes:
    import base64

    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _jwt_secret() -> bytes:
    """Signing secret derived from login password + persisted random salt."""
    salt_path = SETTINGS.data_dir / ".jwt_salt"
    if salt_path.exists():
        salt = salt_path.read_bytes()
    else:
        salt = secrets.token_bytes(32)
        salt_path.write_bytes(salt)
        try:
            salt_path.chmod(0o600)
        except OSError:
            pass
    return hashlib.sha256(("squillachat-jwt:" + (SETTINGS.auth_password or "") + ":").encode() + salt).digest()


def _json(obj) -> str:
    return json.dumps(obj, separators=(",", ":"))


def jwt_encode(payload: dict) -> str:
    header = {"alg": JWT_ALG, "typ": "JWT"}
    body = {**payload, "iat": int(time.time()), "iss": "squillachat"}
    signing_input = _b64url(_json(header).encode()) + "." + _b64url(_json(body).encode())
    sig = hmac.new(_jwt_secret(), signing_input.encode(), hashlib.sha256).digest()
    return signing_input + "." + _b64url(sig)


def jwt_decode(token: str) -> Optional[dict]:
    try:
        h, p, s = token.split(".")
        expected = hmac.new(_jwt_secret(), (h + "." + p).encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64url_decode(s)):
            return None
        payload = json.loads(_b64url_decode(p))
        if payload.get("iss") != "squillachat":
            return None
        exp = payload.get("exp")
        if exp is not None and time.time() > exp:
            return None
        return payload
    except Exception:
        return None


def issue_token() -> str:
    return jwt_encode({"sub": "admin", "exp": int(time.time()) + TOKEN_TTL_SEC})


def check_password(supplied: str) -> bool:
    expected = SETTINGS.auth_password
    if not expected:
        return True
    return hmac.compare_digest(supplied, expected)


def _authorized(request: Request) -> bool:
    if not SETTINGS.auth_password:
        return True
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return jwt_decode(auth[7:]) is not None
    return False


class JWTAuthMiddleware(BaseHTTPMiddleware):
    """Protects everything except login endpoint and static assets."""

    PUBLIC_PREFIXES = ("/api/auth/", "/static/", "/media/")
    PUBLIC_PATHS = ("/login", "/healthz", "/favicon.ico")

    async def dispatch(self, request: Request, call_next):
        if not SETTINGS.auth_password:
            return await call_next(request)
        path = request.url.path
        if path == "/api/auth/login" or path in self.PUBLIC_PATHS or path.startswith(self.PUBLIC_PREFIXES):
            return await call_next(request)
        if _authorized(request):
            return await call_next(request)
        if path.startswith("/api/"):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        # browser page -> serve SPA login (client-side routing shows login view)
        return await call_next(request) if path == "/" else JSONResponse({"error": "unauthorized"}, status_code=401)
