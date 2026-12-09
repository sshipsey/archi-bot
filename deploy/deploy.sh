#!/bin/sh
# Deploys one tested commit of main to /opt/archipelago-bot and restarts the bot.
#
# Installed on the VM as /usr/local/bin/archibot-deploy (root-owned, not run from
# the checkout). The `deployer` user's SSH key is forced to run it via sudo, with
# the SSH command GitHub Actions sends (the commit to deploy) as its one argument.
set -eu

APP=/opt/archipelago-bot
SHA=${1:-}

case "$SHA" in
  *[!0-9a-f]* | "") echo "deploy: expected a full commit sha, got '$SHA'" >&2; exit 2 ;;
esac
if [ "${#SHA}" -ne 40 ]; then
  echo "deploy: expected a 40-character commit sha" >&2; exit 2
fi

as_app() { sudo -u apbot -H "$@"; }

cd "$APP"
as_app git fetch --quiet origin main
if ! as_app git merge-base --is-ancestor "$SHA" origin/main; then
  echo "deploy: $SHA is not on origin/main" >&2; exit 3
fi
if as_app git merge-base --is-ancestor "$SHA" HEAD; then
  echo "deploy: $SHA is already deployed (HEAD is $(as_app git rev-parse --short HEAD))"
  exit 0
fi

as_app git merge --ff-only --quiet "$SHA"
as_app venv/bin/pip install --quiet --disable-pip-version-check -r requirements.txt
systemctl restart archipelago-bot

sleep 5
if ! systemctl is-active --quiet archipelago-bot; then
  echo "deploy: archipelago-bot is not running after restart" >&2
  journalctl -u archipelago-bot -n 30 --no-pager >&2
  exit 4
fi
echo "deploy: now running $(as_app git log -1 --format='%h %s')"
