# Web UI with Manual-Check Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a password-protected web page to the Discord bot. It shows an archipelago.gg room overview and lets players release manual-slot locations through a tightly restricted `!admin /send_location`.

**Architecture:** One Python process. FastAPI and uvicorn run in the same asyncio loop as `discord.Client` and share each room's `APWatcher`. A `TrackerClient` polls the archipelago.gg tracker API. An `AdminSender` is the only code that writes admin commands: per release it does login → `/send_location <player> <location_id>` → confirm via `ItemSend` → logout.

**Tech Stack:** Python ≥3.10, discord.py, websockets, FastAPI, uvicorn, Jinja2, Starlette `SessionMiddleware` (itsdangerous), httpx, htmx (vendored), pytest + pytest-asyncio.

**Spec:** `docs/superpowers/specs/2026-12-08-web-ui-manual-release-design.md`

## Global Constraints

- Code must run on Python 3.10 (local dev) and 3.11 (Debian 12 VM). Use `from __future__ import annotations`.
- Only `bot/admin.py` may send a `Say` whose text starts with `!admin`. The web layer calls only `AdminSender.release_manual_location`. No generic command endpoint, and no `/release`.
- The admin command is built from integers plus the server's own player name: `/send_location <player_name> <location_id>`. The location **ID**, never the name.
- Never log or render `AP_SERVER_PASSWORD` or `WEB_PASSWORD`.
- Env vars: `WEB_PASSWORD`, `WEB_SECRET_KEY`, `AP_SERVER_PASSWORD`, `MANUAL_GAMES` (comma-separated exact game names), `WEB_PORT` (default `8080`), `WEB_ROOM_CHANNEL` (optional), `AP_WEB_BASE` (default `https://archipelago.gg`), plus the existing `DISCORD_TOKEN` and `AP_VERSION`.
- Manual-game fallback when `MANUAL_GAMES` is unset: the game starts with `Manual_` or ends with ` Manual`.
- uvicorn binds `127.0.0.1` only, with `proxy_headers=True, forwarded_allow_ips="127.0.0.1"`.
- Tracker poll interval 30 s. Release confirmation timeout 10 s. Admin reply timeout 10 s.
- Session cookie: signed, HttpOnly, SameSite=Lax, 7 days. Login rate limit 5 attempts/min per client IP. Password compared with `hmac.compare_digest`.
- The web UI and release require room-link mode. In host and port mode the UI shows exactly: `web UI needs an archipelago.gg room link`.
- User-facing copy, exact (used by tests):
  - `"{name} is not a manual slot."`
  - `"Location {location_id} does not belong to {name}."`
  - `"{location_name} is already checked for {name}."`
  - `"Can't release for {name}: player name contains spaces or quotes."`
  - `"Location set mismatch — release disabled"`
  - `"{player} is logged in as admin (since {HH:MM}). Ask them to run `!admin logout`."`
  - `"Admin session was taken by someone else during the release; nothing was sent."`
  - `"Server password rejected (Password incorrect)."`
  - `"Remote administration is disabled on this room (no server password)."`
  - `"AP_SERVER_PASSWORD is not set."`
  - `"No confirmation from the server within 10s — check the room before retrying."`
  - `"Bot is not connected to the room."`
  - `"Tracker data not loaded yet — try again in a moment."`
  - `"Sent {location_name} for {name}."`
  - Confirm dialog: `"Release {location_name} for {name}? Its item will be sent to another player right away. This can't be undone."`

## Review Focus

1. **Tracker lag:** `/api/tracker` is cached server-side for 60 s, so a just-released check must stay ✓ and must not show Release again until the tracker catches up. Pinned in Task 2 (`test_released_overlay_survives_stale_refresh`).
2. **Double release:** two quick clicks, or two people releasing the same location. The second must be refused as already checked and must not send a second command. Pinned in Task 5 (`test_concurrent_release_same_location_sends_once`).
3. **Room asleep / bot disconnected** when Release is clicked: fail fast with "Bot is not connected to the room." and don't hang. Pinned in Task 5 (`test_not_connected`).
4. **Room wakes on a new port:** the watcher must reconnect to the new port without a re-`/watch`. Pinned in Task 3 (`test_reconnect_resolves_port_each_time`).
5. **Expired session clicking Release** through htmx: the browser must be sent to `/login` (`HX-Redirect`), not have an error page pasted into the row. Pinned in Task 6 (`test_htmx_unauthenticated_gets_hx_redirect`).

---

## File Structure

