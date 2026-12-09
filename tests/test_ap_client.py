import json

import pytest
import websockets

from bot.ap_client import APWatcher


class FakeWS:
    def __init__(self):
        self.sent = []

    async def send(self, data):
        self.sent.append(json.loads(data))


def make_watcher(port_resolver=None):
    events = []

    async def on_event(kind, payload):
        events.append((kind, payload))

    w = APWatcher("host", 1, "Slot", None, on_event, port_resolver=port_resolver)
    w.events = events
    return w


CONNECTED = {"cmd": "Connected", "slot": 4, "players": [], "slot_info": {}}


async def test_listener_receives_print_json():
    w = make_watcher()
    got = []
    w.add_listener(got.append)
    pkt = {"cmd": "PrintJSON", "type": "Chat", "slot": 2, "message": "hi", "data": []}
    await w._handle(pkt)
    assert got == [pkt]


async def test_listener_exception_does_not_break_handling():
    w = make_watcher()

    def boom(_):
        raise RuntimeError("x")

    got = []
    w.add_listener(boom)
    w.add_listener(got.append)
    await w._handle({"cmd": "PrintJSON", "type": "Chat", "data": []})
    assert len(got) == 1


async def test_connected_sets_own_slot():
    w = make_watcher()
    assert w.own_slot is None
    await w._handle(CONNECTED)
    assert w.own_slot == 4


async def test_connect_listener_called_on_every_connected():
    w = make_watcher()
    calls = []
    w.add_connect_listener(lambda: calls.append(1))
    await w._handle(CONNECTED)
    await w._handle(CONNECTED)
    assert calls == [1, 1]


async def test_say_sends_packet():
    w = make_watcher()
    w.ws = FakeWS()
    assert not w.connected
    await w._handle(CONNECTED)
    assert w.connected
    await w.say("!admin logout")
    assert w.ws.sent == [[{"cmd": "Say", "text": "!admin logout"}]]


async def test_say_when_disconnected_raises():
    w = make_watcher()
    with pytest.raises(ConnectionError):
        await w.say("hi")
    w.ws = FakeWS()  # socket open but Connected not yet received
    with pytest.raises(ConnectionError):
        await w.say("hi")


async def test_itemsend_without_release_does_not_announce():
    w = make_watcher()
    for _ in range(2):
        await w._handle({"cmd": "PrintJSON", "type": "ItemSend",
                         "item": {"player": 1}, "data": []})
    assert w._pending == {}
    assert not [e for e in w.events if e[0] == "completed"]


async def _backoffs(monkeypatch, w, n=8):
    """Delays slept between n failed connection attempts."""
    async def fail():
        raise OSError("down")

    sleeps = []

    async def fake_sleep(delay):
        sleeps.append(delay)
        if len(sleeps) >= n:
            w._stop = True

    monkeypatch.setattr(w, "_connect_once", fail)
    monkeypatch.setattr("bot.ap_client.asyncio.sleep", fake_sleep)
    await w.run()
    return sleeps


async def _resolver():
    return 1


async def test_backoff_capped_at_60s_in_room_link_mode(monkeypatch):
    sleeps = await _backoffs(monkeypatch, make_watcher(port_resolver=_resolver))
    assert sleeps == [5, 10, 20, 40, 60, 60, 60, 60]


async def test_backoff_grows_to_300s_in_host_port_mode(monkeypatch):
    sleeps = await _backoffs(monkeypatch, make_watcher())
    assert sleeps == [5, 10, 20, 40, 80, 160, 300, 300]


async def test_reconnect_resolves_port_each_time(monkeypatch):
    ports = iter([1111, 2222])

    async def resolver():
        return next(ports)

    urls = []

    async def fake_connect(url, **kw):
        urls.append(url)
        raise OSError("nope")

    monkeypatch.setattr(websockets, "connect", fake_connect)
    w = make_watcher(port_resolver=resolver)
    for _ in range(2):
        with pytest.raises(ConnectionError):
            await w._connect_once()
    assert [u.rsplit(":", 1)[1] for u in urls] == ["1111", "1111", "2222", "2222"]
    assert w.port == 2222


def make_failing_watcher():
    async def on_event(kind, payload):
        raise RuntimeError("403 Forbidden (error code: 50001): Missing Access")

    return APWatcher("host", 1, "Slot", None, on_event)


async def test_failed_connected_post_keeps_the_connection(caplog):
    w = make_failing_watcher()
    with caplog.at_level("ERROR", logger="ap_client"):
        await w._handle(CONNECTED)
    assert w._is_connected and w.own_slot == 4
    assert any("could not post status event" in r.getMessage() for r in caplog.records)


async def test_failed_announcement_is_logged_with_the_slot(caplog):
    w = make_failing_watcher()
    w.players[3] = "Alice"
    with caplog.at_level("ERROR", logger="ap_client"):
        await w._announce(3, [])
    msgs = [r.getMessage() for r in caplog.records]
    assert any("could not post completed event" in m and "Alice" in m and "Missing Access" in m
               for m in msgs)
