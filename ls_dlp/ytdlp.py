"""Everything that is yt-dlp's to know: what is live, and how a stream is recorded.

Nothing in this package reads YouTube itself. A `session()` asks yt-dlp, as a
library, what a channel's streams tab lists and how a stream is doing; a
recording is yt-dlp run as a child process, with the arguments `record_args()`
builds. Both are given the same cookies, JavaScript runtimes and extra
arguments, so that what is seen to be live is what gets recorded.

The child is this very program, run as `ls-dlp yt-dlp ...`: the yt-dlp that
answers the questions is then the one that records, in a standalone binary
too, and `run()` makes sure it takes an interrupt as the request to finish
the file that it is.
"""

from __future__ import annotations

import itertools
import logging
import optparse
import shlex
import signal
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, cast, get_args

import yt_dlp
from yt_dlp import YoutubeDL
from yt_dlp.cookies import CookieLoadError
from yt_dlp.utils import YoutubeDLError

from .errors import CookieError, ProbeError, YtDlpArgumentError

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping
    from pathlib import Path

    from .target import Target

log = logging.getLogger("ls_dlp.yt_dlp")

COMMAND = "yt-dlp"

DEFAULT_OUTPUT = "%(channel)s/%(title)s [%(id)s].%(ext)s"

PROGRESS_MARK = "[ls-dlp:progress]"
POST_MARK = "[ls-dlp:post]"
SAVED_MARK = "[ls-dlp:saved]"

FIRST_PAGE = 30

_NO_STREAMS_TAB = "does not have a streams tab"

LiveStatus = Literal["is_live", "is_upcoming", "was_live", "post_live", "not_live"]


@dataclass(frozen=True)
class Options:
    """What every yt-dlp run is given, whether it reads a channel or records a stream."""

    savedir: Path
    output: str = DEFAULT_OUTPUT
    cookies_from_browser: str | None = None
    cookies: Path | None = None
    js_runtimes: tuple[str, ...] = ()
    live_from_start: bool = True
    args: tuple[str, ...] = ()


@dataclass(frozen=True)
class Stream:
    """A stream, as yt-dlp last saw it."""

    id: str
    url: str
    title: str
    channel: str
    status: LiveStatus
    start: float | None = None

    @property
    def label(self) -> str:
        """What a line about the stream calls it: `channel · title [id]`."""
        return " ".join(filter(None, (" · ".join(filter(None, (self.channel, self.title))), f"[{self.id}]")))


@dataclass(frozen=True)
class Channel:
    """A channel's streams tab, as yt-dlp last read it."""

    name: str
    streams: tuple[Stream, ...] = ()


def shared_args(options: Options) -> list[str]:
    """The arguments that decide what yt-dlp is let in to: the cookies and the JavaScript runtimes."""
    args: list[str] = []
    if options.cookies_from_browser:
        args += ["--cookies-from-browser", options.cookies_from_browser]
    if options.cookies is not None:
        args += ["--cookies", str(options.cookies)]
    for runtime in options.js_runtimes:
        args += ["--js-runtimes", runtime]
    return args


def record_args(options: Options, url: str) -> list[str]:
    """The arguments yt-dlp records the stream at `url` with.

    The extra arguments come last, so that they win over everything here.
    """
    return [
        *shared_args(options),
        "--live-from-start" if options.live_from_start else "--no-live-from-start",
        "--no-playlist",
        "--newline",
        "--progress-delta",
        "1",
        "--progress-template",
        f"download:{PROGRESS_MARK} %(info.format_id)s %(progress.downloaded_bytes)s",
        "--progress-template",
        f"postprocess:{POST_MARK} %(progress.postprocessor)s %(progress.status)s",
        "--no-quiet",
        "--print",
        f"after_move:{SAVED_MARK} %(filepath)s",
        "--paths",
        str(options.savedir),
        "--output",
        options.output,
        *options.args,
        "--",
        url,
    ]


def child_command() -> list[str]:
    """How to run yt-dlp as a child: this program, told to be yt-dlp."""
    if getattr(sys, "frozen", False):
        return [sys.executable, COMMAND]
    return [sys.executable, "-m", "ls_dlp", COMMAND]


def run(args: list[str]) -> None:
    """Be yt-dlp: what `ls-dlp yt-dlp ...` does.

    An interrupt is what ends a recording with its file finished, so it is
    made sure to arrive even when whatever started this program ignores it.

    Raises:
        SystemExit: Always; yt-dlp exits with its own status.
    """
    signal.signal(signal.SIGINT, signal.default_int_handler)
    yt_dlp.main(args)


def check(options: Options) -> None:
    """Have yt-dlp read the arguments a recording would be run with.

    Raises:
        YtDlpArgumentError: yt-dlp refuses them, or would only print something and leave.
    """
    _params(record_args(options, "https://www.youtube.com/watch?v=xxxxxxxxxxx"))


