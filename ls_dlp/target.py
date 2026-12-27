"""What there is to watch: a channel, for whatever goes live on it, or one stream.

A channel is taken in any of the shapes its URL comes in -- `/@handle`,
`/channel/UC...`, `/c/name`, `/user/name`, with or without a tab after it --
or as a bare `@handle` or channel ID. A stream is taken as a `watch?v=`,
`youtu.be/`, `/live/`, `/shorts/` or `/embed/` URL. Anything else is refused
rather than handed to yt-dlp, which would download a whole playlist or
channel if that is what the URL names.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from .errors import UnsupportedUrlError

Kind = Literal["channel", "stream"]

_HOST = r"(?:https?://)?(?:www\.|m\.)?youtube\.com"
_CHANNEL = re.compile(rf"{_HOST}/(?P<base>@[^/?#\s]+|(?:channel|c|user)/[^/?#\s]+)(?:/[a-z]*)?/?(?:[?#]\S*)?")
_STREAM = re.compile(
    rf"(?:{_HOST}/(?:watch\?(?:\S*?&)?v=|live/|shorts/|embed/)|(?:https?://)?youtu\.be/)(?P<id>[\w-]{{11}})(?![\w-])\S*"
)
_HANDLE = re.compile(r"@[^/?#\s]+")
_CHANNEL_ID = re.compile(r"UC[\w-]{22}")

_ORIGIN = "https://www.youtube.com"


@dataclass(frozen=True)
class Target:
    """A channel to watch, or a stream to wait for."""

    kind: Kind
    url: str
    id: str = ""

    @property
    def streams_url(self) -> str:
        """The channel's streams tab, which lists what is live and what is coming up."""
        return f"{self.url}/streams"


def parse_target(text: str) -> Target:
    """Read a URL, a `@handle` or a channel ID as what to watch.

    Args:
        text: What was given on the command line or in the config file.

    Returns:
        The target, its URL in the one shape everything else compares.

    Raises:
        UnsupportedUrlError: It is neither a YouTube channel nor a YouTube stream.
    """
    text = text.strip()
    if _HANDLE.fullmatch(text):
        return Target("channel", f"{_ORIGIN}/{text}")
    if _CHANNEL_ID.fullmatch(text):
        return Target("channel", f"{_ORIGIN}/channel/{text}")
    if match := _STREAM.fullmatch(text):
        return Target("stream", f"{_ORIGIN}/watch?v={match['id']}", match["id"])
    if match := _CHANNEL.fullmatch(text):
        return Target("channel", f"{_ORIGIN}/{match['base']}")
    msg = f"{text} is neither a YouTube channel (https://www.youtube.com/@handle) nor a stream (watch?v=...)."
    raise UnsupportedUrlError(msg)
