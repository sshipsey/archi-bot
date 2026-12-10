import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from bot import main
from bot.config import load_config
from bot.kickoff import KickoffStore, countdown_frames, go_frame, link_message, run_countdown


def test_countdown_runs_ten_to_one_then_go_with_a_line_each():
    frames = countdown_frames()
    assert [f.big for f in frames] == [str(n) for n in range(10, 0, -1)]
    assert all(f.line for f in frames) and go_frame().big == "GO!" and go_frame().image


def test_every_count_has_a_gif():
    assert all(f.image for f in countdown_frames())


def test_run_countdown_spaces_frames_a_step_apart_and_corrects_for_slow_edits():
    clock, shown, slept = [0.0], [], []

    async def sleep(s):
        slept.append(round(s, 3))
        clock[0] += s

    async def show(frame):
        shown.append(frame.big)
        clock[0] += 0.3   # every edit takes 0.3s

    asyncio.run(run_countdown(show, step=1.0, sleep=sleep, now=lambda: clock[0]))
    assert shown == [str(n) for n in range(10, 0, -1)] + ["GO!"]
    assert slept == [0.7] * 10   # not a full second each: the edit's time counts


def test_flag_is_claimed_once_per_room_and_survives_restart(tmp_path):
    path = str(tmp_path / "started.json")
    store = KickoffStore(path)
    assert store.claim("AbC123", "42") is True and store.claim("AbC123", "43") is False
    assert KickoffStore(path).started_at("AbC123") and KickoffStore(path).claim("Other", "42")
    store.release("AbC123")
    assert store.started_at("AbC123") is None and store.claim("AbC123", "42")


def test_link_message_names_the_event_and_points_at_the_site_without_an_unfurl():
    msg = link_message("https://archipelago.shipsey.io", "SGDR 2027")
    assert "<https://archipelago.shipsey.io>" in msg and "SGDR 2027 is live" in msg


def test_site_url_defaults_and_is_configurable():
    assert load_config({}).site_url == "https://archipelago.shipsey.io"
    assert load_config({"SITE_URL": "https://x.example/"}).site_url == "https://x.example"


def _interaction(manage=True, channel=7):
    return SimpleNamespace(
        channel_id=channel, user=SimpleNamespace(id=42),
        permissions=SimpleNamespace(manage_guild=manage),
        response=SimpleNamespace(send_message=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()))


def _run_start(tmp_path, interaction, rooms, store_cfg):
    async def instant(show, **k):
        await show(go_frame())
    with patch.object(main, "KICKOFF_PATH", str(tmp_path / "started.json")), \
         patch.object(main, "rooms", rooms), \
         patch.object(main, "load_store", lambda: store_cfg), \
         patch.object(main, "post_problem", AsyncMock(return_value=None)), \
         patch.object(main, "run_countdown", instant), \
         patch.object(main.asyncio, "sleep", AsyncMock()):
        asyncio.run(main.start.callback(interaction))


def test_start_needs_manage_server_and_a_watched_room(tmp_path):
    nope = _interaction(manage=False)
    _run_start(tmp_path, nope, {7: MagicMock()}, {"7": {"room_id": "AbC123"}})
    assert "Manage Server" in nope.response.send_message.call_args.args[0]
    unwatched = _interaction()
    _run_start(tmp_path, unwatched, {}, {})
    assert "/watch first" in unwatched.response.send_message.call_args.args[0]
    assert not (tmp_path / "started.json").exists()


def test_start_fires_once_then_refuses_and_posts_the_site_link(tmp_path):
    cfg = {"7": {"room_id": "AbC123"}}
    first = _interaction()
    _run_start(tmp_path, first, {7: MagicMock()}, cfg)
    sent = first.followup.send.await_args_list
    assert len(sent) == 2 and sent[0].kwargs["embed"].description.startswith("# GO!")   # a message per frame
    assert "archipelago.shipsey.io" in first.followup.send.call_args.args[0]
    second = _interaction()
    _run_start(tmp_path, second, {7: MagicMock()}, cfg)
    assert "already been kicked off" in second.response.send_message.call_args.args[0]
    assert not second.followup.send.called


def test_progress_is_only_recorded_once_the_room_has_kicked_off(tmp_path):
    from types import SimpleNamespace
    from bot.history import HistoryStore, Point
    state = SimpleNamespace(room_id="r1", updated_at=100.0,
                            slots={1: SimpleNamespace(checked={1, 2}, total=10)})
    with patch.object(main, "KICKOFF_PATH", str(tmp_path / "started.json")), \
            patch.object(main, "history", HistoryStore(str(tmp_path / "h.json"))):
        main.record_progress(state)
        assert main.history.points("r1") == []       # no /start yet
        KickoffStore(main.KICKOFF_PATH).claim("r1", "1")
        main.record_progress(state)
        assert main.history.points("r1") == [Point(100.0, 2, 10)]
