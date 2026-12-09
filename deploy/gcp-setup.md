# Deploying to a GCP e2-micro (always-free)

## 1. Create the VM
- console.cloud.google.com → Compute Engine → Create instance
- Machine type: **e2-micro**; Region: **us-west1, us-central1, or us-east1** (free tier only applies there)
- Boot disk: Debian 12, 30 GB **standard** persistent disk (free tier limit)
- Firewall: tick **Allow HTTP traffic** and **Allow HTTPS traffic** (adds the `http-server` / `https-server` tags). These are needed for the web UI; the bot itself only makes outbound connections.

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

Create `/opt/archipelago-bot/.env` from `.env.example` with your real Discord token (and the web UI settings, see section 3), then:

```bash
sudo cp deploy/archipelago-bot.service /etc/systemd/system/
sudo systemctl enable --now archipelago-bot
journalctl -u archipelago-bot -f   # watch logs
```

To update by hand: `git pull`, then `venv/bin/pip install -r requirements.txt`, then
`sudo systemctl restart archipelago-bot`. Or set up automatic deploys (below).

### Automatic deploys
`.github/workflows/deploy.yml` deploys main after the `tests` workflow passes on a push
to main; you can also start it by hand from the Actions tab. It SSHes in as a `deployer`
user whose key can only run `deploy/deploy.sh` (installed root-owned, so a change to the
repo copy doesn't change what root runs until you reinstall it). The script fast-forwards
the checkout to the tested commit, reinstalls requirements, restarts the bot, and fails
the job if the bot isn't running afterwards. Changes to `deploy/archipelago-bot.service`
or the Caddyfile still need installing by hand.

One-time setup on the VM:

```bash
sudo install -o root -g root -m 755 /opt/archipelago-bot/deploy/deploy.sh /usr/local/bin/archibot-deploy
sudo useradd -m -s /bin/sh deployer
echo 'deployer ALL=(root) NOPASSWD: /usr/local/bin/archibot-deploy' | sudo tee /etc/sudoers.d/archibot-deploy
sudo chmod 440 /etc/sudoers.d/archibot-deploy
sudo install -o deployer -g deployer -m 700 -d /home/deployer/.ssh
# paste the public half of a new ed25519 key after the options:
echo 'restrict,command="sudo /usr/local/bin/archibot-deploy \"$SSH_ORIGINAL_COMMAND\"" ssh-ed25519 AAAA... github-deploy' \
  | sudo tee /home/deployer/.ssh/authorized_keys
sudo chown deployer:deployer /home/deployer/.ssh/authorized_keys
sudo chmod 600 /home/deployer/.ssh/authorized_keys
```

On GitHub, create an environment named `production` (Settings → Environments) holding:
- secret `DEPLOY_SSH_KEY`: the private half of that key;
- secret `DEPLOY_KNOWN_HOSTS`: the output of `ssh-keyscan -t ed25519 <vm address>`;
- variable `DEPLOY_HOST`: the VM's address (the web UI's domain works, since its IP is static).

If you edit `deploy.sh`, reinstall it with the first command above.

## 3. Web UI (optional)
The bot serves the web UI on `127.0.0.1:WEB_PORT` (default 8080), and only when `WEB_PASSWORD`
is set in `.env`. Caddy provides HTTPS in front of it.

1. **Static IP.** The VM's external IP is ephemeral. In the console: VPC network → IP addresses →
   ⋮ on your VM's External row → **Promote to static IP address**.
2. **DNS.** At your DNS provider add an A record for a subdomain (e.g. `ap.yourdomain.com`) pointing
   at that IP. On Cloudflare set it to **DNS only** (grey cloud).
