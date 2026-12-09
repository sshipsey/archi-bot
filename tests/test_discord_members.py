import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import discord
import pytest

from bot.discord_members import (INTENT_OFF, NO_SERVER, Member, MemberDirectory,
                                 MembersUnavailable, member_from_api)

GUILD = 353368812403294220


def api_member(uid, username, global_name=None, nick=None, avatar=None, guild_avatar=None, bot=False):
    return {"user": {"id": str(uid), "username": username, "global_name": global_name,
                     "avatar": avatar, "bot": bot}, "nick": nick, "avatar": guild_avatar}


def test_member_names_prefer_nick_then_display_name():
    assert member_from_api(GUILD, api_member(1, "frankie", "Frank", "Franky")).name == "Franky"
    assert member_from_api(GUILD, api_member(1, "frankie", "Frank")).name == "Frank"
    assert member_from_api(GUILD, api_member(1, "frankie")).name == "frankie"


def test_member_avatar_urls():
    uid = 175928847299117063
    assert member_from_api(GUILD, api_member(uid, "a", guild_avatar="g1", avatar="u1")).avatar_url == \
        f"https://cdn.discordapp.com/guilds/{GUILD}/users/{uid}/avatars/g1.png?size=64"
    assert member_from_api(GUILD, api_member(uid, "a", avatar="u1")).avatar_url == \
        f"https://cdn.discordapp.com/avatars/{uid}/u1.png?size=64"
    assert member_from_api(GUILD, api_member(uid, "a")).avatar_url == \
        f"https://cdn.discordapp.com/embed/avatars/{(uid >> 22) % 6}.png"


def test_bots_are_skipped():
    assert member_from_api(GUILD, api_member(1, "ship-archi", bot=True)) is None


class FakeHTTP:
    def __init__(self, pages=None, error=None):
        self.pages, self.error, self.calls = pages or [[]], error, 0

    async def get_members(self, guild_id, limit, after):
        self.calls += 1
        if self.error:
            raise self.error
        return self.pages[min(self.calls - 1, len(self.pages) - 1)]


def directory(http, channel=SimpleNamespace(guild=SimpleNamespace(id=GUILD)), cache_secs=600):
    client = SimpleNamespace(get_channel=lambda cid: channel, http=http)
    return MemberDirectory(client, cache_secs=cache_secs)


def test_lists_members_sorted_and_caches():
    http = FakeHTTP([[api_member(2, "zed"), api_member(1, "amy"), api_member(3, "bot", bot=True)]])
    d = directory(http)
    names = [m.name for m in asyncio.run(d.for_channel(5))]
    assert names == ["amy", "zed"]
    asyncio.run(d.for_channel(5))
    assert http.calls == 1


def test_intent_off_is_explained():
    forbidden = discord.Forbidden(Mock(status=403, reason="Forbidden"), {"code": 50001, "message": "Missing Access"})
    with pytest.raises(MembersUnavailable, match="Server Members Intent"):
        asyncio.run(directory(FakeHTTP(error=forbidden)).for_channel(5))
    assert "Server Members Intent" in INTENT_OFF


def test_channel_outside_a_server_is_explained():
    with pytest.raises(MembersUnavailable) as e:
        asyncio.run(directory(FakeHTTP(), channel=SimpleNamespace()).for_channel(5))
    assert str(e.value) == NO_SERVER


def test_failed_refresh_keeps_the_last_list():
    http = FakeHTTP([[api_member(1, "amy")]])
    d = directory(http, cache_secs=0)

    async def go():
        first = await d.for_channel(5)
        http.error = RuntimeError("discord down")
        return first, await d.for_channel(5)
    first, second = asyncio.run(go())
    assert first == second == [Member("1", "amy", "amy", second[0].avatar_url)]
