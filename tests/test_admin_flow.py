import asyncio
from datetime import datetime

import pytest
from websockets.exceptions import ConnectionClosedError

from bot.admin import AdminSender, ReleaseResult
from tests.fakes import FakeServer, FakeTracker, FakeWatcher, chat
from tests.test_admin_validation import NAMES, make_state

PLAYERS = {1: "Ship_IRL", 2: "Frank_IRL", 3: "Link", 9: "Watcher"}
T_1402 = datetime(2026, 12, 8, 14, 2).timestamp()
SENT_SQUAT = ReleaseResult(True, "Sent 335x1 Squat for Ship_IRL.")


def setup(server=None, password="pw", state="default", **kw):
    watcher = FakeWatcher(PLAYERS, NAMES, own_slot=9,
                          script=server if server is not None else FakeServer())
    tracker = FakeTracker(make_state() if state == "default" else state)
    sender = AdminSender(watcher, tracker, password, None, **kw)
    return watcher, tracker, sender


async def test_happy_path():
    w, t, s = setup()
    res = await s.release_manual_location(1, 187641003)
    assert w.said == ["!admin login pw", "!admin /send_location Ship_IRL 187641003", "!admin logout"]
    assert res == SENT_SQUAT
    assert t.released == [(1, 187641003)]
    assert s.last_error is None


async def test_success_clears_previous_error():
    w, t, s = setup(server=FakeServer(password="other"))
    await s.release_manual_location(1, 187641003)
    assert s.last_error is not None
    w.script = FakeServer(password="pw")
    assert await s.release_manual_location(1, 187641003) == SENT_SQUAT
    assert s.last_error is None


async def test_wrong_password():
    w, t, s = setup(server=FakeServer(password="other"), clock=lambda: 123.0)
    res = await s.release_manual_location(1, 187641003)
    assert res == ReleaseResult(False, "Server password rejected (Password incorrect).")
    assert w.said == ["!admin login pw"]
    assert s.last_error == ("Server password rejected (Password incorrect).", 123.0)
    assert t.released == []


async def test_admin_disabled():
    w, t, s = setup(server=FakeServer(password=None))
    res = await s.release_manual_location(1, 187641003)
    assert res == ReleaseResult(False, "Remote administration is disabled on this room (no server password).")
    assert w.said == ["!admin login pw"]
    assert s.last_error[0] == res.message


async def test_no_password_configured():
    w, t, s = setup(password=None)
    res = await s.release_manual_location(1, 187641003)
    assert res == ReleaseResult(False, "AP_SERVER_PASSWORD is not set.")
    assert w.said == []
    assert s.last_error[0] == "AP_SERVER_PASSWORD is not set."


async def test_session_taken_mid_release():
    w, t, s = setup(server=FakeServer(steal_on_send=True))
    res = await s.release_manual_location(1, 187641003)
    assert res == ReleaseResult(False, "Admin session was taken by someone else during the release; nothing was sent.")
    assert w.said.count("!admin /send_location Ship_IRL 187641003") == 1
    assert w.said[-1] == "!admin logout"
    assert t.released == []
    assert s.last_error[0] == res.message


async def test_other_admin_result_passed_through():
    w, t, s = setup(server=FakeServer(send_reply="Could not find player Ship_IRL to collect for"))
    res = await s.release_manual_location(1, 187641003)
    assert res == ReleaseResult(False, "Could not find player Ship_IRL to collect for")
    assert w.said[-1] == "!admin logout"
    assert t.released == []


async def test_confirmation_timeout():
    w, t, s = setup(server=FakeServer(send_ok=False), confirm_timeout=0.05)
    res = await s.release_manual_location(1, 187641003)
    assert res == ReleaseResult(False, "No confirmation from the server within 10s — check the room before retrying.")
    assert w.said[-1] == "!admin logout"
    assert t.released == []


async def test_login_reply_timeout():
    w, t, s = setup(server=lambda w, text: [], reply_timeout=0.05)
    res = await s.release_manual_location(1, 187641003)
    assert res == ReleaseResult(False, "No confirmation from the server within 10s — check the room before retrying.")
    assert w.said == ["!admin login pw", "!admin logout"]
    assert t.released == []
    assert s.last_error[0] == res.message


async def test_itemsend_for_other_location_is_not_confirmation():
    def script(w, text):
        out = FakeServer()(w, text)
        for pkt in out:
            if pkt["type"] == "ItemSend":
                pkt["item"]["location"] = 187641004
        return out

    w, t, s = setup(server=script, confirm_timeout=0.05)
    res = await s.release_manual_location(1, 187641003)
    assert not res.ok
    assert t.released == []


async def test_human_admin_blocks():
    w, t, s = setup(clock=lambda: T_1402)
    s.on_print_json(chat(2, "!admin login ****"))
    res = await s.release_manual_location(1, 187641003)
    assert res == ReleaseResult(False, "Frank_IRL is logged in as admin (since 14:02). Ask them to run `!admin logout`.")
    assert w.said == []
    assert s.human_admin == ("Frank_IRL", T_1402)
    assert s.last_error is None


