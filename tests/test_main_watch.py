import asyncio
from unittest.mock import patch

import pytest

from bot import main
from bot.config import Config


def test_parse_watch_target_room_link():
    assert main.parse_watch_target("https://archipelago.gg/room/AbC123", None) == {"room_id": "AbC123"}


def test_parse_watch_target_host_and_port():
    assert main.parse_watch_target("ap.example.com", 38281) == {
        "server": "ap.example.com", "port": 38281}


def test_parse_watch_target_host_without_port():
    with pytest.raises(ValueError, match="Give a port, or an archipelago.gg room link"):
        main.parse_watch_target("some.host", None)


def _conf():
    return Config(web_password="pw", web_secret_key="k", ap_server_password=None,
                  manual_games=None)


async def _noop(*a, **k):
    return None


def test_start_room_link_mode_builds_tracker_and_admin():
    async def go():
        with patch("bot.tracker.TrackerClient.run", _noop), patch("bot.ap_client.APWatcher.run", _noop):
            handle = main.start_room(7, {"room_id": "AbC123", "slot": "Bob", "password": None}, _conf())
            try:
                assert handle.tracker is not None
                assert handle.admin is not None
                assert handle.watcher.host == "archipelago.gg"
                assert handle.watcher.port_resolver == handle.tracker.current_port
                assert len(handle.tasks) == 2
            finally:
                await asyncio.gather(*handle.tasks)
                main.rooms.pop(7, None)
    asyncio.run(go())


def test_start_room_host_mode_has_no_tracker():
    async def go():
        with patch("bot.ap_client.APWatcher.run", _noop):
            handle = main.start_room(8, {"server": "h", "port": 1, "slot": "Bob", "password": None}, _conf())
            try:
                assert handle.tracker is None and handle.admin is None
                assert (handle.watcher.host, handle.watcher.port) == ("h", 1)
            finally:
                await asyncio.gather(*handle.tasks)
                main.rooms.pop(8, None)
    asyncio.run(go())


def test_web_server_builds_offline():
    server = main.build_web_server(_conf())
    assert server.config.port == 8080 and server.config.host == "127.0.0.1"


def test_parse_watch_target_bare_host_with_port_is_host_mode():
    assert main.parse_watch_target("localhost", 25565) == {"server": "localhost", "port": 25565}


def test_parse_watch_target_bare_id_without_port_is_room_mode():
    assert main.parse_watch_target("AbC-12_x", None) == {"room_id": "AbC-12_x"}


def test_parse_watch_target_url_with_port_is_room_mode():
    assert main.parse_watch_target("https://archipelago.gg/room/AbC123", 1234) == {"room_id": "AbC123"}


class _FakeClient:
    def __init__(self):
        self.finished = False
        self.closed = False

    async def start(self, token):
        await asyncio.sleep(0.05)
        self.finished = True

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        self.closed = True


class _Web:
    def __init__(self, exc):
        self.exc = exc

    async def serve(self):
        if self.exc:
            raise self.exc


@pytest.mark.parametrize("exc", [RuntimeError("boom"), SystemExit(1), None])
def test_web_failure_is_logged_and_discord_keeps_running(exc, caplog):
    fake = _FakeClient()

    async def go():
        with patch.object(main, "client", fake):
            await main.run_bot("tok", _Web(exc))
    with caplog.at_level("ERROR", logger="bot"):
        asyncio.run(go())
    assert fake.finished and fake.closed
    assert any("Web server" in r.message for r in caplog.records)


def _interaction(**perms):
    from types import SimpleNamespace
    import discord
    return SimpleNamespace(channel_id=42, app_permissions=discord.Permissions(**perms))


def _post_problem(interaction, channel=None, error=None):
    from unittest.mock import AsyncMock
    fetch = AsyncMock(side_effect=error) if error else AsyncMock(return_value=channel)
    with patch.object(main.client, "fetch_channel", fetch):
        return asyncio.run(main.post_problem(interaction))


ALL = dict(view_channel=True, send_messages=True, send_messages_in_threads=True, attach_files=True)


def test_post_problem_none_when_the_bot_can_post():
    assert _post_problem(_interaction(**ALL), channel=object()) is None


def test_post_problem_when_the_bot_cannot_see_the_channel():
    from unittest.mock import Mock
    import discord
    forbidden = discord.Forbidden(Mock(status=403, reason="Forbidden"), {"code": 50001, "message": "Missing Access"})
    assert _post_problem(_interaction(**ALL), error=forbidden) == main.CANT_SEE_CHANNEL


def test_post_problem_names_missing_permissions():
    msg = _post_problem(_interaction(view_channel=True), channel=object())
    assert "**Send Messages**" in msg and "**Attach Files**" in msg
    assert "View Channel" not in msg


def test_post_problem_threads_need_send_in_threads():
    from unittest.mock import MagicMock
    import discord
    thread = MagicMock(spec=discord.Thread)
    perms = dict(ALL, send_messages_in_threads=False)
    assert "Send Messages in Threads" in _post_problem(_interaction(**perms), channel=thread)
    perms = dict(ALL, send_messages=False)
    assert _post_problem(_interaction(**perms), channel=thread) is None
