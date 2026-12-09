from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    web_password: str | None
    web_secret_key: str | None
    ap_server_password: str | None
    manual_games: frozenset[str] | None
    web_port: int = 8080
    web_room_channel: int | None = None
    ap_web_base: str = "https://archipelago.gg"
    web_cookie_secure: bool = True
    web_admin_password: str | None = None
    site_url: str = "https://archipelago.shipsey.io"   # where /start sends everyone


def _get(env: Mapping[str, str], key: str) -> str | None:
    value = env.get(key)
    if value is None or not value.strip():
        return None
    return value


def _parse_manual_games(raw: str | None) -> frozenset[str] | None:
    if raw is None:
        return None
    games = frozenset(g.strip() for g in raw.split(",") if g.strip())
    return games or None


def load_config(env: Mapping[str, str] | None = None) -> Config:
    if env is None:
        env = os.environ
    port = _get(env, "WEB_PORT")
    room = _get(env, "WEB_ROOM_CHANNEL")
    return Config(
        web_password=_get(env, "WEB_PASSWORD"),
        web_secret_key=_get(env, "WEB_SECRET_KEY"),
        ap_server_password=_get(env, "AP_SERVER_PASSWORD"),
        manual_games=_parse_manual_games(_get(env, "MANUAL_GAMES")),
        web_port=int(port) if port is not None else 8080,
        web_room_channel=int(room) if room is not None else None,
        ap_web_base=_get(env, "AP_WEB_BASE") or "https://archipelago.gg",
        web_cookie_secure=_parse_bool(_get(env, "WEB_COOKIE_SECURE"), default=True),
        web_admin_password=_get(env, "WEB_ADMIN_PASSWORD"),
        site_url=(_get(env, "SITE_URL") or "https://archipelago.shipsey.io").rstrip("/"),
    )


def _parse_bool(raw: str | None, *, default: bool) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() not in ("0", "false", "no")


def is_manual_game(game: str, manual_games: frozenset[str] | None) -> bool:
    if manual_games is not None:
        return game in manual_games
    return game.startswith("Manual_") or game.endswith(" Manual")