def _params(argv: list[str]) -> dict[str, Any]:
    """What a `YoutubeDL` is to be built with for a command line."""
    try:
        return yt_dlp.parse_options(argv).ydl_opts
    except optparse.OptParseError as exc:
        said = str(exc).strip().rsplit("error: ", 1)[-1]
        msg = f"yt-dlp refuses its arguments: {said}"
        raise YtDlpArgumentError(msg) from exc
    except SystemExit as exc:
        msg = f"yt-dlp would record nothing with these arguments: {shlex.join(argv)}"
        raise YtDlpArgumentError(msg) from exc


def _reason(exc: BaseException) -> str:
    """An error of yt-dlp's as one line, without the `ERROR:` it starts with."""
    lines = str(exc).strip().splitlines()
    return lines[0].removeprefix("ERROR:").strip() if lines else type(exc).__name__


class _Messages:
    """Where yt-dlp writes while it is asked something: the log `-v` shows, the warnings kept."""

    def __init__(self) -> None:
        self.warnings: list[str] = []

    def debug(self, message: str) -> None:
        log.debug("%s", message)

    def info(self, message: str) -> None:
        log.debug("%s", message)

    def warning(self, message: str) -> None:
        self.warnings.append(message)
        log.debug("warning: %s", message)

    def error(self, message: str) -> None:
        log.debug("error: %s", message)


class Session:
    """One yt-dlp to ask, with the cookies as they were when it was opened."""

    def __init__(self, ydl: Any, messages: _Messages) -> None:
        self._ydl = ydl
        self._messages = messages

    def channel(self, target: Target) -> Channel:
        """Read a channel's streams tab.

        Args:
            target: The channel.

        Returns:
            The channel's name, and what is live or coming up on it. A
            channel that has never streamed has no such tab, and nothing live.

        Raises:
            CookieError: The cookies could not be loaded.
            ProbeError: yt-dlp could not read the tab.
        """
        try:
            with _translated():
                info = self._ydl.extract_info(target.streams_url, download=False, process=False)
                entries = info.get("entries") if info.get("_type") == "playlist" else None
                listed = list(itertools.islice(entries or (), FIRST_PAGE))
        except CookieError:
            raise
        except ProbeError as exc:
            if _NO_STREAMS_TAB in str(exc):
                return Channel(name="")
            raise
        if entries is None:
            msg = f"{target.url} did not read as a channel."
            raise ProbeError(msg)
        name = str(info.get("channel") or info.get("uploader") or "")
        streams = (_stream(entry, channel=name) for entry in listed)
        return Channel(name, tuple(s for s in streams if s is not None and s.status in {"is_live", "is_upcoming"}))

    def stream(self, target: Target) -> Stream:
        """Read how a stream is doing.

        Args:
            target: The stream.

        Returns:
            The stream: live, coming up (with when, if yt-dlp says), or over.

        Raises:
            CookieError: The cookies could not be loaded.
            ProbeError: yt-dlp could not read it, or what it read is no stream
                at all: a video that is gone, private, or not there yet.
        """
        self._messages.warnings.clear()
        with _translated():
            info = self._ydl.extract_info(target.url, download=False, process=False)
        stream = _stream(info)
        if stream is None:
            said = self._messages.warnings[-1] if self._messages.warnings else "yt-dlp could not tell how it is doing"
            msg = f"[{target.id}] {said}"
            raise ProbeError(msg)
        return stream


@contextmanager
def session(options: Options) -> Generator[Session]:
    """Open a yt-dlp to ask, set up the way a recording would be.

    A new one reads the browser's cookies anew, which is why one is opened
    for every round of questions rather than kept: the browser rotates them.

    Raises:
        YtDlpArgumentError: yt-dlp refuses the arguments.
        CookieError: The cookies could not be loaded.
    """
    params = _params([*shared_args(options), *options.args, "--color", "never"])
    messages = _Messages()
    params.update(
        logger=messages,
        quiet=True,
        noprogress=True,
        ignoreerrors=False,
        ignore_no_formats_error=True,
    )
    with _translated(), YoutubeDL(params) as ydl:
        yield Session(ydl, messages)


@contextmanager
def _translated() -> Generator[None]:
    """Turn what yt-dlp raises into this package's errors."""
    try:
        yield
    except CookieLoadError as exc:
        raise CookieError(_reason(exc)) from exc
    except YoutubeDLError as exc:
        raise ProbeError(_reason(exc)) from exc


def _stream(info: Mapping[str, Any] | None, *, channel: str = "") -> Stream | None:
    """A stream out of what yt-dlp extracted; None when that names no stream."""
    if not info:
        return None
    video_id, status = info.get("id"), info.get("live_status")
    if not isinstance(video_id, str) or status not in get_args(LiveStatus):
        return None
    start = info.get("release_timestamp")
    return Stream(
        id=video_id,
        url=f"https://www.youtube.com/watch?v={video_id}",
        title=str(info.get("title") or ""),
        channel=str(info.get("channel") or channel),
        status=cast("LiveStatus", status),
        start=float(start) if isinstance(start, int | float) else None,
    )
