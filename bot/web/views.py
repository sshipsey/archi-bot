"""View models for the overview table and a manual slot's check list."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from bot.admin import release_disabled_reason
from bot.config import is_manual_game
from bot.history import Point, series
from bot.tracker import HintInfo, RoomState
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


HINT_AVOID, HINT_PRIORITY = 20, 30
PROGRESSION, USEFUL, TRAP = 1, 2, 4


@dataclass(frozen=True)
class HintRow:
    item: str
    location: str
    finder: str       # slot name whose world holds the item
    receiver: str     # slot name the item is for
    entrance: str
    priority: bool
    avoid: bool
    kind: str         # "progression", "useful", "trap" or "" (filler)


@dataclass(frozen=True)
class Blocker:
    """Who holds items a group is waiting on: a linked Discord person when their group
    has exactly one, otherwise the group's name (or the slot's, if it has no group)."""
    label: str
    person: object = None   # discord_members.Member
    count: int = 0


@dataclass
class GroupHints:
    """Unfound hints touching a group: items to go and get, and items waited on."""
    to_find: list[HintRow] = field(default_factory=list)   # in the group's worlds
    waiting: list[HintRow] = field(default_factory=list)   # the group's items, in others' worlds
    found: int = 0
    blockers: list[Blocker] = field(default_factory=list)  # who holds the waiting items

    @property
    def any(self) -> bool:
        return bool(self.to_find or self.waiting)


@dataclass
class PlayerGroup:
    name: str | None  # None: the untitled list shown when no groups are set
    rows: list[SlotRow] = field(default_factory=list)
    people: list = field(default_factory=list)  # discord_members.Member, for linked users
    hints: GroupHints = field(default_factory=GroupHints)

    @property
    def done(self) -> int:
        return sum(r.done for r in self.rows)

    @property
    def total(self) -> int:
        return sum(r.total for r in self.rows)

    @property
    def pct(self) -> int:
        """Rounded down, so a group only reads 100% once every check is sent."""
        return self.done * 100 // self.total if self.total else 0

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


def short_age(seconds: int) -> str:
    """Seconds as the coarsest whole unit that still reads naturally: 45s, 11m, 2h, 3d."""
    seconds = max(0, int(seconds))
    if seconds >= 86400:
        return f"{seconds // 86400}d"
    if seconds >= 3600:
        return f"{seconds // 3600}h"
    if seconds >= 120:
        return f"{seconds // 60}m"
    return f"{seconds}s"


OFFLINE_NOTICE_AFTER_SECS = 90   # a reconnect blip isn't worth a banner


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


def hint_rows(state: RoomState, item_names: dict[str, dict[int, str]],
              location_names: dict[str, dict[int, str]]) -> list[tuple[HintInfo, HintRow, bool]]:
    """Every hint with display names, and whether it's found (by the hint or the tracker)."""
    out = []
    for h in state.hints:
        finder, receiver = state.slots.get(h.finding), state.slots.get(h.receiving)
        if finder is None or receiver is None:
            continue
        found = h.found or h.location in finder.checked
        kind = ("progression" if h.item_flags & PROGRESSION else "useful" if h.item_flags & USEFUL
                else "trap" if h.item_flags & TRAP else "")
        row = HintRow(
            item=item_names.get(receiver.game, {}).get(h.item, f"Item {h.item}"),
            location=location_names.get(finder.game, {}).get(h.location, f"Location {h.location}"),
            finder=finder.name, receiver=receiver.name, entrance=h.entrance,
            priority=h.status == HINT_PRIORITY, avoid=h.status == HINT_AVOID, kind=kind)
        out.append((h, row, found))
    return out


def attach_hints(groups: list[PlayerGroup], hints: list[tuple[HintInfo, HintRow, bool]]) -> None:
    """Give each group the hints that touch its slots, priority first."""
    def order(r: HintRow):
        return (not r.priority, r.avoid, r.kind != "progression", r.item.lower())
    owner: dict[str, Blocker] = {}  # slot name -> who to name for it
    for g in groups:
        for r in g.rows:
            if g.name and g.name != EVERYONE_ELSE:
                person = g.people[0] if len(g.people) == 1 else None
                owner[r.name] = Blocker(person.name if person else g.name, person)
            else:
                owner[r.name] = Blocker(r.name)
    for g in groups:
        names = {r.name for r in g.rows}
        gh = GroupHints()
        for _, row, found in hints:
            mine_find, mine_get = row.finder in names, row.receiver in names
            if not (mine_find or mine_get):
                continue
            if found:
                gh.found += 1
            elif mine_find:
                gh.to_find.append(row)
            else:
                gh.waiting.append(row)
        gh.to_find.sort(key=order)
        gh.waiting.sort(key=order)
        counts: dict[str, Blocker] = {}
        for row in gh.waiting:
            b = owner.get(row.finder, Blocker(row.finder))
            key = b.label
            counts[key] = Blocker(b.label, b.person, counts[key].count + 1 if key in counts else 1)
        gh.blockers = sorted(counts.values(), key=lambda b: (-b.count, b.label.lower()))
        g.hints = gh


