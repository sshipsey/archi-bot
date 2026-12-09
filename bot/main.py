"""Archipelago completion Discord bot.

/watch server port slot [password] -> watch a room from the current channel.
/start -> one-time kick-off countdown (Manage Server), once per room.
When any slot in the multiworld completes, posts "{slot} completed" with a
rendered image of all released checks.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
from datetime import datetime, timezone
from urllib.parse import urlparse

import discord
import uvicorn
from discord import app_commands

from .admin import AdminSender
from .ap_client import APWatcher
from .config import Config, load_config
from .room import RoomHandle, select_web_room
from .tracker import TrackerClient, parse_room_link
from .web.app import create_app
from .web.groups import GroupStore
from .web.views import event_title
from .discord_members import MemberDirectory
from .kickoff import (PREWARM_SECS, Frame, KickoffStore, countdown_images, link_message,
                      run_countdown)

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # one INFO line per tracker poll
log = logging.getLogger("bot")

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
STORE_PATH = os.path.join(DATA_DIR, "watched.json")
GROUPS_PATH = os.path.join(DATA_DIR, "groups.json")
KICKOFF_PATH = os.path.join(DATA_DIR, "started.json")

intents = discord.Intents.default()
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

conf = load_config()
rooms: dict[int, RoomHandle] = {}  # channel_id -> handle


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


def parse_watch_target(server: str, port: int | None) -> dict:
    if port is None or "://" in server:
        room_id = parse_room_link(server)
        if room_id is not None:
            return {"room_id": room_id}
    if port is None:
        raise ValueError("Give a port, or an archipelago.gg room link")
    return {"server": server, "port": port}


def start_room(channel_id: int, cfg: dict, conf: Config) -> RoomHandle:
    on_event = make_event_handler(channel_id)
    if "room_id" in cfg:
        tracker = TrackerClient(conf.ap_web_base, cfg["room_id"])
        host = urlparse(conf.ap_web_base).hostname or "archipelago.gg"
        # the resolver sets the real port before each connect
        watcher = APWatcher(host, 0, cfg["slot"], cfg.get("password"), on_event,
                            port_resolver=tracker.current_port)
        admin = AdminSender(watcher, tracker, conf.ap_server_password, conf.manual_games)
        tasks = [asyncio.create_task(watcher.run()), asyncio.create_task(tracker.run())]
        handle = RoomHandle(channel_id, watcher, tracker, admin, tasks)
    else:
        watcher = APWatcher(cfg["server"], cfg["port"], cfg["slot"], cfg.get("password"), on_event)
        handle = RoomHandle(channel_id, watcher, None, None, [asyncio.create_task(watcher.run())])
    rooms[channel_id] = handle
    return handle


def stop_room(handle: RoomHandle) -> None:
    handle.watcher.stop()
    for task in handle.tasks:
        task.cancel()


def describe(cfg: dict) -> str:
    return f"room {cfg['room_id']}" if "room_id" in cfg else f"{cfg['server']}:{cfg['port']}"


CANT_SEE_CHANNEL = (
    "I can't see this channel, so I couldn't post here. Add me to this server "
    "(invite me with the **bot** scope, not just commands), or give my role "
    "**View Channel** here, then run /watch again.")


async def post_problem(interaction: discord.Interaction) -> str | None:
    """Why the bot couldn't post in the interaction's channel, or None if it can.

    A slash command works even where the bot can't see the channel (a user-installed
    command, a server it isn't in, a private channel), so check before saving a watch.
    """
    try:
        channel = await client.fetch_channel(interaction.channel_id)
    except (discord.Forbidden, discord.NotFound):
        return CANT_SEE_CHANNEL
    perms = interaction.app_permissions
    send = ("send_messages_in_threads", "Send Messages in Threads") \
        if isinstance(channel, discord.Thread) else ("send_messages", "Send Messages")
    needed = [("view_channel", "View Channel"), send, ("attach_files", "Attach Files")]
    missing = [label for attr, label in needed if not getattr(perms, attr)]
    if missing:
        return ("I can't post properly in this channel. Give my role "
                + ", ".join(f"**{m}**" for m in missing)
                + " here, then run /watch again.")
    return None


@tree.command(description="Watch an Archipelago room; posts here when any slot completes.")
@app_commands.describe(server="AP host, or an archipelago.gg room link", slot="Any valid slot name in the room (used to log in)",
                       port="Room port (not needed with a room link)",
                       password="Room password, if any")
async def watch(interaction: discord.Interaction, server: str, slot: str,
                port: int | None = None, password: str | None = None):
    ch = interaction.channel_id
    try:
        target = parse_watch_target(server, port)
    except ValueError as e:
        await interaction.response.send_message(str(e))
        return
    problem = await post_problem(interaction)
    if problem:
        await interaction.response.send_message(problem, ephemeral=True)
        return
    if ch in rooms:
        stop_room(rooms.pop(ch))
    cfg = {**target, "slot": slot, "password": password}
    store = load_store()
    store[str(ch)] = cfg
    save_store(store)
    start_room(ch, cfg, conf)
    await interaction.response.send_message(
        f"Watching `{describe(cfg)}` (logging in as **{slot}**). "
        "I'll post here when anyone completes their game.")


@tree.command(description="Stop watching the room bound to this channel.")
async def unwatch(interaction: discord.Interaction):
    ch = interaction.channel_id
    if ch in rooms:
        stop_room(rooms.pop(ch))
        store = load_store()
        store.pop(str(ch), None)
        save_store(store)
        await interaction.response.send_message("Stopped watching.")
    else:
        await interaction.response.send_message("Nothing being watched in this channel.")


def room_key(cfg: dict) -> str:
    """What the once-only /start flag is stored against: the room, not the channel."""
    return cfg["room_id"] if "room_id" in cfg else f"{cfg['server']}:{cfg['port']}"


def frame_embed(frame: Frame) -> discord.Embed:
    text = f"# {frame.big}\n{frame.line}" if frame.big else frame.line
    embed = discord.Embed(description=text, color=frame.color)
    if frame.image:
        embed.set_image(url=frame.image)
    return embed


@tree.command(description="Kick off the event with a countdown. Works once per room.")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def start(interaction: discord.Interaction):
    ch = interaction.channel_id
    if not interaction.permissions.manage_guild:   # the default above can be loosened in Discord
        await interaction.response.send_message(
            "Only someone with **Manage Server** can kick things off.", ephemeral=True)
        return
    cfg = load_store().get(str(ch)) if ch in rooms else None
    if cfg is None:
        await interaction.response.send_message(
            "Nothing is being watched in this channel. Run /watch first.", ephemeral=True)
        return
    problem = await post_problem(interaction)
    if problem:
        await interaction.response.send_message(problem, ephemeral=True)
        return
    kickoffs, key = KickoffStore(KICKOFF_PATH), room_key(cfg)
    if not kickoffs.claim(key, str(interaction.user.id)):
        await interaction.response.send_message(
            f"This room has already been kicked off ({kickoffs.started_at(key)}).", ephemeral=True)
        return
    try:
        await interaction.response.send_message(embed=frame_embed(Frame("", "Get ready…", 0x6B2BD9)))
    except discord.HTTPException:
        kickoffs.release(key)   # nothing went out, so let them try again
        raise

    # Pre-warm: show every gif once, to the starter only, so Discord has fetched and cached them
    # before the countdown reaches them. Best effort; the countdown goes ahead either way.
    try:
        urls = countdown_images()
        warmed = [await interaction.followup.send(   # Discord allows 10 embeds a message
            "Warming up the visuals…", ephemeral=True, wait=True,
            embeds=[discord.Embed().set_image(url=u) for u in urls[i:i + 6]])
            for i in range(0, len(urls), 6)]
        await asyncio.sleep(PREWARM_SECS)
        for msg in warmed:
            await msg.delete()
    except discord.HTTPException:
        log.warning("gif pre-warm failed; counting down anyway", exc_info=True)

    async def show(frame: Frame):
        await interaction.edit_original_response(embed=frame_embed(frame))
    try:
        await run_countdown(show)
    except discord.HTTPException:
        log.exception("countdown for %s broke off part way; leaving it marked started", key)
    await interaction.followup.send(link_message(conf.site_url, event_title(datetime.now(timezone.utc).date())))


@tree.command(description="Show watch status for this channel.")
async def status(interaction: discord.Interaction):
    ch = interaction.channel_id
    if ch in rooms:
        w = rooms[ch].watcher
        state = "connected" if w.ws is not None else "reconnecting…"
        saved = load_store().get(str(ch))
        where = describe(saved) if saved else f"{w.host}:{w.port}"
        done = ", ".join(sorted(w.players.get(s, str(s)) for s in w.announced)) or "none yet"
        await interaction.response.send_message(
            f"Watching `{where}` as **{w.slot}** ({state}). Completed: {done}")
    else:
        await interaction.response.send_message("Nothing being watched in this channel.")


@client.event
async def on_ready():
    await tree.sync()
    log.info("Logged in as %s", client.user)
    for ch_str, cfg in load_store().items():
        ch = int(ch_str)
        if ch not in rooms:
            start_room(ch, cfg, conf)
            log.info("Restored watcher for channel %s -> %s", ch, describe(cfg))


def build_web_server(conf: Config) -> uvicorn.Server:
    app = create_app(conf, lambda: select_web_room(rooms, conf.web_room_channel),
                     GroupStore(GROUPS_PATH), MemberDirectory(client))
    return uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=conf.web_port, proxy_headers=True,
        forwarded_allow_ips="127.0.0.1", log_level="info"))


async def amain() -> None:
    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        raise SystemExit("Set DISCORD_TOKEN (see .env.example)")
    web = None
    if conf.web_password:
        web = build_web_server(conf)
    else:
        log.warning("WEB_PASSWORD is not set; the web UI is disabled")
    await run_bot(token, web)


async def serve_web(server) -> None:
    """Run the web server; any failure is logged and never stops the bot."""
    try:
        await server.serve()
        log.error("Web server stopped; the bot continues Discord-only")
    except (Exception, SystemExit):  # uvicorn exits via sys.exit on bind errors
        log.exception("Web server failed; the bot continues Discord-only")


async def run_bot(token: str, web) -> None:
    async with client:
        jobs = [client.start(token)]
        if web is not None:
            jobs.append(serve_web(web))
        await asyncio.gather(*jobs)


def run():
    asyncio.run(amain())


if __name__ == "__main__":
    run()
