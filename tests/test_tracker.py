import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from bot.tracker import TrackerClient, parse_room_link

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / f"{name}.json").read_text())


class Server:
    def __init__(self):
        self.hits = {"room_status": 0, "static": 0, "live": 0}
        self.live = load("tracker")
        self.live_status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/room_status/ROOM":
            self.hits["room_status"] += 1
            return httpx.Response(200, json=load("room_status"))
        if path == "/api/static_tracker/TRK":
            self.hits["static"] += 1
            return httpx.Response(200, json=load("static_tracker"))
        if path == "/api/tracker/TRK":
            self.hits["live"] += 1
            return httpx.Response(self.live_status, json=self.live)
        return httpx.Response(404)


@pytest.fixture
def server():
    return Server()


@pytest.fixture
async def tc(server):
    http = httpx.AsyncClient(transport=httpx.MockTransport(server))
    yield TrackerClient("https://ap.test", "ROOM", http=http, clock=lambda: 1000.0)
    await http.aclose()


def test_parse_room_link():
    assert parse_room_link("https://archipelago.gg/room/AbC-12_x") == "AbC-12_x"
    assert parse_room_link("https://archipelago.gg/room/AbC-12_x/") == "AbC-12_x"
    assert parse_room_link("AbC-12_x") == "AbC-12_x"
    assert parse_room_link("archipelago.gg") is None
    assert parse_room_link("https://archipelago.gg/tracker/xyz") is None


async def test_current_port(tc):
    assert await tc.current_port() == 38281


async def test_refresh_builds_slots(tc):
    state = await tc.refresh()
    s1 = state.slots[1]
    assert (s1.name, s1.game, s1.total, s1.checked, s1.status) == (
        "Ship_IRL", "Ship IRL Manual", 13, {187641002}, 0)
    assert s1.last_activity == datetime(2026, 12, 8, 14, 2, tzinfo=timezone.utc)
    assert state.slots[2].last_activity is None
    assert state.slots[3].status == 30
    assert state.slots[3].checked == {1, 2, 3}
    assert state.tracker_id == "TRK" and state.port == 38281
    assert state.updated_at == 1000.0
    assert state.stale is False


async def test_static_fetched_once_per_tracker_id(tc, server):
    await tc.refresh()
    await tc.refresh()
    assert server.hits["static"] == 1
    assert server.hits["live"] == 2


async def test_released_overlay_survives_stale_refresh(tc, server):
    await tc.refresh()
    tc.mark_released(1, 187641003)
    state = await tc.refresh()
    assert 187641003 in state.slots[1].checked
    server.live["player_checks_done"][0]["locations"].append(187641003)
    state = await tc.refresh()
    assert 187641003 in state.slots[1].checked
    assert tc._released == {}


async def test_live_failure_marks_stale_keeps_last(tc, server):
    first = await tc.refresh()
    snapshot = {k: set(v.checked) for k, v in first.slots.items()}
    updated = first.updated_at
    server.live_status = 500
    state = await tc.refresh()
    assert state.stale is True
    assert {k: v.checked for k, v in state.slots.items()} == snapshot
    assert state.updated_at == updated


async def test_mark_released_updates_state_immediately(tc):
    state = await tc.refresh()
    tc.mark_released(1, 187641003)
    assert 187641003 in state.slots[1].checked


async def test_released_kept_when_live_fetch_fails(tc, server):
    await tc.refresh()
    tc.mark_released(1, 187641003)
    server.live_status = 500
    state = await tc.refresh()
    assert state.stale is True
    assert 187641003 in state.slots[1].checked


async def test_first_refresh_failure_raises(tc, server):
    server.live_status = 500
    with pytest.raises(httpx.HTTPStatusError):
        await tc.refresh()
