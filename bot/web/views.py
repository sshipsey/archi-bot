"""View models for the overview table and a manual slot's check list."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from bot.admin import release_disabled_reason
from bot.config import is_manual_game
from bot.tracker import RoomState

GOAL_STATUS = 30
WAITING_FOR_CONNECTION = "Waiting for room connection — release disabled"


@dataclass(frozen=True)
class SlotRow:
    slot: int
    name: str
    game: str
    done: int
    total: int
    pct: int
    status: str
    last_active: str
    is_manual: bool
    disabled_reason: str | None


@dataclass(frozen=True)
class CheckRow:
    location_id: int
    name: str
    checked: bool


def format_last_active(last: datetime | None, now: datetime) -> str:
    if last is None:
        return "never"
    seconds = max(0, int((now - last).total_seconds()))
    if seconds >= 86400:
        return f"{seconds // 86400}d ago"
    if seconds >= 3600:
        return f"{seconds // 3600}h ago"
    if seconds >= 60:
        return f"{seconds // 60}m ago"
    return "just now"


def build_overview(state: RoomState, location_names_by_game: dict[str, dict[int, str]],
                   manual_games: frozenset[str] | None, now: datetime) -> list[SlotRow]:
    rows = []
    for slot in state.slots.values():
        done = len(slot.checked)
        manual = is_manual_game(slot.game, manual_games)
        reason = None
        if manual and slot.game not in location_names_by_game:
            # The watcher hasn't connected and loaded the datapackage yet; release
            # itself still refuses (as a location set mismatch).
            reason = WAITING_FOR_CONNECTION
        elif manual:
            reason = release_disabled_reason(slot, location_names_by_game[slot.game],
                                             manual_games)
        if slot.status == GOAL_STATUS:
            status = "goal"
        else:
            status = "playing" if slot.last_activity else "not started"
        rows.append(SlotRow(
            slot=slot.slot, name=slot.name, game=slot.game, done=done, total=slot.total,
            pct=done * 100 // slot.total if slot.total else 0, status=status,
            last_active=format_last_active(slot.last_activity, now),
            is_manual=manual, disabled_reason=reason))
    rows.sort(key=lambda r: (r.status == "goal", -r.pct, r.name))
    return rows


def build_checks(state: RoomState, location_names_by_game: dict[str, dict[int, str]],
                 slot_id: int) -> list[CheckRow]:
    slot = state.slots[slot_id]
    names = location_names_by_game.get(slot.game, {})
    return [CheckRow(loc, names[loc], loc in slot.checked) for loc in sorted(names)]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
