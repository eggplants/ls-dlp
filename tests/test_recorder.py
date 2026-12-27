from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from conftest import make_stream

from ls_dlp import recorder
from ls_dlp.recorder import Recording, start
from ls_dlp.ytdlp import Options

if TYPE_CHECKING:
    from subprocess import Popen

FAKE_YT_DLP = """\
import signal, sys, time

print("[youtube] Extracting URL", flush=True)
if "--fail" in sys.argv:
    print("WARNING: something minor", flush=True)
    print("ERROR: [youtube] live0000001: This live event has ended.", flush=True)
    sys.exit(1)
print("1: [ls-dlp:progress] 394 NA", flush=True)
try:
    written = 0
    while True:
        written += 1000
        print(f"1: [ls-dlp:progress] 394 {written}", flush=True)
        print(f"2: [ls-dlp:progress] 140 {written // 10}", flush=True)
        time.sleep(0.02)
except KeyboardInterrupt:
    pass
try:
    print("[ls-dlp:post] Merger started", flush=True)
    time.sleep(0.3)
    print("[ls-dlp:saved] " + sys.argv[sys.argv.index("--paths") + 1] + "/Title [live0000001].mp4", flush=True)
except KeyboardInterrupt:
    print("ERROR: Interrupted by user", flush=True)
    sys.exit(1)
"""

posix = pytest.mark.skipif(os.name != "posix", reason="a child is interrupted by a signal of its own on POSIX only")


class Silent:
    """A child that says nothing and never ends, for what `feed` alone decides."""

    stdout = None

    def poll(self):
        return None


def fed(*lines):
    recording = Recording(make_stream(), cast("Popen[str]", Silent()))
    for line in lines:
        recording.feed(line)
    return recording


def test_what_is_written_adds_up_over_the_formats():
    recording = fed(
        "[youtube] live0000001: Downloading webpage",
        "1: [ls-dlp:progress] 394 1000",
        "2: [ls-dlp:progress] 140 300",
        "1: [ls-dlp:progress] 394 2500",
    )

    assert recording.size == 2800
    assert recording.phase == "recording"


def test_a_recording_is_starting_until_something_is_written():
    assert fed("[youtube] live0000001: Downloading webpage", "[ls-dlp:progress] 394 NA").phase == "starting"


def test_a_postprocessor_after_the_download_means_the_file_is_being_finished():
    before = fed("[ls-dlp:post] MetadataParser started")
    after = fed("[ls-dlp:progress] 394 1000", "[ls-dlp:post] Merger started", "[ls-dlp:progress] 394 9")

    assert before.phase == "starting"
    assert after.phase == "finishing"


def test_the_finished_file_is_what_yt_dlp_names():
    recording = fed("[ls-dlp:saved] /videos/Channel/Title [live0000001].mp4")

    assert recording.saved == Path("/videos/Channel/Title [live0000001].mp4")


def test_the_reason_of_a_failure_is_the_last_error_yt_dlp_gave():
    recording = fed(
        "ERROR: [youtube] live0000001: first",
        "ERROR: [youtube] live0000001: Sign in to confirm you're not a bot",
        "[ls-dlp:progress] 394 10",
        "some trailing line",
    )

    assert recording.reason() == "[youtube] live0000001: Sign in to confirm you're not a bot"
    assert fed("only this").reason() == "only this"
    assert fed().reason() == "yt-dlp said nothing."


@pytest.fixture
def fake_yt_dlp(monkeypatch, tmp_path):
    script = tmp_path / "fake_yt_dlp.py"
    script.write_text(FAKE_YT_DLP, encoding="utf-8")
    monkeypatch.setattr(recorder, "child_command", lambda: [sys.executable, str(script)])
    return script


def until(condition, timeout=10.0):
    """Wait for something a child does in its own time."""
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "the child took too long"
        time.sleep(0.01)


@posix
def test_stopping_a_recording_has_yt_dlp_finish_the_file(fake_yt_dlp, tmp_path):
    recording = start(make_stream(), Options(savedir=tmp_path / "out"))
    until(lambda: recording.phase == "recording")
    assert recording.poll() is None
    assert recording.size > 0

    recording.stop()
    until(lambda: recording.phase == "finishing")
    recording.stop()
    until(lambda: recording.poll() is not None)

    assert recording.poll() == 0
    assert recording.stopped
    assert recording.saved == tmp_path / "out" / "Title [live0000001].mp4"


@posix
def test_a_recording_is_out_of_reach_of_the_terminals_interrupt(fake_yt_dlp, tmp_path):
    recording = start(make_stream(), Options(savedir=tmp_path))
    try:
        assert os.getpgid(recording.process.pid) != os.getpgid(0)
    finally:
        recording.kill()
        recording.process.wait(timeout=10)


def test_killing_a_recording_ends_it_at_once(fake_yt_dlp, tmp_path):
    recording = start(make_stream(), Options(savedir=tmp_path))
    until(lambda: recording.phase == "recording")

    recording.kill()
    until(lambda: recording.poll() is not None)

    assert recording.poll() != 0
    assert recording.stopped
    assert recording.saved is None


def test_a_recording_that_fails_says_why(fake_yt_dlp, tmp_path):
    recording = start(make_stream(), Options(savedir=tmp_path, args=("--fail",)))
    until(lambda: recording.poll() is not None)

    assert recording.poll() == 1
    assert not recording.stopped
    assert recording.reason() == "[youtube] live0000001: This live event has ended."
    recording.stop()
    assert not recording.stopped
