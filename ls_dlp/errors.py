"""Every error this package raises, under one base class the CLI catches."""

from __future__ import annotations


class LsDlpError(Exception):
    """Base class for every error this package raises."""


class UnsupportedUrlError(LsDlpError):
    """The URL is neither a YouTube channel nor a YouTube stream."""


class YtDlpArgumentError(LsDlpError):
    """yt-dlp refuses the arguments it would be run with."""


class ProbeError(LsDlpError):
    """yt-dlp could not read a channel or a stream."""


class CookieError(ProbeError):
    """yt-dlp could not load the cookies, so nothing can be read until that is seen to."""
