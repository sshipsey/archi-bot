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

## Layout
- `bot/ap_client.py` — AP websocket protocol, release detection
- `bot/render.py` — text-client-style image rendering
- `bot/main.py` — Discord bot, `/watch` `/unwatch` `/status`, persistence
- `deploy/` — systemd unit + GCP free-tier setup guide

## Run locally
```bash
python3 -m venv venv && venv/bin/pip install -r requirements.txt
cp .env.example .env   # add your Discord token
venv/bin/python -m bot.main
```

See `deploy/gcp-setup.md` for hosting it free on GCP.
