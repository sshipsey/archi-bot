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
