"""Archipelago completion Discord bot.

/watch server port slot [password] -> watch a room from the current channel.
When any slot in the multiworld completes, posts "{slot} completed" with a
rendered image of all released checks.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os

import discord
from discord import app_commands

from .ap_client import APWatcher

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
STORE_PATH = os.path.join(DATA_DIR, "watched.json")

intents = discord.Intents.default()
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

watchers: dict[int, tuple[APWatcher, asyncio.Task]] = {}  # channel_id -> (watcher, task)


def load_store() -> dict:
    try:
        with open(STORE_PATH) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def save_store(store: dict):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(STORE_PATH, "w") as f:
        json.dump(store, f, indent=2)


def make_event_handler(channel_id: int):
    async def on_event(kind: str, payload: dict):
        channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
        if kind == "status":
            await channel.send(payload["message"])
        elif kind == "completed":
            name, count, image = payload["slot_name"], payload["count"], payload["image"]
            msg = f"<a:ravecat:1456792211021893746> **{name} completed!**" if payload["goaled"] else f"<a:ravecat:1456792211021893746> **{name} released their items**"
            if image:
                msg += f" — {count} checks released"
                await channel.send(msg, file=discord.File(io.BytesIO(image), filename=f"{name}_release.png"))
            else:
                await channel.send(msg)
    return on_event


def start_watcher(channel_id: int, cfg: dict):
    w = APWatcher(cfg["server"], cfg["port"], cfg["slot"], cfg.get("password"),
                  make_event_handler(channel_id))
    watchers[channel_id] = (w, asyncio.create_task(w.run()))


@tree.command(description="Watch an Archipelago room; posts here when any slot completes.")
@app_commands.describe(server="AP server host, e.g. archipelago.gg", port="Room port",
                       slot="Any valid slot name in the room (used to log in)",
                       password="Room password, if any")
async def watch(interaction: discord.Interaction, server: str, port: int, slot: str,
                password: str | None = None):
    ch = interaction.channel_id
    if ch in watchers:
        watchers[ch][0].stop()
        watchers[ch][1].cancel()
    cfg = {"server": server, "port": port, "slot": slot, "password": password}
    store = load_store()
    store[str(ch)] = cfg
    save_store(store)
    start_watcher(ch, cfg)
    await interaction.response.send_message(
        f"Watching `{server}:{port}` (logging in as **{slot}**). "
        "I'll post here when anyone completes their game.")


@tree.command(description="Stop watching the room bound to this channel.")
async def unwatch(interaction: discord.Interaction):
    ch = interaction.channel_id
    if ch in watchers:
        watchers[ch][0].stop()
        watchers[ch][1].cancel()
        del watchers[ch]
        store = load_store()
        store.pop(str(ch), None)
        save_store(store)
        await interaction.response.send_message("Stopped watching.")
    else:
        await interaction.response.send_message("Nothing being watched in this channel.")


@tree.command(description="Show watch status for this channel.")
async def status(interaction: discord.Interaction):
    ch = interaction.channel_id
    if ch in watchers:
        w = watchers[ch][0]
        state = "connected" if w.ws is not None else "reconnecting…"
        done = ", ".join(sorted(w.players.get(s, str(s)) for s in w.announced)) or "none yet"
        await interaction.response.send_message(
            f"Watching `{w.host}:{w.port}` as **{w.slot}** ({state}). Completed: {done}")
    else:
        await interaction.response.send_message("Nothing being watched in this channel.")


@client.event
async def on_ready():
    await tree.sync()
    log.info("Logged in as %s", client.user)
    for ch_str, cfg in load_store().items():
        ch = int(ch_str)
        if ch not in watchers:
            start_watcher(ch, cfg)
            log.info("Restored watcher for channel %s -> %s:%s", ch, cfg["server"], cfg["port"])


def run():
    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        raise SystemExit("Set DISCORD_TOKEN (see .env.example)")
    client.run(token)


if __name__ == "__main__":
    run()
