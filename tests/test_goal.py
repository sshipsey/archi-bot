import asyncio
import json
import re

from fastapi.testclient import TestClient

from bot.config import Config
from bot.admin import ReleaseResult
from bot.goal import GoalMarker, GoalResult
from bot.web.app import create_app
from bot.web.groups import GroupStore
from tests.fakes import FakeTracker, FakeWatcher
from tests.test_web_routes import PASSWORD, make_room, make_state

ADMIN = "correct horse"


class FakeSocket:
    """The room's end of a connection: answers Connect, and says Goal once it gets the goal."""

    def __init__(self, watcher, refuse=None, silent=False, goal_ack=True):
        self.watcher, self.refuse, self.silent, self.goal_ack = watcher, refuse, silent, goal_ack
        self.sent: list[dict] = []
        self.closed = False
        self._inbox: asyncio.Queue = asyncio.Queue()
        self._inbox.put_nowait(json.dumps([{"cmd": "RoomInfo"}]))

    async def send(self, raw):
        for pkt in json.loads(raw):
            self.sent.append(pkt)
            if pkt["cmd"] == "Connect" and not self.silent:
                reply = ({"cmd": "ConnectionRefused", "errors": [self.refuse]} if self.refuse
                         else {"cmd": "Connected", "slot": 2})
                self._inbox.put_nowait(json.dumps([reply]))
            elif pkt["cmd"] == "StatusUpdate" and self.goal_ack:
                self.watcher.emit({"cmd": "PrintJSON", "type": "Goal", "slot": 2})

    async def recv(self):
        return await self._inbox.get()

    async def close(self):
        self.closed = True


def finished_state():
    state = make_state()
    state.slots[2].checked = set(range(state.slots[2].total))   # Frank_IRL: every check done
    return state


class FakeAdmin:
    def __init__(self, result=ReleaseResult(True, "Released everything left in X.")):
        self.result, self.calls = result, []

    async def release_slot(self, slot_id):
        self.calls.append(slot_id)
        return self.result


def marker(sock_kwargs=None, state=None, admin=None):
    watcher = FakeWatcher({}, {})
    watcher.host, watcher.port, watcher.password = "archipelago.gg", 1234, "join-pw"
    tracker = FakeTracker(state or finished_state())
    socks = []

    async def opener(host, port):
        assert (host, port) == ("archipelago.gg", 1234)
        socks.append(FakeSocket(watcher, **(sock_kwargs or {})))
        return socks[-1]

    admin = admin or FakeAdmin()
    m = GoalMarker(watcher, tracker, admin, opener=opener, timeout=0.2)
    m.admin = admin
    return m, tracker, socks


def test_marks_goal_as_the_slot_and_hangs_up():
    m, tracker, socks = marker()
    result = asyncio.run(m.finish_slot(2))
    assert result == GoalResult(True, "Marked Frank_IRL as goal reached.")
    connect, status = socks[0].sent
    assert connect["name"] == "Frank_IRL" and connect["game"] == "Frank IRL Manual"
    assert connect["password"] == "join-pw" and "TextOnly" not in connect["tags"]
    assert connect["items_handling"] == 0
    assert status == {"cmd": "StatusUpdate", "status": 30}
    assert socks[0].closed and tracker.state.slots[2].status == 30


def test_refused_connection_explains_why_and_sends_no_goal():
    m, tracker, socks = marker({"refuse": "InvalidPassword"})
    result = asyncio.run(m.finish_slot(2))
    assert not result.ok and "join password" in result.message
    assert [p["cmd"] for p in socks[0].sent] == ["Connect"] and socks[0].closed
    assert tracker.state.slots[2].status == 0


def test_no_confirmation_is_not_reported_as_done():
    m, tracker, _ = marker({"goal_ack": False})
    result = asyncio.run(m.finish_slot(2))
    assert not result.ok and "didn't confirm" in result.message
    assert tracker.state.slots[2].status == 0


def test_silent_room_times_out():
    m, _, socks = marker({"silent": True})
    result = asyncio.run(m.finish_slot(2))
    assert not result.ok and "didn't answer" in result.message and socks[0].closed


def test_already_at_goal_and_unknown_slots_open_nothing():
    m, _, socks = marker()
    assert "already reached" in asyncio.run(m.finish_slot(3)).message   # Link is at goal
    assert "Unknown slot" in asyncio.run(m.finish_slot(99)).message
    assert socks == []


def test_a_finished_slot_only_gets_the_goal():
    m, tracker, socks = marker()                      # Frank_IRL: every check done
    assert asyncio.run(m.finish_slot(2)).message == "Marked Frank_IRL as goal reached."
    assert m.admin.calls == []


