"""How far the room had got over time, for the progress graph.

Stored as JSON, keyed by archipelago.gg room id, one [unix time, checks done, checks total]
per point:

    {"AbC123": [[1765324800, 5585, 17587], ...]}

The tracker poll offers a point every 30 seconds; one is kept every 10 minutes, and a quiet
stretch (the same count twice running) just moves its last point forward, so the file stays
small. Past MAX_POINTS the oldest half is thinned to hourly, so the start of the event is
coarsened rather than lost.
Recording only runs once /start has kicked the room off (see main.py), which also wipes any
earlier points. The graph works in whole days in the event's time zone, cut from these points.
"""
from __future__ import annotations

import json
import logging
import os
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, time, timedelta, tzinfo

log = logging.getLogger(__name__)

SAVE_EVERY = 10 * 60
MAX_POINTS = 20000      # past this the oldest half is thinned to one point an hour
MAX_LINE = 500          # most vertices in the drawn line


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
            if len(pts) > MAX_POINTS:
                _thin_oldest(pts)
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
    line: list[tuple[float, int]]          # the finer points the line is drawn through


def _thin_oldest(pts: list[Point]) -> None:
    """Shrink the oldest half to the last point of each hour, in place."""
    half = len(pts) // 2
    hourly: dict[int, Point] = {}
    for p in pts[:half]:
        hourly[int(p.at // 3600)] = p
    pts[:half] = hourly.values()
    del pts[:-MAX_POINTS]   # only if thinning wasn't enough: drop the very oldest


def _thin_line(line: list[tuple[float, int]], limit: int) -> list[tuple[float, int]]:
    """At most about `limit` vertices: the last one in each equal slice of time, plus the first.

    The total only goes up, so a slice's last value is exact at its edge and spikes survive.
    """
    if len(line) <= limit:
        return line
    t0, t1 = line[0][0], line[-1][0]
    width = (t1 - t0) / (limit - 1) or 1.0
    last: dict[int, tuple[float, int]] = {}
    for t, d in line:
        last[int((t - t0) / width)] = (t, d)
    out = list(last.values())
    return out if out[0] == line[0] else [line[0]] + out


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
    times = [p.at for p in points]

    def done_at(at: float) -> int:
        i = bisect_right(times, at) - 1
        return points[max(i, 0)].done

    for hours in STEPS:
        grid = _boundaries(start, now, hours, tz)
        if len(grid) + 2 <= MAX_SAMPLES or hours == STEPS[-1]:
            break
    def only_up(rows: list[tuple[float, int]]) -> list[tuple[float, int]]:
        # never past the live count, and never down: a dip (a bad poll) holds the high-water mark
        out, high = [], 0
        for t, d in rows:
            high = max(high, min(d, now_done))
            out.append((t, high))
        return out

    fine = only_up([(p.at, p.done) for p in points if start <= p.at < now] + [(now, now_done)])
    fine_times = [t for t, _ in fine]

    def on_line(at: float) -> int:
        """The line's height at `at`, so a marker sits exactly on it."""
        i = bisect_right(fine_times, at)
        if i == 0:
            return fine[0][1]
        if i == len(fine):
            return fine[-1][1]
        (t0, d0), (t1, d1) = fine[i - 1], fine[i]
        return round(d0 + (d1 - d0) * (at - t0) / (t1 - t0)) if t1 > t0 else d1

    samples = [fine[0]] + [(t, on_line(t)) for t in grid] + [(now, now_done)]
    line = _thin_line(fine, MAX_LINE)
    # Label the day changes when the graph spans a few; otherwise a spread of hours.
    midnights = [t for t in grid if datetime.fromtimestamp(t, tz).hour == 0]
    pool = midnights if hours < 24 and len(midnights) >= 2 else grid
    marks = pool[::max(1, -(-len(pool) // 7))]
    midnight = datetime.combine(datetime.fromtimestamp(now, tz).date(), time.min, tz).timestamp()
    return Series(hours, samples, marks, max(0, now_done - done_at(midnight)), line)
