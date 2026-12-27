from __future__ import annotations

import logging
from dataclasses import replace

import pytest
from conftest import FakeRecording, make_stream
from rich.console import Console

from ls_dlp import console
from ls_dlp.console import Display, LiveDisplay, Log, countdown, duration, logger, progress, setup, status
from ls_dlp.monitor import Snapshot

EMPTY = Snapshot(channels=0, upcoming=0, unreadable=0, next_check=None, waiting=(), recordings=(), stopping=False)


def snapshot(**fields):
    return replace(EMPTY, **fields)


def recording(phase="recording", size=0, elapsed=0.0, **stream):
    fake = FakeRecording(make_stream(**stream))
    fake.phase, fake.size, fake.elapsed = phase, size, elapsed
    return fake


@pytest.mark.parametrize(
    ("seconds", "text"),
    [(0, "0:00"), (0.2, "0:01"), (59, "0:59"), (60, "1:00"), (3599.5, "1:00:00"), (3725, "1:02:05"), (-5, "0:00")],
)
def test_a_length_of_time_grows_an_hours_part_when_it_needs_one(seconds, text):
    assert duration(seconds) == text


@pytest.mark.parametrize(
    ("fields", "line"),
    [
        ({"channels": 1, "next_check": 42}, "watching 1 channel · next check in 0:42"),
        (
            {"channels": 3, "upcoming": 2, "unreadable": 1, "next_check": 0},
            "watching 3 channels · 2 upcoming · 1 unreadable · next check in 0:00",
        ),
        ({}, "watching"),
        ({"channels": 3, "stopping": True, "recordings": (recording(),)}, "finishing 1 recording · Ctrl+C again kills"),
        ({"stopping": True, "recordings": (recording(), recording())}, "finishing 2 recordings · Ctrl+C again kills"),
    ],
)
def test_the_status_line_says_how_the_watch_stands(fields, line):
    assert status(snapshot(**fields)) == line


def test_a_recording_shows_what_it_is_at_and_how_much_is_written_in_how_long():
    assert progress(recording("starting")) == "starting"
    assert progress(recording("recording", size=1_500_000, elapsed=65)) == "1.5 MB in 1:05"
    assert progress(recording("finishing", size=2_000_000_000, elapsed=3600)) == "finishing · 2.0 GB in 1:00:00"


def test_a_stream_that_is_coming_up_counts_down_to_its_start():
    assert countdown(make_stream(status="is_upcoming", start=1000.0), now=400.0) == "starts in 10:00"
    assert countdown(make_stream(status="is_upcoming", start=1000.0), now=1000.0) == "starts any moment"
    assert countdown(make_stream(status="is_upcoming"), now=0.0) == "waiting"


@pytest.mark.parametrize(
    ("flags", "out", "err"),
    [
        ({}, "hello\n", "careful\nerror: broken\n"),
        ({"quiet": True}, "", "careful\nerror: broken\n"),
    ],
)
def test_setup_splits_the_warnings_from_the_rest(capsys, flags, out, err):
    setup(**flags)
    logger.info("hello")
    logger.warning("careful")
    logger.error("broken")
    assert capsys.readouterr() == (out, err)


def test_setup_replaces_what_it_set_up_before(capsys):
    setup()
    setup()
    logger.info("once")
    assert capsys.readouterr().out == "once\n"


def test_setup_hands_back_the_display_the_flags_ask_for():
    assert isinstance(setup(), LiveDisplay)
    assert type(setup(quiet=True)) is Display
    assert isinstance(setup(verbose=True), Log)
    assert isinstance(setup(quiet=True, verbose=True), Log)


def test_verbose_logs_everything_with_a_timestamp_what_yt_dlp_writes_included(capsys):
    setup(verbose=True)
    logging.getLogger("ls_dlp.yt_dlp").debug("[live0000001] [youtube] Extracting URL")
    logger.info("live: Channel")

    err = capsys.readouterr().err.splitlines()
    assert err[0].endswith("DEBUG   ls_dlp.yt_dlp: [live0000001] [youtube] Extracting URL")
    assert err[1].endswith("INFO    ls_dlp: live: Channel")


def test_what_yt_dlp_writes_stays_out_of_the_way_otherwise(capsys):
    setup()
    logging.getLogger("ls_dlp.yt_dlp").debug("[live0000001] [youtube] Extracting URL")
    assert capsys.readouterr() == ("", "")


def test_a_title_is_printed_as_it_is(capsys):
    setup()
    logger.info("live: %s", "[bold]not markup[/bold] :smile: 100%")
    assert capsys.readouterr().out == "live: [bold]not markup[/bold] :smile: 100%\n"


def test_the_live_lines_name_every_recording_and_every_stream_waited_for():
    display = LiveDisplay()
    shown = snapshot(
        channels=2,
        next_check=30,
        recordings=(recording(size=1_500_000, elapsed=65, video_id="live0000001", title="Now [1/2]"),),
        waiting=(make_stream("soon0000001", "is_upcoming", title="Later"),),
    )
    out = Console(width=120, color_system=None)

    with out.capture() as capture:
        out.print(display.render(shown))

    lines = [line.rstrip() for line in capture.get().splitlines()]
    assert lines[0].endswith("watching 2 channels · next check in 0:30")
    assert lines[1] == "● Channel · Now [1/2] [live0000001] 1.5 MB in 1:05"
    assert lines[2] == "○ Channel · Later [soon0000001]     waiting"


def test_the_live_lines_stay_down_where_there_is_no_terminal(capsys):
    display = setup()
    display.update(snapshot(channels=1, next_check=30))
    display.close()

    assert capsys.readouterr() == ("", "")


def test_verbose_says_how_far_each_recording_has_got_every_so_often(monkeypatch, caplog):
    clock = [0.0]
    monkeypatch.setattr(console.time, "monotonic", lambda: clock[0])
    display = Log()
    shown = snapshot(recordings=(recording(size=1_500_000, elapsed=65),))

    with caplog.at_level(logging.INFO, logger="ls_dlp"):
        display.update(shown)
        clock[0] = 59.0
        display.update(shown)
        assert caplog.messages == []
        clock[0] = 60.0
        display.update(shown)
        display.update(shown)

    assert caplog.messages == ["recording: Channel · Title [live0000001]: 1.5 MB in 1:05"]
