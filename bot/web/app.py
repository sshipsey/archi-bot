from __future__ import annotations

import asyncio
import hmac
import logging
import secrets
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Callable

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from bot.admin import (ADMIN_DISABLED, NO_PASSWORD as NO_SERVER_PASSWORD, PASSWORD_REJECTED,
                       ReleaseResult)
from bot.config import Config
from bot.goal import GoalResult, NOT_CONNECTED as GOAL_NOT_CONNECTED
from bot.room import RoomHandle
from bot.discord_members import MembersUnavailable
from bot.web.groups import Group, GroupStore, groups_from_assignments
from bot.web.views import (CheckRow, OFFLINE_NOTICE_AFTER_SECS, build_chart, short_age, RoomProgress, SlotRow, attach_hints, build_checks, build_overview,
                           event_title, format_last_active, group_slots, hint_rows, summarize,
                           utcnow)

log = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent
SESSION_MAX_AGE = 7 * 86400
LOGIN_WINDOW_S = 60
LOGIN_MAX_ATTEMPTS = 5
NO_PASSWORD = "WEB_PASSWORD is not set"
NEEDS_ROOM_LINK = "web UI needs an archipelago.gg room link"
NOT_CONNECTED = "Bot is not connected to the room."
RELEASE_CRASHED = "Something went wrong — reload to see whether it was sent."
SESSION_EXPIRED = "Your session expired. Log in again."
TOO_MANY_ATTEMPTS = "Too many tries. Wait a minute, then try again."
TRACKER_NOT_READY = "The tracker isn't loaded yet. This panel will try again shortly."
SEND_PROBLEM_SHOWN_SECS = 600  # the "last send problem" banner only covers recent failures
TRACKER_NOT_LOADED = "The tracker isn't loaded yet. Reload in a few seconds."
GROUPS_NOT_STORED = "This server has nowhere to save player groups."


# What players read for known admin problems; the raw message stays in the logs.
PLAYER_WORDING = {
    NO_SERVER_PASSWORD: "Sending is off: ship-archi can't sign in to the room. The host needs to fix it.",
    PASSWORD_REJECTED: "Sending is off: the room rejected ship-archi's admin password. "
                       "The host needs to fix it.",
    ADMIN_DISABLED: "Sending is off: this room doesn't allow admin commands.",
}


def for_players(message: str) -> str:
    return PLAYER_WORDING.get(message, message)


class LoginRequired(Exception):
    pass


class CsrfFailed(Exception):
    pass


