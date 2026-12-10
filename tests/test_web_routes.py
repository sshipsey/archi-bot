import logging
import re
import time

from fastapi.testclient import TestClient

from bot.admin import ReleaseResult
from bot.config import Config
from bot.room import RoomHandle
from bot.tracker import RoomState, SlotInfo
from bot.web.app import create_app
from tests.fakes import FakeTracker, FakeWatcher
from tests.test_web_views import NAMES, SHIP

PASSWORD = "hunter2"
LOC = 187641003


class FakeAdmin:
    def __init__(self, result=None):
        self.result = result or ReleaseResult(True, "Sent 335x1 Squat for Ship_IRL.")
        self.calls: list[tuple] = []
        self.last_error = None

    async def release_manual_location(self, slot_id, location_id):
        self.calls.append((slot_id, location_id))
        return self.result


def make_state(updated_at=None) -> RoomState:
    slots = {
        1: SlotInfo(1, "Ship_IRL", "Ship IRL Manual", 13, {187641002}, 0, None),
        2: SlotInfo(2, "Frank_IRL", "Frank IRL Manual", 8, set(), 0, None),
        3: SlotInfo(3, "Link", "A Link to the Past", 216, set(), 30, None),
    }
    return RoomState("room", "tracker", 38281, slots,
                     updated_at if updated_at is not None else time.time() - 12, False)


def make_room(admin=None, names=None, state=...):
    watcher = FakeWatcher({}, names if names is not None else NAMES)
    state = make_state() if state is ... else state
    return RoomHandle(1, watcher, FakeTracker(state), admin or FakeAdmin(), [])


def make_client(room):
    cfg = Config(web_password=PASSWORD, web_secret_key="s3cret",
                 ap_server_password=None, manual_games=None, web_cookie_secure=False)
    client = TestClient(create_app(cfg, lambda: room), follow_redirects=False)
    html = client.get("/login").text
    csrf = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
    client.post("/login", data={"password": PASSWORD, "csrf": csrf})
    page = client.get("/login").text  # the session's new CSRF token is rendered here too
    client.headers["X-CSRF-Token"] = re.search(r'"X-CSRF-Token": "([^"]+)"', page).group(1)
    return client


def test_overview_lists_slots():
    r = make_client(make_room()).get("/")
    assert r.status_code == 200
    assert "Ship_IRL" in r.text and "1/13" in r.text
    assert r.text.count('class="badge"') == 2
    assert "tracker updated 12s ago" in r.text


def test_release_is_logged(caplog):
    client = make_client(make_room())
    with caplog.at_level(logging.INFO):
        client.post("/release", data={"slot_id": 1, "location_id": LOC})
    messages = [r.getMessage() for r in caplog.records]
    assert f"release requested ip=testclient slot=1 location={LOC}" in messages
    lines = [m for m in messages if m.startswith("release ip=")]
    assert len(lines) == 1
    assert "slot=1" in lines[0] and f"location={LOC}" in lines[0] and "ok=True" in lines[0]
    assert "ip=testclient" in lines[0]
    assert PASSWORD not in caplog.text


class RaisingAdmin(FakeAdmin):
    async def release_manual_location(self, slot_id, location_id):
        self.calls.append((slot_id, location_id))
        raise RuntimeError("boom")


def test_release_unexpected_error_shows_message_in_row(caplog):
    admin = RaisingAdmin()
    client = make_client(make_room(admin))
    with caplog.at_level(logging.INFO):
        r = client.post("/release", data={"slot_id": 1, "location_id": LOC})
    assert r.status_code == 200
    assert f'id="check-1-{LOC}"' in r.text
    assert "Something went wrong — reload to see whether it was sent." in r.text
    assert "hx-post" not in r.text
    assert f"release requested ip=testclient slot=1 location={LOC}" in caplog.text
    assert any(rec.exc_info and "boom" in str(rec.exc_info[1]) for rec in caplog.records)


def test_checks_partial_has_release_buttons_with_confirm():
    r = make_client(make_room()).get("/slot/1/checks")
    assert r.status_code == 200
    assert r.text.count('hx-post="/release"') == 12
    for loc, name in SHIP.items():
        if loc == 187641002:
            continue
        assert (f'hx-confirm="Send {name} for Ship_IRL? Its item goes to another '
                "player right away. This can't be undone.\"") in r.text


def test_release_success_row():
    admin = FakeAdmin()
    r = make_client(make_room(admin)).post("/release", data={"slot_id": 1, "location_id": LOC})
    assert admin.calls == [(1, LOC)]
    assert 'class="check done just-sent"' in r.text
    assert "sent!" in r.text and "Sent 335x1 Squat for Ship_IRL." in r.text
    assert "hx-post" not in r.text


def test_release_failure_row_shows_message_escaped():
    admin = FakeAdmin(ReleaseResult(False, "<b>x</b> is logged in as admin…"))
    r = make_client(make_room(admin)).post("/release", data={"slot_id": 1, "location_id": LOC})
    assert "Not sent: &lt;b&gt;" in r.text and "<b>x</b>" not in r.text
    assert 'hx-post="/release"' in r.text


