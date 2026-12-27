from __future__ import annotations

import logging
from pathlib import Path

import pytest
from conftest import make_stream

from ls_dlp.console import Display
from ls_dlp.errors import CookieError, ProbeError
from ls_dlp.monitor import GIVE_UP, MAX_BACKOFF, MAX_WAIT, Monitor
from ls_dlp.target import parse_target
from ls_dlp.ytdlp import Channel, Options

CHANNEL = "https://www.youtube.com/@channel"
OTHER = "https://www.youtube.com/@other"
STREAM = "https://www.youtube.com/watch?v=stream00001"

NOON = 1_800_000_000.0


@pytest.fixture
def watch(asked, launcher, clock):
    """Build a monitor over the fakes, its clock also telling the time of day."""

    def build(*urls, interval=60.0, display=None):
        return Monitor(
            [parse_target(url) for url in urls],
            Options(savedir=Path("out")),
            display or Display(),
            interval=interval,
            open_session=asked.open,
            launch=launcher,
            clock=clock,
            now=lambda: NOON + clock.now,
        )

    return build


@pytest.fixture
def lines(caplog):
    """Every line the monitor has logged so far, as `(level, message)`."""
    caplog.set_level(logging.DEBUG, logger="ls_dlp")
    return lambda: [(record.levelname, record.getMessage()) for record in caplog.records]


def test_a_stream_that_is_live_on_a_channel_gets_one_recording(watch, asked, launcher, clock, lines):
    asked.channels[CHANNEL] = Channel("Channel", (make_stream("live0000001"),))
    monitor = watch(CHANNEL)

    assert monitor.tick()
    clock.advance(60)
    assert monitor.tick()

    assert [recording.stream.id for recording in launcher.started] == ["live0000001"]
    assert lines() == [("INFO", "live: Channel · Title [live0000001]")]
    assert monitor.snapshot().recordings == tuple(launcher.started)


def test_every_stream_that_is_live_at_once_is_recorded_side_by_side(watch, asked, launcher):
    asked.channels[CHANNEL] = Channel("Channel", (make_stream("live0000001"), make_stream("live0000002")))
    asked.channels[OTHER] = Channel("Other", (make_stream("live0000003"),))

    watch(CHANNEL, OTHER).tick()

    assert [recording.stream.id for recording in launcher.started] == ["live0000001", "live0000002", "live0000003"]


def test_a_stream_that_is_coming_up_on_a_channel_is_counted_but_left_alone(watch, asked, launcher):
    asked.channels[CHANNEL] = Channel("Channel", (make_stream("soon0000001", "is_upcoming"),))
    monitor = watch(CHANNEL)

    monitor.tick()

    assert launcher.started == []
    assert monitor.snapshot().upcoming == 1


def test_a_channel_is_read_once_per_interval(watch, asked, clock):
    monitor = watch(CHANNEL, interval=60)

    monitor.tick()
    clock.advance(59)
    monitor.tick()
    assert asked.asked == [CHANNEL]
    assert monitor.snapshot().next_check == 1

    clock.advance(1)
    monitor.tick()
    assert asked.asked == [CHANNEL, CHANNEL]
    assert asked.opened == 2


def test_a_stream_that_was_recorded_is_not_recorded_again_while_it_is_still_listed(
    watch, asked, launcher, clock, lines
):
    asked.channels[CHANNEL] = Channel("Channel", (make_stream("live0000001"),))
    monitor = watch(CHANNEL)
    monitor.tick()

    launcher.started[0].save("out/Channel/Title [live0000001].mp4")
    clock.advance(60)
    assert monitor.tick()

    assert len(launcher.started) == 1
    assert monitor.snapshot().recordings == ()
    assert lines()[-1] == ("INFO", "saved: out/Channel/Title [live0000001].mp4")


def test_a_recording_that_fails_is_tried_again_after_a_wait_that_doubles(watch, asked, launcher, clock, lines):
    asked.channels[CHANNEL] = Channel("Channel", (make_stream("live0000001"),))
    monitor = watch(CHANNEL, interval=60)
    monitor.tick()

    launcher.started[0].fail("Sign in to confirm you're not a bot")
    monitor.tick()
    assert lines()[-1] == (
        "WARNING",
        "failed: Channel · Title [live0000001]: Sign in to confirm you're not a bot (next try in 1:00)",
    )
    clock.advance(59)
    monitor.tick()
    assert len(launcher.started) == 1

    clock.advance(1)
    monitor.tick()
    assert len(launcher.started) == 2

    launcher.started[1].fail()
    monitor.tick()
    assert lines()[-1][1].endswith("(next try in 2:00)")
    clock.advance(60)
    monitor.tick()
    assert len(launcher.started) == 2
    clock.advance(60)
    monitor.tick()
    assert len(launcher.started) == 3


