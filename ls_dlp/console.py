"""What the command line shows while it watches.

Three ways, picked by `setup()`: a few live lines for how the watch stands
right now, with one printed line per thing that happens (the default); one
timestamped log line per thing that happens, yt-dlp's own output included
(`-v`); nothing but the warnings and the errors (`-q`). Every message goes
through `logger`; how the watch stands -- what is recorded, what is waited
for, when the channels are read next -- goes to a `Display` as a `Snapshot`.
"""

from __future__ import annotations

import logging
import math
import time
from typing import TYPE_CHECKING

from rich.console import Console, Group
from rich.filesize import decimal
from rich.live import Live
from rich.spinner import Spinner
from rich.table import Table
from rich.text import Text

if TYPE_CHECKING:
    from rich.console import RenderableType

    from .monitor import Snapshot
    from .recorder import Recording
    from .ytdlp import Stream

logger = logging.getLogger("ls_dlp")

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

HEARTBEAT = 60.0


def duration(seconds: float) -> str:
    """A length of time as `m:ss`, or `h:mm:ss` from an hour on."""
    minutes, secs = divmod(max(0, math.ceil(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


def status(snapshot: Snapshot) -> str:
    """The one line that says how the watch stands."""
    count = len(snapshot.recordings)
    if snapshot.stopping:
        return f"finishing {count} recording{'' if count == 1 else 's'} · Ctrl+C again kills"
    parts: list[str] = []
    if snapshot.channels:
        parts.append(f"watching {snapshot.channels} channel{'' if snapshot.channels == 1 else 's'}")
    if snapshot.upcoming:
        parts.append(f"{snapshot.upcoming} upcoming")
    if snapshot.unreadable:
        parts.append(f"{snapshot.unreadable} unreadable")
    if snapshot.next_check is not None:
        parts.append(f"next check in {duration(snapshot.next_check)}")
    return " · ".join(parts) or "watching"


def progress(recording: Recording) -> str:
    """How far a recording has got: what it is at, and how much is written in how long."""
    if recording.phase == "starting":
        return "starting"
    written = f"{decimal(recording.size)} in {duration(recording.elapsed)}"
    return f"finishing · {written}" if recording.phase == "finishing" else written


def countdown(stream: Stream, now: float) -> str:
    """How long until a stream that is coming up starts."""
    if stream.start is None:
        return "waiting"
    if stream.start <= now:
        return "starts any moment"
    return f"starts in {duration(stream.start - now)}"


class Display:
    """What the command line shows of how the watch stands: nothing, until a subclass says otherwise."""

    def update(self, snapshot: Snapshot) -> None:
        """The watch stands like this now; called after every tick."""

    def close(self) -> None:
        """The watch is over."""


class Log(Display):
    """`-v`: how far each recording has got, as a log line every `HEARTBEAT` seconds."""

    def __init__(self) -> None:
        """Start with nothing said yet."""
        self._said = time.monotonic()

    def update(self, snapshot: Snapshot) -> None:
        """Say how far each recording has got, if it has been a while."""
        if time.monotonic() - self._said < HEARTBEAT:
            return
        self._said = time.monotonic()
        for recording in snapshot.recordings:
            logger.info("recording: %s: %s", recording.stream.label, progress(recording))


class LiveDisplay(Display):
    """The default: a line for how the watch stands, and one per recording and per stream waited for.

    The live part only draws on a terminal; anywhere else, the lines
    `logger` prints are all there is.
    """

    def __init__(self) -> None:
        """Set up the console the live lines and the printed ones share."""
        self.console = Console()
        self._live: Live | None = None
        self._spinner = Spinner("dots")

    def update(self, snapshot: Snapshot) -> None:
        """Redraw the live lines."""
        if not self.console.is_terminal:
            return
        if self._live is None:
            self._live = Live(console=self.console, transient=True, refresh_per_second=10)
            self._live.start()
        self._live.update(self.render(snapshot))

    def close(self) -> None:
        """Take the live lines down."""
        if self._live is not None:
            self._live.stop()
            self._live = None

    def render(self, snapshot: Snapshot) -> RenderableType:
        """The live lines for a snapshot."""
        self._spinner.update(text=Text(status(snapshot)))
        lines = Table.grid(padding=(0, 1))
        lines.add_column(no_wrap=True)
        lines.add_column(no_wrap=True, overflow="ellipsis")
        lines.add_column(no_wrap=True, style="dim")
        for recording in snapshot.recordings:
            lines.add_row(Text("●", style="red"), Text(recording.stream.label), Text(progress(recording)))
        now = time.time()
        for stream in snapshot.waiting:
            lines.add_row(Text("○", style="dim"), Text(stream.label), Text(countdown(stream, now)))
        return Group(self._spinner, lines) if lines.row_count else self._spinner


class ConsoleHandler(logging.Handler):
    """Print each record as a line: the warnings and the errors on stderr, the rest on stdout.

    While the live lines are up, their console routes both above them.
    """

    def __init__(self, console: Console) -> None:
        """Print through `console`, and its stderr counterpart."""
        super().__init__()
        self._out = console
        self._err = Console(stderr=True)

    def emit(self, record: logging.LogRecord) -> None:
        """Print the record, with `error:` in front of an error."""
        message = record.getMessage()
        if record.levelno >= logging.ERROR:
            message = f"error: {message}"
        console = self._err if record.levelno >= logging.WARNING else self._out
        console.print(message, markup=False, emoji=False, highlight=False, soft_wrap=True)


def setup(*, quiet: bool = False, verbose: bool = False) -> Display:
    """Route `logger` to the terminal the way the flags say, and hand back the display to report to.

    Args:
        quiet: Nothing but the warnings and the errors.
        verbose: One timestamped log line per thing that happens, on stderr,
            and every line yt-dlp writes; overrides `quiet`.

    Returns:
        The display for the watch to report how it stands to.
    """
    logger.handlers.clear()
    if verbose:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(LOG_FORMAT, LOG_DATE_FORMAT))
        logger.setLevel(logging.DEBUG)
        logger.addHandler(handler)
        return Log()
    display = Display() if quiet else LiveDisplay()
    logger.setLevel(logging.WARNING if quiet else logging.INFO)
    logger.addHandler(ConsoleHandler(display.console if isinstance(display, LiveDisplay) else Console()))
    return display
