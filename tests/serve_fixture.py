"""Serve the web UI on 127.0.0.1:8080 with fixture data and a fake admin, for a manual look.

    python -m tests.serve_fixture      (log in with the password "test")
"""
from __future__ import annotations

import asyncio
import time

import uvicorn

from bot.admin import ReleaseResult
from bot.config import Config
from bot.room import RoomHandle
from bot.tracker import RoomState, SlotInfo
from bot.web.app import create_app
from tests.fakes import FakeTracker, FakeWatcher
from tests.test_web_views import NAMES


class FakeAdmin:
    last_error = None

    def __init__(self, tracker: FakeTracker):
        self._tracker = tracker

    async def release_manual_location(self, slot_id: int, location_id: int) -> ReleaseResult:
        await asyncio.sleep(1)
        self._tracker.mark_released(slot_id, location_id)
        return ReleaseResult(True, f"Sent location {location_id}.")


def build_room() -> RoomHandle:
    slots = {
        1: SlotInfo(1, "Ship_IRL", "Ship IRL Manual", 13, {187641002}, 0, None),
        2: SlotInfo(2, "Frank_IRL", "Frank IRL Manual", 8, set(), 0, None),
        3: SlotInfo(3, "Link", "A Link to the Past", 216, set(range(216)), 30, None),
    }
    tracker = FakeTracker(RoomState("room", "tracker", 38281, slots, time.time(), False))
    return RoomHandle(1, FakeWatcher({}, NAMES), tracker, FakeAdmin(tracker), [])


def main() -> None:
    room = build_room()
    cfg = Config(web_password="test", web_secret_key="fixture", ap_server_password=None,
                 manual_games=None, web_cookie_secure=False)  # served over plain http
    uvicorn.run(create_app(cfg, lambda: room), host="127.0.0.1", port=8080)


if __name__ == "__main__":
    main()