3. **Ports.** Make sure "Allow HTTP traffic" and "Allow HTTPS traffic" are ticked on the VM.
4. **Install Caddy** (from Caddy's apt repo):
   ```bash
   sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
   curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
   curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
   sudo apt update && sudo apt install -y caddy
   ```
5. **Configure Caddy.** Copy `deploy/Caddyfile` to `/etc/caddy/Caddyfile`, replace `ap.example.com`
   with your hostname (and the port if you changed `WEB_PORT`), then:
   ```bash
   sudo systemctl reload caddy
   ```
6. **Set in `.env`:** `WEB_PASSWORD`, `WEB_SECRET_KEY`, `AP_SERVER_PASSWORD` (and optionally
   `MANUAL_GAMES`, `WEB_ROOM_CHANNEL`), then `sudo systemctl restart archipelago-bot`.

The web UI and manual release need the room to be watched via an archipelago.gg room link.

### Seeds with custom APWorlds
Seeds that use custom APWorlds can't be generated on archipelago.gg. Generate locally instead:
set `server_options.server_password` in the generator's `host.yaml` **before** running
`Generate.py`, then upload the resulting seed to archipelago.gg. A password can't be added to a
room afterwards, and without one remote administration is disabled (releases from the web UI
are refused). Use the same value as `AP_SERVER_PASSWORD`.

## 4. Discord app setup
1. https://discord.com/developers/applications → New Application → Bot → copy token into `.env`
2. Privileged intents: switch on **Server Members Intent** if you want Discord names and avatars
   on the web UI (the admin page links player groups to members). The bot only reads the member
   list over the API, so it keeps running even if the intent is off.
3. OAuth2 → URL Generator: scopes `bot` + `applications.commands`; bot permissions
   **View Channels**, **Send Messages**, **Send Messages in Threads**, **Attach Files** and
   **Use External Emojis** (permissions integer `274878204928`). Open the generated URL to invite the bot.
   The Installation page's default install link is separate: if it offers only
   `applications.commands`, people who use it get the slash commands without the bot joining,
   and `/watch` then refuses because the bot can't see the channel.

## 5. Use it
In the Discord channel where announcements should go:

```
/watch server:https://archipelago.gg/room/<id> slot:Frank_IRL
```

Any valid slot name in the room works — the bot logs in as a TextOnly observer
and sees every player's messages. When anyone completes, it posts
"{slot} completed!" with the full check-drop image.

Arguments: `server` (room link or host), `slot`, optional `port` and `password` (the room
password, if any). With a room link the port is looked up for you. You can still pass a host and
`port:38281`, but then the web UI is unavailable.

Notes:
- archipelago.gg rooms get a **new port** when they restart after idling. With a room link the bot finds the new port itself; in host + port mode, re-run `/watch` with the new port.
- Watched rooms persist in `data/watched.json`; the bot reconnects after VM reboots.

## Admin commands while the bot is running
The bot logs in as admin only for a few seconds per release.

The archipelago.gg room page's command box does not affect the bot's admin login: its commands
run on the server without a client, never log in, and print only to the room log. It is the
recommended place for one-off admin commands.

Only `!admin login` from a game or text client blocks releases: the bot refuses to release until
that player runs `!admin logout`, so run it when you are done. (A room restart ends every admin
session, so the block also clears when the room sleeps and wakes.)

## Verify after deploying
Not yet run. Do this on a throwaway room:

1. Generate locally with the three manual worlds and `server_password` set. Upload it to archipelago.gg.
2. Deploy to the VM and `/watch` the room link.
3. Log in at `https://<subdomain>`, release one check, and confirm:
   - the item reaches its recipient;
   - room chat shows the three `!admin` lines;
   - the row flips to ✓ and survives the next 30 s refresh.
4. Log in as admin manually from a text client. Release → the human-admin refusal. Run `!admin logout` → release works again.
5. **Room page command box:** as the room owner, run `/players` from the archipelago.gg room page while idle and again during a release. Confirm the release still succeeds and that no human-admin refusal follows.
6. Let the room idle until it sleeps, wake it, and confirm the bot reconnects on the new port without a re-`/watch`.

Results: _(to be filled in)_
