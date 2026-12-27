"""The config file: `$XDG_CONFIG_HOME/ls-dlp/config.toml`: defaults, and the channels to watch.

```toml
savedir = "~/Videos/ls-dlp"   # what `-d` defaults to
output = "%(channel)s/%(title)s [%(id)s].%(ext)s"   # what `-o` defaults to
interval = 60                 # what `-i` defaults to: seconds between two reads of the channels
live_from_start = true        # whether a stream is recorded from its start unless `--no-live-from-start` is given

cookies_from_browser = "chrome"   # what `-b` defaults to
cookies = "~/cookies.txt"         # what `--cookies` defaults to
js_runtimes = ["node"]            # what `-j` defaults to
args = ["--embed-thumbnail"]      # what yt-dlp is given besides, ahead of what follows `--`

[[watch]]                     # what `ls-dlp watch` watches; `-S` adds to it
url = "https://www.youtube.com/@LofiGirl"
title = "Lofi Girl"           # a reminder, not read
```

`ls-dlp config` writes the file: `init` lays down a commented template, a
subcommand per key sets it, `unset` takes one out again, and `watch` adds a
channel. `check` reads the file back and points out what nothing would act
on. The writes go through tomlkit so the comments in a hand-edited file
survive.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, get_args

import tomlkit
from tomlkit.exceptions import ParseError
from tomlkit.items import AoT, Array, InlineTable, Table

from .errors import LsDlpError

if TYPE_CHECKING:
    from collections.abc import Callable

CONFIG_RELPATH = Path("ls-dlp") / "config.toml"

Option = Literal[
    "savedir",
    "output",
    "interval",
    "live_from_start",
    "cookies_from_browser",
    "cookies",
    "js_runtimes",
    "args",
]

KEYS: tuple[str, ...] = (*get_args(Option), "watch")

MIN_INTERVAL = 15

TEMPLATE = """\
# see `ls-dlp config -h` for details

# options
savedir = "."
output = "%(channel)s/%(title)s [%(id)s].%(ext)s"
interval = 60
live_from_start = true

# what yt-dlp is run with
# cookies_from_browser = "chrome"
# cookies = "~/cookies.txt"
# js_runtimes = ["node"]
# args = ["--embed-thumbnail"]

