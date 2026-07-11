# Deploying to a GCP e2-micro (always-free)

## 1. Create the VM
- console.cloud.google.com → Compute Engine → Create instance
- Machine type: **e2-micro**; Region: **us-west1, us-central1, or us-east1** (free tier only applies there)
- Boot disk: Debian 12, 30 GB **standard** persistent disk (free tier limit)
- No external ports need opening (the bot makes only outbound connections)

## 2. Install
SSH into the VM (browser SSH is fine):

```bash
sudo apt update && sudo apt install -y python3-venv git fonts-dejavu-core
sudo useradd -r -m -d /opt/archipelago-bot apbot
sudo -u apbot bash -c '
  cd /opt/archipelago-bot
  # copy the project here (git clone, or scp the archipelago-bot folder)
  python3 -m venv venv
  venv/bin/pip install -r requirements.txt
'
```

Create `/opt/archipelago-bot/.env` from `.env.example` with your real Discord token, then:

```bash
sudo cp deploy/archipelago-bot.service /etc/systemd/system/
sudo systemctl enable --now archipelago-bot
journalctl -u archipelago-bot -f   # watch logs
```

## 3. Discord app setup
1. https://discord.com/developers/applications → New Application → Bot → copy token into `.env`
2. No privileged intents needed.
3. OAuth2 → URL Generator: scopes `bot` + `applications.commands`; bot permissions
   **Send Messages** and **Attach Files**. Open the generated URL to invite the bot.

## 4. Use it
In the Discord channel where announcements should go:

```
/watch server:archipelago.gg port:38281 slot:YourSlotName
```

Any valid slot name in the room works — the bot logs in as a TextOnly observer
and sees every player's messages. When anyone completes, it posts
"{slot} completed!" with the full check-drop image.

Notes:
- archipelago.gg rooms get a **new port** when they restart after idling — re-run `/watch` with the new port.
- Watched rooms persist in `data/watched.json`; the bot reconnects after VM reboots.
