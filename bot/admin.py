"""Admin-side release of manual locations: validation, command building and sending.

AdminSender is the only code allowed to send `!admin` text to the AP server.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from bot.config import is_manual_game
from bot.tracker import RoomState, SlotInfo

if TYPE_CHECKING:
    from bot.ap_client import APWatcher
    from bot.tracker import TrackerClient

log = logging.getLogger(__name__)

CONFIRM_TIMEOUT_S = 10
REPLY_TIMEOUT_S = 10

NOT_CONNECTED = "Bot is not connected to the room."
TRACKER_NOT_LOADED = "Tracker data not loaded yet — try again in a moment."
NO_PASSWORD = "AP_SERVER_PASSWORD is not set."
LOCATION_MISMATCH = ("This slot's checks don't match the room's data, so sending is off."
                     " Ask the host to restart the bot.")
PASSWORD_REJECTED = "Server password rejected (Password incorrect)."
ADMIN_DISABLED = "Remote administration is disabled on this room (no server password)."
SESSION_TAKEN = "Admin session was taken by someone else during the release; nothing was sent."
CONFIRM_TIMEOUT = (f"No confirmation from the server within {CONFIRM_TIMEOUT_S}s"
                   " — check the room before retrying.")

# The server splits commands with shlex, so whitespace, quotes and backslash (an escape)
# would change the player name it sees.
_BAD_NAME_RE = re.compile(r"[\s'\"\\]")


class ReleaseRefused(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class ReleasePlan:
    command: str
    player_name: str
    location_name: str


def release_disabled_reason(
    slot: SlotInfo,
    location_names: dict[int, str],
    manual_games: frozenset[str] | None,
) -> str | None:
    """Why releasing for this slot is disallowed, or None if it is allowed."""
    if not is_manual_game(slot.game, manual_games):
        return f"{slot.name} is not a manual slot."
    if len(location_names) != slot.total:
        return LOCATION_MISMATCH
    if _BAD_NAME_RE.search(slot.name):
        return f"Can't release for {slot.name}: player name contains spaces or quotes."
    return None


def plan_release(
    state: RoomState,
    location_names_by_game: dict[str, dict[int, str]],
    manual_games: frozenset[str] | None,
    slot_id: int,
    location_id: int,
) -> ReleasePlan:
    slot = state.slots.get(slot_id)
    if slot is None:
        raise ReleaseRefused(f"Unknown slot {slot_id}.")
    names = location_names_by_game.get(slot.game, {})
    reason = release_disabled_reason(slot, names, manual_games)
    if reason:
        raise ReleaseRefused(reason)
    location_name = names.get(location_id)
    if location_name is None:
        raise ReleaseRefused(f"Location {location_id} does not belong to {slot.name}.")
    if location_id in slot.checked:
        raise ReleaseRefused(f"{location_name} is already checked for {slot.name}.")
    return ReleasePlan(f"/send_location {slot.name} {location_id}", slot.name, location_name)


@dataclass(frozen=True)
class ReleaseResult:
    ok: bool
    message: str


class _Failed(Exception):
    """A failed admin attempt; `message` is the user-facing copy."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class _TimedOut(_Failed):
    def __init__(self):
        super().__init__(CONFIRM_TIMEOUT)


def _text(pkt: dict) -> str:
    return "".join(part.get("text", "") for part in pkt.get("data") or [])


def _is_result(pkt: dict) -> bool:
    return pkt.get("type") in ("CommandResult", "AdminCommandResult")