@pytest.mark.parametrize("clear_pkt", [
    chat(2, "!admin logout"),
    {"cmd": "PrintJSON", "type": "Part", "data": [{"text": "Frank_IRL left"}], "slot": 2},
], ids=["logout", "part"])
async def test_human_unblocks(clear_pkt):
    w, t, s = setup()
    s.on_print_json(chat(2, "!admin login ****"))
    s.on_print_json(clear_pkt)
    assert s.human_admin is None
    assert await s.release_manual_location(1, 187641003) == SENT_SQUAT


async def test_logout_from_other_slot_does_not_unblock():
    w, t, s = setup()
    s.on_print_json(chat(2, "!admin login ****"))
    s.on_print_json(chat(3, "!admin logout"))
    s.on_print_json({"cmd": "PrintJSON", "type": "Part", "data": [], "slot": 3})
    assert s.human_admin[0] == "Frank_IRL"


async def test_reconnect_clears_stale_human_admin():
    w, t, s = setup()
    s.on_print_json(chat(2, "!admin login ****"))
    assert s.human_admin is not None
    w.emit_connected()  # room slept and woke: every admin session ended, no Part was seen
    assert s.human_admin is None
    assert await s.release_manual_location(1, 187641003) == SENT_SQUAT


async def test_human_admin_refusal_shows_date_when_not_today():
    yesterday = datetime(2026, 12, 7, 14, 2).timestamp()
    now = datetime(2026, 12, 8, 9, 30).timestamp()
    times = iter([yesterday])
    w, t, s = setup(clock=lambda: next(times, now))
    s.on_print_json(chat(2, "!admin login ****"))
    res = await s.release_manual_location(1, 187641003)
    assert res == ReleaseResult(
        False, "Frank_IRL is logged in as admin (since 2026-12-07 14:02). Ask them to run `!admin logout`.")


async def test_own_login_echo_ignored():
    w, t, s = setup()
    assert await s.release_manual_location(1, 187641003) == SENT_SQUAT
    assert s.human_admin is None


async def test_own_slot_login_outside_release_window_counts():
    w, t, s = setup(clock=lambda: T_1402)
    s.on_print_json(chat(9, "!admin login ****"))
    assert s.human_admin == ("Watcher", T_1402)


async def test_not_connected():
    w, t, s = setup()
    w.connected = False
    res = await s.release_manual_location(1, 187641003)
    assert res == ReleaseResult(False, "Bot is not connected to the room.")
    assert w.said == []
    assert s.last_error is None


@pytest.mark.parametrize("err", [ConnectionError("gone"), ConnectionClosedError(None, None)],
                         ids=["ConnectionError", "ConnectionClosed"])
async def test_say_failure_reports_not_connected_and_releases_lock(err):
    w, t, s = setup()
    w.say_error = err
    res = await s.release_manual_location(1, 187641003)
    assert res == ReleaseResult(False, "Bot is not connected to the room.")
    assert t.released == []
    w.say_error = None
    assert await asyncio.wait_for(s.release_manual_location(1, 187641003), 1) == SENT_SQUAT


async def test_tracker_not_loaded():
    w, t, s = setup(state=None)
    res = await s.release_manual_location(1, 187641003)
    assert res == ReleaseResult(False, "Tracker data not loaded yet — try again in a moment.")
    assert w.said == []


async def test_plan_refusal_passed_through():
    w, t, s = setup()
    res = await s.release_manual_location(3, 1)
    assert res == ReleaseResult(False, "Link is not a manual slot.")
    assert w.said == []
    assert s.last_error is None


async def test_concurrent_release_same_location_sends_once():
    w, t, s = setup()
    results = await asyncio.gather(s.release_manual_location(1, 187641003),
                                   s.release_manual_location(1, 187641003))
    assert sorted(results, key=lambda r: not r.ok) == [
        SENT_SQUAT, ReleaseResult(False, "335x1 Squat is already checked for Ship_IRL.")]
    assert sum(text.startswith("!admin /send_location") for text in w.said) == 1


async def test_release_slot_sends_one_release_for_that_slot_and_logs_out():
    w, t, s = setup()
    res = await s.release_slot(2)
    assert w.said == ["!admin login pw", "!admin /release Frank_IRL", "!admin logout"]
    assert res == ReleaseResult(True, "Released everything left in Frank_IRL.")
    assert s.last_error is None


async def test_release_slot_failures_send_nothing():
    w, t, s = setup(server=FakeServer(password="other"))
    assert not (await s.release_slot(2)).ok and w.said == ["!admin login pw"]
    w, t, s = setup()
    assert (await s.release_slot(99)).message == "Unknown slot 99."
    w.connected = False
    assert (await s.release_slot(2)).message == "Bot is not connected to the room."
    assert w.said == []


async def test_release_slot_will_not_run_while_a_human_is_admin():
    w, t, s = setup()
    s.human_admin = ("Steve", T_1402)
    res = await s.release_slot(2)
    assert not res.ok and "Steve is logged in as admin" in res.message and w.said == []
