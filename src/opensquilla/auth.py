"""Token auth middleware: protects WebUI + API when OPENSQUILLA_AUTH_MODE=token."""

from __future__ import annotations

import hmac
import secrets

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from .config import SETTINGS

SESSION_COOKIE = "squillachat_session"


def _check(request: Request) -> bool:
    token = SETTINGS.auth_token
    if not token:
        return True
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer ") and hmac.compare_digest(auth[7:], token):
        return True
    if request.query_params.get("token") and hmac.compare_digest(request.query_params["token"], token):
        return True
    cookie = request.cookies.get(SESSION_COOKIE, "")
    if cookie and hmac.compare_digest(cookie, _cookie_value(token)):
        return True
    return False


def _cookie_value(token: str) -> str:
    import hashlib

    return hashlib.sha256(("squillachat:" + token).encode()).hexdigest()


class TokenAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if SETTINGS.auth_mode != "token" or not SETTINGS.auth_token:
            return await call_next(request)
        path = request.url.path
        if path == "/login" or path == "/healthz" or path.startswith("/static/") or path.startswith("/media/"):
            return await call_next(request)
        if path == "/logout":
            resp = RedirectResponse("/login", status_code=302)
            resp.delete_cookie(SESSION_COOKIE)
            return resp
        if _check(request):
            return await call_next(request)
        # Browser navigation: redirect to login; API: 401
        if "text/html" in request.headers.get("accept", "") and not path.startswith("/api/"):
            return RedirectResponse("/login", status_code=302)
        return Response('{"error":"unauthorized"}', status_code=401, media_type="application/json")


LOGIN_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>SquillaChat Login</title>
<style>body{font-family:system-ui;background:#111827;color:#e5e7eb;display:flex;align-items:center;justify-content:center;height:100vh;margin:0}
.card{background:#1f2937;padding:2rem;border-radius:12px;width:320px}input{width:100%;padding:.6rem;margin:.6rem 0;border-radius:8px;border:1px solid #374151;background:#111827;color:#e5e7eb;box-sizing:border-box}
button{width:100%;padding:.6rem;background:#6366f1;color:#fff;border:0;border-radius:8px;cursor:pointer}h1{font-size:1.2rem;margin:0 0 1rem}</style></head>
<body><form class="card" method="post" action="/login"><h1>SquillaChat</h1>
<input type="password" name="token" placeholder="Access token" autofocus>
<button type="submit">Sign in</button></form></body></html>"""


async def login_get(request: Request):
    return Response(LOGIN_PAGE, media_type="text/html")


async def login_post(request: Request):
    from starlette.responses import RedirectResponse

    form = await request.form()
    supplied = form.get("token") or ""
    if SETTINGS.auth_token and secrets.compare_digest(supplied, SETTINGS.auth_token):
        resp = RedirectResponse("/", status_code=302)
        resp.set_cookie(SESSION_COOKIE, _cookie_value(SETTINGS.auth_token), httponly=True, samesite="lax")
        return resp
    return Response(LOGIN_PAGE.replace("<h1>", "<h1>Invalid token</h1>"), media_type="text/html", status_code=401)
