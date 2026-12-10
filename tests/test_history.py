from datetime import datetime
from zoneinfo import ZoneInfo

from bot.history import HistoryStore, Point, series

NY = ZoneInfo("America/New_York")


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=NY).timestamp()


def test_record_keeps_a_point_per_interval(tmp_path):
    store = HistoryStore(str(tmp_path / "h.json"), save_every=900)
    store.record("r", 10, 100, 1000.0)
    store.record("r", 11, 100, 1500.0)   # too soon
    store.record("r", 12, 100, 1900.0)
    assert [p.done for p in store.points("r")] == [10, 12]


def test_quiet_stretch_moves_the_last_point_on(tmp_path):
    store = HistoryStore(str(tmp_path / "h.json"), save_every=10)
    for i, t in enumerate((0, 20, 40, 60, 80)):
        store.record("r", 5, 100, float(t))
    assert store.points("r") == [Point(0, 5, 100), Point(80, 5, 100)]
    store.record("r", 6, 100, 100.0)
    assert [p.done for p in store.points("r")] == [5, 5, 6]


def test_reset_forgets_one_room(tmp_path):
    path = str(tmp_path / "h.json")
    store = HistoryStore(path)
    store.record("a", 1, 9, 1.0)
    store.record("b", 2, 9, 1.0)
    store.reset("a")
    assert store.points("a") == [] and len(HistoryStore(path).points("b")) == 1


def test_survives_a_restart_and_keeps_rooms_apart(tmp_path):
    path = str(tmp_path / "h.json")
    HistoryStore(path).record("a", 3, 9, 1.0)
    again = HistoryStore(path)
    assert again.points("a") == [Point(1.0, 3, 9)]
    assert again.points("b") == []


def test_corrupt_file_starts_again(tmp_path):
    path = tmp_path / "h.json"
    path.write_text("{nope")
    store = HistoryStore(str(path))
    assert store.points("a") == []
    store.record("a", 1, 2, 5.0)
    assert store.points("a") == [Point(5.0, 1, 2)]


def hourly(day, h0, h1, start_done, per_hour):
    return [Point(at(day, h), start_done + per_hour * (h - h0), 1000) for h in range(h0, h1 + 1)]


def test_a_short_history_is_plotted_hourly():
    pts = hourly(9, 8, 14, 0, 10)
    s = series(pts, now_done=70, now=at(9, 14, 30), tz=NY)
    assert s.step == 1
    assert s.samples[0] == (at(9, 8), 0) and s.samples[-1] == (at(9, 14, 30), 70)
    assert [round((t - at(9, 8)) / 3600) for t, _ in s.samples[1:-1]] == [1, 2, 3, 4, 5, 6]


def test_it_steps_up_when_hourly_gets_dense():
    pts = hourly(7, 0, 23, 0, 1) + hourly(8, 0, 23, 24, 1) + hourly(9, 0, 12, 48, 1)
    s = series(pts, now_done=61, now=at(9, 12, 30), tz=NY)
    assert s.step == 4 and len(s.samples) <= 24
    assert all(datetime.fromtimestamp(t, NY).hour % 4 == 0 for t, _ in s.samples[1:-1])


def test_a_long_history_ends_up_daily():
    pts = [Point(at(1, 12), 0, 1000)] + [Point(at(d, 12), d * 10, 1000) for d in range(2, 30)]
    s = series(pts, now_done=300, now=at(30, 12), tz=NY)
    assert s.step == 24
    assert all(datetime.fromtimestamp(t, NY).hour == 0 for t, _ in s.samples[1:-1])


def test_gained_today_counts_from_us_east_midnight():
    pts = [Point(at(8, 20), 100, 1000), Point(at(8, 23, 30), 150, 1000), Point(at(9, 9), 300, 1000)]
    assert series(pts, now_done=450, now=at(9, 14), tz=NY).gained_today == 300


def test_the_line_never_runs_past_the_live_count():
    pts = [Point(at(9, 8), 0, 100), Point(at(9, 9), 50, 100), Point(at(9, 10), 90, 100)]
    s = series(pts, now_done=60, now=at(9, 10, 30), tz=NY)
    assert max(d for _, d in s.samples) == 60


def test_no_history_means_no_series():
    assert series([], 0, at(9, 12), NY) is None
    assert series([Point(at(9, 12), 5, 10)], 5, at(9, 12), NY) is None


def test_the_line_only_ever_goes_up():
    pts = [Point(at(9, 8), 10, 100), Point(at(9, 9), 40, 100), Point(at(9, 10), 25, 100),
           Point(at(9, 11), 50, 100)]
    s = series(pts, now_done=60, now=at(9, 11, 30), tz=NY)
    done = [d for _, d in s.samples]
    assert done == sorted(done) and done[-1] == 60


def test_labels_fall_on_day_changes_when_the_graph_spans_days():
    pts = hourly(7, 0, 23, 0, 1) + hourly(8, 0, 23, 24, 1) + hourly(9, 0, 12, 48, 1)
    s = series(pts, now_done=61, now=at(9, 12, 30), tz=NY)
    assert [datetime.fromtimestamp(t, NY).strftime("%d %H") for t in s.marks] == ["08 00", "09 00"]
    short = series(hourly(9, 8, 14, 0, 10), now_done=70, now=at(9, 14, 30), tz=NY)
    assert 1 <= len(short.marks) <= 7


def test_markers_sit_on_the_drawn_line():
    pts = [Point(at(9, 8), 0, 100), Point(at(9, 8, 50), 30, 100), Point(at(9, 9, 10), 60, 100)]
    s = series(pts, now_done=60, now=at(9, 9, 20), tz=NY)
    nine = next(d for t, d in s.samples if t == at(9, 9))
    assert 30 < nine < 60     # between the 8:50 and 9:10 points, as the line is


def test_the_line_keeps_ten_minute_detail_but_markers_stay_coarse():
    pts = [Point(at(9, 8) + i * 600, i * 5, 1000) for i in range(30)]
    s = series(pts, now_done=150, now=at(9, 8) + 30 * 600, tz=NY)
    assert len(s.line) == 31 and len(s.samples) <= 8 and s.step == 1


def test_a_long_line_is_thinned_but_keeps_both_ends_and_the_spike():
    from bot.history import MAX_LINE
    pts = [Point(at(1, 0) + i * 600, i if i < 2000 else i + 5000, 90000) for i in range(4000)]
    s = series(pts, now_done=9000, now=at(1, 0) + 4000 * 600, tz=NY)
    assert len(s.line) <= MAX_LINE + 1
    assert s.line[0][1] == 0 and s.line[-1][1] == 9000
    ds = [d for _, d in s.line]
    assert ds == sorted(ds) and max(b - a for a, b in zip(ds, ds[1:])) >= 5000   # the jump survives


def test_past_the_cap_the_oldest_points_are_thinned_not_dropped(tmp_path):
    import bot.history as h
    store = HistoryStore(str(tmp_path / "h.json"), save_every=0)
    cap = h.MAX_POINTS
    try:
        h.MAX_POINTS = 40
        for i in range(60):
            store.record("r", i, 100, 1000.0 + i * 600)   # a point every 10 minutes
    finally:
        h.MAX_POINTS = cap
    pts = store.points("r")
    assert len(pts) <= 41 and pts[0].at < 1000.0 + 3600     # the start of the event is still there
    assert pts[-1].done == 59