def test_release_already_checked_renders_checked_row():
    msg = "245x1 Bench is already checked for Ship_IRL."
    admin = FakeAdmin(ReleaseResult(False, msg))
    r = make_client(make_room(admin)).post("/release",
                                           data={"slot_id": 1, "location_id": 187641002})
    assert 'class="check done"' in r.text
    assert msg in r.text
    assert "hx-post" not in r.text
    assert "sent!" not in r.text


def test_release_rejects_non_integer_ids():
    admin = FakeAdmin()
    client = make_client(make_room(admin))
    assert client.post("/release", data={"slot_id": "1", "location_id": "abc"}).status_code == 422
    assert client.post("/release", data={"slot_id": "true", "location_id": "1"}).status_code == 422
    assert admin.calls == []


def test_release_requires_csrf():
    admin = FakeAdmin()
    client = make_client(make_room(admin))
    del client.headers["X-CSRF-Token"]
    r = client.post("/release", data={"slot_id": 1, "location_id": LOC},
                    headers={"HX-Request": "true"})
    assert r.status_code == 403 and r.headers["HX-Redirect"] == "/login?expired=1"
    assert admin.calls == []


def test_last_error_banner():
    admin = FakeAdmin()
    admin.last_error = ("Server password rejected (Password incorrect).", time.time() - 120)
    r = make_client(make_room(admin)).get("/")
    assert "Sending is off: the room rejected ship-archi" in r.text
    assert "(2m ago)" in r.text


def test_last_error_banner_drops_after_ten_minutes():
    admin = FakeAdmin()
    admin.last_error = ("Server password rejected (Password incorrect).", time.time() - 601)
    client = make_client(make_room(admin))
    assert "Last send problem" not in client.get("/").text
    assert "Last send problem" not in client.get("/partials/table").text


def test_host_port_mode_message():
    room = RoomHandle(1, FakeWatcher({}, {}), None, None, [])
    r = make_client(room).get("/")
    assert r.status_code == 200
    assert r.text == "web UI needs an archipelago.gg room link"


def test_no_room_message():
    r = make_client(None).get("/")
    assert r.status_code == 200
    assert r.text == "web UI needs an archipelago.gg room link"


def test_tracker_not_loaded_yet():
    r = make_client(make_room(state=None)).get("/")
    assert r.status_code == 200
    assert "Loading tracker data…" in r.text


def test_stale_marker():
    state = make_state()
    state.stale = True
    r = make_client(make_room(state=state)).get("/")
    assert "· stale" in r.text


def test_table_partial():
    r = make_client(make_room()).get("/partials/table")
    assert 'hx-trigger="every 30s"' in r.text and "Frank_IRL" in r.text


def test_checks_before_room_connection_shows_waiting():
    r = make_client(make_room(names={})).get("/slot/1/checks")
    assert r.status_code == 200
    assert "Waiting for the bot to connect to the room." in r.text
    assert "match the room" not in r.text
    assert "hx-post" not in r.text


def test_checks_for_non_manual_slot_is_404():
    assert make_client(make_room()).get("/slot/3/checks").status_code == 404


def test_name_with_apostrophe_escaped():
    names = {**NAMES, "Ship IRL Manual": {**SHIP, LOC: "The Princess's Secret Slide"}}
    r = make_client(make_room(names=names)).get("/slot/1/checks")
    assert 'hx-confirm="Send The Princess&#39;s Secret Slide for Ship_IRL?' in r.text


def test_table_partial_preserves_open_panels():
    r = make_client(make_room()).get("/partials/table")
    for slot in (1, 2):
        assert f'id="panel-{slot}" class="irl-panel" hx-preserve="true"' in r.text
        assert f'id="expand-{slot}"' in r.text
    assert 'id="panel-3"' not in r.text
    assert 'id="find"' in r.text and 'hx-preserve="true"' in r.text


def test_table_partial_refreshes_header_and_banner():
    admin = FakeAdmin()
    admin.last_error = ("Server password rejected (Password incorrect).", time.time() - 120)
    state = make_state()
    state.stale = True
    r = make_client(make_room(admin, state=state)).get("/partials/table")
    assert "Sending is off: the room rejected ship-archi" in r.text
    assert "tracker updated" in r.text and "· stale" in r.text


def test_table_partial_without_room_keeps_refreshing():
    r = make_client(None).get("/partials/table")
    assert r.status_code == 200
    assert 'hx-trigger="every 30s"' in r.text
    assert "web UI needs an archipelago.gg room link" in r.text


def test_checks_before_tracker_loads_keeps_polling():
    r = make_client(make_room(state=None)).get("/slot/1/checks")
    assert r.status_code == 200
    assert "The tracker isn't loaded yet." in r.text or "The tracker isn&#39;t loaded yet." in r.text
    assert "every 30s" in r.text


def test_overview_summary_and_groups():
    r = make_client(make_room()).get("/")
    assert "3 worlds" in r.text and "goals reached" in r.text
    assert "Real-life checks" in r.text
    # No player groups set: one plain list, no group headings.
    assert "Everyone else" not in r.text and "group-title" not in r.text
    assert 'aria-label="All slots"' in r.text