| File | Responsibility |
|---|---|
| `bot/config.py` (new) | Env parsing into `Config`; `is_manual_game` |
| `bot/tracker.py` (new) | Room-link parsing, archipelago.gg API client, `RoomState` with a released-overlay |
| `bot/ap_client.py` (modify) | Port resolver for room links, PrintJSON listeners, `say()`, own slot number |
| `bot/admin.py` (new) | Release validation, human-admin tracking, login/send/confirm/logout flow |
| `bot/room.py` (new) | `RoomHandle` bundle + `select_web_room` |
| `bot/web/app.py` (new) | FastAPI app factory, auth, CSRF, rate limit, routes |
| `bot/web/views.py` (new) | Pure view-model builders for overview and manual checks |
| `bot/web/templates/*.html`, `bot/web/static/*` (new) | Jinja templates, CSS, vendored htmx |
| `bot/main.py` (modify) | Run Discord + uvicorn together; `/watch` room-link support; `RoomHandle` registry |
| `tests/…` (new) | pytest suite, fakes in `tests/fakes.py` |
| `deploy/Caddyfile`, `deploy/gcp-setup.md`, `.env.example`, `README.md`, `requirements*.txt` | Deployment |

---

### Task 1: Test harness and config

**Files:**
- Create: `bot/config.py`, `requirements-dev.txt`, `pytest.ini`, `tests/__init__.py`, `tests/test_config.py`
- Modify: `requirements.txt`, `.gitignore` (add `__pycache__/`, `.pytest_cache/`); `git rm -r --cached bot/__pycache__`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class Config:
      web_password: str | None
      web_secret_key: str | None
      ap_server_password: str | None
      manual_games: frozenset[str] | None
      web_port: int = 8080
      web_room_channel: int | None = None
      ap_web_base: str = "https://archipelago.gg"
  def load_config(env: Mapping[str, str] | None = None) -> Config   # None → os.environ; blank strings → None
  def is_manual_game(game: str, manual_games: frozenset[str] | None) -> bool
  ```

- [ ] **Step 1: Add dependencies.** `requirements.txt` adds `fastapi>=0.110`, `uvicorn>=0.29`, `jinja2>=3.1`, `itsdangerous>=2.1`, `httpx>=0.27`, `python-multipart>=0.0.9`. `requirements-dev.txt`: `-r requirements.txt`, `pytest>=8`, `pytest-asyncio>=0.23`. `pytest.ini`: `[pytest]\nasyncio_mode = auto\ntestpaths = tests\nmarkers = integration: needs a local Archipelago checkout`. Run `pip install -r requirements-dev.txt`.

- [ ] **Step 2: Write failing tests** in `tests/test_config.py`:
  ```python
  def test_defaults():
      c = load_config({})
      assert c.web_port == 8080 and c.ap_web_base == "https://archipelago.gg"
      assert c.manual_games is None and c.ap_server_password is None

  def test_manual_games_parsed_and_trimmed():
      c = load_config({"MANUAL_GAMES": "Ship IRL Manual, Frank IRL Manual ,"})
      assert c.manual_games == frozenset({"Ship IRL Manual", "Frank IRL Manual"})

  def test_blank_env_is_none():
      assert load_config({"AP_SERVER_PASSWORD": ""}).ap_server_password is None

  @pytest.mark.parametrize("game,expected", [
      ("Ship IRL Manual", True), ("Manual_Pokemon_Someone", True),
      ("A Link to the Past", False), ("Manually", False)])
  def test_is_manual_fallback(game, expected):
      assert is_manual_game(game, None) is expected

  def test_is_manual_explicit_list_overrides_fallback():
      games = frozenset({"Ship IRL Manual"})
      assert is_manual_game("Ship IRL Manual", games)
      assert not is_manual_game("Frank IRL Manual", games)
  ```

- [ ] **Step 3:** Run `pytest tests/test_config.py -v`. Expected: FAIL (module not found).
- [ ] **Step 4:** Implement `bot/config.py` per Interfaces.
- [ ] **Step 5:** Run `pytest -v`. Expected: all PASS.
- [ ] **Step 6: Commit** `feat: config module and pytest harness`.

---

### Task 2: Tracker client

**Files:**
- Create: `bot/tracker.py`, `tests/test_tracker.py`, `tests/fixtures/room_status.json`, `tests/fixtures/static_tracker.json`, `tests/fixtures/tracker.json`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  ```python
  def parse_room_link(text: str) -> str | None
      # "https://archipelago.gg/room/<id>" (any scheme/host, optional trailing "/") or a bare id → id; else None
  @dataclass
  class SlotInfo:
      slot: int; name: str; game: str; total: int
      checked: set[int]                 # tracker checked ∪ released overlay
      status: int                       # ClientStatus; 30 = goal
      last_activity: datetime | None    # UTC
  @dataclass
  class RoomState:
      room_id: str; tracker_id: str; port: int
      slots: dict[int, SlotInfo]        # team 0 only
      updated_at: float                 # time.time() of last successful live fetch
      stale: bool                       # last live fetch failed
  class TrackerClient:
      def __init__(self, base_url: str, room_id: str, http: httpx.AsyncClient | None = None,
                   clock: Callable[[], float] = time.time): ...
      state: RoomState | None
      async def current_port(self) -> int            # GET /api/room_status/<id> → last_port
      async def refresh(self) -> RoomState           # see step 3
      def mark_released(self, slot: int, location_id: int) -> None
      async def run(self, interval: float = 30.0) -> None   # refresh loop, never raises
  ```

- [ ] **Step 1: Write fixtures.** These are small JSON files matching the real shapes:
  - `room_status`: `{"tracker": "TRK", "players": [["Ship_IRL","Ship IRL Manual"],["Frank_IRL","Frank IRL Manual"],["Link","A Link to the Past"]], "last_port": 38281, "last_activity": "...", "timeout": 7200, "downloads": []}`. The slot number is the list index + 1.
  - `static_tracker`: `player_game` and `player_locations_total` (`[{"team":0,"player":1,"total_locations":13}, …]`), `datapackage`, `groups: []`.
  - `tracker`: `player_checks_done` (`[{"team":0,"player":1,"locations":[187641002]}, …]`), `player_status` (`[{"team":0,"player":3,"status":30}, …]`), `activity_timers` (`{"team":0,"player":1,"time":"Tue, 08 Dec 2026 14:02:00 GMT"}` or `null`), `aliases`, `hints`, `connection_timers`, `total_checks_done`, `player_items_received`.

- [ ] **Step 2: Write failing tests** using `httpx.MockTransport` that serves the fixtures by path. Tests:
  - `test_parse_room_link`: `"https://archipelago.gg/room/AbC-12_x"` → `"AbC-12_x"`, with a trailing slash too, bare `"AbC-12_x"` → same, `"archipelago.gg"` → `None`, `"https://archipelago.gg/tracker/xyz"` → `None`.
  - `test_current_port` → `38281`.
  - `test_refresh_builds_slots`: slot 1 is `SlotInfo(name="Ship_IRL", game="Ship IRL Manual", total=13, checked={187641002}, status=0, …)`, `last_activity == datetime(2026,12,8,14,2,tzinfo=timezone.utc)`, and slot 3 `status == 30`. `stale is False`.
  - `test_static_fetched_once_per_tracker_id`: two `refresh()` calls → the static endpoint is hit once and the live endpoint twice.
  - `test_released_overlay_survives_stale_refresh`: `mark_released(1, 187641003)`, then `refresh()` with a tracker that lacks it → `187641003 in state.slots[1].checked`. Then serve a tracker that includes it → the overlay entry is dropped (assert `tc._released == {}`).
  - `test_live_failure_marks_stale_keeps_last`: first refresh OK, then the live endpoint returns 500 → `refresh()` returns the previous slots with `stale is True`, and doesn't raise.

- [ ] **Step 3: Implement `bot/tracker.py`.** `refresh()` does:
  1. `room_status` gives the tracker id, port and players.
  2. If the tracker id changed or the static data isn't cached yet, fetch `static_tracker`.
  3. Fetch the live `tracker`, merge in `_released: dict[int, set[int]]`, and prune overlay ids the tracker now reports.
  4. If any step fails, set `stale=True` on the existing state and return it. If there's no state yet, re-raise.

  Parse times with `email.utils.parsedate_to_datetime`. Ignore teams other than 0.
- [ ] **Step 4:** Run `pytest tests/test_tracker.py -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: archipelago.gg tracker API client`.

---

### Task 3: Watcher hooks (port resolver, listeners, say)

**Files:**
- Modify: `bot/ap_client.py` (constructor, `_connect_once`, `_handle`, `_on_print_json`, and the redundant condition at line 194)
- Create: `tests/test_ap_client.py`

**Interfaces:**
- Consumes: none.
- Produces (additions to `APWatcher`):
  ```python
  def __init__(self, host, port, slot, password, on_event,
               port_resolver: Callable[[], Awaitable[int]] | None = None): ...
  own_slot: int | None                       # from Connected["slot"]
  slot_games: dict[int, str]                 # existing
  location_names: dict[str, dict[int, str]]  # existing: game -> id -> name
  def add_listener(self, cb: Callable[[dict], None]) -> None   # called with every PrintJSON packet, sync
  @property
  def connected(self) -> bool                # ws open AND Connected received
  async def say(self, text: str) -> None     # sends {"cmd":"Say","text":text}; raises ConnectionError if not connected
  ```

- [ ] **Step 1: Write failing tests.** Drive `_handle` directly, with `_send` monkeypatched to record packets:
  - `test_listener_receives_print_json`: register a listener, `_handle({"cmd":"PrintJSON","type":"Chat","slot":2,"message":"hi","data":[]})` → the listener gets that dict.
  - `test_connected_sets_own_slot`: `_handle({"cmd":"Connected","slot":4,"players":[],"slot_info":{}})` → `own_slot == 4`.
  - `test_say_sends_packet`: with a fake ws and Connected handled, `await w.say("!admin logout")` → recorded `{"cmd":"Say","text":"!admin logout"}`.
  - `test_say_when_disconnected_raises`: `pytest.raises(ConnectionError)`.
  - `test_itemsend_without_release_does_not_announce`: feed `ItemSend` packets from slot 1 (with no prior `Release`) → `on_event` is never called with `"completed"` and `_pending` stays empty.
  - `test_reconnect_resolves_port_each_time`: the resolver returns 1111 then 2222; patch `websockets.connect` to record the URL and raise → after two `_connect_once()` attempts the recorded ports are `[1111, …, 2222, …]` (`w.port` is updated before each connect).
- [ ] **Step 2:** Run `pytest tests/test_ap_client.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - At the top of `_connect_once`, call `self.port = await self.port_resolver()` when a resolver is set.
  - Set `self._is_connected` on `Connected` and clear it in `finally`.
  - Call the listeners at the start of the `PrintJSON` branch, wrapped in try/except with a log line.
  - Replace `ptype in ("Release", "Collect") and ptype == "Release"` with `ptype == "Release"`.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: watcher listeners, say(), room-link port resolution`.

---

### Task 4: Release validation

**Files:**
- Create: `bot/admin.py` (validation part), `tests/test_admin_validation.py`

**Interfaces:**
- Consumes: `is_manual_game` (Task 1), `RoomState`/`SlotInfo` (Task 2), `APWatcher.location_names` / `slot_games` (Task 3).
- Produces:
  ```python
  class ReleaseRefused(Exception):
      message: str
  @dataclass(frozen=True)
  class ReleasePlan:
      command: str          # "/send_location Ship_IRL 187641002"
      player_name: str
      location_name: str
  def release_disabled_reason(slot: SlotInfo, location_names: dict[int, str],
                              manual_games: frozenset[str] | None) -> str | None
      # None if releasable; "{name} is not a manual slot." / "Location set mismatch — release disabled"
      # / "Can't release for {name}: player name contains spaces or quotes."
  def plan_release(state: RoomState, location_names_by_game: dict[str, dict[int, str]],
                   manual_games: frozenset[str] | None, slot_id: int, location_id: int) -> ReleasePlan
      # raises ReleaseRefused with the exact copy from Global Constraints
  ```

- [ ] **Step 1: Write failing tests.** Build a `RoomState` using Ship_IRL's 13 IDs `187641002…187641014` (names from the spec table), and Link's ALttP slot:
  - `test_valid_plan`: slot 1, `187641003` → `command == "/send_location Ship_IRL 187641003"`, `location_name == "335x1 Squat"`.
  - `test_non_manual_refused` → message `"Link is not a manual slot."`
  - `test_foreign_location_refused` (Frank's `187642002` on Ship) → `"Location 187642002 does not belong to Ship_IRL."`
  - `test_already_checked_refused` (`187641002`) → `"245x1 Bench is already checked for Ship_IRL."`
  - `test_name_with_space_refused` (a slot named `"Ship IRL"`) → `"Can't release for Ship IRL: player name contains spaces or quotes."`. Same for a name containing `'` and one containing `"`.
  - `test_count_mismatch_disables` (total 14 vs 13 names) → `release_disabled_reason(...) == "Location set mismatch — release disabled"`, and `plan_release` raises with the same message.
  - `test_unknown_slot` → raises `ReleaseRefused` (any message).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. The name check is `re.search(r"[\s'\"]", name)`. The mismatch check is `len(location_names) != slot.total`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat: manual release validation`.

---

### Task 5: Admin sender flow

**Files:**
- Modify: `bot/admin.py`
- Create: `tests/fakes.py`, `tests/test_admin_flow.py`

**Interfaces:**
- Consumes: `plan_release`, `ReleaseRefused` (Task 4); `APWatcher.add_listener`, `say`, `connected`, `own_slot`, `players`, `location_names` (Task 3); `TrackerClient.state`, `mark_released` (Task 2).
- Produces:
  ```python
  @dataclass(frozen=True)
  class ReleaseResult:
      ok: bool
      message: str
  class AdminSender:
      def __init__(self, watcher: APWatcher, tracker: TrackerClient, server_password: str | None,
                   manual_games: frozenset[str] | None, *, confirm_timeout: float = 10.0,
                   reply_timeout: float = 10.0, clock: Callable[[], float] = time.time): ...
          # registers self.on_print_json via watcher.add_listener
      human_admin: tuple[str, float] | None     # (player name, since epoch)
      last_error: tuple[str, float] | None      # (message, epoch); set on any failed admin attempt, cleared on success
      def on_print_json(self, pkt: dict) -> None
      async def release_manual_location(self, slot_id: int, location_id: int) -> ReleaseResult
  ```
- `tests/fakes.py` provides `FakeWatcher` (records `say()` texts, `connected` flag, and a `script` callback that emits PrintJSON replies into the listeners like a server would) and `FakeTracker` (holds a `RoomState`, records `mark_released`).

**Flow (`release_manual_location`), all under one `asyncio.Lock`:**
1. If not `watcher.connected` → `"Bot is not connected to the room."` (not stored as `last_error`).
2. If `tracker.state is None` → `"Tracker data not loaded yet — try again in a moment."`. Otherwise call `plan_release` with the tracker state. If the state is stale, the last-known checked sets are used, per spec §5.4. On refusal → `ReleaseResult(False, message)` (not stored as `last_error`).
3. If `human_admin` is set → the refusal copy with `HH:MM` local time of `since` (not stored as `last_error`).
4. If there's no server password → `"AP_SERVER_PASSWORD is not set."` (stored).
5. `say("!admin login <pw>")`. Wait for a `CommandResult` whose text contains `Login successful` / `Password incorrect` / `Remote administration is disabled`. Map these to success or the copy in Global Constraints. A timeout counts as a failure with the confirmation-timeout copy.
6. `say("!admin " + plan.command)`. Wait for either an `ItemSend` with `item.player == slot_id and item.location == location_id` (success), or a `CommandResult`/`AdminCommandResult`. A result containing `You must first login` gives the "taken" copy; any other result text is passed through as the failure message. A timeout gives the timeout copy.
7. On success call `tracker.mark_released(slot_id, location_id)`.
8. Always (if login succeeded) `say("!admin logout")` and wait briefly for the reply. A failure here is only logged.
9. Text of a PrintJSON = `"".join(part.get("text","") for part in pkt["data"])`.

**Human-admin tracking (`on_print_json`):**
- A `Chat` whose `message.lower()` starts with `!admin login` sets `human_admin = (players[slot], now)`. Skip it if it comes from `own_slot` while this sender is inside its own release window.
- `!admin logout` from the same slot clears it.
- A `Part` with that slot clears it.

- [ ] **Step 1: Write failing tests** with `FakeWatcher`, configured to reply the way the real server does:
  - `test_happy_path`: the `say` sequence is exactly `["!admin login pw", "!admin /send_location Ship_IRL 187641003", "!admin logout"]`; the result is `ReleaseResult(True, "Sent 335x1 Squat for Ship_IRL.")`; `mark_released(1, 187641003)` is recorded; `last_error is None`.
  - `test_wrong_password`: the server replies `Password incorrect.` → `(False, "Server password rejected (Password incorrect).")`; `say` has only the login; `last_error[0]` equals that message.
  - `test_admin_disabled` → `"Remote administration is disabled on this room (no server password)."`
  - `test_no_password_configured` → `"AP_SERVER_PASSWORD is not set."` and no `say` calls.
  - `test_session_taken_mid_release`: the send gets `CommandResult "You must first login using !admin login [password]"` → the taken copy; there is no retry (the send text appears once); logout is still attempted.
  - `test_confirmation_timeout` (`confirm_timeout=0.05`, the server never sends ItemSend) → `"No confirmation from the server within 10s — check the room before retrying."`. The copy keeps 10s regardless of the test timeout value. Make the number come from a module constant `CONFIRM_TIMEOUT_S = 10` used in the copy.
  - `test_human_admin_blocks`: feed `Chat` from slot 2 (`Frank_IRL`) `"!admin login ****"` with `clock` = 14:02 local → result message `"Frank_IRL is logged in as admin (since 14:02). Ask them to run `!admin logout`."`; no `say` calls.
  - `test_human_logout_unblocks` and `test_human_part_unblocks`: after `"!admin logout"` from slot 2, or `{"type":"Part","slot":2}`, the release proceeds.
  - `test_own_login_echo_ignored`: the fake server echoes the bot's own `!admin login ****` as Chat from `own_slot` during the release → `human_admin` stays `None` afterwards.
  - `test_not_connected` → `"Bot is not connected to the room."` immediately; no `say`.
  - `test_tracker_not_loaded`: `FakeTracker.state = None` → `"Tracker data not loaded yet — try again in a moment."`; no `say`.
  - `test_concurrent_release_same_location_sends_once`: `asyncio.gather` of two releases for the same location → one ok, the other `"335x1 Squat is already checked for Ship_IRL."`; `/send_location` appears in `say` exactly once. (This works because step 7 marks it released before the lock is released, and `FakeTracker` reflects `mark_released` in `state`.)
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Use one `asyncio.Future` per wait, resolved from `on_print_json`, with `asyncio.wait_for`.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: admin sender with per-release login and human-admin detection`.

