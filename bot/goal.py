"""Finish a slot: release everything left in its world, then mark it goal reached.

The release goes through the admin session (bot/admin.py). The goal is separate: the server only accepts a goal from a connection that is a real client of that slot, and
refuses it from a watcher. So for each call we open a short second connection as the slot,
send the goal status and hang up. It sends no items and takes the slot over from nobody:
a slot can have several connections.
"""
from __future__ import annotations

import asyncio
import json
import logging
import ssl
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Awaitable, Callable

import websockets

from bot.ap_client import CLIENT_VERSION

if TYPE_CHECKING:
    from bot.admin import AdminSender
    from bot.ap_client import APWatcher
    from bot.tracker import TrackerClient

log = logging.getLogger(__name__)

CLIENT_GOAL = 30
STEP_TIMEOUT_S = 10

NOT_CONNECTED = "Bot is not connected to the room."
TRACKER_NOT_LOADED = "Tracker data not loaded yet — try again in a moment."
UNREACHABLE = "Couldn't open a connection to the room. Try again in a moment."
NO_ANSWER = ("The room didn't answer in time. Check the room before trying again: "
             "the goal may still have gone through.")
NOT_CONFIRMED = ("Sent the goal, but the room didn't confirm it. Check the room before trying "
                 "again.")


@dataclass(frozen=True)
class GoalResult:
    ok: bool
    message: str


class _Refused(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


Opener = Callable[[str, int], Awaitable["websockets.WebSocketClientProtocol"]]


async def open_socket(host: str, port: int):
    last = None
    for scheme in ("wss", "ws"):
        try:
            return await websockets.connect(
                f"{scheme}://{host}:{port}", max_size=64 * 1024 * 1024,
                ssl=ssl.create_default_context() if scheme == "wss" else None)
        except Exception as e:
            last = e
    raise ConnectionError(f"could not connect: {last}")


def refusal_message(slot_name: str, game: str, errors: list[str]) -> str:
    if "InvalidSlot" in errors:
        return f"The room has no slot called {slot_name}."
    if "InvalidGame" in errors:
        return f"The room doesn't think {slot_name} plays {game}."
    if "InvalidPassword" in errors:
        return ("The room rejected the join password ship-archi has. "
                "Run /watch again with the right one.")
    return f"The room refused the connection: {', '.join(errors) or 'unknown reason'}."


class GoalMarker:
    """Finishes one slot at a time: releases what's left, then marks the goal."""

    def __init__(self, watcher: APWatcher, tracker: TrackerClient, admin: AdminSender, *,
                 opener: Opener = open_socket, timeout: float = STEP_TIMEOUT_S):
        self._watcher = watcher
        self._tracker = tracker
        self._admin = admin
        self._released: set[int] = set()   # released by us; the tracker may not show it yet
        self._open = opener
        self._timeout = timeout
        self._lock = asyncio.Lock()
        self._waiter: tuple[int, asyncio.Future] | None = None
        watcher.add_listener(self._on_print_json)

    def _on_print_json(self, pkt: dict) -> None:
        if self._waiter is not None and pkt.get("type") == "Goal":
            slot, fut = self._waiter
            if pkt.get("slot") == slot and not fut.done():
                fut.set_result(pkt)

    async def finish_slot(self, slot_id: int) -> GoalResult:
        async with self._lock:
            if not self._watcher.connected:
                return GoalResult(False, NOT_CONNECTED)
            state = self._tracker.state
            if state is None:
                return GoalResult(False, TRACKER_NOT_LOADED)
            slot = state.slots.get(slot_id)
            if slot is None:
                return GoalResult(False, f"Unknown slot {slot_id}.")
            if slot.status == CLIENT_GOAL:
                return GoalResult(False, f"{slot.name} has already reached its goal.")
            released = False
            if slot.total > len(slot.checked) and slot_id not in self._released:
                result = await self._admin.release_slot(slot_id)
                if not result.ok:
                    return GoalResult(False, result.message)   # nothing went out; no goal
                self._released.add(slot_id)
                released = True
            try:
                await self._mark(slot_id, slot.name, slot.game)
            except _Refused as e:
                log.warning("marking goal for slot %s failed: %s", slot_id, e.message)
                if released or slot_id in self._released:
                    return GoalResult(False, f"Everything left in {slot.name} was released, but the "
                                             f"goal wasn't marked: {e.message} Click again to retry.")
                return GoalResult(False, e.message)
            self._tracker.mark_goal(slot_id)
            log.info("marked goal reached for %s", slot.name)
            return GoalResult(True, f"Released everything left in {slot.name} and marked it as goal reached."
                              if released else f"Marked {slot.name} as goal reached.")

    async def _mark(self, slot_id: int, name: str, game: str) -> None:
        try:
            ws = await asyncio.wait_for(self._open(self._watcher.host, self._watcher.port),
                                        self._timeout)
        except Exception as e:
            log.warning("goal connection failed: %s", e)
            raise _Refused(UNREACHABLE)
        fut = asyncio.get_running_loop().create_future()
        self._waiter = (slot_id, fut)
        try:
            await self._handshake(ws, name, game)
            await ws.send(json.dumps([{"cmd": "StatusUpdate", "status": CLIENT_GOAL}]))
            try:
                await asyncio.wait_for(fut, self._timeout)
            except asyncio.TimeoutError:
                raise _Refused(NOT_CONFIRMED)
        finally:
            self._waiter = None
            fut.cancel()
            try:
                await ws.close()
            except Exception:
                pass

    async def _handshake(self, ws, name: str, game: str) -> None:
        async def packets():
            while True:
                try:
                    raw = await asyncio.wait_for(ws.recv(), self._timeout)
                except (asyncio.TimeoutError, websockets.ConnectionClosed):
                    raise _Refused(NO_ANSWER)
                for pkt in json.loads(raw):
                    yield pkt

        async for pkt in packets():
            cmd = pkt.get("cmd")
            if cmd == "RoomInfo":
                await ws.send(json.dumps([{
                    "cmd": "Connect", "game": game, "name": name,
                    "password": self._watcher.password, "uuid": uuid.uuid4().hex,
                    "version": {"class": "Version", "major": CLIENT_VERSION[0],
                                "minor": CLIENT_VERSION[1], "build": CLIENT_VERSION[2]},
                    "items_handling": 0, "tags": [], "slot_data": False}]))
            elif cmd == "ConnectionRefused":
                raise _Refused(refusal_message(name, game, pkt.get("errors", [])))
            elif cmd == "Connected":
                return
