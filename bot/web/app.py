from __future__ import annotations

import hmac
import logging
import secrets
import time
from collections import deque
from pathlib import Path
from typing import Callable

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from bot.config import Config
from bot.room import RoomHandle

log = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent
SESSION_MAX_AGE = 7 * 86400
LOGIN_WINDOW_S = 60
LOGIN_MAX_ATTEMPTS = 5
NO_PASSWORD = "WEB_PASSWORD is not set"


class LoginRequired(Exception):
    pass


class CsrfFailed(Exception):
    pass


def create_app(cfg: Config, get_room: Callable[[], RoomHandle | None]) -> FastAPI:
    secret_key = cfg.web_secret_key
    if secret_key is None:
        secret_key = secrets.token_urlsafe(32)
        log.warning("WEB_SECRET_KEY is not set; using a random key, "
                    "so web sessions reset whenever the bot restarts")

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.get_room = get_room
    templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
    attempts: dict[str, deque[float]] = {}

    def csrf_token(request: Request) -> str:
        token = request.session.get("csrf")
        if not token:
            token = secrets.token_urlsafe(32)
            request.session["csrf"] = token
        return token

    def render(request: Request, name: str, status_code: int = 200, **context) -> HTMLResponse:
        context["csrf"] = csrf_token(request)
        return templates.TemplateResponse(request, name, context, status_code=status_code)

    def rate_limited(request: Request) -> bool:
        """Record a login attempt; True once the client is over the limit."""
        host = request.client.host if request.client else "unknown"
        now = time.monotonic()
        window = attempts.setdefault(host, deque())
        while window and now - window[0] >= LOGIN_WINDOW_S:
            window.popleft()
        if len(window) >= LOGIN_MAX_ATTEMPTS:
            return True
        window.append(now)
        return False

    async def submitted_csrf(request: Request) -> str:
        header = request.headers.get("x-csrf-token")
        if header:
            return header
        form = await request.form()
        value = form.get("csrf")
        return value if isinstance(value, str) else ""

    async def verify_csrf(request: Request) -> None:
        expected = request.session.get("csrf")
        given = await submitted_csrf(request)
        if not expected or not hmac.compare_digest(expected.encode(), given.encode()):
            raise CsrfFailed

    async def require_login(request: Request) -> None:
        if not request.session.get("auth"):
            raise LoginRequired

    async def require_login_csrf(request: Request) -> None:
        await require_login(request)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            await verify_csrf(request)

    app.state.require_login = require_login
    app.state.require_login_csrf = require_login_csrf

    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, exc: LoginRequired) -> Response:
        if request.headers.get("hx-request"):
            return Response(status_code=200, headers={"HX-Redirect": "/login"})
        return RedirectResponse("/login", status_code=303)

    @app.exception_handler(CsrfFailed)
    async def _csrf_failed(request: Request, exc: CsrfFailed) -> Response:
        return PlainTextResponse("CSRF check failed", status_code=403)

    @app.get("/login", response_class=HTMLResponse)
    async def login_form(request: Request):
        return render(request, "login.html")

    @app.post("/login", response_class=HTMLResponse)
    async def login_submit(request: Request):
        if rate_limited(request):
            return PlainTextResponse("Too many login attempts; try again in a minute",
                                     status_code=429)
        await verify_csrf(request)
        form = await request.form()
        password = form.get("password")
        password = password if isinstance(password, str) else ""
        if hmac.compare_digest(password.encode(), cfg.web_password.encode()):
            request.session.clear()
            request.session["auth"] = True
            csrf_token(request)
            return RedirectResponse("/", status_code=303)
        return render(request, "login.html", error="Wrong password")

    @app.post("/logout", dependencies=[Depends(require_login_csrf)])
    async def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    @app.get("/", response_class=PlainTextResponse, dependencies=[Depends(require_login)])
    async def index():
        return "ok"

    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

    # Middleware added later is outermost: the password check wraps SessionMiddleware
    # (a 503 needs no session), which wraps the routes.
    app.add_middleware(SessionMiddleware, secret_key=secret_key, max_age=SESSION_MAX_AGE,
                       same_site="lax", https_only=False)

    @app.middleware("http")
    async def _require_password_configured(request: Request, call_next):
        if cfg.web_password is None:
            return PlainTextResponse(f"{NO_PASSWORD}. Set it in the environment and restart.",
                                     status_code=503)
        return await call_next(request)

    return app
