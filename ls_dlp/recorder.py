"""A recording: one yt-dlp child, writing one stream to disk.

The child runs in a session of its own, so that the terminal's Ctrl+C
reaches this program only. That leaves it to `Recording.stop()` to pass the
interrupt on, exactly once: yt-dlp takes the first as the request to stop
downloading and put the file together, and a second would cut that short.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from .ytdlp import POST_MARK, PROGRESS_MARK, SAVED_MARK, child_command, log, record_args

if TYPE_CHECKING:
    from collections.abc import Callable

    from .ytdlp import Options, Stream

Phase = Literal["starting", "recording", "finishing"]

TAIL = 50

_PROGRESS = re.compile(rf"{re.escape(PROGRESS_MARK)} (?P<format>\S+) (?P<bytes>\d+)")
_SAVED = re.compile(rf"^{re.escape(SAVED_MARK)} (?P<path>.+)$")


class Recording:
    """One yt-dlp child and what it has said so far."""

    def __init__(
        self,
        stream: Stream,
        process: subprocess.Popen[str],
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Follow a child that has just been started.

        Args:
            stream: The stream it records.
            process: The child, its output a pipe of text.
            clock: What the time recorded for is measured on.
        """
        self.stream = stream
        self.process = process
        self.phase: Phase = "starting"
        self.saved: Path | None = None
        self.stopped = False
        self._clock = clock
        self._began = clock()
        self._sizes: dict[str, int] = {}
        self._tail: deque[str] = deque(maxlen=TAIL)
        self._reader = threading.Thread(target=self._read, name=f"yt-dlp-{stream.id}", daemon=True)
        self._reader.start()

    @property
    def size(self) -> int:
        """The bytes written so far, over every format."""
        return sum(self._sizes.values())

    @property
    def elapsed(self) -> float:
        """The seconds since the child was started."""
        return self._clock() - self._began

    def feed(self, line: str) -> None:
        """Take in one line of the child's output."""
        if match := _PROGRESS.search(line):
            self._sizes[match["format"]] = int(match["bytes"])
            if self.phase == "starting":
                self.phase = "recording"
            return
        if PROGRESS_MARK in line:
            return
        if match := _SAVED.match(line):
            self.saved = Path(match["path"])
        elif line.startswith(POST_MARK) and self.phase == "recording":
            self.phase = "finishing"
        elif line:
            self._tail.append(line)
        log.debug("[%s] %s", self.stream.id, line)

    def poll(self) -> int | None:
        """The child's exit status, once it has ended and everything it said is taken in."""
        code = self.process.poll()
        if code is not None:
            self._reader.join(timeout=5)
        return code

    def stop(self) -> None:
        """Ask the child to finish the file with what it has, unless it is at that already."""
        if self.stopped or self.phase == "finishing" or self.process.poll() is not None:
            return
        self.stopped = True
        if os.name == "posix":
            self.process.send_signal(signal.SIGINT)

    def kill(self) -> None:
        """End the child at once, leaving whatever it has written as it is."""
        if self.process.poll() is None:
            self.stopped = True
            self.process.terminate()

    def reason(self) -> str:
        """Why the child failed: its last `ERROR:` line, else the last thing it said."""
        errors = [line for line in self._tail if line.startswith("ERROR:")]
        if errors:
            return errors[-1].removeprefix("ERROR:").strip()
        return self._tail[-1] if self._tail else "yt-dlp said nothing."

    def _read(self) -> None:
        if self.process.stdout is None:
            return
        for line in self.process.stdout:
            self.feed(line.rstrip("\r\n"))


def start(stream: Stream, options: Options) -> Recording:
    """Start yt-dlp on a stream.

    Args:
        stream: The stream to record.
        options: What yt-dlp is run with.

    Returns:
        The recording under way.

    Raises:
        OSError: The child could not be started.
    """
    process = subprocess.Popen(
        [*child_command(), *record_args(options, stream.url)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
        start_new_session=os.name == "posix",
    )
    return Recording(stream, process)
