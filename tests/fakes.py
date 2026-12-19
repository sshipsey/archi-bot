"""Test doubles for APWatcher and TrackerClient that mimic the real server's replies."""
from __future__ import annotations

import asyncio
import re
from typing import Callable

from bot.tracker import RoomState

LOGIN_OK = "Login successful. You can now issue server side commands."
LOGIN_BAD = "Password incorrect."
LOGIN_DISABLED = "Sorry, Remote administration is disabled"
NOT_LOGGED_IN = "You must first login using !admin login [password]"
LOGOUT_OK = "Logout successful. You can no longer issue server side commands."


def print_json(type_: str, text: str = "", **extra) -> dict:
    pkt = {"cmd": "PrintJSON", "type": type_, "data": [{"text": text}] if text else []}
    pkt.update(extra)
    return pkt


def chat(slot: int, message: str) -> dict:
    return print_json("Chat", f"Player{slot}: {message}", slot=slot, message=message)


class FakeWatcher:
    """Records say() texts; `script(watcher, text)` returns the packets the server would send back.

    Replies are delivered on the next loop iteration, like a reply arriving over the socket.
    """

    def __init__(self, players: dict[int, str], location_names: dict[str, dict[int, str]],
                 own_slot: int = 9, script: Callable[[FakeWatcher, str], list[dict]] | None = None):
        self.players = players
        self.location_names = location_names
        self.own_slot = own_slot
        self.connected = True
        self.said: list[str] = []
        self.script = script
        self.say_error: BaseException | None = None
        self._listeners: list[Callable[[dict], None]] = []
        self._connect_listeners: list[Callable[[], None]] = []

    def add_listener(self, cb: Callable[[dict], None]) -> None:
        self._listeners.append(cb)

    def add_connect_listener(self, cb: Callable[[], None]) -> None:
        self._connect_listeners.append(cb)

    def emit_connected(self) -> None:
        for cb in self._connect_listeners:
            cb()

    def emit(self, pkt: dict) -> None:
        for cb in self._listeners:
            cb(pkt)

    async def say(self, text: str) -> None:
        if not self.connected:
            raise ConnectionError("not connected")
        if self.say_error is not None:
            raise self.say_error
        self.said.append(text)
        if self.script is not None:
            loop = asyncio.get_running_loop()
            for pkt in self.script(self, text):
                loop.call_soon(self.emit, pkt)


class FakeServer:
    """A `script` that behaves like MultiServer for !admin login / send_location / logout."""

    def __init__(self, password: str | None = "pw", *, send_ok: bool = True,
                 send_reply: str | None = None, steal_on_send: bool = False):
        self.password = password
        self.send_ok = send_ok          # False: success prints nothing and no ItemSend follows
        self.send_reply = send_reply    # AdminCommandResult text instead of an ItemSend
        self.steal_on_send = steal_on_send
        self.logged_in = False

    def __call__(self, w: FakeWatcher, text: str) -> list[dict]:
        out: list[dict] = []
        if text.startswith("!admin login "):
            out.append(chat(w.own_slot, "!admin login ****"))
            if self.password is None:
                out.append(print_json("CommandResult", LOGIN_DISABLED))
            elif text[len("!admin login "):] == self.password:
                self.logged_in = True
                out.append(print_json("CommandResult", LOGIN_OK))
            else:
                out.append(print_json("CommandResult", LOGIN_BAD))
            return out
        out.append(chat(w.own_slot, text))
        if self.steal_on_send:
            self.logged_in = False
        m = re.fullmatch(r"!admin /send_location (\S+) (\d+)", text)
        if m:
            if not self.logged_in:
                out.append(print_json("CommandResult", NOT_LOGGED_IN))
            elif self.send_reply is not None:
                out.append(print_json("AdminCommandResult", self.send_reply))
            elif self.send_ok:
                slot = next(s for s, n in w.players.items() if n == m.group(1))
                out.append(print_json(
                    "ItemSend", "item sent", receiving=2,
                    item={"item": 77, "location": int(m.group(2)), "player": slot, "flags": 1}))
        m = re.fullmatch(r"!admin /release (\S+)", text)
        if m:
            if not self.logged_in:
                out.append(print_json("CommandResult", NOT_LOGGED_IN))
            else:
                slot = next((s for s, n in w.players.items() if n == m.group(1)), None)
                if slot is None:
                    out.append(print_json("AdminCommandResult", f"Could not find player {m.group(1)} to release"))
                else:
                    out.append(print_json("Release", "released all remaining items", slot=slot, team=0))
        elif text == "!admin logout":
            if self.logged_in:
                self.logged_in = False
                out.append(print_json("CommandResult", LOGOUT_OK))
            else:
                out.append(print_json("CommandResult", NOT_LOGGED_IN))
        return out


class FakeTracker:
    def __init__(self, state: RoomState | None):
        self.state = state
        self.released: list[tuple[int, int]] = []

    def mark_goal(self, slot: int) -> None:
        if self.state is not None and slot in self.state.slots:
            self.state.slots[slot].status = 30

    def mark_released(self, slot: int, location_id: int) -> None:
        self.released.append((slot, location_id))
        if self.state is not None and slot in self.state.slots:
            self.state.slots[slot].checked.add(location_id)
