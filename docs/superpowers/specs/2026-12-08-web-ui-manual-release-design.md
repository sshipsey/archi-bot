# Web UI with manual-check release — design

Date: 2026-12-08
Status: draft, awaiting approval

## 1. Intent

The multiworld includes slots for IRL checks with no game client behind them
(`Olivia_SM64` / `Olivia SM64 Manual`, `Ship_IRL` / `Ship IRL Manual`,
`Frank_IRL` / `Frank IRL Manual`; 22 locations total, IDs in the 18764xxxx range).
Players need an easy way to report a finished milestone. Today there is no
clickable client for these worlds.

We are adding a small password-protected web page to the existing Discord bot.
It does two things:

1. **Room overview** in the style of Cheesetracker: one row per slot showing
   game, checks done out of total, a progress bar, goal status and last activity.
2. **Manual check release**: for each manual slot, a list of its locations with
   a **Release** button next to each unchecked one. After a confirmation step,
   the bot sends the check using the AP server admin command `/send_location`.

Everyone who plays shares a single password, and every manual slot is visible
to them. We trust players to release only their own checks. The confirmation
dialog is the only safeguard, and that is intentional.

## 2. Goals / non-goals / anti-goals

**Goals**
- One shared password gates the whole UI.
- Overview of every slot in the watched room, refreshed automatically.
- Release one manual location per click, with a confirmation step that names
  the slot and the location and says it can't be undone.
- The Discord completion announcements keep working unchanged.
- Runs in the same process on the same GCP e2-micro as the bot.

**Non-goals**
- Per-user accounts, or limiting a player to their own slot.
- Releasing non-manual slots, using `/release` (release all), or any other admin
  command.
- Hints, item tracking, or a full clone of Cheesetracker (owners, notes, etc.).
- Sending client goal status for manual slots. Their completion condition is
  unconditional at generation time. This can be revisited later.

**Anti-goals (failure even if it "works")**
- The web layer is able to run an admin command other than `/send_location`
  for a manual slot's unchecked location.
- A release goes to the wrong location or slot because of name parsing or
  fuzzy matching.
- A click silently does nothing. The user must see whether the check landed.
- The server password or UI password leaks into logs, the page, or room chat.

## 3. Constraints and verified facts

Verified against Archipelago `main` source on 2026-12-08:

- **Server password on archipelago.gg:** archipelago.gg can't generate with custom
  APWorlds, so this seed is generated locally and the multidata uploaded. Uploaded
  rooms use the server options embedded at generation time
  (`customserver.py` → `_load(multidata, True)`; `Main.py` bakes
  `settings.server_options` into the multidata). So **`server_options.server_password`
  must be set in the generator's `host.yaml` before generating**. It can't be
  added to a room afterwards. The website's own generate page has a *Server
  Password* field too, but that only matters for seeds generated on the site.
  Without a password, admin replies "Sorry, Remote administration is disabled".
- **Admin flow:** the client sends `{"cmd":"Say","text":"!admin login <pw>"}`, then
  `{"cmd":"Say","text":"!admin /send_location <player> <location>"}`. Replies come
  back only to that client as `PrintJSON` with type `CommandResult` /
  `AdminCommandResult`. A TextOnly connection is allowed to do this.
- **Every `!admin …` line is echoed to room chat** for all players, with the
  password masked. So each release shows up publicly as
  `<bot slot>: !admin /send_location Ship_IRL 187641002`. That's acceptable and
  even useful as an audit trail, but players will see it.
- **Only one admin session exists per room.** Logging in sets a single global
  `commandprocessor.client`. If a human admin logs in, the bot's session is
  replaced, and vice versa. An admin session also ends whenever the connection drops.
- **`/send_location <player> <location…>`** runs the same path as a real
  `LocationChecks` (`register_location_checks`): items go to their recipients,
  the `ItemSend` messages are broadcast, and the trackers update. If the location
  argument is **all digits it is treated as a location ID**. Otherwise it is
  fuzzy-matched (`get_intended_text`). Arguments are split with `shlex`, falling
  back to whitespace splitting on a quoting error (e.g. `Princess's`). On success
  it prints nothing.
