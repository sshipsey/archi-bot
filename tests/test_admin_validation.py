import pytest

from bot.admin import (LOCATION_MISMATCH, ReleasePlan, ReleaseRefused, plan_release,
                       release_disabled_reason)
from bot.tracker import RoomState, SlotInfo

SHIP_NAMES = [
    "245x1 Bench", "335x1 Squat", "430x1 Deadlift", "1000 Pound Club",
    "Cook a New Recipe", "10k Steps 7 Days in a Row", "Finish a Novel",
    "Visit a New Museum", "Visit an Aquarium", "Attend a Planetarium Show",
    "Ride a Scenic Train", "Explore a New Town", "Take an Overnight Family Trip",
]
SHIP = {187641002 + i: n for i, n in enumerate(SHIP_NAMES)}
FRANK = {187642002 + i: f"Check {i + 1}" for i in range(8)}
NAMES = {"Ship IRL Manual": SHIP, "Frank IRL Manual": FRANK}


def make_state(ship_name="Ship_IRL", ship_total=13):
    slots = {
        1: SlotInfo(1, ship_name, "Ship IRL Manual", ship_total, {187641002}, 0, None),
        2: SlotInfo(2, "Frank_IRL", "Frank IRL Manual", 8, set(), 0, None),
        3: SlotInfo(3, "Link", "A Link to the Past", 100, set(), 0, None),
    }
    return RoomState("room", "tracker", 38281, slots, 0.0, False)


def plan(state, slot, loc):
    return plan_release(state, NAMES, None, slot, loc)


def test_valid_plan():
    p = plan(make_state(), 1, 187641003)
    assert p == ReleasePlan("/send_location Ship_IRL 187641003", "Ship_IRL", "335x1 Squat")


def test_non_manual_refused():
    with pytest.raises(ReleaseRefused) as e:
        plan(make_state(), 3, 1)
    assert e.value.message == "Link is not a manual slot."


def test_foreign_location_refused():
    with pytest.raises(ReleaseRefused) as e:
        plan(make_state(), 1, 187642002)
    assert e.value.message == "Location 187642002 does not belong to Ship_IRL."


def test_already_checked_refused():
    with pytest.raises(ReleaseRefused) as e:
        plan(make_state(), 1, 187641002)
    assert e.value.message == "245x1 Bench is already checked for Ship_IRL."


@pytest.mark.parametrize("name", ["Ship IRL", "Ship'IRL", 'Ship"IRL', "Ship\\IRL"])
def test_bad_name_refused(name):
    with pytest.raises(ReleaseRefused) as e:
        plan(make_state(ship_name=name), 1, 187641003)
    assert e.value.message == f"Can't release for {name}: player name contains spaces or quotes."


def test_count_mismatch_disables():
    state = make_state(ship_total=14)
    msg = LOCATION_MISMATCH
    assert release_disabled_reason(state.slots[1], SHIP, None) == msg
    with pytest.raises(ReleaseRefused) as e:
        plan(state, 1, 187641003)
    assert e.value.message == msg


def test_releasable_reason_is_none():
    assert release_disabled_reason(make_state().slots[1], SHIP, None) is None


def test_unknown_slot():
    with pytest.raises(ReleaseRefused):
        plan(make_state(), 99, 187641003)
