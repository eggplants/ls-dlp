"""Fakes every test file shares: a yt-dlp to ask, recordings that never start a process, a clock."""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

import pytest

from ls_dlp.ytdlp import Channel, Stream


@pytest.fixture(autouse=True)
def _own_home(monkeypatch, tmp_path):
    """Keep the config files of whoever runs the tests out of them: this program's, and yt-dlp's."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home" / ".config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "home" / ".cache"))


def pytest_collection_modifyitems(config, items):
    """Skip what hits YouTube on GitHub's runners, which it takes for bots."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    skip = pytest.mark.skip(reason="YouTube refuses GitHub's runners")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)


def make_stream(video_id="live0000001", status="is_live", *, title="Title", channel="Channel", start=None):
    return Stream(
        id=video_id,
        url=f"https://www.youtube.com/watch?v={video_id}",
        title=title,
        channel=channel,
        status=status,
        start=start,
    )


class Clock:
    """A clock that only moves when told to."""

    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeAsked:
    """Stands in for `ytdlp.Session`: what each channel and stream reads as, by URL and by ID.

    An exception as an answer is raised instead; a list is handed out in
    order, its last answer repeated.
    """

    def __init__(self, channels=None, streams=None):
        self.channels = channels or {}
        self.streams = streams or {}
        self.asked = []
        self.opened = 0
        self.broken = None

    @contextmanager
    def open(self, options):
        self.opened += 1
        if self.broken is not None:
            raise self.broken
        yield self

    def channel(self, target):
        self.asked.append(target.url)
        return self._answer(self.channels.get(target.url, Channel(name="")))

    def stream(self, target):
        self.asked.append(target.url)
        return self._answer(self.streams[target.id])

    @staticmethod
    def _answer(answer):
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeRecording:
    """Stands in for `recorder.Recording`: a recording that ends when a test says so."""

    def __init__(self, stream):
        self.stream = stream
        self.phase = "recording"
        self.saved = None
        self.stopped = False
        self.size = 0
        self.elapsed = 0.0
        self.code = None
        self.said = "yt-dlp said nothing."
        self.stops = 0
        self.kills = 0

    def poll(self):
        return self.code

    def stop(self):
        self.stopped = True
        self.stops += 1

    def kill(self):
        self.stopped = True
        self.kills += 1

    def reason(self):
        return self.said

    def save(self, path="out/Channel/Title.mp4"):
        self.saved = Path(path)
        self.code = 0

    def fail(self, said="it broke"):
        self.said = said
        self.code = 1


class Launcher:
    """Stands in for `recorder.start`: hands out `FakeRecording`s and keeps them."""

    def __init__(self):
        self.started = []
        self.broken = None

    def __call__(self, stream, options):
        if self.broken is not None:
            raise self.broken
        recording = FakeRecording(stream)
        self.started.append(recording)
        return recording


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def asked():
    return FakeAsked()


@pytest.fixture
def launcher():
    return Launcher()
