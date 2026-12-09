from datetime import datetime, timedelta, timezone

from bot.tracker import RoomState, SlotInfo
from bot.web.groups import Group, groups_from_assignments
from bot.web.views import (EVERYONE_ELSE, WAITING_FOR_CONNECTION, build_checks, build_overview,
                           format_last_active, group_slots, summarize)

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
    assert [r.name for r in rows] == ["Frank_IRL", "Link", "Ship_IRL"]
    frank, link, ship = rows
    assert (ship.done, ship.total, ship.pct) == (1, 13, 7)
    assert ship.is_manual is True and ship.disabled_reason is None
    assert ship.status == "idle" and frank.status == "not started"
    assert link.status == "goal" and link.is_manual is False


def test_waiting_for_connection_reason_when_game_not_loaded():
    rows = {r.name: r for r in build_overview(make_state(), {}, None, NOW)}
    assert rows["Ship_IRL"].disabled_reason == WAITING_FOR_CONNECTION
    assert rows["Frank_IRL"].disabled_reason == WAITING_FOR_CONNECTION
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


def test_recent_activity_is_playing():
    state = make_state()
    state.slots[1].last_activity = NOW - timedelta(hours=2)
    rows = {r.name: r for r in build_overview(state, NAMES, None, NOW)}
    assert rows["Ship_IRL"].status == "playing"


def _grouped_state():
    state = make_state()
    state.slots[4] = SlotInfo(4, "Ship_Tunic", "TUNIC", 302, set(), 0, None)
    state.slots[5] = SlotInfo(5, "CupnE", "Cuphead", 79, set(), 0, None)
    return state


def test_no_groups_is_one_untitled_list():
    groups = group_slots(build_overview(_grouped_state(), NAMES, None, NOW), [])
    assert len(groups) == 1 and groups[0].name is None
    assert [r.name for r in groups[0].rows] == ["CupnE", "Frank_IRL", "Link", "Ship_IRL", "Ship_Tunic"]


def test_group_slots_follows_the_mapping():
    rows = build_overview(_grouped_state(), NAMES, None, NOW)
    mapping = [Group("Steve", ("Ship_Tunic", "Ship_IRL", "Gone_Slot")), Group("Cup", ("CupnE",)),
               Group("Nobody", ("Not_In_Room",))]
    groups = group_slots(rows, mapping)
    # Mapping order; empty groups dropped; unclaimed slots last under Everyone else.
    assert [g.name for g in groups] == ["Steve", "Cup", EVERYONE_ELSE]
    assert [r.name for r in groups[0].rows] == ["Ship_IRL", "Ship_Tunic"]
    assert [r.name for r in groups[2].rows] == ["Frank_IRL", "Link"]
    assert (groups[0].done, groups[0].total) == (1, 315)


def test_a_slot_is_only_claimed_once():
    rows = build_overview(_grouped_state(), NAMES, None, NOW)
    groups = group_slots(rows, [Group("A", ("Link",)), Group("B", ("Link", "CupnE"))])
    assert [[r.name for r in g.rows] for g in groups][:2] == [["Link"], ["CupnE"]]


def test_groups_from_assignments():
    groups = groups_from_assignments({"b_2": "frank", "a_1": " Frank ", "c": "", "d": "Ann  Lee",
                                      "e": "frank"})
    assert groups == [Group("Ann Lee", ("d",)), Group("frank", ("b_2", "e")), Group("Frank", ("a_1",))]


def test_summarize():
    s = summarize(build_overview(make_state(), NAMES, None, NOW), NOW)
    assert (s.slots, s.done, s.total, s.goals) == (3, 217, 237, 1)
    assert s.pct == 91
    assert s.real_life_left == 12 + 8
    assert (s.last_name, s.last_active) == ("Link", "1h ago")
    assert s.started


def test_summarize_before_the_run_starts():
    state = make_state()
    for slot in state.slots.values():
        slot.checked = set()
        slot.last_activity = None
    s = summarize(build_overview(state, NAMES, None, NOW), NOW)
    assert not s.started and s.last_name is None


def test_event_title_names_the_season_and_its_starting_year():
    from datetime import date
    from bot.web.views import event_title
    cases = {
        date(2026, 10, 31): "SGDR 2026",
        date(2026, 11, 1): "WGDR 2026",
        date(2026, 12, 31): "WGDR 2026",
        date(2027, 1, 1): "WGDR 2026",
        date(2027, 2, 15): "WGDR 2026",
        date(2027, 3, 31): "WGDR 2026",
        date(2027, 4, 1): "SGDR 2027",
        date(2027, 7, 4): "SGDR 2027",
    }
    assert {d: event_title(d) for d in cases} == cases


def test_room_progress_speeds_the_cat_up_from_quarter_to_five_times():
    from bot.web.views import RoomProgress
    start, mid, end = RoomProgress(0, 1000), RoomProgress(500, 1000), RoomProgress(1000, 1000)
    assert round(start.cat_speed, 3) == 0.25 and round(end.cat_speed, 3) == 5.0
    assert 0.25 < mid.cat_speed < 2.0                       # exponential: most of the speed-up is late
    assert start.cat_secs == "11.200" and end.cat_secs == "0.560"
    assert [RoomProgress(d, 1000).stage for d in (0, 249, 250, 500, 999, 1000)] == [0, 0, 1, 2, 3, 4]
    assert end.stage_name == "Lights up" and end.complete and end.left == 0


def test_room_progress_never_shows_100_early():
    from bot.web.views import RoomProgress
    assert RoomProgress(17586, 17587).pct_label == "99.9"
    assert RoomProgress(5585, 17587).pct_label == "31.7"
    assert RoomProgress(0, 0).pct_label == "0.0" and RoomProgress(0, 0).stage == 0
