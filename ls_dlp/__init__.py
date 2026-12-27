""".. include:: ../README.md"""

from __future__ import annotations

import importlib.metadata

from .config import Config, ConfigError, Watch, default_config_path, load_config
from .errors import CookieError, LsDlpError, ProbeError, UnsupportedUrlError, YtDlpArgumentError
from .monitor import Monitor, Snapshot
from .recorder import Recording
from .target import Target, parse_target
from .ytdlp import Channel, Options, Session, Stream, session

try:
    __version__ = importlib.metadata.version(__name__)
except importlib.metadata.PackageNotFoundError:
    __version__ = "0.0.0"

__all__ = (
    "Channel",
    "Config",
    "ConfigError",
    "CookieError",
    "LsDlpError",
    "Monitor",
    "Options",
    "ProbeError",
    "Recording",
    "Session",
    "Snapshot",
    "Stream",
    "Target",
    "UnsupportedUrlError",
    "Watch",
    "YtDlpArgumentError",
    "__version__",
    "default_config_path",
    "load_config",
    "parse_target",
    "session",
)