---

### Task 6: Web app — auth shell

**Files:**
- Create: `bot/room.py`, `bot/web/__init__.py`, `bot/web/app.py`, `bot/web/templates/base.html`, `bot/web/templates/login.html`, `bot/web/static/style.css`, `bot/web/static/htmx.min.js` (htmx 1.9.12, vendored from `https://unpkg.com/htmx.org@1.9.12/dist/htmx.min.js`), `tests/test_web_auth.py`

**Interfaces:**
- Consumes: `Config` (Task 1), `TrackerClient` (2), `APWatcher` (3), `AdminSender` (5).
- Produces:
  ```python
  # bot/room.py
  @dataclass
  class RoomHandle:
      channel_id: int
      watcher: APWatcher
      tracker: TrackerClient | None      # None in host/port mode
      admin: AdminSender | None          # None in host/port mode
      tasks: list[asyncio.Task]
  def select_web_room(rooms: dict[int, RoomHandle], web_room_channel: int | None) -> RoomHandle | None
      # web_room_channel set → that one (or None); else the only room if exactly one; else None

  # bot/web/app.py
  def create_app(cfg: Config, get_room: Callable[[], RoomHandle | None]) -> FastAPI
  ```
- Routes in this task: `GET /login`, `POST /login` (form `password`, `csrf`), `POST /logout`, and `GET /` (a placeholder body `ok` behind auth; Task 7 replaces it). Static files are mounted at `/static`.