def test_the_wait_after_a_failure_stops_growing(watch, asked, launcher, clock, lines):
    asked.channels[CHANNEL] = Channel("Channel", (make_stream("live0000001"),))
    monitor = watch(CHANNEL, interval=60)
    for _ in range(8):
        monitor.tick()
        launcher.started[-1].fail()
        monitor.tick()
        clock.advance(MAX_BACKOFF)

    assert lines()[-1][1].endswith("(next try in 15:00)")


def test_a_recording_that_cannot_be_started_counts_as_failed(watch, asked, launcher, lines):
    asked.channels[CHANNEL] = Channel("Channel", (make_stream("live0000001"),))
    launcher.broken = OSError(8, "Exec format error")

    assert watch(CHANNEL).tick()

    assert lines()[-1] == (
        "WARNING",
        "failed: Channel · Title [live0000001]: yt-dlp did not start: Exec format error (next try in 1:00)",
    )


def test_a_channel_that_cannot_be_read_is_warned_about_once_and_said_to_be_back(watch, asked, clock, lines):
    asked.channels[CHANNEL] = [ProbeError("HTTP Error 500"), ProbeError("HTTP Error 500"), Channel("Channel")]
    monitor = watch(CHANNEL)

    monitor.tick()
    clock.advance(60)
    monitor.tick()
    assert lines() == [("WARNING", f"{CHANNEL}: HTTP Error 500")]
    assert monitor.snapshot().unreadable == 1

    clock.advance(60)
    monitor.tick()
    assert lines()[-1] == ("INFO", f"{CHANNEL}: read again.")
    assert monitor.snapshot().unreadable == 0


def test_one_channel_that_cannot_be_read_does_not_keep_the_others_from_being_read(watch, asked, launcher):
    asked.channels[CHANNEL] = ProbeError("HTTP Error 404")
    asked.channels[OTHER] = Channel("Other", (make_stream("live0000003"),))

    watch(CHANNEL, OTHER).tick()

    assert [recording.stream.id for recording in launcher.started] == ["live0000003"]


def test_cookies_that_cannot_be_loaded_are_warned_about_once_and_tried_again_next_time(watch, asked, clock, lines):
    asked.broken = CookieError("could not find chrome cookies database")
    monitor = watch(CHANNEL, OTHER)

    assert monitor.tick()
    monitor.tick()
    clock.advance(60)
    monitor.tick()
    assert lines() == [("WARNING", "cookies: could not find chrome cookies database")]
    assert asked.opened == 2

    asked.broken = None
    clock.advance(60)
    monitor.tick()
    assert lines()[-1] == ("INFO", "cookies: read again.")
    assert asked.asked == [CHANNEL, OTHER]


def test_a_stream_given_by_its_url_is_waited_for_recorded_and_then_done_with(watch, asked, launcher, clock, lines):
    soon = make_stream("stream00001", "is_upcoming", start=NOON + 300)
    asked.streams["stream00001"] = [soon, make_stream("stream00001")]
    monitor = watch(STREAM, interval=60)

    assert monitor.tick()
    assert monitor.snapshot().waiting == (soon,)
    assert monitor.snapshot().next_check is None
    assert lines()[0][1].startswith("waiting: Channel · Title [stream00001] (starts ")

    clock.advance(299)
    monitor.tick()
    assert asked.asked == [STREAM]

    clock.advance(1)
    assert monitor.tick()
    assert [recording.stream.id for recording in launcher.started] == ["stream00001"]
    assert monitor.snapshot().waiting == ()

    launcher.started[0].save()
    assert not monitor.tick()
    assert monitor.ok


@pytest.mark.parametrize(
    ("start", "wait"),
    [
        (NOON + 86400, MAX_WAIT),
        (NOON - 30, 60),
        (None, 60),
    ],
)
def test_a_stream_that_is_coming_up_is_read_again_at_its_start_but_neither_too_late_nor_too_often(
    watch, asked, clock, start, wait
):
    asked.streams["stream00001"] = make_stream("stream00001", "is_upcoming", start=start)
    monitor = watch(STREAM, interval=60)

    monitor.tick()
    clock.advance(wait - 1)
    monitor.tick()
    assert len(asked.asked) == 1
    clock.advance(1)
    monitor.tick()
    assert len(asked.asked) == 2


@pytest.mark.parametrize(
    ("status", "what"),
    [("was_live", "is over"), ("post_live", "is over"), ("not_live", "is not a live stream")],
)
def test_a_stream_given_by_its_url_that_is_not_live_is_given_up_on(watch, asked, launcher, lines, status, what):
    asked.streams["stream00001"] = make_stream("stream00001", status)
    monitor = watch(STREAM)

    assert not monitor.tick()

    assert not monitor.ok
    assert launcher.started == []
    assert lines() == [("ERROR", f"gave up: Channel · Title [stream00001] {what}; yt-dlp itself downloads it.")]


