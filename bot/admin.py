"""Admin-side release of manual locations: validation and command building."""
from __future__ import annotations

import re
from dataclasses import dataclass

from bot.config import is_manual_game
from bot.tracker import RoomState, SlotInfo

_BAD_NAME_RE = re.compile(r"[\s'\"]")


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
        return "Location set mismatch — release disabled"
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
