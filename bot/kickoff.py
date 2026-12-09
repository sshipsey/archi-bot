"""The /start kick-off: a hype countdown from 10, once per room.

The once-only flag is stored against the room (like player groups), so a new event starts fresh
while re-watching the same room stays locked:

    {"AbC123": {"at": "2026-12-12T18:00:00+00:00", "by": "123456789012345678"}}
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Awaitable, Callable

log = logging.getLogger(__name__)

RAVECAT = "<a:ravecat:1456792211021893746>"
GIF_CDN = "https://media.giphy.com/media/{}/giphy.gif"
# Third-party gifs, all checked to load; swap ids freely. A dead one only means an empty image.
GIF_NEON_RAVE = GIF_CDN.format("26gmgLBJWIckWF94c")
GIF_HYPE = GIF_CDN.format("mXUMLmXSq8grCXRvVQ")
GIF_LETS_GO = GIF_CDN.format("7WHITBxbuhlB9yAq3i")
GIF_CROWD = GIF_CDN.format("1o1lMaJcWt2yFza60r")
GIF_KIRBY = GIF_CDN.format("Ls5nik2jfOGppvdFtU")
GIF_LUCKY = GIF_CDN.format("mSfHITqiExCYG4KXUA")
GIF_WITCH = GIF_CDN.format("t4cCKrEkociVYDJrrr")
GIF_TRUCK = GIF_CDN.format("3o7TKsI8KhnezTjb9K")
GIF_MARIO = GIF_CDN.format("14635jsdqAbP1e")
GIF_FESTIVAL = GIF_CDN.format("VGV6xcEAScGfNLutK7")
GIF_LIVE = GIF_CDN.format("SK9mhBeGaB7Mc")

# The site's own palette, so the countdown strobes through it.
UV, ACID, PINK = 0x6B2BD9, 0xE6FF3A, 0xFF2E93


@dataclass(frozen=True)
class Frame:
    big: str                  # what the embed shouts: "10", "GO"
    line: str                 # the hype line under it
    color: int
    image: str | None = None


def countdown_frames() -> list[Frame]:
    r = RAVECAT
    rows = [
        ("10", f"Doors are opening. {r}", UV, GIF_NEON_RAVE),
        ("9", "Hydrate. Stretch your hands. You will need both.", PINK, GIF_KIRBY),
        ("8", f"Somewhere a Hookshot is getting nervous. {r}", ACID, GIF_LUCKY),
        ("7", "Every item in the multiworld just woke up.", UV, GIF_WITCH),
        ("6", "The logic has been told. The logic is scared.", PINK, GIF_TRUCK),
        ("5", f"FIVE. Hold onto your sequence breaks. {r}{r}", ACID, GIF_HYPE),
        ("4", "Four. Your slot names have never looked so good.", UV, GIF_MARIO),
        ("3", f"THREE. {r}{r}{r}", PINK, GIF_LETS_GO),
        ("2", "TWO. Nobody blink.", ACID, GIF_FESTIVAL),
        ("1", f"ONE. {r}{r}{r}{r}{r}", PINK, GIF_CROWD),
    ]
    return [Frame(*row) for row in rows]


def go_frame() -> Frame:
    r = RAVECAT
    return Frame("GO!", f"{r} **THE MULTIWORLD IS LIVE** {r}", ACID, GIF_LIVE)


def link_message(site_url: str, event: str) -> str:
    return (f"{RAVECAT}{RAVECAT}{RAVECAT} **{event} is live. Follow the action here** "
            f"{RAVECAT}{RAVECAT}{RAVECAT}\n<{site_url}>")


STEP_SECS = 3.0   # per count: slow enough for each frame's gif to load before the next


PREWARM_SECS = 4.0   # head start for Discord to fetch the gifs, before the first count


def countdown_images() -> list[str]:
    """Every gif the countdown will show, in order, once each."""
    return list(dict.fromkeys(f.image for f in [*countdown_frames(), go_frame()] if f.image))


async def run_countdown(show: Callable[[Frame], Awaitable[None]], *, step: float = STEP_SECS,
                        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                        now: Callable[[], float] = time.monotonic) -> None:
    """Show each frame `step` seconds apart, correcting for edit latency so ten counts take
    about thirty seconds. The GO frame is shown last, after the final step."""
    frames = [*countdown_frames(), go_frame()]
    start = now()
    for i, frame in enumerate(frames):
        wait = start + i * step - now()
        if wait > 0:
            await sleep(wait)
        await show(frame)


class KickoffStore:
    """Which rooms have already been kicked off."""

    def __init__(self, path: str):
        self.path = path

    def _read(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return {}
        except (OSError, json.JSONDecodeError):
            log.exception("could not read %s; treating nothing as started", self.path)
            return {}
        return data if isinstance(data, dict) else {}

    def started_at(self, room_key: str) -> str | None:
        entry = self._read().get(room_key)
        return entry.get("at") if isinstance(entry, dict) else None

    def claim(self, room_key: str, by: str) -> bool:
        """Mark the room started. False if it already was. No awaits in here, so two /start
        commands can't both win."""
        data = self._read()
        if room_key in data:
            return False
        data[room_key] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "by": by}
        self._write(data)
        return True

    def release(self, room_key: str) -> None:
        """Undo a claim, for a countdown that couldn't even begin."""
        data = self._read()
        if data.pop(room_key, None) is not None:
            self._write(data)

    def _write(self, data: dict) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        os.replace(tmp, self.path)
