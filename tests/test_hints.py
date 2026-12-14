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


def test_blockers_name_the_person_or_the_group():
    from bot.discord_members import Member
    state = make_state()
    # Link (slot 3) waits on two items in Ship_IRL's world and one in Frank_IRL's.
    state.hints = [HintInfo(3, 1, 187641003, 500, False), HintInfo(3, 1, 187641004, 500, False),
                   HintInfo(3, 2, 999, 500, False)]
    steve = Member("1", "Steve", "steve", "https://cdn/1.png")
    people = {"1": steve, "2": Member("2", "Anna", "anna", "a"), "3": Member("3", "CC", "cc", "c")}
    groups = group_slots(build_overview(state, NAMES, None, NOW),
                         [Group("Steve", ("Ship_IRL",), ("1",)), Group("Hero", ("Link",)),
                          Group("Farmers", ("Frank_IRL",), ("2", "3"))], people)
    attach_hints(groups, hint_rows(state, ITEMS, NAMES))
    hero = groups[1]
    assert [(b.label, b.person, b.count) for b in hero.hints.blockers] == \
        [("Steve", steve, 2), ("Farmers", None, 1)]   # one person: them; two people: the group


def test_blockers_use_the_slot_name_for_everyone_else():
    state = make_state()
    state.hints = [HintInfo(3, 2, 999, 500, False)]   # Link waits on Frank_IRL, who has no group
    groups = group_slots(build_overview(state, NAMES, None, NOW), [Group("Hero", ("Link",))])
    attach_hints(groups, hint_rows(state, ITEMS, NAMES))
    hero, rest = groups
    assert rest.name == "Everyone else"
    assert [b.label for b in hero.hints.blockers] == ["Frank_IRL"]


def test_group_percentage_rounds_down():
    from bot.web.views import PlayerGroup, SlotRow

    def row(done, total):
        return SlotRow(1, "a", "g", done, total, 0, "playing", "", False, None)

    assert PlayerGroup("x", [row(999, 1000)]).pct == 99
    assert PlayerGroup("x", [row(1, 4), row(3, 4)]).pct == 50
    assert PlayerGroup("x", []).pct == 0