- [ ] **Step 1: Write failing tests** with `fastapi.testclient.TestClient` and `WEB_PASSWORD="hunter2"`:
  - `test_unauthenticated_redirects_to_login`: `GET /` → 303 to `/login`.
  - `test_htmx_unauthenticated_gets_hx_redirect`: `GET /` with header `HX-Request: true` → 200 with header `HX-Redirect: /login`.
  - `test_login_success_sets_cookie`: GET `/login`, pull the csrf from the form, POST the correct password → 303 to `/`; then `GET /` → 200.
  - `test_login_wrong_password` → 200 with the re-rendered login form containing `Wrong password`.
  - `test_login_rate_limited`: 5 wrong attempts then a 6th (even a correct one) → 429.
  - `test_post_requires_csrf`: logged in, `POST /logout` without `X-CSRF-Token` or a `csrf` form field → 403.
  - `test_no_web_password_configured`: `WEB_PASSWORD` unset → every route returns 503 with `WEB_PASSWORD is not set`.
  - `test_select_web_room`: the three cases from the Interfaces block.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `SessionMiddleware(secret_key=cfg.web_secret_key, max_age=7*86400, same_site="lax", https_only=False)`. Caddy terminates TLS; the cookie is still HttpOnly by default.
  - Keep a per-session CSRF token in `session["csrf"]`. `base.html` puts `hx-headers='{"X-CSRF-Token": "..."}'` on `<body>`.
  - The rate limiter is an in-memory `dict[str, deque[float]]` keyed by `request.client.host`, with a 60 s window.
  - Use an auth dependency that raises a redirect, or `HX-Redirect` for htmx requests.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat: web app auth shell`.

---

### Task 7: Web app — overview, manual checks, release

**Files:**
- Create: `bot/web/views.py`, `bot/web/templates/overview.html`, `bot/web/templates/_table.html`, `bot/web/templates/_checks.html`, `bot/web/templates/_check_row.html`, `tests/test_web_views.py`, `tests/test_web_routes.py`
- Modify: `bot/web/app.py`, `bot/web/static/style.css`

**Interfaces:**
- Consumes: `RoomHandle` (6), `release_disabled_reason` (4), `AdminSender.release_manual_location`, `last_error` (5), `RoomState` (2).
- Produces:
  ```python
  @dataclass(frozen=True)
  class SlotRow:
      slot: int; name: str; game: str; done: int; total: int; pct: int
      status: str             # "goal" if status == 30, "playing" if last_activity else "not started"
      last_active: str        # "2d ago" / "1h ago" / "5m ago" / "just now" / "never"
      is_manual: bool
      disabled_reason: str | None
  @dataclass(frozen=True)
  class CheckRow:
      location_id: int; name: str; checked: bool
  def build_overview(state: RoomState, location_names_by_game: dict[str, dict[int, str]],
                     manual_games: frozenset[str] | None, now: datetime) -> list[SlotRow]
      # sort: non-goal by pct desc then name; goal slots last
  def build_checks(state: RoomState, location_names_by_game: dict[str, dict[int, str]],
                   slot_id: int) -> list[CheckRow]          # sorted by location_id
  ```
- Routes:
  - `GET /`: the full page. Header shows `tracker updated {n}s ago` (plus `· stale` if `state.stale`). If `admin.last_error` is set, show a red banner with `{message} ({HH:MM})`. If `get_room()` is None, or the room has no tracker, the body is exactly `web UI needs an archipelago.gg room link`.
  - `GET /partials/table`: `_table.html`. The table refreshes with `hx-trigger="every 30s"`.
  - `GET /slot/{slot_id}/checks`: `_checks.html`, loaded inline when a manual row's ▸ is clicked.
  - `POST /release` (form `slot_id`, `location_id`): calls `release_manual_location`, logs `release ip=<client ip> slot=<id> location=<id> ok=<bool>` at INFO, and returns `_check_row.html`. On success the row is ✓ with `sent`. On failure the Release button stays and the error text shows inline. A `ReleaseResult` message is shown as plain escaped text.

- [ ] **Step 1: Write failing view tests** (`tests/test_web_views.py`), using the Task 2 fixtures turned into a `RoomState`:
  - `test_overview_rows_and_sort`: the goal slot (Link, 30) is last; Ship_IRL is `done=1,total=13,pct=7,is_manual=True,disabled_reason=None`; Link is `is_manual=False`.
  - `test_last_active_formatting`: deltas 3 days → `"3d ago"`, 90 min → `"1h ago"`, 30 s → `"just now"`, None → `"never"`.
  - `test_build_checks_marks_checked`: `187641002` is checked, the rest aren't; 13 rows in ID order; names match the spec table.
- [ ] **Step 2: Write failing route tests** (`tests/test_web_routes.py`), logged in, with a stub `RoomHandle` whose `admin` is a fake that records calls and returns a scripted `ReleaseResult`:
  - `test_overview_lists_slots`: `GET /` contains `Ship_IRL` and `1/13`, and the `manual` badge appears exactly twice (Ship_IRL, Frank_IRL).
  - `test_release_is_logged`: with `caplog`, `POST /release` logs one line containing `slot=1`, `location=187641003`, `ok=True` and the client IP. No password appears in `caplog.text`.
  - `test_checks_partial_has_release_buttons_with_confirm`: `GET /slot/1/checks` → 12 `Release` buttons, each with `hx-confirm="Release 335x1 Squat for Ship_IRL? Its item will be sent to another player right away. This can't be undone."` (per location), `hx-post="/release"`.
  - `test_release_success_row`: `POST /release` → the fake was called with `(1, 187641003)`; the response contains `✓` and `sent`.
  - `test_release_failure_row_shows_message_escaped`: the fake returns `(False, "<b>x</b> is logged in as admin…")` → the response contains `&lt;b&gt;` and a Release button.
  - `test_last_error_banner`: `admin.last_error = ("Server password rejected (Password incorrect).", t)` → the overview shows it.
  - `test_host_port_mode_message`: a room with `tracker=None` → `web UI needs an archipelago.gg room link`.
  - `test_name_with_apostrophe_escaped`: the location name `The Princess's Secret Slide` renders without breaking the `hx-confirm` attribute (Jinja autoescape; assert `Princess&#39;s` is in the attribute).