def test_ravecat_is_on_the_pages_and_always_animated():
    client = make_client(make_room())
    for path in ("/", "/login"):
        html = client.get(path).text
        assert 'src="/static/ravecat.gif"' in html
        assert "prefers-reduced-motion" not in html  # dances for everyone, by the host's choice
    assert client.get("/static/ravecat.gif").headers["content-type"] == "image/gif"


def test_slot_names_link_to_their_archipelago_tracker():
    client = make_client(make_room())
    html = client.get("/").text
    assert 'href="https://archipelago.gg/tracker/tracker/0/3"' in html  # make_state's tracker id is "tracker"
    assert 'href="https://archipelago.gg/tracker/tracker/0/1"' in client.get("/slot/1/checks").text


def test_group_hints_panel_is_collapsed_and_lists_hints():
    from bot.tracker import HintInfo
    state = make_state()
    state.hints = [HintInfo(3, 1, LOC, 500, False, "", 1, 30)]
    html = make_client(make_room(state=state)).get("/").text
    assert '<details class="hints" id="hints-1">' in html  # collapsed: no "open"
    assert "335x1 Squat" in html and "priority" in html and "1</strong> to find" in html


def test_dancefloor_bar_shows_room_progress_and_sets_the_cat_speed():
    from bot.web.views import RoomProgress
    html = make_client(make_room()).get("/").text
    state = make_state()
    done = sum(len(si.checked) for si in state.slots.values())
    total = sum(si.total for si in state.slots.values())
    pr = RoomProgress(done, total)
    assert 'class="floor"' in html and f'data-stage="{pr.stage}"' in html
    assert f'aria-valuenow="{done}"' in html and f'aria-valuemax="{total}"' in html
    assert f"--cat-dur: {pr.cat_secs}s" in html and "ravecat-strip.webp" in html
    assert "cat-sticker" not in html   # the bar's cat replaces the summary sticker
    assert "checks done ·" not in html  # the old summary stat moved into the bar


def test_favicon_is_the_ravecat_and_needs_no_login():
    client = make_client(make_room())
    r = client.get("/favicon.ico")
    assert r.status_code == 200 and r.headers["content-type"] == "image/x-icon"
    html = client.get("/login").text
    assert 'rel="icon" href="/static/favicon.gif"' in html and "apple-touch-icon" in html
    assert client.get("/static/favicon.gif").headers["content-type"] == "image/gif"


def test_dark_mode_switch_sits_in_every_header_and_theme_is_set_before_paint():
    client = make_client(make_room())
    for path in ("/", "/login"):
        html = client.get(path).text
        assert html.count('class="theme-toggle"') == 1 and 'aria-label="Dark mode"' in html
        head = html.split("</head>")[0]
        assert "ship-archi:theme" in head and "documentElement.dataset.theme" in head
        assert "prefers-color-scheme: dark" in head   # first visit follows the system setting


def test_progress_graph_needs_history_and_has_a_switch(tmp_path):
    from bot.history import HistoryStore
    plain = make_client(make_room()).get("/").text
    assert 'class="floor-graph"' not in plain and 'data-floor-view="bar"' not in plain

    store = HistoryStore(str(tmp_path / "h.json"))
    store.record("room", 1, 237, time.time() - 3 * 86400)
    cfg = Config(web_password=PASSWORD, web_secret_key="s3cret",
                 ap_server_password=None, manual_games=None, web_cookie_secure=False)
    client = TestClient(create_app(cfg, lambda: make_room(), None, None, store))
    html = client.get("/login").text
    client.post("/login", data={"password": PASSWORD,
                                "csrf": re.search(r'name="csrf" value="([^"]+)"', html).group(1)})
    page = client.get("/").text
    assert 'class="floor-graph"' in page and page.count('class="gr-dot') >= 3
    assert 'data-floor-view="graph"' in page and 'data-floor-view="bar"' in page


def test_header_links_to_the_rooms_sphere_tracker():
    html = make_client(make_room()).get("/").text
    assert 'href="https://archipelago.gg/sphere_tracker/tracker"' in html
    assert 'href="https://archipelago.gg/room/room"' in html


def test_stale_age_reads_in_the_coarsest_unit():
    from bot.web.views import short_age
    assert [short_age(s) for s in (12, 119, 120, 3599, 7200, 200000)] == ["12s", "119s", "2m", "59m", "2h", "2d"]
    room = make_room(state=make_state(updated_at=time.time() - 7300))
    assert "tracker updated 2h ago" in make_client(room).get("/").text


def test_site_says_when_the_archipelago_server_is_unreachable():
    room = make_room()
    assert "Archipelago server unreachable" not in make_client(room).get("/").text
    room.watcher.offline_secs = 60
    assert "Archipelago server unreachable" not in make_client(room).get("/").text   # just a blip
    room.watcher.offline_secs = 700
    assert "Archipelago server unreachable for 11m" in make_client(room).get("/").text