def test_a_stream_given_by_its_url_that_cannot_be_read_is_given_up_on_after_a_few_tries(watch, asked, clock, lines):
    asked.streams["stream00001"] = ProbeError("[stream00001] This video is unavailable")
    monitor = watch(STREAM, interval=60)

    for _ in range(GIVE_UP - 1):
        assert monitor.tick()
        clock.advance(MAX_BACKOFF)
    assert not monitor.tick()

    assert not monitor.ok
    assert lines()[0] == ("WARNING", f"{STREAM}: [stream00001] This video is unavailable")
    assert lines()[-1] == ("ERROR", f"gave up: {STREAM}: [stream00001] This video is unavailable")
    assert monitor.snapshot().unreadable == 0


def test_a_stream_given_by_its_url_whose_recording_keeps_failing_is_given_up_on(watch, asked, launcher, clock, lines):
    asked.streams["stream00001"] = make_stream("stream00001")
    monitor = watch(STREAM, interval=60)

    for attempt in range(GIVE_UP):
        assert monitor.tick()
        launcher.started[-1].fail("Requested format is not available")
        assert monitor.tick() is (attempt < GIVE_UP - 1)
        clock.advance(MAX_BACKOFF)

    assert len(launcher.started) == GIVE_UP
    assert not monitor.ok
    assert lines()[-1] == ("ERROR", "gave up: Channel · Title [stream00001]: Requested format is not available")


def test_a_stream_is_not_read_while_it_is_being_recorded(watch, asked, launcher, clock):
    asked.streams["stream00001"] = make_stream("stream00001")
    monitor = watch(STREAM, interval=60)

    monitor.tick()
    clock.advance(600)
    monitor.tick()

    assert asked.asked == [STREAM]
    assert len(launcher.started) == 1


def test_stopping_has_every_recording_finish_and_starts_nothing_new(watch, asked, launcher, clock, lines):
    asked.channels[CHANNEL] = Channel("Channel", (make_stream("live0000001"),))
    monitor = watch(CHANNEL)
    monitor.tick()
    asked.channels[CHANNEL] = Channel("Channel", (make_stream("live0000001"), make_stream("live0000002")))

    monitor.stop()
    monitor.stop()
    clock.advance(60)
    assert monitor.tick()

    assert monitor.snapshot().stopping
    assert launcher.started[0].stops == 2
    assert len(launcher.started) == 1
    assert lines()[-1] == ("INFO", "stopping: 1 recording to finish; Ctrl+C again kills.")

    launcher.started[0].save()
    assert not monitor.tick()
    assert lines()[-1] == ("INFO", "saved: out/Channel/Title.mp4")


def test_a_recording_that_was_stopped_before_it_wrote_anything_is_no_failure(watch, asked, launcher, lines):
    asked.channels[CHANNEL] = Channel("Channel", (make_stream("live0000001"),))
    monitor = watch(CHANNEL)
    monitor.tick()

    monitor.stop()
    launcher.started[0].code = 1
    assert not monitor.tick()

    assert lines()[-1] == ("INFO", "stopped: Channel · Title [live0000001]")
    assert monitor.ok


def test_a_recording_that_ends_well_without_a_file_is_not_recorded_again(watch, asked, launcher, clock, lines):
    asked.channels[CHANNEL] = Channel("Channel", (make_stream("live0000001"),))
    monitor = watch(CHANNEL)
    monitor.tick()

    launcher.started[0].code = 0
    clock.advance(60)
    monitor.tick()

    assert lines()[-1] == ("INFO", "finished: Channel · Title [live0000001] (yt-dlp wrote no new file)")
    assert len(launcher.started) == 1


def test_run_goes_round_until_nothing_is_left_and_reports_how_it_stands(watch, asked, launcher):
    asked.streams["stream00001"] = make_stream("stream00001")

    class Once(Display):
        def __init__(self):
            self.snapshots = []
            self.closed = False

        def update(self, snapshot):
            self.snapshots.append(snapshot)
            launcher.started[0].save()

        def close(self):
            self.closed = True

    display = Once()

    assert watch(STREAM, display=display).run()

    assert [len(snapshot.recordings) for snapshot in display.snapshots] == [1]
    assert display.closed


def test_run_cut_short_kills_the_recordings(watch, asked, launcher):
    asked.channels[CHANNEL] = Channel("Channel", (make_stream("live0000001"),))

    class Interrupted(Display):
        closed = False

        def update(self, snapshot):
            raise KeyboardInterrupt

        def close(self):
            self.closed = True

    display = Interrupted()

    with pytest.raises(KeyboardInterrupt):
        watch(CHANNEL, display=display).run()

    assert launcher.started[0].kills == 1
    assert display.closed
