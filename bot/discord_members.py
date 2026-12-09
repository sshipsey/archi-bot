"""Discord members of the watched room's server: display names and avatar URLs.

Members come from Discord's REST API (list guild members), not the gateway, so the bot's
connection never depends on the privileged Server Members Intent. The intent still has to
be switched on in the Developer Portal for the list call to be allowed; until it is, callers
get MembersUnavailable with a message saying so.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass

import discord

log = logging.getLogger(__name__)

CDN = "https://cdn.discordapp.com"
CACHE_SECS = 600
FETCH_TIMEOUT_SECS = 5
INTENT_OFF = ("Discord won't share the member list yet. In the Developer Portal, open the bot's "
              "Bot page and switch on Server Members Intent (no restart needed).")
NO_SERVER = ("The watched channel isn't in a server the bot can see. Run /watch again in a "
             "channel of your Discord server.")
FETCH_FAILED = "Couldn't load Discord members just now. Reload to try again."


class MembersUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Member:
    id: str
    name: str        # what the server shows: nickname, else display name, else username
    username: str
    avatar_url: str


def member_from_api(guild_id: int, data: dict) -> Member | None:
    """A Member from Discord's guild member JSON; None for bots."""
    user = data.get("user") or {}
    if user.get("bot") or "id" not in user:
        return None
    uid = str(user["id"])
    if data.get("avatar"):
        avatar = f"{CDN}/guilds/{guild_id}/users/{uid}/avatars/{data['avatar']}.png?size=64"
    elif user.get("avatar"):
        avatar = f"{CDN}/avatars/{uid}/{user['avatar']}.png?size=64"
    else:
        avatar = f"{CDN}/embed/avatars/{(int(uid) >> 22) % 6}.png"
    username = user.get("username", uid)
    name = data.get("nick") or user.get("global_name") or username
    return Member(uid, name, username, avatar)


class MemberDirectory:
    def __init__(self, client: discord.Client, cache_secs: float = CACHE_SECS):
        self.client = client
        self.cache_secs = cache_secs
        self._cache: dict[int, tuple[float, list[Member]]] = {}
        self._lock = asyncio.Lock()

    async def _guild_id(self, channel_id: int) -> int:
        channel = self.client.get_channel(channel_id)
        if channel is None:
            try:
                channel = await self.client.fetch_channel(channel_id)
            except (discord.Forbidden, discord.NotFound):
                raise MembersUnavailable(NO_SERVER) from None
        guild = getattr(channel, "guild", None)
        if guild is None:
            raise MembersUnavailable(NO_SERVER)
        return guild.id

    async def _fetch(self, guild_id: int) -> list[Member]:
        members, after = [], None
        while True:
            try:
                page = await self.client.http.get_members(guild_id, 1000, after)
            except discord.Forbidden:
                raise MembersUnavailable(INTENT_OFF) from None
            members += [m for m in (member_from_api(guild_id, d) for d in page) if m]
            if len(page) < 1000:
                break
            after = int(page[-1]["user"]["id"])
        members.sort(key=lambda m: m.name.lower())
        return members

    async def for_channel(self, channel_id: int) -> list[Member]:
        """The members of the server holding channel_id, at most CACHE_SECS old.

        A failed refresh falls back to the last list, so a Discord hiccup doesn't blank
        the page; with nothing cached, it raises MembersUnavailable.
        """
        async with self._lock:
            guild_id = await self._guild_id(channel_id)
            cached = self._cache.get(guild_id)
            if cached and time.monotonic() - cached[0] < self.cache_secs:
                return cached[1]
            try:
                members = await asyncio.wait_for(self._fetch(guild_id), FETCH_TIMEOUT_SECS)
            except MembersUnavailable:
                if cached:
                    return cached[1]
                raise
            except Exception:
                log.exception("fetching members of guild %s failed", guild_id)
                if cached:
                    return cached[1]
                raise MembersUnavailable(FETCH_FAILED) from None
            self._cache[guild_id] = (time.monotonic(), members)
            return members
