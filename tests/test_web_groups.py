import json
import re

from fastapi.testclient import TestClient

from bot.config import Config
from bot.web.app import create_app
from bot.web.groups import Group, GroupStore
from tests.test_web_routes import PASSWORD, make_room

ADMIN = "correct horse"


def test_store_round_trip_per_room(tmp_path):
    store = GroupStore(str(tmp_path / "data" / "groups.json"))
    assert store.load("room") == []
    store.save("room", [Group("Frank", ("Frank_IRL",))])
    store.save("other", [Group("Ann", ("Ann_1",))])
    assert store.load("room") == [Group("Frank", ("Frank_IRL",))]
    assert json.loads((tmp_path / "data" / "groups.json").read_text())["room"] == [
        {"name": "Frank", "slots": ["Frank_IRL"], "discord": []}]
    store.save("room", [])
    assert store.load("room") == [] and store.load("other") == [Group("Ann", ("Ann_1",))]


def test_store_survives_a_broken_file(tmp_path):
    path = tmp_path / "groups.json"
    path.write_text("{not json")
    assert GroupStore(str(path)).load("room") == []


def client_for(tmp_path, password, admin_password=ADMIN):
    cfg = Config(web_password=PASSWORD, web_secret_key="s3cret", ap_server_password=None,
                 manual_games=None, web_cookie_secure=False, web_admin_password=admin_password)
    store = GroupStore(str(tmp_path / "groups.json"))
    client = TestClient(create_app(cfg, lambda: make_room(), store), follow_redirects=False)
    csrf = re.search(r'name="csrf" value="([^"]+)"', client.get("/login").text).group(1)
    r = client.post("/login", data={"password": password, "csrf": csrf})
    page = client.get("/login").text
    client.csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    client.login_status = r.status_code
    return client, store


def test_player_password_cannot_reach_admin(tmp_path):
    client, _ = client_for(tmp_path, PASSWORD)
    assert client.login_status == 303
    assert client.get("/admin").status_code == 404
    assert client.post("/admin", data={"csrf": client.csrf}).status_code == 404
    assert "/admin" not in client.get("/").text


def test_admin_password_logs_in_and_sees_admin(tmp_path):
    client, _ = client_for(tmp_path, ADMIN)
    assert client.login_status == 303
    assert 'href="/admin"' in client.get("/").text
    page = client.get("/admin")
    assert page.status_code == 200
    assert page.text.count('name="slot"') == 3


def test_admin_password_unset_is_not_a_login(tmp_path):
    client, _ = client_for(tmp_path, "", admin_password=None)
    assert client.login_status == 200  # re-rendered login form


def test_saving_groups_updates_the_overview(tmp_path):
    client, store = client_for(tmp_path, ADMIN)
    assert "group-title" not in client.get("/").text  # no groups: one plain list
    r = client.post("/admin", data={"csrf": client.csrf,
                                    "slot": ["Ship_IRL", "Frank_IRL", "Link", "Hacker_Slot"],
                                    "player": ["Steve", "Frank", "", "Mallory"]})
    assert r.status_code == 303 and r.headers["location"] == "/admin?saved=1"
    assert store.load("room") == [Group("Frank", ("Frank_IRL",)), Group("Steve", ("Ship_IRL",))]
    html = client.get("/").text
    assert html.index(">Frank<") < html.index(">Steve<") < html.index(">Everyone else<")
    assert 'value="Steve"' in client.get("/admin?saved=1").text


def test_admin_save_requires_csrf(tmp_path):
    client, store = client_for(tmp_path, ADMIN)
    r = client.post("/admin", data={"slot": ["Link"], "player": ["X"]})
    assert r.status_code == 303 and "expired" in r.headers["location"]
    assert store.load("room") == []


from bot.discord_members import Member, MembersUnavailable  # noqa: E402

AMY = Member("111", "Amy", "amy", "https://cdn.discordapp.com/embed/avatars/1.png")
BOB = Member("222", "Bob", "bob_b", "https://cdn.discordapp.com/embed/avatars/2.png")


class FakeMembers:
    def __init__(self, members=(AMY, BOB), error=None):
        self.members, self.error = list(members), error

    async def for_channel(self, channel_id):
        if self.error:
            raise MembersUnavailable(self.error)
        return self.members


def discord_client(tmp_path, members):
    cfg = Config(web_password=PASSWORD, web_secret_key="s3cret", ap_server_password=None,
                 manual_games=None, web_cookie_secure=False, web_admin_password=ADMIN)
    store = GroupStore(str(tmp_path / "groups.json"))
    store.save("room", [Group("Steve", ("Ship_IRL",)), Group("Shared", ("Link",))])
    client = TestClient(create_app(cfg, lambda: make_room(), store, members), follow_redirects=False)
    csrf = re.search(r'name="csrf" value="([^"]+)"', client.get("/login").text).group(1)
    client.post("/login", data={"password": ADMIN, "csrf": csrf})
    client.csrf = re.search(r'name="csrf" value="([^"]+)"', client.get("/login").text).group(1)
    return client, store


def test_linking_discord_members_shows_them_on_the_room_page(tmp_path):
    client, store = discord_client(tmp_path, FakeMembers())
    assert "Add a Discord member" in client.get("/admin").text
    client.post("/admin/discord", data={"csrf": client.csrf, "add-0": "111", "add-1": "222"})
    client.post("/admin/discord", data={"csrf": client.csrf, "add-1": "111"})
    assert [g.discord for g in store.load("room")] == [("111",), ("222", "111")]
    html = client.get("/").text
    assert AMY.avatar_url in html and BOB.avatar_url in html
    assert "Bob, Amy" in html  # the shared group lists both, in the order linked
    # Unknown IDs aren't accepted; removing works.
    client.post("/admin/discord", data={"csrf": client.csrf, "add-0": "999", "remove-1": "222"})
    assert [g.discord for g in store.load("room")] == [("111",), ("111",)]


def test_slot_groups_keep_their_discord_links_when_resaved(tmp_path):
    client, store = discord_client(tmp_path, FakeMembers())
    client.post("/admin/discord", data={"csrf": client.csrf, "add-0": "111"})
    client.post("/admin", data={"csrf": client.csrf, "slot": ["Ship_IRL", "Frank_IRL"],
                                "player": ["Steve", "Steve"]})
    assert store.load("room") == [Group("Steve", ("Frank_IRL", "Ship_IRL"), ("111",))]


def test_member_problems_show_on_admin_and_dont_break_the_room_page(tmp_path):
    client, store = discord_client(tmp_path, FakeMembers(error="Switch on Server Members Intent"))
    store.save("room", [Group("Steve", ("Ship_IRL",), ("111",))])
    assert "Switch on Server Members Intent" in client.get("/admin").text
    r = client.get("/")
    assert r.status_code == 200 and "cdn.discordapp.com" not in r.text


def test_named_groups_get_a_this_is_me_pin_but_everyone_else_does_not(tmp_path):
    client, store = client_for(tmp_path, PASSWORD)
    assert 'class="pin-me"' not in client.get("/").text   # no groups: one flat list, nothing to pin
    store.save("room", [Group("Frank", ("Frank_IRL",))])
    html = client.get("/").text
    assert html.count('class="pin-me"') == 1 and 'data-group="Frank"' in html
    assert 'data-group="Everyone else"' not in html
