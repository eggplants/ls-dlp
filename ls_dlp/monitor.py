"""The watch itself: read what is live, start a recording for it, see every recording out.

A `Monitor` goes round in ticks. Each one takes in the recordings that have
ended, and -- when it is time -- opens a yt-dlp session to read every channel
and every stream that is waited for. Whatever is live and neither being
recorded nor recorded already gets a recording of its own, so several
streams are written side by side.

A channel is read every `interval` seconds, for as long as the watch runs.
A stream given by its own URL is read again when it is scheduled to start,
though never later than `MAX_WAIT` from now, since a start gets moved; once
it is recorded, it is done with. A recording that fails is tried again after
a wait that doubles up to `MAX_BACKOFF`, for as long as the stream is live.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from .console import duration, logger
from .errors import CookieError, ProbeError
from .recorder import start
from .ytdlp import session

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from contextlib import AbstractContextManager

    from .console import Display
    from .recorder import Recording
    from .target import Target
    from .ytdlp import Options, Session, Stream

TICK = 0.5
MAX_BACKOFF = 900.0
MAX_WAIT = 600.0
GIVE_UP = 5


@dataclass
class _Awaited:
    """A stream given by its own URL, until it is recorded."""

    target: Target
    due: float = 0.0
    stream: Stream | None = None
    unread: int = 0


@dataclass(frozen=True)
class Snapshot:
    """What a `Display` draws: the watch as it stands after a tick."""

    channels: int
    upcoming: int
    unreadable: int
    next_check: float | None
    waiting: tuple[Stream, ...]
    recordings: tuple[Recording, ...]
    stopping: bool


class Monitor:
    """Watch channels and streams, and record what goes live."""

    def __init__(
        self,
        targets: Iterable[Target],
        options: Options,
        display: Display,
        *,
        interval: float = 60.0,
        open_session: Callable[[Options], AbstractContextManager[Session]] = session,
        launch: Callable[[Stream, Options], Recording] = start,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], float] = time.time,
    ) -> None:
        """Set a watch up.

        Args:
            targets: The channels to watch and the streams to wait for.
            options: What yt-dlp is run with.
            display: Where to show how the watch stands.
            interval: The seconds between two reads of the channels.
            open_session: What opens the yt-dlp that is asked what is live.
            launch: What starts a recording.
            clock: What waits are measured on.
            now: The time of day, to compare a scheduled start with.
        """
        targets = list(targets)
        self._channels = [target for target in targets if target.kind == "channel"]
        self._awaited = {target.id: _Awaited(target) for target in targets if target.kind == "stream"}
        self._options = options
        self._display = display
        self._interval = interval
        self._open_session = open_session
        self._launch = launch
        self._clock = clock
        self._now = now
        self._recordings: dict[str, Recording] = {}
        self._done: set[str] = set()
        self._failures: dict[str, int] = {}
        self._retry_at: dict[str, float] = {}
        self._troubles: dict[str, str] = {}
        self._upcoming: dict[str, int] = {}
        self._next_channels = clock()
        self._stopping = False
        self._announced = False
        self._wake = threading.Event()
        self.ok = True

    def run(self) -> bool:
        """Watch until nothing is left to watch or `stop()` is called.

        Returns:
            Whether every stream given by its own URL was recorded.

        Raises:
            KeyboardInterrupt: The watch was cut short; the recordings under way are killed.
        """
        try:
            while self.tick():
                self._display.update(self.snapshot())
                self._wake.wait(TICK)
                self._wake.clear()
        except KeyboardInterrupt:
            for recording in self._recordings.values():
                recording.kill()
            raise
        finally:
            self._display.close()
        return self.ok

    def stop(self) -> None:
        """Wind the watch down: nothing new is started, every recording finishes its file.

        Safe to call from a signal handler, and more than once.
        """
        self._stopping = True
        for recording in list(self._recordings.values()):
            recording.stop()
        self._wake.set()

    def tick(self) -> bool:
        """Go round once: take in what has ended, read what is due.

        Returns:
            Whether anything is left to watch or to wait for.
        """
        self._reap()
        if self._stopping:
            if self._recordings and not self._announced:
                self._announced = True
                logger.info(
                    "stopping: %d recording%s to finish; Ctrl+C again kills.",
                    len(self._recordings),
                    "" if len(self._recordings) == 1 else "s",
                )
            return bool(self._recordings)
        self._read()
        return bool(self._channels or self._awaited or self._recordings)

    def snapshot(self) -> Snapshot:
        """The watch as it stands, for a `Display` to draw."""
        return Snapshot(
            channels=len(self._channels),
            upcoming=sum(self._upcoming.values()),
            unreadable=len(self._troubles),
            next_check=max(0.0, self._next_channels - self._clock()) if self._channels else None,
            waiting=tuple(awaited.stream for awaited in self._awaited.values() if awaited.stream is not None),
            recordings=tuple(self._recordings.values()),
            stopping=self._stopping,
        )

    def _read(self) -> None:
        """Read every channel and every awaited stream whose time has come, in one session."""
        clock = self._clock()
        channels = self._channels if clock >= self._next_channels else []
        awaited = [a for a in self._awaited.values() if clock >= a.due and a.target.id not in self._recordings]
        if not channels and not awaited:
            return
        if channels:
            self._next_channels = clock + self._interval
        for one in awaited:
            one.due = clock + self._interval
        try:
            with self._open_session(self._options) as asked:
                for channel in channels:
                    if not self._stopping:
                        self._read_channel(asked, channel)
                for one in awaited:
                    if not self._stopping:
                        self._read_stream(asked, one)
        except CookieError as exc:
            self._trouble("cookies", str(exc))
        else:
            self._settled("cookies")

    def _read_channel(self, asked: Session, channel: Target) -> None:
        try:
            read = asked.channel(channel)
        except CookieError:
            raise
        except ProbeError as exc:
            self._trouble(channel.url, str(exc))
            return
        self._settled(channel.url)
        self._upcoming[channel.url] = sum(stream.status == "is_upcoming" for stream in read.streams)
        for stream in read.streams:
            if stream.status == "is_live":
                self._consider(stream)

    def _read_stream(self, asked: Session, awaited: _Awaited) -> None:
        target = awaited.target
        try:
            stream = asked.stream(target)
        except CookieError:
            raise
        except ProbeError as exc:
            awaited.unread += 1
            if awaited.unread >= GIVE_UP:
                self._give_up(target.id, f"{target.url}: {exc}")
            else:
                self._trouble(target.url, str(exc))
                awaited.due = self._clock() + self._backoff(awaited.unread)
            return
        self._settled(target.url)
        awaited.unread = 0
        if stream.status == "is_live":
            awaited.stream = None
            self._consider(stream)
        elif stream.status == "is_upcoming":
            if awaited.stream is None or awaited.stream.start != stream.start:
                logger.info("waiting: %s%s", stream.label, _starts(stream))
            awaited.stream = stream
            if stream.start is not None:
                until = stream.start - self._now()
                awaited.due = self._clock() + min(max(until, self._interval), MAX_WAIT)
        else:
            what = "is over" if stream.status in {"was_live", "post_live"} else "is not a live stream"
            self._give_up(target.id, f"{stream.label} {what}; yt-dlp itself downloads it.")

    def _consider(self, stream: Stream) -> None:
        """Start recording a live stream, unless that is under way, done, or to be left alone for now."""
        if stream.id in self._recordings or stream.id in self._done:
            return
        if self._clock() < self._retry_at.get(stream.id, 0.0):
            return
        logger.info("live: %s", stream.label)
        try:
            self._recordings[stream.id] = self._launch(stream, self._options)
        except OSError as exc:
            self._failed(stream, f"yt-dlp did not start: {exc.strerror or exc}")

    def _reap(self) -> None:
        """Take in every recording that has ended."""
        for video_id, recording in list(self._recordings.items()):
            code = recording.poll()
            if code is None:
                continue
            del self._recordings[video_id]
            if recording.saved is not None:
                logger.info("saved: %s", recording.saved)
            elif recording.stopped:
                logger.info("stopped: %s", recording.stream.label)
                continue
            elif code == 0:
                logger.info("finished: %s (yt-dlp wrote no new file)", recording.stream.label)
            else:
                self._failed(recording.stream, recording.reason())
                continue
            self._done.add(video_id)
            self._failures.pop(video_id, None)
            self._retry_at.pop(video_id, None)
            self._awaited.pop(video_id, None)

    def _failed(self, stream: Stream, reason: str) -> None:
        """Note a recording that failed, and when the stream may be tried again."""
        count = self._failures[stream.id] = self._failures.get(stream.id, 0) + 1
        awaited = self._awaited.get(stream.id)
        if awaited is not None and count >= GIVE_UP:
            self._give_up(stream.id, f"{stream.label}: {reason}")
            return
        wait = self._backoff(count)
        self._retry_at[stream.id] = self._clock() + wait
        if awaited is not None:
            awaited.due = self._retry_at[stream.id]
        logger.warning("failed: %s: %s (next try in %s)", stream.label, reason, duration(wait))

    def _give_up(self, video_id: str, why: str) -> None:
        """Stop waiting for a stream given by its own URL."""
        awaited = self._awaited.pop(video_id, None)
        if awaited is not None:
            self._troubles.pop(awaited.target.url, None)
        self.ok = False
        logger.error("gave up: %s", why)

    def _backoff(self, count: int) -> float:
        """How long to wait after `count` failures in a row."""
        return max(self._interval, min(self._interval * 2 ** (count - 1), MAX_BACKOFF))

    def _trouble(self, key: str, message: str) -> None:
        """Warn that something could not be read, unless that was said the last time already."""
        if self._troubles.get(key) != message:
            self._troubles[key] = message
            logger.warning("%s: %s", key, message)

    def _settled(self, key: str) -> None:
        """Say that what could not be read is read again."""
        if self._troubles.pop(key, None) is not None:
            logger.info("%s: read again.", key)


def _starts(stream: Stream) -> str:
    """When a stream that is coming up starts, as the tail of a line about it."""
    if stream.start is None:
        return ""
    local = datetime.fromtimestamp(stream.start, UTC).astimezone()
    return f" (starts {local:%Y-%m-%d %H:%M})"
