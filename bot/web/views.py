"""View models for the overview table and a manual slot's check list."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from bot.admin import release_disabled_reason
from bot.config import is_manual_game
from bot.tracker import RoomState
from bot.web.groups import Group

GOAL_STATUS = 30
IDLE_AFTER = timedelta(hours=24)
EVERYONE_ELSE = "Everyone else"
WAITING_FOR_CONNECTION = ("Waiting for the bot to connect to the room. "
                          "Sending checks will work once it has.")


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
    last_activity: datetime | None = None

    @property
    def remaining(self) -> int:
        return self.total - self.done


@dataclass
class PlayerGroup:
    name: str | None  # None: the untitled list shown when no groups are set
    rows: list[SlotRow] = field(default_factory=list)
    people: list = field(default_factory=list)  # discord_members.Member, for linked users

    @property
    def done(self) -> int:
        return sum(r.done for r in self.rows)

    @property
    def total(self) -> int:
        return sum(r.total for r in self.rows)

    @property
    def goals(self) -> int:
        return sum(r.status == "goal" for r in self.rows)


@dataclass(frozen=True)
class RoomSummary:
    slots: int
    done: int
    total: int
    goals: int
    real_life_left: int
    last_name: str | None
    last_active: str | None

    @property
    def pct(self) -> int:
        return self.done * 100 // self.total if self.total else 0

    @property
    def started(self) -> bool:
        return self.done > 0 or self.last_name is not None


@dataclass(frozen=True)
class CheckRow:
    location_id: int
    name: str
    checked: bool


def event_title(today: date) -> str:
    """The run's name: WGDR (winter, November to March) or SGDR (summer, April to October),
    with the year the event started, so February 2027 is still WGDR 2026."""
    if today.month >= 11:
        return f"WGDR {today.year}"
    if today.month <= 3:
        return f"WGDR {today.year - 1}"
    return f"SGDR {today.year}"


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
        elif slot.last_activity is None:
            status = "not started"
        else:
            status = "playing" if now - slot.last_activity < IDLE_AFTER else "idle"
        rows.append(SlotRow(
            slot=slot.slot, name=slot.name, game=slot.game, done=done, total=slot.total,
            pct=done * 100 // slot.total if slot.total else 0, status=status,
            last_active=format_last_active(slot.last_activity, now),
            is_manual=manual, disabled_reason=reason, last_activity=slot.last_activity))
    # A stable order, so rows don't jump around between refreshes.
    rows.sort(key=lambda r: r.name.lower())
    return rows


def group_slots(rows: list[SlotRow], groups: list[Group],
                people: dict | None = None) -> list[PlayerGroup]:
    """Arrange rows under the configured player groups.

    With no groups, every slot goes in one untitled list. Otherwise each group lists its
    slots that are in the room, and any slot no group claims goes under Everyone else.
    """
    people = people or {}  # Discord user ID -> Member
    if not groups:
        return [PlayerGroup(None, list(rows))] if rows else []
    by_name = {r.name: r for r in rows}
    claimed: set[str] = set()
    out = []
    for g in groups:
        members = [by_name[s] for s in g.slots if s in by_name and s not in claimed]
        claimed.update(r.name for r in members)
        if members:
            out.append(PlayerGroup(g.name, sorted(members, key=lambda r: r.name.lower()),
                                   [people[u] for u in g.discord if u in people]))
    rest = [r for r in rows if r.name not in claimed]
    if rest:
        out.append(PlayerGroup(EVERYONE_ELSE, rest))
    return out


def summarize(rows: list[SlotRow], now: datetime) -> RoomSummary:
    active = [r for r in rows if r.last_activity is not None]
    last = max(active, key=lambda r: r.last_activity) if active else None
    return RoomSummary(
        slots=len(rows), done=sum(r.done for r in rows), total=sum(r.total for r in rows),
        goals=sum(r.status == "goal" for r in rows),
        real_life_left=sum(r.remaining for r in rows if r.is_manual),
        last_name=last.name if last else None,
        last_active=format_last_active(last.last_activity, now) if last else None)


def build_checks(state: RoomState, location_names_by_game: dict[str, dict[int, str]],
                 slot_id: int) -> list[CheckRow]:
    slot = state.slots[slot_id]
    names = location_names_by_game.get(slot.game, {})
    return [CheckRow(loc, names[loc], loc in slot.checked) for loc in sorted(names)]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