- **Tracker API (public, CORS-open):**
  - `GET /api/room_status/<room_id>` → `tracker`, `players` [(name, game)…],
    `last_port`, `last_activity`, `timeout`.
  - `GET /api/static_tracker/<tracker_id>` → `player_game`, `player_locations_total`,
    `datapackage` (checksums), `groups`.
  - `GET /api/tracker/<tracker_id>` → `aliases`, `player_checks_done`
    (per player: sorted checked location IDs), `total_checks_done`,
    `activity_timers`, `connection_timers`, `player_status` (client status; 30 = goal), `hints`.
  - The tracker API reflects saved room state, so it may lag a live release by a
    few seconds. Our own websocket connection sees the release immediately
    (the `ItemSend` broadcast and `RoomUpdate`).
- **Rooms change port** when they wake from idle. Today the bot is configured with
  host and port and has to be re-`/watch`ed. `room_status.last_port` fixes this.
- Hosting is a GCP e2-micro with 1 GB RAM. The current guide says no inbound ports
  are needed. Serving the UI changes that (see §6).

## 4. Approaches considered

| | Approach | Trade-off | Outcome |
|---|---|---|---|
| A | Log in as each manual slot and send `LocationChecks` by ID | No server password needed and only player-level access. Each send shows a join/leave in chat. | Not chosen |
| **B** | **Single admin login, `!admin /send_location`** | One connection and the mechanism the user asked for. Needs a server password at generation. The bot holds full admin power, so the code must restrict it hard. | **Chosen by the user** |
| C | Drive the room owner's command box on the archipelago.gg room page | Depends on the user's browser session cookie. Fragile and inappropriate for the bot to hold. | Rejected |

The user picked B: the room will have a server password and no slot passwords.
The admin power is contained by the code structure described in §5.3.

## 5. Design

### 5.1 Shape

One Python process, as today. A **FastAPI** app served by **uvicorn** runs inside
the bot's asyncio event loop next to `discord.Client`, so the web app and the
Discord bot share the same `APWatcher` objects in memory. *(My call: FastAPI fits
an asyncio codebase, and a second process would need IPC for no benefit.)*

The frontend is server-rendered HTML (Jinja2) plus **htmx** for partial refreshes and
the release button, with a small amount of CSS and no build step. *(My call: it's
small, easy to deploy on the VM, and no React toolchain is needed.)*

```
discord.Client ─┐
                ├─ asyncio loop ── APWatcher (room) ── wss://archipelago.gg:<port>
FastAPI/uvicorn ┘        │                 └─ admin session (lazy login)
                         └─ TrackerPoller ── https://archipelago.gg/api/...
```

### 5.2 Room configuration

- `/watch` accepts an **archipelago.gg room link** (`https://archipelago.gg/room/<id>`)
  as well as host and port. With a room link, the watcher resolves the port from
  `/api/room_status/<id>` on every (re)connect, so idle restarts with a new port
  heal themselves. Host and port mode is kept for non-webhost servers (no tracker
  overview in that mode). **The web UI and manual release require room-link mode**,
  because they depend on the tracker API (§5.4). In host and port mode the web UI
  shows "web UI needs an archipelago.gg room link". *(My call: one data layer, not two.)*
- The tracker client takes its base URL from `AP_WEB_BASE` (default
  `https://archipelago.gg`), so tests can point it at a stub.
- The **web UI shows a single room**: the one named by `WEB_ROOM_CHANNEL`, or
  the only watched room if there's just one. *(My call: the use case is one
  month-long multiworld. Multiple rooms can come later.)*
- **Server password** comes from the env var `AP_SERVER_PASSWORD` in `.env`, never
  from a Discord command, because slash command arguments show up in Discord.
- **Which slots count as manual:** the env var `MANUAL_GAMES`, a comma-separated
  list of exact game names (e.g. `Olivia SM64 Manual,Ship IRL Manual,Frank IRL Manual`).
  If unset, any game that starts with `Manual_` or ends with ` Manual` counts.
  *(My call: an explicit list is safest. The fallback covers community Manual
  worlds and these custom ones.)*

### 5.3 The release path (the admin containment)

There is exactly one code path that writes an admin command:

```python
async def release_manual_location(slot_id: int, location_id: int) -> ReleaseResult
```

Inside `APWatcher` (or a small `AdminSender` it owns), it:

1. **Validates**:
   - `slot_id` belongs to a manual game (§5.2).
   - `location_id` is in that game's datapackage `location_name_to_id`.
   - `location_id` is in that slot's location set and not already checked
     (from the live checked set, see 5.4). Otherwise it rejects with a clear reason.