- [ ] **Step 3:** Run both test files. Expected: FAIL.
- [ ] **Step 4: Implement** the views, templates and routes. The confirm uses htmx `hx-confirm` (the browser's native dialog). *(Plan call: native confirm is enough of a safeguard and needs no JS.)* Layout follows the spec §5.5 sketches. The progress bar is a CSS width percentage. Make it readable on a phone (table scrolls horizontally inside its own container).
- [ ] **Step 5:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 6:** Do a manual look: run a small script `python -m tests.serve_fixture` (create `tests/serve_fixture.py`, which starts `create_app` with a fixture-backed `RoomHandle` and a fake admin on `127.0.0.1:8080`). Open it in a browser, log in, expand Ship_IRL, release one check, and confirm the dialog copy and the row flip.
- [ ] **Step 7: Commit** `feat: overview, manual checks and release UI`.

---

### Task 8: Wire it into the bot

**Files:**
- Modify: `bot/main.py`
- Create: `tests/test_main_watch.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  ```python
  rooms: dict[int, RoomHandle]          # replaces `watchers`
  def parse_watch_target(server: str, port: int | None) -> dict
      # room link/id → {"room_id": id}; else host requires port → {"server": host, "port": port}
      # raises ValueError("Give a port, or an archipelago.gg room link") when host without port
  def start_room(channel_id: int, cfg: dict, conf: Config) -> RoomHandle
  async def amain() -> None             # runs client.start(token) and uvicorn Server.serve() via asyncio.gather
  ```
- Stored watch config (`data/watched.json`): `{"room_id", "slot", "password"}` or `{"server", "port", "slot", "password"}`. Existing entries without `room_id` keep working.
- The `/watch` signature becomes `watch(server: str, slot: str, port: int | None = None, password: str | None = None)`. The `server` description reads `"AP host, or an archipelago.gg room link"`.
- Room-link mode: the AP host is `urlparse(conf.ap_web_base).hostname`. The `port_resolver` is `tracker.current_port`. Start `tracker.run()` as a task. Create `AdminSender(watcher, tracker, conf.ap_server_password, conf.manual_games)`.
- `/unwatch` cancels all of the handle's tasks. `/status` shows `room <id>` or `host:port`.

- [ ] **Step 1: Write failing tests:** `test_parse_watch_target` (room link, bare host+port, host without port → ValueError), and `test_start_room_link_mode_builds_tracker_and_admin`. The latter runs inside an event loop with `TrackerClient.run` and `APWatcher.run` patched to no-op coroutines: the handle has a tracker and an admin, and `watcher.host == "archipelago.gg"`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `run()` becomes `asyncio.run(amain())`.
  - uvicorn config: `uvicorn.Config(create_app(conf, lambda: select_web_room(rooms, conf.web_room_channel)), host="127.0.0.1", port=conf.web_port, proxy_headers=True, forwarded_allow_ips="127.0.0.1", log_level="info")`.
  - If `WEB_PASSWORD` is unset, log a warning and skip starting uvicorn. The bot still runs Discord-only.
- [ ] **Step 4:** Run `pytest -v`. Expected: all PASS.
- [ ] **Step 5:** Smoke run locally with a real `.env` (Discord token) and `/watch` against a real archipelago.gg room link. The bot connects, and `http://127.0.0.1:8080` shows the overview.
- [ ] **Step 6: Commit** `feat: run web UI alongside the bot; /watch accepts room links`.

---

### Task 9: Local-server integration test

**Files:**
- Create: `tests/test_integration_local_server.py`, `tests/README.md` (how to run it)

**Interfaces:**
- Consumes: `APWatcher` (3), `AdminSender` (5), `FakeTracker` (Task 5 fakes).

This test is opt-in. It's marked `@pytest.mark.integration` and skipped unless `AP_SOURCE_DIR` (an Archipelago checkout) and `AP_TEST_MULTIDATA` (a seed `.archipelago` generated with the three manual APWorlds) are set.

- [ ] **Step 1: Write the test.**
  1. Start `python MultiServer.py $AP_TEST_MULTIDATA --port 38999 --server_password testpw` as a subprocess, with `cwd=AP_SOURCE_DIR`, and wait for the port to open.
  2. Start an `APWatcher("localhost", 38999, "Frank_IRL", None, noop)` and wait for `connected`.
  3. Build an `AdminSender` with `FakeTracker`. Its state is built from the watcher's `players` / `slot_games` / `location_names`, with nothing checked.
  4. Release `Ship_IRL`'s `187641002` and assert `ok`.
  5. Then:
     - assert that releasing it again is refused (already checked, via the overlay);
     - assert `human_admin is None`;
     - with a second raw websocket client logged in as `Ship_IRL` that sends `!admin login testpw`, assert the next release is refused with the human-admin copy.
- [ ] **Step 2:** Document in `tests/README.md` how to generate the seed: put the three APWorlds and YAMLs in place and run `Generate.py` from the `AP_SOURCE_DIR` checkout.
- [ ] **Step 3:** Run `pytest -m integration -v` with the env vars set. Expected: PASS. Without them: SKIPPED.
- [ ] **Step 4: Commit** `test: opt-in integration test against local MultiServer`.

---

### Task 10: Deployment and docs

**Files:**
- Create: `deploy/Caddyfile`, `.env.example`
- Modify: `deploy/gcp-setup.md`, `README.md`

- [ ] **Step 1:** `deploy/Caddyfile`: `ap.example.com {\n    reverse_proxy 127.0.0.1:8080\n}`, with a comment to replace the hostname.
- [ ] **Step 2:** `.env.example` lists every env var from Global Constraints, with comments. `WEB_SECRET_KEY` gets a hint: `python -c "import secrets;print(secrets.token_urlsafe(32))"`.
- [ ] **Step 3:** Update `deploy/gcp-setup.md`:
  - Remove "No external ports need opening".
  - Add: promote the external IP to static (console path: VPC network → IP addresses → ⋮ on the External row → Promote to static IP address); DNS A record (DNS-only if on Cloudflare); tick Allow HTTP/HTTPS traffic; the Caddy apt install and Caddyfile commands; `systemctl reload caddy`.
  - Add a section "Seeds with custom APWorlds" that says to set `server_options.server_password` in `host.yaml` before `Generate.py`, then upload.
  - Change the `/watch` example to use a room link.
- [ ] **Step 4:** Update `README.md`: the web UI feature, the new layout entries (`bot/web/`, `bot/tracker.py`, `bot/admin.py`), and running tests (`pip install -r requirements-dev.txt && pytest`).
- [ ] **Step 5: Manual end-to-end** on a throwaway room (record the results in the PR description):
  1. Generate locally with the three manual worlds and `server_password` set. Upload it to archipelago.gg.
  2. Deploy to the VM and `/watch` the room link.
  3. Log in at `https://<subdomain>`, release one check, and confirm:
     - the item reaches its recipient;
     - room chat shows the three `!admin` lines;
     - the row flips to ✓ and survives the next 30 s refresh.
  4. Log in as admin manually from a text client. Release → the human-admin refusal. Run `!admin logout` → release works again.
  5. **Room page command box:** as the room owner, run `/players` from the archipelago.gg room page while idle and again during a release. Record in `gcp-setup.md` whether it disturbs the chat admin login, and whether its output showed up at the bot. If it did, add a follow-up note: ignore admin results outside the release window.
  6. Let the room idle until it sleeps, wake it, and confirm the bot reconnects on the new port without a re-`/watch`.
- [ ] **Step 6: Commit** `docs: deployment for web UI (Caddy, static IP, server password)`.