# channels `ls-dlp watch` watches
# watch = [
#   { url = "https://www.youtube.com/@LofiGirl", title = "Lofi Girl" },
#   ...
# ]
watch = []
"""


class ConfigError(LsDlpError):
    """The config file cannot be read or does not have the expected shape."""


def default_config_path() -> Path:
    """Where the config file is looked for when `--config` is not given.

    Returns:
        `$XDG_CONFIG_HOME/ls-dlp/config.toml`, `~/.config` standing in for an
        unset or relative `XDG_CONFIG_HOME` as the XDG spec says.
    """
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config"
    return base / CONFIG_RELPATH


@dataclass(frozen=True)
class Watch:
    """A `[[watch]]` entry: a channel `ls-dlp watch` watches."""

    url: str
    title: str = ""


@dataclass(frozen=True)
class Config:
    """The parsed config file. An option that is None is left to the command line."""

    watch: tuple[Watch, ...] = ()
    path: Path | None = None
    savedir: Path | None = None
    output: str | None = None
    interval: int | None = None
    live_from_start: bool | None = None
    cookies_from_browser: str | None = None
    cookies: Path | None = None
    js_runtimes: tuple[str, ...] | None = None
    args: tuple[str, ...] = ()
    unknown: tuple[str, ...] = ()


def load_config(path: Path | None = None) -> Config:
    """Read the config file.

    Args:
        path: The file to read instead of `default_config_path()`.

    Returns:
        The config; an empty one when the file does not exist.

    Raises:
        ConfigError: The file is not valid TOML, or a key is not shaped as expected.
    """
    where = path if path is not None else default_config_path()
    try:
        raw = where.read_bytes()
    except FileNotFoundError:
        return Config()
    except OSError as exc:
        msg = f"cannot read {where}: {exc.strerror or exc}"
        raise ConfigError(msg) from exc
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        msg = f"{where} is not valid TOML: {exc}"
        raise ConfigError(msg) from exc
    savedir, cookies = _string(data, "savedir", where), _string(data, "cookies", where)
    interval = data.get("interval")
    if interval is not None and (type(interval) is not int or interval < MIN_INTERVAL):
        msg = f"{where}: interval must be a whole number of seconds, {MIN_INTERVAL} or more."
        raise ConfigError(msg)
    live_from_start = data.get("live_from_start")
    if live_from_start is not None and not isinstance(live_from_start, bool):
        msg = f"{where}: live_from_start must be a boolean."
        raise ConfigError(msg)
    return Config(
        watch=_watch(data.get("watch", []), where),
        path=where,
        savedir=Path(savedir).expanduser() if savedir else None,
        output=_string(data, "output", where) or None,
        interval=interval,
        live_from_start=live_from_start,
        cookies_from_browser=_string(data, "cookies_from_browser", where) or None,
        cookies=Path(cookies).expanduser() if cookies else None,
        js_runtimes=_strings(data, "js_runtimes", where),
        args=_strings(data, "args", where) or (),
        unknown=tuple(key for key in data if key not in KEYS),
    )


def _string(data: dict[str, object], name: str, where: Path) -> str | None:
    value = data.get(name)
    if value is not None and not isinstance(value, str):
        msg = f"{where}: {name} must be a string."
        raise ConfigError(msg)
    return value


def _strings(data: dict[str, object], name: str, where: Path) -> tuple[str, ...] | None:
    value = data.get(name)
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        msg = f"{where}: {name} must be an array of strings."
        raise ConfigError(msg)
    return tuple(value)


def _watch(entries: object, where: Path) -> tuple[Watch, ...]:
    if not isinstance(entries, list):
        msg = f"{where}: watch must be an array of [[watch]] tables."
        raise ConfigError(msg)
    watches: list[Watch] = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("url"), str) or not entry["url"]:
            msg = f'{where}: every [[watch]] entry needs a url = "..." line.'
            raise ConfigError(msg)
        title = entry.get("title", "")
        if not isinstance(title, str):
            msg = f"{where}: [[watch]] title must be a string."
            raise ConfigError(msg)
        watches.append(Watch(url=entry["url"], title=title))
    return tuple(watches)


def init_config(path: Path | None = None) -> Path:
    """Lay down the commented template.

    Args:
        path: The file to create instead of `default_config_path()`.

    Returns:
        The file created.

    Raises:
        ConfigError: The file is already there, or cannot be written.
    """
    where = path if path is not None else default_config_path()
    if where.exists():
        msg = f"{where} already exists."
        raise ConfigError(msg)
    _write(where, TEMPLATE)
    return where


def set_option(name: Option, value: str | int | bool | list[str], path: Path | None = None) -> Path:  # noqa: FBT001
    """Write a top-level key, replacing the one already there.

    Args:
        name: The key.
        value: A string for `savedir`, `output`, `cookies_from_browser` and
            `cookies`, kept as given; a number of seconds for `interval`;
            True or False for `live_from_start`; a list of strings for
            `js_runtimes` and `args`.
        path: The file to edit instead of `default_config_path()`.

    Returns:
        The file written.

    Raises:
        ConfigError: The file cannot be read, parsed or written.
    """

    def edit(document: tomlkit.TOMLDocument) -> None:
        document[name] = value

    return _edit(path, edit)


def unset_option(name: Option, path: Path | None = None) -> Path:
    """Take a top-level key out, leaving it to the command line again.

    Args:
        name: The key.
        path: The file to edit instead of `default_config_path()`.

    Returns:
        The file written.

    Raises:
        ConfigError: The file cannot be read, parsed or written.
    """

    def edit(document: tomlkit.TOMLDocument) -> None:
        if name in document:
            del document[name]

    return _edit(path, edit)


def store_watch(watch: Watch, path: Path | None = None) -> Path:
    """Add a `[[watch]]` entry, or bring the one for the same channel up to date.

    Args:
        watch: The entry to write.
        path: The file to edit instead of `default_config_path()`.

    Returns:
        The file written.

    Raises:
        ConfigError: The file cannot be read, parsed or written.
    """

    def edit(document: tomlkit.TOMLDocument) -> None:
        entries = document.get("watch")
        if not isinstance(entries, AoT | Array):
            entries = document["watch"] = tomlkit.aot()
        for entry in entries:
            if isinstance(entry, Table | InlineTable) and entry.get("url") == watch.url:
                _fill(entry, watch)
                return
        if isinstance(entries, Array):
            entry: Table | InlineTable = tomlkit.inline_table()
            entries.multiline(multiline=True)
        else:
            entry = tomlkit.table()
            if len(entries) or len(document.body) > 1:
                entry.trivia.indent = "\n"
        _fill(entry, watch)
        entries.append(entry)

    return _edit(path, edit)


def _fill(entry: Table | InlineTable, watch: Watch) -> None:
    entry["url"] = watch.url
    if watch.title:
        entry["title"] = watch.title


def _edit(path: Path | None, edit: Callable[[tomlkit.TOMLDocument], None]) -> Path:
    """Apply `edit` to the parsed file, an empty document standing in for a missing one."""
    where = path if path is not None else default_config_path()
    try:
        document = tomlkit.parse(where.read_text(encoding="utf-8"))
    except FileNotFoundError:
        document = tomlkit.document()
    except OSError as exc:
        msg = f"cannot read {where}: {exc.strerror or exc}"
        raise ConfigError(msg) from exc
    except (UnicodeDecodeError, ParseError) as exc:
        msg = f"{where} is not valid TOML: {exc}"
        raise ConfigError(msg) from exc
    edit(document)
    _write(where, tomlkit.dumps(document))
    return where


def _write(where: Path, text: str) -> None:
    try:
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text(text, encoding="utf-8")
    except OSError as exc:
        msg = f"cannot write {where}: {exc.strerror or exc}"
        raise ConfigError(msg) from exc