2. **Builds the command** from integers only:
   `/send_location <player_name> <location_id>`, where `player_name` comes from the
   server's own player list. *(My call: send the **location ID** rather than the
   name. All-digit input bypasses fuzzy matching and shlex quoting entirely, so
   `The Princess's Secret Slide` can't be misparsed or near-matched. The UI still
   shows the exact name.)* If a player name contains whitespace or quotes, refuse
   the release with an error rather than try to quote it. None of the current
   slot names do.
3. **Holds admin only for the release (decided).** The bot never stays logged in.
   Per release it runs `!admin login <pw>`, waits for "Login successful", sends the
   command, waits for confirmation (step 4), then runs `!admin logout`. That's three
   lines in room chat per release, which is accepted. Humans get admin back
   immediately after, so there's no auto-re-login logic.
   - **Human-admin detection:** the watcher tracks other players' `!admin login`
     chat echoes (PrintJSON `Chat` whose message starts with `!admin login`, from a
     slot other than the bot's). The record is cleared by that player's
     `!admin logout` echo or their disconnect (`Part`). While the record exists,
     release is refused **before** logging in, with: *"<Player> is logged in as admin
     (since <time>). Ask them to run `!admin logout`."* There's no override button.
     Known limits: a wrong-password attempt also blocks until logout/disconnect, and
     a login made before the bot connected can't be seen.
   - **Collision mid-release:** if the command gets "You must first login…" (a human
     logged in during the window), report *"Admin session was taken by someone
     else during the release; nothing was sent."* and don't retry. The bot's own
     logout can't kick a human, because the server only accepts `logout` from the
     current holder (verified in `_cmd_admin`).
   - "Password incorrect" / "Remote administration is disabled" → config error.
4. **Sends** the `Say` and then **confirms the outcome**. `/send_location` prints
   nothing on success, so success means seeing an `ItemSend` from that slot for
   that location, or the location appearing in the slot's checked set via
   `RoomUpdate`/tracker, within ~10 s. A `CommandResult`/`AdminCommandResult`
   message in that window is treated as failure and its text is shown.
5. Serializes releases with an `asyncio.Lock`, one at a time.
6. Logs `who-ish` (client IP) + slot + location to the bot log. Never logs passwords.

Nothing else in the codebase may call the admin `Say`. The web layer can only
call `release_manual_location`. There is no generic command endpoint and no
`/release`.

The existing release-detection logic must not mistake these sends for a
release. `/send_location` emits `ItemSend`s but no `Release` PrintJSON, so it
won't trigger a "completed" Discord post. The builder should verify this.

### 5.4 Data for the UI

- **Static** (per room, refreshed when the tracker changes): from `room_status` +
  `static_tracker`: slot → name, game, total locations. Location names come from
  the datapackage the watcher already caches.
- **A manual slot's location set = its game's datapackage `location_name_to_id`.**
  This holds for these worlds because they have no options that remove
  locations: every defined location is created in every seed (see the handoff
  doc). Guard: if the datapackage count differs from that slot's
  `player_locations_total`, show the slot as read-only with "location set
  mismatch — release disabled" instead of guessing. This guard is never skipped,
  even when the live tracker is down, because it relies only on static data.
- **Live**: poll `/api/tracker/<id>` every ~30 s for checked IDs, client status
  and last activity per slot. *(My call: 30 s is gentle on archipelago.gg and
  matches how fresh a tracker needs to be.)* After a release, the UI gets the
  confirmed state from step 5.3.4 instead of waiting for the next poll.
- The watcher's TextOnly connection only knows the checked locations for the slot
  it's logged in as, so the tracker API is the source of truth for everyone else's
  checked sets. This is also how step 5.3.1 validates "not already checked". If
  the tracker is temporarily unreachable, validation falls back to allowing the
  send, since the server ignores duplicate checks harmlessly, and the UI shows a
  "tracker stale" note.

### 5.5 Pages

**Login** `/login`: one password field. On success it sets a signed, HttpOnly,
SameSite=Lax session cookie (7 days). Bad attempts are rate-limited (5/min per IP).
The password comes from the env var `WEB_PASSWORD`, compared in constant time.

**Overview** `/` (auto-refresh via htmx every 30 s):

```
Archipelago — <room>                         tracker updated 12s ago
┌──────────────┬────────────────────┬─────────────┬──────────┬──────────┐
│ Slot         │ Game               │ Checks      │ Status   │ Active   │
├──────────────┼────────────────────┼─────────────┼──────────┼──────────┤
│ Ship_IRL  ▸  │ Ship IRL Manual    │ ███░░  4/13 │ playing  │ 2d ago   │
│ Frank_IRL ▸  │ Frank IRL Manual   │ ░░░░░  0/8  │ playing  │ never    │
│ SomeoneElse  │ A Link to the Past │ █████ 216/216│ ✓ goal  │ 1h ago   │
└──────────────┴────────────────────┴─────────────┴──────────┴──────────┘
```
Sorted by completion %, with goaled slots at the bottom (*my call*). Manual slots
get a "manual" badge and expand (▸) to show their checks.

**Manual slot** (expanded row or `/slot/<id>`):

```
Ship_IRL — 4 / 13
  ✓ 245x1 Bench
  ✓ Cook a New Recipe
    335x1 Squat                     [ Release ]
    430x1 Deadlift                  [ Release ]
  …
```
Clicking Release opens a confirm dialog:
"Release **335x1 Squat** for **Ship_IRL**? Its item will be sent to another player
right away. This can't be undone." [Cancel] [Release]. On confirm, the button shows
a spinner, then the row flips to ✓ with "sent" on success, or shows the error text.

**Admin status (decided):** there's no always-on indicator. If the **most recent**
admin attempt failed (wrong password, admin disabled, session taken, confirmation
timeout), the overview shows a red banner with that error and its time until the
next successful release clears it. A refusal because a human is logged in is
shown inline at the Release button, not as a banner.

All POST routes need a session plus a CSRF token (htmx header).

### 5.6 Deployment changes

- New dependencies: `fastapi`, `uvicorn`, `jinja2`, `itsdangerous` (signed cookies),
  `httpx` (tracker API). htmx is vendored as a static file.
- New env vars: `WEB_PASSWORD`, `WEB_SECRET_KEY`, `AP_SERVER_PASSWORD`, `MANUAL_GAMES`,
  `WEB_PORT` (default 8080), optional `WEB_ROOM_CHANNEL`. Add `.env.example`, which
  the README references but which doesn't exist yet.
- HTTPS is required, because the password and cookie travel over it. **Decided:
  Caddy** on the VM as a reverse proxy with automatic Let's Encrypt, serving a
  subdomain of the user's own domain. That means a static external IP on the VM,
  a DNS A record for the subdomain, and ports 80/443 opened in the GCP firewall.
  uvicorn binds to 127.0.0.1 only. The app trusts `X-Forwarded-For` from Caddy on
  localhost only, for the login rate limit and the audit log. Add a
  `deploy/Caddyfile` and update `deploy/gcp-setup.md` to match.

## 6. Testing expectations

- Unit tests for release validation: non-manual slot, unknown location, already
  checked, player name with a space → all rejected; valid → exact command string
  `/send_location Ship_IRL 187641002`.
- Admin flow against a fake websocket: login → send → confirm → logout; wrong
  password; disabled; session taken mid-release (no retry, nothing reported as
  sent); confirmation timeout; refusal while a human `!admin login` is tracked, and
  unblocking after their `!admin logout` / `Part`.
- Room page command box: verify whether owner commands from the archipelago.gg
  room page leave the chat admin login untouched, and whether their output is
  routed to the bot's client while it holds admin. If so, ignore admin results
  outside the bot's own release window. Document the finding in `gcp-setup.md`.
- Auth: unauthenticated access redirects, CSRF required on POST, rate limit.
- Automated integration test: a local `MultiServer.py` with the three manual
  APWorlds and a server password set, plus a stub tracker API (via `AP_WEB_BASE`)
  serving `room_status` / `static_tracker` / `tracker` JSON for that seed.
- Manual end-to-end before trusting the real room: generate a throwaway seed
  locally with the manual worlds and `server_password` in host.yaml, upload it to
  archipelago.gg, point the bot at the room link and release a check.

## 7. Left to the builder

- Module layout (e.g. `bot/web/`, `bot/tracker.py`, `bot/admin.py`) and template structure.
- Exact styling, as long as it reads like a clean tracker table and works on a phone.
- Confirmation timeout and poll-interval tuning.
- Whether the expanded manual list is inline or on its own page.
- Fixing the redundant condition at `bot/ap_client.py:194` while nearby.