def create_app(cfg: Config, get_room: Callable[[], RoomHandle | None],
               group_store: GroupStore | None = None, members=None,
               history=None) -> FastAPI:
    """group_store holds the player groups; without one, the overview is one flat list.

    members (a discord_members.MemberDirectory) supplies Discord names and avatars for the
    users linked to groups; without one, the site just shows no Discord people.
    history (a history.HistoryStore) feeds the progress graph; without one there's no graph.
    """
    secret_key = cfg.web_secret_key
    if secret_key is None:
        secret_key = secrets.token_urlsafe(32)
        log.warning("WEB_SECRET_KEY is not set; using a random key, "
                    "so web sessions reset whenever the bot restarts")

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.get_room = get_room
    templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
    # Worked out per render, so the title flips over on its own at the season boundary.
    templates.env.globals["event_title"] = lambda: event_title(utcnow().date())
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

    async def require_admin(request: Request) -> None:
        await require_login_csrf(request)
        if not request.session.get("admin"):
            # Players don't learn that admin pages exist.
            raise HTTPException(status_code=404)

    app.state.require_login = require_login
    app.state.require_login_csrf = require_login_csrf

    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, exc: LoginRequired) -> Response:
        if request.headers.get("hx-request"):
            return Response(status_code=200, headers={"HX-Redirect": "/login"})
        return RedirectResponse("/login", status_code=303)

    @app.exception_handler(CsrfFailed)
    async def _csrf_failed(request: Request, exc: CsrfFailed) -> Response:
        # Usually a tab left open across a bot restart: send them back to log in.
        if request.headers.get("hx-request"):
            return Response(status_code=403, headers={"HX-Redirect": "/login?expired=1"})
        return RedirectResponse("/login?expired=1", status_code=303)

    @app.get("/login", response_class=HTMLResponse)
    async def login_form(request: Request, expired: int = 0):
        return render(request, "login.html", error=SESSION_EXPIRED if expired else None)

    @app.post("/login", response_class=HTMLResponse)
    async def login_submit(request: Request):
        if rate_limited(request):
            return render(request, "login.html", status_code=429, error=TOO_MANY_ATTEMPTS)
        await verify_csrf(request)
        form = await request.form()
        password = form.get("password")
        password = (password if isinstance(password, str) else "").encode()
        # Check both, always, so timing doesn't hint at which password exists.
        is_player = hmac.compare_digest(password, cfg.web_password.encode())
        is_admin = cfg.web_admin_password is not None and hmac.compare_digest(
            password, cfg.web_admin_password.encode())
        if is_player or is_admin:
            request.session.clear()
            request.session["auth"] = True
            request.session["admin"] = is_admin
            csrf_token(request)
            return RedirectResponse("/", status_code=303)
        return render(request, "login.html", error="Wrong password. Try again.")

    @app.post("/logout", dependencies=[Depends(require_login_csrf)])
    async def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    def tracker_room() -> RoomHandle | None:
        room = get_room()
        return room if room is not None and room.tracker is not None else None

    def table_rows(room: RoomHandle, now: datetime) -> list[SlotRow] | None:
        state = room.tracker.state
        if state is None:
            return None
        return build_overview(state, room.watcher.location_names, cfg.manual_games, now)

    def load_groups(state) -> list:
        if group_store is None or state is None:
            return []
        return group_store.load(state.room_id)

    async def server_members(room: RoomHandle) -> tuple[list, str | None]:
        """(members of the watched channel's server, why they're missing or None)."""
        if members is None:
            return [], None
        try:
            return await members.for_channel(room.channel_id), None
        except MembersUnavailable as e:
            return [], str(e)

    def tracker_base(state) -> str | None:
        """archipelago.gg's per-slot tracker page, minus the slot number (team 0 only)."""
        return f"{cfg.ap_web_base.rstrip('/')}/tracker/{state.tracker_id}/0/" if state else None

    def sphere_url(state) -> str | None:
        """archipelago.gg's sphere tracker for the room: which checks open up in which order."""
        return f"{cfg.ap_web_base.rstrip('/')}/sphere_tracker/{state.tracker_id}" if state else None

    async def live_context(room: RoomHandle) -> dict:
        """What the auto-refreshed region shows: tracker age, admin error banner, table."""
        state = room.tracker.state
        now = utcnow()
        last_error = None
        recent = (room.admin is not None and room.admin.last_error is not None
                  and time.time() - room.admin.last_error[1] < SEND_PROBLEM_SHOWN_SECS)
        if recent:
            message, at = room.admin.last_error
            # Relative, so players in other time zones read it right.
            last_error = (for_players(message),
                          format_last_active(datetime.fromtimestamp(at, timezone.utc), now))
        rows = table_rows(room, now)
        groups = load_groups(state)
        people = {}
        if any(g.discord for g in groups):
            people = {m.id: m for m in (await server_members(room))[0]}
        grouped = group_slots(rows, groups, people) if rows is not None else None
        if grouped and state.hints:
            attach_hints(grouped, hint_rows(state, getattr(room.watcher, "item_names", {}),
                                            room.watcher.location_names))
        # Who plays each slot, for the real-life cards and the "last active" line.
        people_by_slot = {r.name: g.people for g in grouped or [] for r in g.rows if g.people}
        summary = summarize(rows, now) if rows is not None else None
        down = getattr(room.watcher, "offline_secs", None)
        chart = None
        if history is not None and summary is not None:
            chart = build_chart(history.points(state.room_id), summary.done, summary.total,
                                time.time())
        return dict(rows=rows, groups=grouped, chart=chart, people_by_slot=people_by_slot,
                    tracker_base=tracker_base(state),
                    summary=summary,
                    progress=RoomProgress(summary.done, summary.total) if summary else None,
                    manual=[r for r in rows if r.is_manual] if rows is not None else [],
                    age=max(0, int(time.time() - state.updated_at)) if state else None,
                    age_text=short_age(time.time() - state.updated_at) if state else None,
                    offline=short_age(down) if down is not None and down >= OFFLINE_NOTICE_AFTER_SECS else None,
                    stale=bool(state and state.stale), last_error=last_error)

    @app.get("/", response_class=HTMLResponse, dependencies=[Depends(require_login)])
    async def index(request: Request):
        room = tracker_room()
        if room is None:
            return PlainTextResponse(NEEDS_ROOM_LINK)
        state = room.tracker.state
        return render(request, "overview.html", room_id=state.room_id if state else None,
                      sphere_url=sphere_url(state),
                      is_admin=bool(request.session.get("admin")), **await live_context(room))

    @app.get("/partials/table", response_class=HTMLResponse,
             dependencies=[Depends(require_login)])
    async def table_partial(request: Request):
        room = tracker_room()
        if room is None:
            # Keep the refreshing wrapper, so the page recovers when the room comes back.
            return render(request, "_table.html", rows=None, groups=None, summary=None,
                          manual=[], people_by_slot={}, tracker_base=None, age=None, stale=False, last_error=None,
                          note=NEEDS_ROOM_LINK)
        return render(request, "_table.html", **await live_context(room))

    @app.get("/slot/{slot_id}/checks", response_class=HTMLResponse,
             dependencies=[Depends(require_login)])
    async def slot_checks(request: Request, slot_id: int):
        room = tracker_room()
        state = room.tracker.state if room else None
        if state is None:
            # 200, so htmx swaps it in; the panel keeps polling and recovers by itself.
            return render(request, "_checks.html", slot=SimpleNamespace(slot=slot_id),
                          checks=[], disabled_reason=TRACKER_NOT_READY, not_ready=True)
        if slot_id not in state.slots:
            raise HTTPException(status_code=404)
        names = room.watcher.location_names
        row = next(r for r in build_overview(state, names, cfg.manual_games, utcnow())
                   if r.slot == slot_id)
        if not row.is_manual:
            raise HTTPException(status_code=404)
        return render(request, "_checks.html", slot=row, tracker_base=tracker_base(state),
                      checks=build_checks(state, names, slot_id),
                      disabled_reason=row.disabled_reason)

    @app.post("/release", response_class=HTMLResponse,
              dependencies=[Depends(require_login_csrf)])
    async def release(request: Request, slot_id: int = Form(...), location_id: int = Form(...)):
        host = request.client.host if request.client else "unknown"
        # Logged before the release, so the audit trail survives anything that follows.
        log.info("release requested ip=%s slot=%s location=%s", host, slot_id, location_id)
        try:
            return await release_row(request, host, slot_id, location_id)
        except Exception:
            log.exception("release of location %s for slot %s failed unexpectedly",
                          location_id, slot_id)
            # 200 so htmx swaps the row; no button, since the outcome is unknown.
            return render(request, "_check_row.html",
                          slot=SimpleNamespace(slot=slot_id, name=f"slot {slot_id}"),
                          check=CheckRow(location_id, f"location {location_id}", False),
                          sent=False, error=RELEASE_CRASHED, disabled_reason=None,
                          hide_release=True)

    async def release_row(request: Request, host: str, slot_id: int,
                          location_id: int) -> HTMLResponse:
        room = tracker_room()
        if room is None or room.admin is None:
            result = ReleaseResult(False, NOT_CONNECTED)
        else:
            # Shielded: cancelling mid-login would skip the logout, so a client
            # disconnect must not cancel the release.
            result = await asyncio.shield(room.admin.release_manual_location(slot_id, location_id))
        log.info("release ip=%s slot=%s location=%s ok=%s", host, slot_id, location_id, result.ok)

        state = room.tracker.state if room else None
        slot = state.slots.get(slot_id) if state else None
        names = room.watcher.location_names.get(slot.game, {}) if slot else {}
        slot_view = SimpleNamespace(slot=slot_id, name=slot.name if slot else f"slot {slot_id}")
        # A refusal for an already-checked location shows the row as checked, with no button.
        checked = result.ok or (slot is not None and location_id in slot.checked)
        check = CheckRow(location_id, names.get(location_id, f"location {location_id}"), checked)
        return render(request, "_check_row.html", slot=slot_view, check=check, sent=result.ok,
                      message=result.message if result.ok else None,
                      error=None if result.ok else for_players(result.message),
                      disabled_reason=None)

    @app.post("/admin/goal", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
    async def admin_goal(request: Request, slot_id: int = Form(...)):
        host = request.client.host if request.client else "unknown"
        # Logged before it happens, so the audit trail survives anything that follows.
        log.info("goal requested ip=%s slot=%s", host, slot_id)
        room = tracker_room()
        try:
            if room is None or room.goal is None:
                result = GoalResult(False, GOAL_NOT_CONNECTED)
            else:
                # Shielded: a client disconnect mustn't cancel the goal halfway.
                result = await asyncio.shield(room.goal.finish_slot(slot_id))
        except Exception:
            log.exception("marking goal for slot %s failed unexpectedly", slot_id)
            result = GoalResult(False, "Something went wrong. Check the room before trying again: items may already have been released.")
        log.info("goal ip=%s slot=%s ok=%s", host, slot_id, result.ok)
        state = room.tracker.state if room else None
        slot = state.slots.get(slot_id) if state else None
        view = SimpleNamespace(slot=slot_id, name=slot.name if slot else f"slot {slot_id}",
                               game=slot.game if slot else "", done=len(slot.checked) if slot else 0,
                               total=slot.total if slot else 0,
                               remaining=slot.total - len(slot.checked) if slot else 0)
        reached = result.ok or (slot is not None and slot.status == 30)
        return render(request, "_goal_row.html", slot=view, reached=reached,
                      error=None if reached else result.message)

    async def admin_page(request: Request, status_code: int = 200, **context) -> HTMLResponse:
        room = tracker_room()
        state = room.tracker.state if room else None
        if group_store is None:
            note = GROUPS_NOT_STORED
        elif room is None:
            note = NEEDS_ROOM_LINK
        elif state is None:
            note = TRACKER_NOT_LOADED
        else:
            note = None
        if note:
            return render(request, "admin.html", status_code=status_code, rows=None,
                          note=note, **context)
        rows = build_overview(state, room.watcher.location_names, cfg.manual_games, utcnow())
        groups = group_store.load(state.room_id)
        assigned = {slot: g.name for g in groups for slot in g.slots}
        server, members_note = await server_members(room)
        by_id = {m.id: m for m in server}
        return render(request, "admin.html", status_code=status_code, rows=rows,
                      assigned=assigned, players=[g.name for g in groups],
                      groups=groups, members=server, members_by_id=by_id,
                      members_note=members_note if members is not None else None,
                      room_id=state.room_id, **context)

    @app.get("/admin", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
    async def admin_form(request: Request, saved: int = 0, linked: int = 0):
        return await admin_page(request, saved=bool(saved), linked=bool(linked))

    @app.post("/admin", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
    async def admin_save(request: Request):
        room = tracker_room()
        state = room.tracker.state if room else None
        if state is None or group_store is None:
            return await admin_page(request, status_code=409)
        form = await request.form()
        slots, players = form.getlist("slot"), form.getlist("player")
        in_room = {s.name for s in state.slots.values()}
        assignments = {s: p for s, p in zip(slots, players)
                       if isinstance(s, str) and isinstance(p, str) and s in in_room}
        groups = groups_from_assignments(assignments, group_store.load(state.room_id))
        group_store.save(state.room_id, groups)
        log.info("player groups saved for room %s: %s", state.room_id,
                 {g.name: len(g.slots) for g in groups})
        return RedirectResponse("/admin?saved=1", status_code=303)

    @app.post("/admin/discord", response_class=HTMLResponse,
              dependencies=[Depends(require_admin)])
    async def admin_discord(request: Request):
        """Link Discord users to the saved groups: per group, remove ticked users, add one."""
        room = tracker_room()
        state = room.tracker.state if room else None
        if state is None or group_store is None:
            return await admin_page(request, status_code=409)
        form = await request.form()
        groups = group_store.load(state.room_id)
        known = {m.id for m in (await server_members(room))[0]}
        updated = []
        for i, g in enumerate(groups):
            remove = set(form.getlist(f"remove-{i}"))
            users = [u for u in g.discord if u not in remove]
            add = form.get(f"add-{i}")
            if isinstance(add, str) and add in known and add not in users:
                users.append(add)
            updated.append(Group(g.name, g.slots, tuple(users)))
        group_store.save(state.room_id, updated)
        log.info("discord links saved for room %s: %s", state.room_id,
                 {g.name: list(g.discord) for g in updated if g.discord})
        return RedirectResponse("/admin?linked=1#discord", status_code=303)

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        # Browsers ask for this before reading the page's own icon links.
        return FileResponse(BASE_DIR / "static" / "favicon.ico", media_type="image/x-icon",
                            headers={"Cache-Control": "public, max-age=604800"})

    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

    # Middleware added later is outermost: the password check wraps SessionMiddleware
    # (a 503 needs no session), which wraps the routes.
    app.add_middleware(SessionMiddleware, secret_key=secret_key, max_age=SESSION_MAX_AGE,
                       same_site="lax", https_only=cfg.web_cookie_secure)

    @app.middleware("http")
    async def _require_password_configured(request: Request, call_next):
        if cfg.web_password is None:
            return PlainTextResponse(f"{NO_PASSWORD}. Set it in the environment and restart.",
                                     status_code=503)
        return await call_next(request)

    return app