def test_leftover_checks_are_released_first_then_the_goal_is_marked():
    m, tracker, socks = marker(state=make_state())    # Frank_IRL has 0 of 8
    result = asyncio.run(m.finish_slot(2))
    assert result == GoalResult(True, "Released everything left in Frank_IRL and marked it as goal reached.")
    assert m.admin.calls == [2] and tracker.state.slots[2].status == 30


def test_a_failed_release_means_no_goal():
    m, tracker, socks = marker(state=make_state(), admin=FakeAdmin(ReleaseResult(False, "nope")))
    assert asyncio.run(m.finish_slot(2)) == GoalResult(False, "nope")
    assert socks == [] and tracker.state.slots[2].status == 0


def test_goal_failure_after_release_says_so_and_retry_does_not_release_again():
    m, tracker, socks = marker({"refuse": "InvalidPassword"}, state=make_state())
    result = asyncio.run(m.finish_slot(2))
    assert not result.ok and "was released, but the goal wasn't marked" in result.message
    socks.clear()
    m._open = lambda host, port: asyncio.sleep(0, FakeSocket(m._watcher))   # now the room accepts
    assert asyncio.run(m.finish_slot(2)).ok
    assert m.admin.calls == [2]                       # released once


def test_refuses_when_the_bot_is_not_connected():
    m, _, socks = marker()
    m._watcher.connected = False
    assert asyncio.run(m.finish_slot(2)) == GoalResult(False, "Bot is not connected to the room.")
    assert socks == []


class FakeGoal:
    def __init__(self, result=GoalResult(True, "ok")):
        self.result, self.calls = result, []

    async def finish_slot(self, slot_id):
        self.calls.append(slot_id)
        return self.result


def web_client(tmp_path, password, goal):
    cfg = Config(web_password=PASSWORD, web_secret_key="s3cret", ap_server_password=None,
                 manual_games=None, web_cookie_secure=False, web_admin_password=ADMIN)
    room = make_room()
    room.goal = goal
    client = TestClient(create_app(cfg, lambda: room, GroupStore(str(tmp_path / "g.json"))),
                        follow_redirects=False)
    csrf = re.search(r'name="csrf" value="([^"]+)"', client.get("/login").text).group(1)
    client.post("/login", data={"password": password, "csrf": csrf})
    page = client.get("/login").text
    client.headers["X-CSRF-Token"] = re.search(r'"X-CSRF-Token": "([^"]+)"', page).group(1)
    return client


def test_players_cannot_finish_slot(tmp_path):
    goal = FakeGoal()
    client = web_client(tmp_path, PASSWORD, goal)
    assert client.post("/admin/goal", data={"slot_id": 2}).status_code == 404
    assert goal.calls == [] and "/admin/goal" not in client.get("/").text


def test_admin_page_lists_unfinished_slots_with_a_confirmed_button(tmp_path):
    client = web_client(tmp_path, ADMIN, FakeGoal())
    html = client.get("/admin").text
    assert 'id="goal-1"' in html and 'id="goal-2"' in html
    assert 'id="goal-3"' not in html                      # Link is already at goal
    assert html.count('hx-post="/admin/goal"') == 2 and "can't be undone" in html


def test_admin_marks_goal_and_the_row_shows_it(tmp_path):
    goal = FakeGoal()
    client = web_client(tmp_path, ADMIN, goal)
    r = client.post("/admin/goal", data={"slot_id": 2})
    assert goal.calls == [2] and r.status_code == 200
    assert 'class="chip-goal"' in r.text and "mark-goal" not in r.text


def test_failure_keeps_the_button_and_says_why(tmp_path):
    client = web_client(tmp_path, ADMIN, FakeGoal(GoalResult(False, "The room has no slot called X.")))
    r = client.post("/admin/goal", data={"slot_id": 2})
    assert "Not finished: The room has no slot called X." in r.text and "mark-goal" in r.text


def test_confirm_warns_when_a_slot_still_has_unchecked_locations(tmp_path):
    html = web_client(tmp_path, ADMIN, FakeGoal()).get("/admin").text
    assert "Frank_IRL still has 8 unchecked locations. Their items go out" in html   # 0 of 8 done
    assert "Ship_IRL still has 12 unchecked locations. Their items go out" in html
    done = web_client(tmp_path, ADMIN, FakeGoal()).post("/admin/goal", data={"slot_id": 2})
    assert "data-release" not in done.text   # a finished row has no button, so no warning
