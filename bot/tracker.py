"""Client for archipelago.gg's public tracker API (per-slot progress)."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable
from urllib.parse import urlparse

import httpx

log = logging.getLogger(__name__)

_ID_RE = re.compile(r"[A-Za-z0-9_-]+")
_ROOM_PATH_RE = re.compile(r"/room/([A-Za-z0-9_-]+)/?")


def parse_room_link(text: str) -> str | None:
    """Return the room id from a room URL or a bare id, else None."""
    text = text.strip()
    if _ID_RE.fullmatch(text):
        return text
    if "://" not in text:
        return None
    m = _ROOM_PATH_RE.fullmatch(urlparse(text).path)
    return m.group(1) if m else None


@dataclass
class SlotInfo:
    slot: int
    name: str
    game: str
    total: int
    checked: set[int]
    status: int
    last_activity: datetime | None


@dataclass(frozen=True)
class HintInfo:
    """One hint: `item` (an id in the receiver's game) sits at `location` (an id in the
    finder's game). Mirrors Archipelago's NetUtils.Hint."""
    receiving: int
    finding: int
    location: int
    item: int
    found: bool
    entrance: str = ""
    item_flags: int = 0
    status: int = 0      # HintStatus: 0 unspecified, 10 no priority, 20 avoid, 30 priority, 40 found


def parse_hints(entries: list) -> list[HintInfo]:
    """Team 0's hints from the tracker API, once each (a hint is listed under both players)."""
    seen: dict[tuple, HintInfo] = {}
    for entry in entries:
        if not entry or entry.get("team") != 0:
            continue
        for h in entry.get("hints") or []:
            try:
                receiving, finding, location, item, found = h[:5]
                extra = list(h[5:8]) + ["", 0, 0][len(h[5:8]):]
                hint = HintInfo(int(receiving), int(finding), int(location), int(item), bool(found),
                                str(extra[0] or ""), int(extra[1] or 0), int(extra[2] or 0))
            except (TypeError, ValueError):
                continue
            seen.setdefault((hint.finding, hint.location, hint.receiving, hint.item), hint)
    return list(seen.values())


@dataclass
class RoomState:
    room_id: str
    tracker_id: str
    port: int
    slots: dict[int, SlotInfo]
    updated_at: float
    stale: bool = False
    hints: list[HintInfo] = field(default_factory=list)


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = parsedate_to_datetime(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class TrackerClient:
    def __init__(self, base_url: str, room_id: str,
                 http: httpx.AsyncClient | None = None,
                 clock: Callable[[], float] = time.time,
                 on_state: Callable[[RoomState], None] | None = None):
        self._on_state = on_state  # called with each fresh state, e.g. to log progress
        self._base = base_url.rstrip("/")
        self._room_id = room_id
        self._http = http or httpx.AsyncClient(timeout=15.0)
        self._clock = clock
        self.state: RoomState | None = None
        self._static_tracker_id: str | None = None
        self._totals: dict[int, int] = {}
        # slot -> location ids released but not yet reported by the tracker
        self._released: dict[int, set[int]] = {}

    async def _get(self, path: str) -> dict:
        resp = await self._http.get(f"{self._base}{path}")
        resp.raise_for_status()
        return resp.json()

    async def _room_status(self) -> dict:
        return await self._get(f"/api/room_status/{self._room_id}")

    async def current_port(self) -> int:
        return int((await self._room_status())["last_port"])

    def mark_released(self, slot: int, location_id: int) -> None:
        self._released.setdefault(slot, set()).add(location_id)
        if self.state is not None and slot in self.state.slots:
            self.state.slots[slot].checked.add(location_id)

    def mark_goal(self, slot: int) -> None:
        if self.state is not None and slot in self.state.slots:
            self.state.slots[slot].status = 30

    async def refresh(self) -> RoomState:
        try:
            self.state = await self._fetch()
        except Exception:
            if self.state is None:
                raise
            log.warning("tracker refresh failed; serving last known state", exc_info=True)
            self.state.stale = True
        return self.state

    async def _fetch(self) -> RoomState:
        status = await self._room_status()
        tracker_id = status["tracker"]
        if tracker_id != self._static_tracker_id:
            static = await self._get(f"/api/static_tracker/{tracker_id}")
            self._totals = {e["player"]: e["total_locations"]
                            for e in static["player_locations_total"] if e["team"] == 0}
            self._static_tracker_id = tracker_id
        live = await self._get(f"/api/tracker/{tracker_id}")

        reported = {e["player"]: set(e["locations"])
                    for e in live["player_checks_done"] if e["team"] == 0}
        statuses = {e["player"]: e["status"]
                    for e in live["player_status"] if e["team"] == 0}
        activity = {e["player"]: _parse_time(e["time"])
                    for e in live["activity_timers"] if e and e["team"] == 0}

        # Drop overlay entries the tracker now reports.
        for slot in list(self._released):
            self._released[slot] -= reported.get(slot, set())
            if not self._released[slot]:
                del self._released[slot]

        slots = {}
        for slot, (name, game) in enumerate(status["players"], start=1):
            slots[slot] = SlotInfo(
                slot=slot, name=name, game=game,
                total=self._totals.get(slot, 0),
                checked=reported.get(slot, set()) | self._released.get(slot, set()),
                status=statuses.get(slot, 0),
                last_activity=activity.get(slot),
            )
        return RoomState(room_id=self._room_id, tracker_id=tracker_id,
                         port=int(status["last_port"]), slots=slots,
                         updated_at=self._clock(), stale=False,
                         hints=parse_hints(live.get("hints") or []))

    async def run(self, interval: float = 30.0) -> None:
        while True:
            try:
                state = await self.refresh()
                if self._on_state is not None and not state.stale:
                    self._on_state(state)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning("tracker refresh failed", exc_info=True)
            await asyncio.sleep(interval)
