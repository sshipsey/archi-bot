"""Opt-in end-to-end test of the admin release flow against a local Archipelago MultiServer.

Skipped unless AP_SOURCE_DIR (an Archipelago checkout) and AP_TEST_MULTIDATA (a seed
.archipelago generated with the three manual APWorlds) are both set. See tests/README.md.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import uuid

import pytest
import websockets

from bot.admin import AdminSender
from bot.ap_client import CLIENT_VERSION, APWatcher
from bot.tracker import RoomState, SlotInfo
from tests.fakes import FakeTracker

AP_SOURCE_DIR = os.environ.get("AP_SOURCE_DIR")
AP_TEST_MULTIDATA = os.environ.get("AP_TEST_MULTIDATA")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (AP_SOURCE_DIR and AP_TEST_MULTIDATA),
                       reason="set AP_SOURCE_DIR and AP_TEST_MULTIDATA to run"),
]

PORT = 38999
PASSWORD = "testpw"
BOT_SLOT = "Frank_IRL"
ADMIN_SLOT = "Ship_IRL"
LOCATION_ID = 187641002


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("localhost", port), timeout=0.5):
            return True
    except OSError:
        return False


async def _wait_for(predicate, timeout: float, what: str) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.2)
    raise TimeoutError(f"timed out waiting for {what}")


def _log_tail(path, lines: int = 40) -> str:
    try:
        return "\n".join(path.read_text(errors="replace").splitlines()[-lines:])
    except OSError:
        return "(no server log)"


@pytest.fixture
async def server(tmp_path):
    # MultiServer writes its .apsave next to the multidata; run from a fresh copy so
    # every run starts with nothing checked.
    multidata = tmp_path / os.path.basename(AP_TEST_MULTIDATA)
    shutil.copyfile(AP_TEST_MULTIDATA, multidata)
    log_path = tmp_path / "multiserver.log"
    with open(log_path, "wb") as log_file:
        proc = subprocess.Popen(
            [sys.executable, "MultiServer.py", str(multidata), "--port", str(PORT),
             "--server_password", PASSWORD],
            cwd=AP_SOURCE_DIR, stdin=subprocess.DEVNULL, stdout=log_file,
            stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 60
        while not _port_open(PORT):
            if proc.poll() is not None:
                raise RuntimeError(f"MultiServer exited early (code {proc.returncode}):\n"
                                   f"{_log_tail(log_path)}")
            if time.monotonic() > deadline:
                raise RuntimeError("MultiServer port did not open within 60s:\n"
                                   f"{_log_tail(log_path)}")
            await asyncio.sleep(0.5)
        yield proc
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


@pytest.fixture
async def watcher(server):
    async def noop(kind: str, payload: dict) -> None:
        pass

    w = APWatcher("localhost", PORT, BOT_SLOT, None, noop)
    task = asyncio.create_task(w.run())
    try:
        await _wait_for(lambda: w.connected, 60, "watcher to connect")
        await _wait_for(lambda: bool(w.slot_games) and all(
            g in w.location_names for g in w.slot_games.values() if g != "Archipelago"),
            30, "slot and datapackage data")
        yield w
    finally:
        w.stop()
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
        if w.ws is not None:
            try:
                await w.ws.close()
            except Exception:
                pass


def _build_state(w: APWatcher) -> RoomState:
    """Room state from the watcher's live data: nothing checked, total = datapackage size."""
    slots = {
        slot: SlotInfo(slot=slot, name=w.players[slot], game=game,
                       total=len(w.location_names.get(game, {})), checked=set(),
                       status=0, last_activity=None)
        for slot, game in w.slot_games.items() if slot in w.players
    }
    return RoomState("room", "tracker", PORT, slots, time.time())


async def _recv(ws, cmd: str, timeout: float = 15) -> dict:
    async def go():
        while True:
            for pkt in json.loads(await ws.recv()):
                if pkt.get("cmd") == cmd:
                    return pkt
                if pkt.get("cmd") == "ConnectionRefused":
                    raise RuntimeError(f"ConnectionRefused: {pkt.get('errors')}")
    return await asyncio.wait_for(go(), timeout)


async def test_release_flow_against_local_server(watcher):
    slot_by_name = {n: s for s, n in watcher.players.items()}
    ship_slot = slot_by_name[ADMIN_SLOT]
    tracker = FakeTracker(_build_state(watcher))
    manual_games = frozenset(g for g in watcher.slot_games.values() if g != "Archipelago")
    sender = AdminSender(watcher, tracker, PASSWORD, manual_games)

    # 1. A real release succeeds and the overlay marks it checked.
    result = await sender.release_manual_location(ship_slot, LOCATION_ID)
    assert result.ok, result.message
    assert LOCATION_ID in tracker.state.slots[ship_slot].checked

    # 2. Releasing it again is refused via the overlay.
    again = await sender.release_manual_location(ship_slot, LOCATION_ID)
    assert not again.ok
    assert "already checked" in again.message

    # 3. No human admin yet.
    assert sender.human_admin is None

    # 4. A human logs in as admin from a second client; the next release is refused.
    other_id = next(i for i in watcher.location_names[watcher.slot_games[ship_slot]]
                    if i != LOCATION_ID)
    async with websockets.connect(f"ws://localhost:{PORT}", max_size=None) as ws:
        await _recv(ws, "RoomInfo")
        await ws.send(json.dumps([{
            "cmd": "Connect", "game": "", "name": ADMIN_SLOT, "password": None,
            "uuid": uuid.uuid4().hex, "tags": ["TextOnly"], "items_handling": 0,
            "slot_data": False,
            "version": {"class": "Version", "major": CLIENT_VERSION[0],
                        "minor": CLIENT_VERSION[1], "build": CLIENT_VERSION[2]},
        }]))
        await _recv(ws, "Connected")
        await ws.send(json.dumps([{"cmd": "Say", "text": f"!admin login {PASSWORD}"}]))
        await _wait_for(lambda: sender.human_admin is not None, 15, "human admin to be detected")

        blocked = await sender.release_manual_location(ship_slot, other_id)
        assert not blocked.ok
        assert "logged in as admin" in blocked.message
        assert ADMIN_SLOT in blocked.message
