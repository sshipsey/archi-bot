# Archipelago Completion Bot

Discord bot that watches an Archipelago multiworld and, when any player
completes their game, posts **"{slot} completed!"** with a rendered image of
the big check drop — every released item, colored like the AP text client.

## How it works
- Connects to the AP room as a **TextOnly** observer using any one slot name;
  the server broadcasts every player's item sends to text clients, so one
  connection watches the whole multiworld.
- On a **Goal**/**Release**, it collects the burst of released `ItemSend`
  messages, resolves item/location names via the (cached) DataPackage, and
  renders a PNG with Pillow (multi-column for huge releases).
- If someone goals with releasing disabled, it still posts a text announcement
  after 90s.

## Web UI
Optional, password-protected page served alongside the bot. It shows each manual
slot's checks with a **Release** button per location, which sends the check via
the room's remote admin. It needs an archipelago.gg room link in `/watch`, plus
`WEB_PASSWORD`, `WEB_SECRET_KEY` and `AP_SERVER_PASSWORD` (see `.env.example`).
It binds to `127.0.0.1` only; `deploy/Caddyfile` puts HTTPS in front.

Slots show as one plain list until you group them. Set `WEB_ADMIN_PASSWORD`, log in
with it, and open **Player groups** (`/admin`) to type who plays each slot; slots with the
same player are grouped on the room page, and slots you leave blank go under Everyone else.
Groups are saved per room in `data/groups.json`, so a new room starts ungrouped.
Below the slot table, **Discord players** links each group to the server members who play it
(several for shared games, none for guests); the room page then shows their names and avatars.
Each group also gets a collapsed **Hints** strip listing its unfound hints: items in the group's
worlds to go and get, and its items waiting in other worlds, priority hints first. The closed strip
names who the group is waiting on: the linked Discord person, or the group's name when it has none
or several. **This is me** on a group title keeps that group at the top, remembered in the browser.
The bot reads the member list from Discord's API, which needs **Server Members Intent** switched
on (Developer Portal → Bot → Privileged Gateway Intents). Nobody is messaged.

## Layout
- `bot/ap_client.py` — AP websocket protocol, release detection
- `bot/render.py` — text-client-style image rendering
- `bot/main.py` — Discord bot, `/watch` `/unwatch` `/status`, persistence
- `bot/tracker.py` — archipelago.gg room/tracker API client
- `bot/admin.py` — admin login and manual release (the only place `!admin` is sent)
- `bot/web/` — FastAPI web UI (templates, static files)
- `deploy/` — systemd unit, Caddyfile and GCP free-tier setup guide

## Run locally
```bash
python3 -m venv venv && venv/bin/pip install -r requirements.txt
cp .env.example .env   # add your Discord token, plus the web UI settings if you want it
venv/bin/python -m bot.main
```
To use the web UI over plain `http://127.0.0.1` locally, also set `WEB_COOKIE_SECURE=0`.

## Tests
```bash
pip install -r requirements-dev.txt && pytest
```

See `deploy/gcp-setup.md` for hosting it free on GCP.
