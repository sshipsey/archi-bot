from datetime import datetime, timedelta, timezone

from bot.tracker import RoomState, SlotInfo
from bot.web.views import build_checks, build_overview, format_last_active

SHIP_NAMES = [
    "245x1 Bench", "335x1 Squat", "430x1 Deadlift", "1000 Pound Club",
    "Cook a New Recipe", "10k Steps 7 Days in a Row", "Finish a Novel",
    "Visit a New Museum", "Visit an Aquarium", "Attend a Planetarium Show",
    "Ride a Scenic Train", "Explore a New Town", "Take an Overnight Family Trip",
]
SHIP = {187641002 + i: n for i, n in enumerate(SHIP_NAMES)}
FRANK = {187642002 + i: f"Check {i + 1}" for i in range(8)}
NAMES = {"Ship IRL Manual": SHIP, "Frank IRL Manual": FRANK}
NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)


def make_state() -> RoomState:
    slots = {
        1: SlotInfo(1, "Ship_IRL", "Ship IRL Manual", 13, {187641002}, 0, NOW - timedelta(days=2)),
        2: SlotInfo(2, "Frank_IRL", "Frank IRL Manual", 8, set(), 0, None),
        3: SlotInfo(3, "Link", "A Link to the Past", 216, set(range(216)), 30,
                    NOW - timedelta(hours=1)),
    }
    return RoomState("room", "tracker", 38281, slots, 0.0, False)


def test_overview_rows_and_sort():
    rows = build_overview(make_state(), NAMES, None, NOW)
    assert [r.name for r in rows] == ["Ship_IRL", "Frank_IRL", "Link"]
    ship, frank, link = rows
    assert (ship.done, ship.total, ship.pct) == (1, 13, 7)
    assert ship.is_manual is True and ship.disabled_reason is None
    assert ship.status == "playing" and frank.status == "not started"
    assert link.status == "goal" and link.is_manual is False


def test_waiting_for_connection_reason_when_game_not_loaded():
    rows = {r.name: r for r in build_overview(make_state(), {}, None, NOW)}
    assert rows["Ship_IRL"].disabled_reason == "Waiting for room connection — release disabled"
    assert rows["Frank_IRL"].disabled_reason == "Waiting for room connection — release disabled"
    assert rows["Link"].disabled_reason is None


def test_last_active_formatting():
    assert format_last_active(NOW - timedelta(days=3), NOW) == "3d ago"
    assert format_last_active(NOW - timedelta(minutes=90), NOW) == "1h ago"
    assert format_last_active(NOW - timedelta(minutes=5), NOW) == "5m ago"
    assert format_last_active(NOW - timedelta(seconds=30), NOW) == "just now"
    assert format_last_active(None, NOW) == "never"


def test_build_checks_marks_checked():
    rows = build_checks(make_state(), NAMES, 1)
    assert [r.location_id for r in rows] == sorted(SHIP)
    assert len(rows) == 13
    assert [r.name for r in rows] == SHIP_NAMES
    assert [r.location_id for r in rows if r.checked] == [187641002]