class AdminSender:
    """Releases one manual location per call: login, /send_location, confirm, logout."""

    def __init__(self, watcher: APWatcher, tracker: TrackerClient, server_password: str | None,
                 manual_games: frozenset[str] | None, *, confirm_timeout: float = CONFIRM_TIMEOUT_S,
                 reply_timeout: float = REPLY_TIMEOUT_S, clock: Callable[[], float] = time.time):
        self._watcher = watcher
        self._tracker = tracker
        self._password = server_password
        self._manual_games = manual_games
        self._confirm_timeout = confirm_timeout
        self._reply_timeout = reply_timeout
        self._clock = clock
        self._lock = asyncio.Lock()
        self._in_release = False
        self._waiter: tuple[Callable[[dict], bool], asyncio.Future] | None = None
        self.human_admin: tuple[str, float] | None = None
        self._human_slot: int | None = None
        self.last_error: tuple[str, float] | None = None
        watcher.add_listener(self.on_print_json)
        watcher.add_connect_listener(self.on_connected)

    # ---------------- watcher listeners ----------------

    def on_connected(self) -> None:
        # A new connection means the room restarted or we reconnected; a room restart
        # ends every admin session, and we never see a Part for a room that slept.
        self.human_admin = None
        self._human_slot = None

    def on_print_json(self, pkt: dict) -> None:
        if self._waiter is not None:
            matches, fut = self._waiter
            if not fut.done() and matches(pkt):
                fut.set_result(pkt)
        self._track_human_admin(pkt)

    def _track_human_admin(self, pkt: dict) -> None:
        kind = pkt.get("type")
        slot = pkt.get("slot")
        if kind == "Chat":
            message = str(pkt.get("message", "")).lower()
            if message.startswith("!admin login"):
                if slot == self._watcher.own_slot and self._in_release:
                    return  # echo of our own login
                name = self._watcher.players.get(slot, f"Slot {slot}")
                self.human_admin = (name, self._clock())
                self._human_slot = slot
            elif message.startswith("!admin logout") and self._is_human_slot(slot):
                self.human_admin = None
        elif kind == "Part" and self._is_human_slot(slot):
            self.human_admin = None

    def _is_human_slot(self, slot) -> bool:
        return self.human_admin is not None and slot == self._human_slot

    # ---------------- release flow ----------------

    async def release_manual_location(self, slot_id: int, location_id: int) -> ReleaseResult:
        async with self._lock:
            if not self._watcher.connected:
                return ReleaseResult(False, NOT_CONNECTED)
            state = self._tracker.state
            if state is None:
                return ReleaseResult(False, TRACKER_NOT_LOADED)
            try:
                plan = plan_release(state, self._watcher.location_names, self._manual_games,
                                    slot_id, location_id)
            except ReleaseRefused as e:
                return ReleaseResult(False, e.message)
            busy = self._human_admin_refusal()
            if busy:
                return ReleaseResult(False, busy)

            def confirms(pkt: dict) -> bool:
                if pkt.get("type") == "ItemSend":
                    item = pkt.get("item") or {}
                    return item.get("player") == slot_id and item.get("location") == location_id
                return _is_result(pkt)

            try:
                if not self._password:
                    raise _Failed(NO_PASSWORD)
                self._in_release = True
                try:
                    await self._send_and_confirm(plan.command, confirms, lambda pkt: pkt.get("type") == "ItemSend")
                    self._tracker.mark_released(slot_id, location_id)
                finally:
                    self._in_release = False
            except _Failed as e:
                self.last_error = (e.message, self._clock())
                log.warning("release of location %s for slot %s failed: %s", location_id, slot_id, e.message)
                return ReleaseResult(False, e.message)
            self.last_error = None
            log.info("released location %s for %s", location_id, plan.player_name)
            return ReleaseResult(True, f"Sent {plan.location_name} for {plan.player_name}.")

    async def release_slot(self, slot_id: int) -> ReleaseResult:
        """Send out every remaining item in a slot's world (`!admin /release <name>`)."""
        async with self._lock:
            if not self._watcher.connected:
                return ReleaseResult(False, NOT_CONNECTED)
            state = self._tracker.state
            if state is None:
                return ReleaseResult(False, TRACKER_NOT_LOADED)
            slot = state.slots.get(slot_id)
            if slot is None:
                return ReleaseResult(False, f"Unknown slot {slot_id}.")
            if _BAD_NAME_RE.search(slot.name):
                return ReleaseResult(
                    False, f"Can't release for {slot.name}: player name contains spaces or quotes.")
            busy = self._human_admin_refusal()
            if busy:
                return ReleaseResult(False, busy)

            def confirms(pkt: dict) -> bool:
                return (pkt.get("type") == "Release" and pkt.get("slot") == slot_id) or _is_result(pkt)

            try:
                if not self._password:
                    raise _Failed(NO_PASSWORD)
                self._in_release = True
                try:
                    await self._send_and_confirm(f"/release {slot.name}", confirms,
                                                 lambda pkt: pkt.get("type") == "Release")
                finally:
                    self._in_release = False
            except _Failed as e:
                self.last_error = (e.message, self._clock())
                log.warning("release of all of slot %s failed: %s", slot_id, e.message)
                return ReleaseResult(False, e.message)
            self.last_error = None
            log.info("released everything left in %s", slot.name)
            return ReleaseResult(True, f"Released everything left in {slot.name}.")

    def _human_admin_refusal(self) -> str | None:
        if self.human_admin is None:
            return None
        name, since = self.human_admin
        return (f"{name} is logged in as admin (since {self._format_since(since)}). "
                "Ask them to run `!admin logout`.")

    def _format_since(self, since: float) -> str:
        """HH:MM for a time today (local), else YYYY-MM-DD HH:MM."""
        then = time.localtime(since)
        same_day = time.strftime("%Y-%m-%d", then) == time.strftime("%Y-%m-%d", time.localtime(self._clock()))
        return time.strftime("%H:%M" if same_day else "%Y-%m-%d %H:%M", then)

    async def _send_and_confirm(self, command: str, confirms: Callable[[dict], bool],
                                succeeded: Callable[[dict], bool]) -> None:
        """Log in, run one admin `command`, wait for `confirms`, and always log out."""
        try:
            reply = await self._request(f"!admin login {self._password}", self._login_reply, self._reply_timeout)
        except _TimedOut:
            await self._logout()  # the login may have been accepted late; never hold admin silently
            raise
        text = _text(reply)
        if "Password incorrect" in text:
            raise _Failed(PASSWORD_REJECTED)
        if "Remote administration is disabled" in text:
            raise _Failed(ADMIN_DISABLED)
        try:
            reply = await self._request("!admin " + command, confirms, self._confirm_timeout)
            if not succeeded(reply):
                text = _text(reply)
                raise _Failed(SESSION_TAKEN if "You must first login" in text else text)
        finally:
            await self._logout()

    async def _logout(self) -> None:
        try:
            await self._request("!admin logout", _is_result, self._reply_timeout)
        except _Failed as e:
            log.warning("admin logout failed: %s", e.message)

    @staticmethod
    def _login_reply(pkt: dict) -> bool:
        if pkt.get("type") != "CommandResult":
            return False
        text = _text(pkt)
        return any(s in text for s in
                   ("Login successful", "Password incorrect", "Remote administration is disabled"))

    async def _request(self, text: str, matches: Callable[[dict], bool], timeout: float) -> dict:
        """Say `text` and wait for the first PrintJSON accepted by `matches`."""
        fut = asyncio.get_running_loop().create_future()
        self._waiter = (matches, fut)
        try:
            try:
                await self._watcher.say(text)
            except Exception:
                log.warning("say() failed during admin release", exc_info=True)
                raise _Failed(NOT_CONNECTED)
            try:
                return await asyncio.wait_for(fut, timeout)
            except asyncio.TimeoutError:
                raise _TimedOut()
        finally:
            self._waiter = None
            fut.cancel()
