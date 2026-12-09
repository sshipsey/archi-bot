from __future__ import annotations

import re

from fastapi.testclient import TestClient

from bot.config import Config
from bot.room import RoomHandle, select_web_room
from bot.web.app import create_app


def make_cfg(password="hunter2", secret="s3cret", cookie_secure=False):
    # TestClient talks plain http, so tests use non-Secure cookies unless checking the flag.
    return Config(web_password=password, web_secret_key=secret,
                  ap_server_password=None, manual_games=None, web_cookie_secure=cookie_secure)


def test_session_cookie_secure_flag():
    # GET /login stores the CSRF token, so it sets the session cookie.
    secure = make_client(make_cfg(cookie_secure=True)).get("/login").headers["set-cookie"].lower()
    plain = make_client(make_cfg()).get("/login").headers["set-cookie"].lower()
    assert "; secure" in secure
    assert "; secure" not in plain


def make_client(cfg=None):
    app = create_app(cfg or make_cfg(), lambda: None)
    return TestClient(app, follow_redirects=False)


def csrf_from(client):
    html = client.get("/login").text
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def login(client, password="hunter2"):
    return client.post("/login", data={"password": password, "csrf": csrf_from(client)})


def test_unauthenticated_redirects_to_login():
    r = make_client().get("/")
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_htmx_unauthenticated_gets_hx_redirect():
    r = make_client().get("/", headers={"HX-Request": "true"})
    assert r.status_code == 200
    assert r.headers["HX-Redirect"] == "/login"


def test_login_success_sets_cookie():
    c = make_client()
    r = login(c)
    assert r.status_code == 303
    assert r.headers["location"] == "/"
    assert "httponly" in r.headers["set-cookie"].lower()
    home = c.get("/")
    assert home.status_code == 200


def test_login_wrong_password():
    c = make_client()
    r = login(c, "nope")
    assert r.status_code == 200
    assert "Wrong password" in r.text
    assert c.get("/").status_code == 303


def test_login_rate_limited():
    c = make_client()
    for _ in range(5):
        assert login(c, "nope").status_code == 200
    r = login(c, "hunter2")
    assert r.status_code == 429
    assert "Too many tries. Wait a minute, then try again." in r.text


def test_login_requires_csrf():
    c = make_client()
    c.get("/login")
    r = c.post("/login", data={"password": "hunter2"})
    assert r.status_code == 303
    assert r.headers["location"] == "/login?expired=1"
    assert c.get("/").status_code == 303
    assert "Your session expired. Log in again." in c.get("/login?expired=1").text


def test_post_requires_csrf():
    c = make_client()
    login(c)
    r = c.post("/logout")
    assert r.status_code == 303 and r.headers["location"] == "/login?expired=1"
    assert c.get("/").status_code == 200  # still logged in: the logout didn't happen
    r = c.post("/logout", headers={"HX-Request": "true"})
    assert r.status_code == 403 and r.headers["HX-Redirect"] == "/login?expired=1"


def test_logout_with_csrf_header_clears_session():
    c = make_client()
    login(c)
    token = re.search(r'X-CSRF-Token": "([^"]+)"', c.get("/login").text).group(1)
    r = c.post("/logout", headers={"X-CSRF-Token": token})
    assert r.status_code == 303
    assert r.headers["location"] == "/login"
    assert c.get("/").status_code == 303


def test_no_web_password_configured():
    c = make_client(make_cfg(password=None))
    for path in ("/", "/login", "/static/style.css"):
        r = c.get(path)
        assert r.status_code == 503
        assert "WEB_PASSWORD is not set" in r.text
    assert c.post("/login", data={"password": "x"}).status_code == 503


def test_missing_secret_key_generates_random_key():
    c = make_client(make_cfg(secret=None))
    assert login(c).status_code == 303
    assert c.get("/").status_code == 200


def test_static_served():
    r = make_client().get("/static/htmx.min.js")
    assert r.status_code == 200


def test_select_web_room():
    a = RoomHandle(1, None, None, None, [])
    b = RoomHandle(2, None, None, None, [])
    assert select_web_room({1: a, 2: b}, 2) is b
    assert select_web_room({1: a}, 2) is None
    assert select_web_room({1: a}, None) is a
    assert select_web_room({1: a, 2: b}, None) is None
    assert select_web_room({}, None) is None