CAT_LOOP_SECS = 2.8          # ravecat.gif: 28 frames at 100ms
CAT_SPEED_START, CAT_SPEED_END = 0.25, 5.0
STAGES = ("Doors open", "Warming up", "Peak time", "Last tracks", "Lights up")


@dataclass(frozen=True)
class RoomProgress:
    """The dancefloor bar: how far the whole room is, and how hard it should party."""
    done: int
    total: int

    @property
    def frac(self) -> float:
        return min(1.0, self.done / self.total) if self.total else 0.0

    @property
    def complete(self) -> bool:
        return self.total > 0 and self.done >= self.total

    @property
    def pct_label(self) -> str:
        """One decimal, rounded down, so 99.96% never reads as 100%."""
        if self.complete:
            return "100"
        tenths = self.done * 1000 // self.total if self.total else 0
        return f"{tenths // 10}.{tenths % 10}"

    @property
    def width(self) -> str:
        return f"{self.frac * 100:.3f}"

    @property
    def stage(self) -> int:
        return 4 if self.complete else min(3, int(self.frac * 4))

    @property
    def stage_name(self) -> str:
        return STAGES[self.stage]

    @property
    def cat_speed(self) -> float:
        """0.25x at the first check, 5x at the last: exponential, so the end gets frantic."""
        return CAT_SPEED_START * (CAT_SPEED_END / CAT_SPEED_START) ** self.frac

    @property
    def cat_secs(self) -> str:
        return f"{CAT_LOOP_SECS / self.cat_speed:.3f}"

    @property
    def beat_secs(self) -> str:
        """One stripe cycle on the bar: lazy at first, racing at the end."""
        return f"{3.2 / (1 + 7 * self.frac):.3f}"

    @property
    def left(self) -> int:
        return max(0, self.total - self.done)


EVENT_TZ = ZoneInfo("America/New_York")  # the graph's hours and days are US East
STEP_LABELS = {1: "every hour", 4: "every 4 hours", 8: "every 8 hours", 24: "daily"}


@dataclass(frozen=True)
class ChartPoint:
    x: float        # percent across the plot
    y: float        # percent up the plot
    tip: str
    latest: bool


@dataclass(frozen=True)
class ProgressChart:
    points: list[ChartPoint]
    line: str                                  # "x,y" pairs on a 100x100 grid, y down; finer than points
    yticks: list[tuple[float, str]]            # (percent up, label)
    xlabels: list[tuple[float, str]]           # (percent across, label)
    step_label: str
    gained_today: int


def _short_count(n: int) -> str:
    return f"{n:,}" if n < 1000 else f"{n / 1000:g}k"


def _axis(top: int) -> tuple[int, int]:
    """A round step and ceiling for the checks axis: about four gridlines, none wasted."""
    raw = max(top, 1) / 4
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    step = max(1, int(step))
    return step, -(-max(top, 1) // step) * step


def _hour(dt: datetime) -> str:
    return f"{dt.hour % 12 or 12}{'a' if dt.hour < 12 else 'p'}"


def build_chart(points: list[Point], done: int, total: int, now: float,
                tz: ZoneInfo = EVENT_TZ) -> ProgressChart | None:
    """The room's running total as a line over time; None before any history."""
    sr = series(points, done, now, tz)
    if sr is None:
        return None
    t0 = sr.samples[0][0]
    span = now - t0
    step, ceiling = _axis(max(d for _, d in sr.samples))
    out = []
    for i, (t, d) in enumerate(sr.samples):
        dt = datetime.fromtimestamp(t, tz)
        when = (f"{dt.strftime('%a')} {dt.strftime('%b')} {dt.day}" if sr.step == 24
                else f"{dt.strftime('%a')} {dt.strftime('%b')} {dt.day}, {_hour(dt)}m")
        pct = d * 100 // total if total else 0
        out.append(ChartPoint(x=(t - t0) / span * 100, y=d / ceiling * 100,
                              tip=f"{when}: {d:,} checks ({pct}%)" if i < len(sr.samples) - 1
                              else f"Now: {d:,} checks ({pct}%)",
                              latest=i == len(sr.samples) - 1))
    labels = []
    for t in sr.marks:
        dt = datetime.fromtimestamp(t, tz)
        text = (f"{dt.strftime('%a')} {dt.day}" if sr.step == 24 or dt.hour == 0
                else _hour(dt))
        labels.append(((t - t0) / span * 100, text))
    return ProgressChart(
        out, " ".join(f"{(t - t0) / span * 100:.2f},{100 - d / ceiling * 100:.2f}"
                      for t, d in sr.line),
        [(v / ceiling * 100, _short_count(v)) for v in range(0, ceiling + 1, step)],
        labels, STEP_LABELS[sr.step], sr.gained_today)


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
