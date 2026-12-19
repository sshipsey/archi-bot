from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bot.admin import AdminSender
    from bot.ap_client import APWatcher
    from bot.goal import GoalMarker
    from bot.tracker import TrackerClient


@dataclass
class RoomHandle:
    channel_id: int
    watcher: APWatcher
    tracker: TrackerClient | None      # None in host/port mode
    admin: AdminSender | None          # None in host/port mode
    tasks: list[asyncio.Task]
    goal: GoalMarker | None = None      # None in host/port mode


def select_web_room(rooms: dict[int, RoomHandle],
                    web_room_channel: int | None) -> RoomHandle | None:
    if web_room_channel is not None:
        return rooms.get(web_room_channel)
    if len(rooms) == 1:
        return next(iter(rooms.values()))
    return None
