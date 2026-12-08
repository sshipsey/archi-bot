from __future__ import annotations

import pytest

from bot.config import is_manual_game, load_config


def test_defaults():
    c = load_config({})
    assert c.web_port == 8080 and c.ap_web_base == "https://archipelago.gg"
    assert c.manual_games is None and c.ap_server_password is None


def test_manual_games_parsed_and_trimmed():
    c = load_config({"MANUAL_GAMES": "Ship IRL Manual, Frank IRL Manual ,"})
    assert c.manual_games == frozenset({"Ship IRL Manual", "Frank IRL Manual"})


def test_blank_env_is_none():
    assert load_config({"AP_SERVER_PASSWORD": ""}).ap_server_password is None


def test_numeric_env_parsed_as_int():
    c = load_config({"WEB_PORT": "9000", "WEB_ROOM_CHANNEL": "123456"})
    assert c.web_port == 9000 and c.web_room_channel == 123456


def test_cookie_secure_defaults_true():
    assert load_config({}).web_cookie_secure is True


@pytest.mark.parametrize("raw,expected", [
    ("0", False), ("false", False), ("No", False), ("1", True), ("true", True), ("", True)])
def test_cookie_secure_parsed(raw, expected):
    assert load_config({"WEB_COOKIE_SECURE": raw}).web_cookie_secure is expected


@pytest.mark.parametrize("game,expected", [
    ("Ship IRL Manual", True), ("Manual_Pokemon_Someone", True),
    ("A Link to the Past", False), ("Manually", False)])
def test_is_manual_fallback(game, expected):
    assert is_manual_game(game, None) is expected


def test_is_manual_explicit_list_overrides_fallback():
    games = frozenset({"Ship IRL Manual"})
    assert is_manual_game("Ship IRL Manual", games)
    assert not is_manual_game("Frank IRL Manual", games)
