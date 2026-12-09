from bot.tracker import HintInfo, parse_hints
from bot.web.groups import Group
from bot.web.views import attach_hints, build_overview, group_slots, hint_rows
from tests.test_web_views import NAMES, NOW, make_state

# make_state(): 1 Ship_IRL (Ship IRL Manual), 2 Frank_IRL (Frank IRL Manual), 3 Link (ALttP)
ITEMS = {"A Link to the Past": {500: "Hookshot"}, "Ship IRL Manual": {600: "Protein Bar"}}


def test_parse_hints_dedupes_and_keeps_team_zero():
    hint = [3, 1, 187641003, 500, False, "", 1, 30]
    entries = [{"team": 0, "player": 1, "hints": [hint]},
               {"team": 0, "player": 3, "hints": [hint]},           # same hint, listed twice
               {"team": 1, "player": 1, "hints": [[1, 1, 9, 9, False]]},
               {"team": 0, "player": 2, "hints": [[2, 3, 7, 600, True], ["bad"]]}]
    hints = parse_hints(entries)
    assert hints == [HintInfo(3, 1, 187641003, 500, False, "", 1, 30),
                     HintInfo(2, 3, 7, 600, True, "", 0, 0)]


def test_hint_rows_name_things_and_trust_the_tracker_for_found():
    state = make_state()
    state.hints = [HintInfo(3, 1, 187641003, 500, False, "", 1, 30),   # Hookshot at Ship's Squat
                   HintInfo(3, 1, 187641002, 500, False)]              # Ship already checked Bench
    rows = hint_rows(state, ITEMS, NAMES)
    (_, first, found1), (_, second, found2) = rows
    assert (first.item, first.location, first.finder, first.receiver) == \
        ("Hookshot", "335x1 Squat", "Ship_IRL", "Link")
    assert first.priority and first.kind == "progression" and not found1
    assert found2  # its location is in Ship_IRL's checked set


def test_attach_hints_splits_to_find_and_waiting_per_group():
    state = make_state()
    state.hints = [HintInfo(3, 1, 187641003, 500, False),   # in Ship's world, for Link
                   HintInfo(1, 3, 999, 600, False),         # Ship's item, in Link's world
                   HintInfo(2, 3, 43, 600, True)]           # found: only counted
    groups = group_slots(build_overview(state, NAMES, None, NOW),
                         [Group("Steve", ("Ship_IRL",)), Group("Hero", ("Link",))])
    attach_hints(groups, hint_rows(state, ITEMS, NAMES))
    steve, hero, rest = groups
    assert [h.item for h in steve.hints.to_find] == ["Hookshot"]
    assert [h.item for h in steve.hints.waiting] == ["Protein Bar"]
    assert [h.item for h in hero.hints.to_find] == ["Protein Bar"]
    assert [h.item for h in hero.hints.waiting] == ["Hookshot"]
    assert hero.hints.found == 1 and rest.name == "Everyone else" and rest.hints.found == 1
