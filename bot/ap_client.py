"""Archipelago room watcher.

Connects to an AP server as a TextOnly observer on one slot, which receives
PrintJSON messages for the entire multiworld. Detects Goal/Release events and
collects the burst of released ItemSend messages for any slot.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import ssl
import time
import uuid
from typing import Awaitable, Callable

import websockets

from . import render

log = logging.getLogger("ap_client")

DATAPACKAGE_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "datapackage")
CLIENT_VERSION = tuple(int(x) for x in os.environ.get("AP_VERSION", "0.6.3").split("."))
RELEASE_QUIET_SECS = 3.0    # flush a release after this long with no new items
GOAL_WAIT_SECS = 90.0       # goal without release -> post text-only after this
MAX_BACKOFF_SECS = 300      # reconnect backoff cap (host and port mode)
ROOM_LINK_MAX_BACKOFF_SECS = 60  # reconnect backoff cap with a room link
OFFLINE_POST_AFTER_SECS = 600    # tell the channel once we've been cut off this long

# Event callback signature: (kind, payload dict)
#   kind = "status"    payload: {"message": str}
#   kind = "completed" payload: {"slot_name", "count", "image": bytes|None, "goaled": bool}
EventCB = Callable[[str, dict], Awaitable[None]]


def _span(seconds: int) -> str:
    """10m, 59m, 2h, 2h 5m."""
    minutes = max(1, seconds // 60)
    if minutes < 60:
        return f"{minutes}m"
    hours, rest = divmod(minutes, 60)
    return f"{hours}h {rest}m" if rest else f"{hours}h"


class APWatcher:
    def __init__(self, host: str, port: int, slot: str, password: str | None, on_event: EventCB,
                 port_resolver: Callable[[], Awaitable[int]] | None = None):
        self.host, self.port, self.slot, self.password = host, port, slot, password
        self.on_event = on_event
        self.port_resolver = port_resolver
        self.own_slot: int | None = None
        self._is_connected = False
        self._listeners: list[Callable[[dict], None]] = []
        self._connect_listeners: list[Callable[[], None]] = []
        self.ws = None
        self.players: dict[int, str] = {}            # slot number -> alias/name
        self.slot_games: dict[int, str] = {}         # slot number -> game name
        self.item_names: dict[str, dict[int, str]] = {}      # game -> id -> name
        self.location_names: dict[str, dict[int, str]] = {}  # game -> id -> name
        self.goaled: set[int] = set()
        self.announced: set[int] = set()
        self._pending: dict[int, list] = {}           # slot -> list of segment-lines
        self._flush_tasks: dict[int, asyncio.Task] = {}
        self._goal_tasks: dict[int, asyncio.Task] = {}
        self._stop = False
        self._connect_announced = False
        self._refused = False                      # the server refused our last connect
        self._last_refusal: str | None = None      # so one refusal is posted once, not every retry
        self._offline_posted = False               # the channel has been told we're cut off
        self._down_since: float | None = time.monotonic()   # None while connected
        self._checksums: dict[str, str] = {}

    # ---------------- connection loop ----------------

    async def run(self):
        backoff = 5
        # A room link's room sleeps and wakes on demand; reconnect promptly after a wake.
        max_backoff = ROOM_LINK_MAX_BACKOFF_SECS if self.port_resolver is not None else MAX_BACKOFF_SECS
        while not self._stop:
            try:
                await self._connect_once()
                if not self._refused:
                    backoff = 5   # a refusal isn't a working connection: keep backing off
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("connection lost (%s:%s): %s", self.host, self.port, e)
            if self._stop:
                break
            await self._maybe_post_offline()
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, max_backoff)

    async def _maybe_post_offline(self) -> None:
        """Once, after a long enough silence, so the channel knows the bot isn't just broken."""
        down = self.offline_secs
        if down is None or self._offline_posted or down < OFFLINE_POST_AFTER_SECS:
            return
        self._offline_posted = True
        await self._emit("status", {"message": (
            f"⚠️ Lost contact with the Archipelago server {_span(down)} ago. "
            "Still trying, and I'll say when it's back.")})

    def stop(self):
        self._stop = True
        if self.ws is not None:
            asyncio.ensure_future(self.ws.close())

    def add_listener(self, cb: Callable[[dict], None]) -> None:
        """Register a sync callback invoked with every PrintJSON packet."""
        self._listeners.append(cb)

    def add_connect_listener(self, cb: Callable[[], None]) -> None:
        """Register a sync callback invoked on every Connected (each (re)connect)."""
        self._connect_listeners.append(cb)

    @property
    def offline_secs(self) -> int | None:
        """How long we've been without a connection to the game server; None while connected."""
        return None if self._down_since is None else int(time.monotonic() - self._down_since)

    @property
    def connected(self) -> bool:
        return self.ws is not None and self._is_connected

    async def say(self, text: str) -> None:
        if not self.connected:
            raise ConnectionError("not connected to the Archipelago server")
        await self._send({"cmd": "Say", "text": text})

    async def _connect_once(self):
        if self.port_resolver is not None:
            try:
                self.port = await self.port_resolver()
            except Exception as e:
                if not self.port:
                    raise
                # archipelago.gg's API being down doesn't mean the game server is
                log.warning("could not look up the room's port (%s); trying %s again", e, self.port)
        last_err = None
        for scheme in ("wss", "ws"):
            try:
                self.ws = await websockets.connect(
                    f"{scheme}://{self.host}:{self.port}",
                    max_size=64 * 1024 * 1024, ping_interval=20, ping_timeout=20,
                    ssl=ssl.create_default_context() if scheme == "wss" else None,
                )
                break
            except Exception as e:
                last_err = e
                self.ws = None
        if self.ws is None:
            raise ConnectionError(f"could not connect: {last_err}")
        try:
            async for raw in self.ws:
                for pkt in json.loads(raw):
                    await self._handle(pkt)
        finally:
            self._is_connected = False
            if self._down_since is None:
                self._down_since = time.monotonic()
            ws, self.ws = self.ws, None
            await ws.close()

    async def _send(self, *pkts: dict):
        if self.ws is not None:
            await self.ws.send(json.dumps(list(pkts)))

    # ---------------- packet handling ----------------

    async def _handle(self, pkt: dict):
        cmd = pkt.get("cmd")
        if cmd == "RoomInfo":
            await self._on_room_info(pkt)
        elif cmd == "DataPackage":
            self._store_datapackage(pkt["data"]["games"])
            await self._send_connect()
        elif cmd == "Connected":
            self.own_slot = pkt.get("slot")
            self._is_connected = True
            was_down, self._down_since = self.offline_secs, None
            if self._offline_posted:
                self._offline_posted = False
                await self._emit("status", {"message": (
                    f"✅ Back in touch with the Archipelago server after {_span(was_down or 0)}.")})
            self._refused = False
            self._last_refusal = None
            for p in pkt.get("players", []):
                self.players[p["slot"]] = p.get("alias") or p.get("name")
            for slot_str, info in pkt.get("slot_info", {}).items():
                self.slot_games[int(slot_str)] = info.get("game", "")
            for cb in self._connect_listeners:
                try:
                    cb()
                except Exception:
                    log.exception("Connected listener failed")
            if not self._connect_announced:
                self._connect_announced = True
                await self._emit("status", {"message": f"Connected to {self.host}:{self.port} as {self.slot} — watching all slots <a:ravecat:1456792211021893746>"})
        elif cmd == "ConnectionRefused":
            # Don't give up for good: a room that is restarting can refuse for a moment. Say so
            # once per reason, then hang up and let the backoff loop try again.
            errs = ", ".join(pkt.get("errors", ["unknown"]))
            self._refused = True
            if errs != self._last_refusal:
                self._last_refusal = errs
                await self._emit("status", {"message": f"Connection refused: {errs}. Still retrying."})
            if self.ws is not None:
                await self.ws.close()
        elif cmd == "RoomUpdate":
            for p in pkt.get("players", []):
                self.players[p["slot"]] = p.get("alias") or p.get("name")
        elif cmd == "PrintJSON":
            for cb in self._listeners:
                try:
                    cb(pkt)
                except Exception:
                    log.exception("PrintJSON listener failed")
            await self._on_print_json(pkt)

    async def _on_room_info(self, pkt: dict):
        self._checksums = pkt.get("datapackage_checksums", {})
        missing = [g for g, c in self._checksums.items() if not self._load_cached(g, c)]
        if missing:
            await self._send({"cmd": "GetDataPackage", "games": missing})
        else:
            await self._send_connect()

    async def _send_connect(self):
        await self._send({
            "cmd": "Connect", "game": "", "name": self.slot,
            "password": self.password, "uuid": uuid.uuid4().hex,
            "version": {"class": "Version", "major": CLIENT_VERSION[0],
                        "minor": CLIENT_VERSION[1], "build": CLIENT_VERSION[2]},
            "items_handling": 0, "tags": ["TextOnly"], "slot_data": False,
        })

    # ---------------- datapackage ----------------

    def _cache_path(self, checksum: str) -> str:
        return os.path.join(DATAPACKAGE_DIR, f"{checksum}.json")

    def _load_cached(self, game: str, checksum: str) -> bool:
        try:
            with open(self._cache_path(checksum)) as f:
                self._ingest_game(game, json.load(f))
            return True
        except (OSError, json.JSONDecodeError):
            return False

    def _store_datapackage(self, games: dict):
        os.makedirs(DATAPACKAGE_DIR, exist_ok=True)
        for game, data in games.items():
            self._ingest_game(game, data)
            checksum = data.get("checksum") or self._checksums.get(game)
            if checksum:
                try:
                    with open(self._cache_path(checksum), "w") as f:
                        json.dump(data, f)
                except OSError:
                    pass

    def _ingest_game(self, game: str, data: dict):
        self.item_names[game] = {v: k for k, v in data.get("item_name_to_id", {}).items()}
        self.location_names[game] = {v: k for k, v in data.get("location_name_to_id", {}).items()}

    # ---------------- PrintJSON / release detection ----------------

    async def _on_print_json(self, pkt: dict):
        ptype = pkt.get("type", "")
        if ptype == "Goal":
            slot = pkt["slot"]
            self.goaled.add(slot)
            if slot not in self._goal_tasks and slot not in self.announced:
                self._goal_tasks[slot] = asyncio.create_task(self._goal_timeout(slot))
        elif ptype == "Release":
            slot = pkt["slot"]
            self._pending.setdefault(slot, [])
            self._restart_flush(slot)
        elif ptype == "ItemSend":
            sender = pkt.get("item", {}).get("player")
            if sender in self._pending:
                self._pending[sender].append(self._parts_to_segments(pkt.get("data", []), sender))
                self._restart_flush(sender)

    def _restart_flush(self, slot: int):
        t = self._flush_tasks.get(slot)
        if t:
            t.cancel()
        self._flush_tasks[slot] = asyncio.create_task(self._flush_after_quiet(slot))

    async def _flush_after_quiet(self, slot: int):
        await asyncio.sleep(RELEASE_QUIET_SECS)
        lines = self._pending.pop(slot, [])
        self._flush_tasks.pop(slot, None)
        gt = self._goal_tasks.pop(slot, None)
        if gt:
            gt.cancel()
        await self._announce(slot, lines)

    async def _goal_timeout(self, slot: int):
        await asyncio.sleep(GOAL_WAIT_SECS)
        self._goal_tasks.pop(slot, None)
        if slot not in self._pending:
            await self._announce(slot, [])

    async def _announce(self, slot: int, lines: list):
        if slot in self.announced:
            return
        self.announced.add(slot)
        name = self.players.get(slot, f"Slot {slot}")
        goaled = slot in self.goaled
        image = None
        if lines:
            title = f"{name} completed! — released {len(lines)} checks" if goaled \
                else f"{name} released {len(lines)} checks"
            image = render.render_log(title, lines)
        await self._emit("completed", {
            "slot_name": name, "count": len(lines), "image": image, "goaled": goaled,
        })

    async def _emit(self, kind: str, payload: dict) -> None:
        """Hand an event to the bot. A failed Discord post is logged, never raised:
        it must not drop the room connection or vanish inside a background task."""
        try:
            await self.on_event(kind, payload)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            what = payload.get("slot_name") or payload.get("message", "")
            log.error("could not post %s event to Discord (%s): %s", kind, what, e)

    # ---------------- JSONMessagePart -> colored segments ----------------

    def _parts_to_segments(self, parts: list, releasing_slot: int) -> list:
        segs = []
        C = render.COLORS
        for p in parts:
            t = p.get("type", "text")
            txt = p.get("text", "")
            if t == "player_id":
                slot = int(txt)
                segs.append((self.players.get(slot, txt),
                             C["goal_player"] if slot == releasing_slot else C["player"]))
            elif t == "player_name":
                segs.append((txt, C["player"]))
            elif t in ("item_id", "item_name"):
                if t == "item_id":
                    game = self.slot_games.get(p.get("player", 0), "")
                    txt = self.item_names.get(game, {}).get(int(txt), f"Item {txt}")
                flags = p.get("flags", 0)
                color = C["progression"] if flags & 1 else C["trap"] if flags & 4 \
                    else C["useful"] if flags & 2 else C["filler"]
                segs.append((txt, color))
            elif t in ("location_id", "location_name"):
                if t == "location_id":
                    game = self.slot_games.get(p.get("player", 0), "")
                    txt = self.location_names.get(game, {}).get(int(txt), f"Location {txt}")
                segs.append((txt, C["location"]))
            elif t == "entrance_name":
                segs.append((txt, C["entrance"]))
            elif t == "color":
                segs.append((txt, render.AP_COLOR_MAP.get(p.get("color", "white"), C["text"])))
            else:
                segs.append((txt, C["text"]))
        return segs
