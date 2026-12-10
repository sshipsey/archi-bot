"""How far the room had got over time, for the progress graph.

Stored as JSON, keyed by archipelago.gg room id, one [unix time, checks done, checks total]
per point:

    {"AbC123": [[1765324800, 5585, 17587], ...]}

The tracker poll offers a point every 30 seconds; one is kept every hour, and a quiet stretch
(the same count twice running) just moves its last point forward, so the file stays small.
Recording only runs once /start has kicked the room off (see main.py), which also wipes any
earlier points. The graph works in whole days in the event's time zone, cut from these points.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, time, timedelta, tzinfo

log = logging.getLogger(__name__)

SAVE_EVERY = 60 * 60
MAX_POINTS = 20000


@dataclass(frozen=True)
class Point:
    at: float
    done: int
    total: int


class HistoryStore:
    def __init__(self, path: str, save_every: float = SAVE_EVERY):
        self.path = path
        self.save_every = save_every
        self._data: dict[str, list[Point]] | None = None

    def _load(self) -> dict[str, list[Point]]:
        if self._data is not None:
            return self._data
        data: dict[str, list[Point]] = {}
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = json.load(f)
            for room, rows in (raw.items() if isinstance(raw, dict) else []):
                data[room] = [Point(float(r[0]), int(r[1]), int(r[2])) for r in rows
                              if isinstance(r, list) and len(r) == 3]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, IndexError):
            log.exception("could not read progress history from %s; starting again", self.path)
            data = {}
        self._data = data
        return data

    def points(self, room_id: str) -> list[Point]:
        return list(self._load().get(room_id, []))

    def record(self, room_id: str, done: int, total: int, at: float) -> None:
        pts = self._load().setdefault(room_id, [])
        if pts and at < pts[-1].at:
            return
        if pts and at - pts[-1].at < self.save_every:
            return
        if len(pts) >= 2 and pts[-1].done == done == pts[-2].done and pts[-1].total == total:
            pts[-1] = Point(at, done, total)  # nothing happened: move the last point on
        else:
            pts.append(Point(at, done, total))
            del pts[:-MAX_POINTS]
        self._save()

    def reset(self, room_id: str) -> None:
        """Forget a room's history, so the graph starts from now."""
        if self._load().pop(room_id, None) is not None:
            self._save()

    def record_state(self, state) -> None:
        """Log a tracker poll (a tracker.RoomState): the room's checks done and in total."""
        self.record(state.room_id, sum(len(s.checked) for s in state.slots.values()),
                    sum(s.total for s in state.slots.values()), state.updated_at)

    def _save(self) -> None:
        data = {room: [[p.at, p.done, p.total] for p in pts]
                for room, pts in self._load().items()}
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, separators=(",", ":"))
            f.write("\n")
        os.replace(tmp, self.path)


STEPS = (1, 4, 8, 24)   # hours between plotted points, finest first
MAX_SAMPLES = 24        # past this many points the graph moves to the next step up


@dataclass(frozen=True)
class Series:
    step: int                              # hours between points
    samples: list[tuple[float, int]]       # (unix time, checks done), oldest first
    marks: list[float]                     # the times worth a label on the time axis
    gained_today: int


def _done_at(points: list[Point], at: float) -> int:
    done = points[0].done
    for p in points:
        if p.at > at:
            break
        done = p.done
    return done


def _boundaries(start: float, now: float, hours: int, tz: tzinfo) -> list[float]:
    """Wall-clock multiples of `hours` (midnight-aligned) after `start`, up to `now`."""
    first = datetime.fromtimestamp(start, tz)
    t = first.replace(hour=first.hour - first.hour % hours if hours < 24 else 0,
                      minute=0, second=0, microsecond=0, tzinfo=None)
    out = []
    while True:
        at = t.replace(tzinfo=tz).timestamp()
        if at > now:
            return out
        if at > start:
            out.append(at)
        t += timedelta(hours=hours)


def series(points: list[Point], now_done: int, now: float, tz: tzinfo) -> Series | None:
    """The room's running total over time, at the finest spacing that isn't too dense.

    Points sit on hour boundaries in the event's time zone (every hour, 4, 8, then 24), with
    the first and the live count at either end. None before any history.
    """
    if not points or now <= points[0].at:
        return None
    start = points[0].at
    for hours in STEPS:
        grid = _boundaries(start, now, hours, tz)
        if len(grid) + 2 <= MAX_SAMPLES or hours == STEPS[-1]:
            break
    samples = [(start, points[0].done)] + [(t, _done_at(points, t)) for t in grid] + [(now, now_done)]
    # never let a stale saved point draw the line backwards past the live count
    samples = [(t, min(d, now_done)) for t, d in samples]
    # and only ever up: a total that dipped (a bad poll) is held at its high-water mark
    high = 0
    for i, (t, d) in enumerate(samples):
        high = max(high, d)
        samples[i] = (t, high)
    # Label the day changes when the graph spans a few; otherwise a spread of hours.
    midnights = [t for t in grid if datetime.fromtimestamp(t, tz).hour == 0]
    pool = midnights if hours < 24 and len(midnights) >= 2 else grid
    marks = pool[::max(1, -(-len(pool) // 7))]
    midnight = datetime.combine(datetime.fromtimestamp(now, tz).date(), time.min, tz).timestamp()
    return Series(hours, samples, marks, max(0, now_done - _done_at(points, midnight)))
