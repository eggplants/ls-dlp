"""Command line entry point for ls-dlp."""

from __future__ import annotations

import shutil
import signal
import sys
import time
from argparse import (
    Action,
    ArgumentDefaultsHelpFormatter,
    ArgumentParser,
    ArgumentTypeError,
    BooleanOptionalAction,
    Namespace,
    RawDescriptionHelpFormatter,
)
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, get_args

from yt_dlp.version import __version__ as yt_dlp_version

from . import __version__
from .config import (
    KEYS,
    MIN_INTERVAL,
    Config,
    Option,
    Watch,
    default_config_path,
    init_config,
    load_config,
    set_option,
    store_watch,
    unset_option,
)
from .console import logger, setup
from .errors import LsDlpError, UnsupportedUrlError
from .monitor import Monitor
from .target import Target, parse_target
from .ytdlp import COMMAND, DEFAULT_OUTPUT, Options, check, run, session

if TYPE_CHECKING:
    from collections.abc import Generator
    from types import FrameType

    from .console import Display

CONFIG_COMMANDS = ("config", "c")
WATCH_COMMANDS = ("watch", "w")

DEFAULT_INTERVAL = 60

SAME_REQUEST = 1.0


class HelpFormatter(ArgumentDefaultsHelpFormatter, RawDescriptionHelpFormatter):
    """Show argument defaults while keeping the description's own line breaks."""

    def _get_help_string(self, action: Action) -> str | None:
        if not action.option_strings or action.default is None:
            return action.help
        return super()._get_help_string(action)


def make_parser(prog: str, description: str, epilog: str | None = None) -> ArgumentParser:
    """An `ArgumentParser` laid out the way every command here is."""
    return ArgumentParser(
        prog=prog,
        description=description,
        epilog=epilog,
        formatter_class=lambda prog: HelpFormatter(
            prog,
            width=shutil.get_terminal_size(fallback=(120, 50)).columns,
            max_help_position=40,
        ),
    )


def seconds(text: str) -> int:
    """Read what `-i` was given: a whole number of seconds, `MIN_INTERVAL` or more."""
    try:
        value = int(text)
    except ValueError:
        msg = f"{text!r} is not a whole number of seconds"
        raise ArgumentTypeError(msg) from None
    if value < MIN_INTERVAL:
        msg = f"{value} is too often; {MIN_INTERVAL} seconds or more"
        raise ArgumentTypeError(msg)
    return value


def split_extra(argv: list[str]) -> tuple[list[str], list[str]]:
    """Cut a command line at its first `--`: what is for this program, and what is for yt-dlp."""
    if "--" not in argv:
        return argv, []
    cut = argv.index("--")
    return argv[:cut], argv[cut + 1 :]


def parse_args(args: list[str] | None = None, *, watch: bool = False) -> Namespace:
    """Parse the command line.

    Args:
        args: Arguments to parse instead of `sys.argv[1:]`. Used by the tests.
        watch: Parse what came after `ls-dlp watch`: the same options, but no
            URLs -- they come from the config file -- and nothing that only
            makes sense with one.

    Returns:
        The parsed arguments; `args` holds what followed `--`, for yt-dlp.
    """
    own, extra = split_extra(sys.argv[1:] if args is None else args)
    if watch:
        parser = make_parser(
            "ls-dlp watch",
            "Watch every [[watch]] channel of the config file, and record what goes live (see -S)",
            epilog="what follows `--` is handed to yt-dlp, after everything this program gives it",
        )
        parser.set_defaults(urls=[], store=False)
    else:
        parser = make_parser(
            "ls-dlp",
            "Watch YouTube channels and record their live streams from the start, with yt-dlp",
            epilog="what follows `--` is handed to yt-dlp, after everything this program gives it"
            "\n\nwatch: `%(prog)s watch --help` watches the channels -S stored"
            "\nconfig: `%(prog)s config --help` sets up the config file"
            f"\nyt-dlp: `%(prog)s {COMMAND} ...` runs the yt-dlp this program records with",
        )
        parser.add_argument(
            "urls",
            metavar="url",
            nargs="*",
            help="channel to watch (its url, @handle or id), or stream to wait for and record once",
        )
        parser.add_argument(
            "-S",
            "--store",
            action="store_true",
            help="remember each channel in the config file, for `%(prog)s watch` to watch",
        )
    parser.add_argument(
        "-d", "--savedir", metavar="DIR", type=Path, help="directory to record into (default: the config's, else .)"
    )
    parser.add_argument(
        "-o",
        "--output",
        metavar="TEMPLATE",
        help=f"yt-dlp output template under it (default: the config's, else {DEFAULT_OUTPUT.replace('%', '%%')})",
    )
    parser.add_argument(
        "-i",
        "--interval",
        metavar="SECONDS",
        type=seconds,
        help=f"seconds between two reads of the channels (default: the config's, else {DEFAULT_INTERVAL})",
    )
    parser.add_argument(
        "--live-from-start",
        action=BooleanOptionalAction,
        help="record a stream from its start rather than from now (default: the config's, else on)",
    )
    parser.add_argument(
        "-b",
        "--cookies-from-browser",
        metavar="BROWSER",
        help="browser to take the cookies of, as yt-dlp names it: chrome, firefox:PROFILE, ...",
    )
    parser.add_argument("--cookies", metavar="FILE", type=Path, help="Netscape cookies file to take the cookies of")
    parser.add_argument(
        "-j",
        "--js-runtimes",
        metavar="RUNTIME",
        action="append",
        help="JavaScript runtime yt-dlp may use besides deno, as it names it: node, bun:PATH, ...; repeatable",
    )
    parser.add_argument(
        "-c",
        "--config",
        metavar="FILE",
        type=Path,
        help=f"config file to read (default: {default_config_path()})",
    )
    noise = parser.add_mutually_exclusive_group()
    noise.add_argument("-q", "--quiet", action="store_true", help="print nothing but the warnings and the errors")
    noise.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="log everything with a timestamp, yt-dlp's own output included, instead of the live display",
    )
    parser.add_argument(
        "-V", "--version", action="version", version=f"%(prog)s {__version__} (yt-dlp {yt_dlp_version})"
    )
    if not own and not extra and not watch:
        parser.print_help()
        raise SystemExit(0)
    parsed = parser.parse_args(own)
    if not watch and not parsed.urls:
        parser.error("the following arguments are required: url")
    parsed.args = extra
    return parsed


def apply_config(parsed: Namespace, config: Config) -> None:
    """Fill in the flags the command line left out from the config file.

    Args:
        parsed: The parsed command line, updated in place.
        config: The config file.
    """
    if parsed.savedir is None:
        parsed.savedir = config.savedir if config.savedir is not None else Path()
    if parsed.output is None:
        parsed.output = config.output or DEFAULT_OUTPUT
    if parsed.interval is None:
        parsed.interval = config.interval or DEFAULT_INTERVAL
    if parsed.live_from_start is None:
        parsed.live_from_start = config.live_from_start is not False
    if parsed.cookies_from_browser is None:
        parsed.cookies_from_browser = config.cookies_from_browser
    if parsed.cookies is None:
        parsed.cookies = config.cookies
    if parsed.js_runtimes is None:
        parsed.js_runtimes = list(config.js_runtimes or ())
    parsed.args = [*config.args, *parsed.args]


def make_options(parsed: Namespace) -> Options:
    """What yt-dlp is run with, once `apply_config` has settled every flag."""
    return Options(
        savedir=parsed.savedir.expanduser(),
        output=parsed.output,
        cookies_from_browser=parsed.cookies_from_browser,
        cookies=parsed.cookies.expanduser() if parsed.cookies is not None else None,
        js_runtimes=tuple(parsed.js_runtimes),
        live_from_start=parsed.live_from_start,
        args=tuple(parsed.args),
    )


def config_options(config: Config) -> Options:
    """What yt-dlp is run with when the command line adds nothing to the config file."""
    parsed = Namespace(**{**dict.fromkeys(get_args(Option)), "args": []})
    apply_config(parsed, config)
    return make_options(parsed)


def parse_config_args(args: list[str]) -> Namespace:
    """Parse `ls-dlp config ...`.

    Args:
        args: What came after `config`.

    Returns:
        The parsed arguments; `command` names the subcommand.
    """
    parser = make_parser("ls-dlp config", "Set up the config file")
    parser.add_argument(
        "-c",
        "--config",
        metavar="FILE",
        type=Path,
        help=f"config file to edit (default: {default_config_path()})",
    )
    commands = parser.add_subparsers(dest="command", metavar="command", required=True)
    commands.add_parser("init", help="create the file from a commented template")
    savedir = commands.add_parser("savedir", help="set what -d defaults to")
    savedir.add_argument("value", metavar="dir", type=Path, help="directory to record into")
    output = commands.add_parser("output", help="set what -o defaults to")
    output.add_argument("value", metavar="template", help="yt-dlp output template under the directory")
    interval = commands.add_parser("interval", help="set what -i defaults to")
    interval.add_argument("value", metavar="seconds", type=seconds, help="seconds between two reads of the channels")
    live = commands.add_parser("live-from-start", help="set whether a stream is recorded from its start by default")
    live.add_argument("value", choices=("true", "false"))
    browser = commands.add_parser("cookies-from-browser", help="set what -b defaults to")
    browser.add_argument("value", metavar="browser", help="browser to take the cookies of, as yt-dlp names it")
    cookies = commands.add_parser("cookies", help="set what --cookies defaults to")
    cookies.add_argument("value", metavar="file", type=Path, help="Netscape cookies file")
    runtimes = commands.add_parser("js-runtimes", help="set what -j defaults to")
    runtimes.add_argument("value", metavar="runtime", nargs="+", help="JavaScript runtime, as yt-dlp names it")
    extra = commands.add_parser("args", help="set what yt-dlp is given besides; put them after `--`")
    extra.add_argument("value", metavar="arg", nargs="+", help="argument for yt-dlp")
    unset = commands.add_parser("unset", help="take a key out, leaving it to the command line again")
    unset.add_argument("key", choices=get_args(Option))
    watch = commands.add_parser("watch", help="add a channel for `ls-dlp watch`, without watching it now")
    watch.add_argument("url", help="a channel: its url, @handle or id; its name is read from YouTube")
    commands.add_parser("check", help="read the file back and point out what nothing would act on")
    if not args:
        parser.print_help()
        raise SystemExit(0)
    return parser.parse_args(args)


def check_config(config: Config) -> list[str]:
    """What in the config file nothing would act on, or would fail on.

    `load_config` has already refused what does not parse; this is the rest:
    a key nothing reads, a `savedir` that is not a directory, a `cookies`
    file that is not there, arguments yt-dlp refuses, a `[[watch]]` url that
    is no channel or that is listed twice.

    Args:
        config: The config file, as `load_config` read it.

    Returns:
        One line per problem, in file order; empty when there is none.
    """
    problems = [f"{key}: nothing reads it; the keys are {', '.join(KEYS)}." for key in config.unknown]
    if config.savedir is not None and config.savedir.exists() and not config.savedir.is_dir():
        problems.append(f"savedir: {config.savedir} is not a directory.")
    if config.cookies is not None and not config.cookies.is_file():
        problems.append(f"cookies: {config.cookies} is not a file.")
    try:
        check(config_options(config))
    except LsDlpError as exc:
        problems.append(str(exc))
    seen: set[Target] = set()
    for watch in config.watch:
        try:
            target = parse_target(watch.url)
        except UnsupportedUrlError:
            problems.append(f"[[watch]] {watch.url}: not a channel.")
            continue
        if target.kind != "channel":
            problems.append(f"[[watch]] {watch.url}: a stream, which is recorded once; give it on the command line.")
        elif target in seen:
            problems.append(f"[[watch]] {watch.url}: listed twice.")
        seen.add(target)
    return problems


def check_main(path: Path | None) -> None:
    """Run `ls-dlp config check`: one line per problem on stderr, or an `ok:` line.

    Raises:
        SystemExit: The file does not exist, or `check_config` found something.
    """
    config = load_config(path)
    if config.path is None:
        where = path if path is not None else default_config_path()
        print(f"error: {where} does not exist; `ls-dlp config init` creates it.", file=sys.stderr)
        raise SystemExit(1)
    problems = check_config(config)
    for problem in problems:
        print(f"{config.path}: {problem}", file=sys.stderr)
    if problems:
        raise SystemExit(1)
    print(f"ok: {config.path} ({len(config.watch)} channels to watch)")


def channel_watch(target: Target, options: Options) -> Watch:
    """The `[[watch]]` entry for a channel, its name read from YouTube.

    Raises:
        UnsupportedUrlError: The target is a stream, which is recorded once and so not kept.
        ProbeError: yt-dlp could not read the channel.
    """
    if target.kind != "channel":
        msg = f"{target.url} is a stream, which is recorded once; only a channel is kept to watch."
        raise UnsupportedUrlError(msg)
    with session(options) as asked:
        return Watch(url=target.url, title=asked.channel(target).name)


def config_main(args: list[str]) -> None:
    """Run `ls-dlp config ...`.

    Raises:
        SystemExit: The file could not be read or written, the channel `watch`
            reads the name of could not be read, or `check` found something wrong.
    """
    parsed = parse_config_args(args)
    try:
        if parsed.command == "init":
            print("created:", init_config(parsed.config))
        elif parsed.command == "check":
            check_main(parsed.config)
        elif parsed.command == "watch":
            setup()
            watch = channel_watch(parse_target(parsed.url), config_options(load_config(parsed.config)))
            path = store_watch(watch, parsed.config)
            print(f"saved: {watch.title or watch.url} in {path}")
        elif parsed.command == "unset":
            path = unset_option(parsed.key, parsed.config)
            print(f"unset: {parsed.key} in {path}")
        else:
            name = parsed.command.replace("-", "_")
            value = parsed.value
            if name == "live_from_start":
                value = value == "true"
            elif name in {"savedir", "cookies"}:
                value = str(value.expanduser().absolute())
            path = set_option(name, value, parsed.config)
            print(f"saved: {name} in {path}")
    except LsDlpError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


def url_targets(urls: list[str]) -> list[Target]:
    """What the command line names, each once.

    Raises:
        UnsupportedUrlError: A URL is neither a channel nor a stream.
    """
    return list(dict.fromkeys(parse_target(url) for url in urls))


def watch_targets(config: Config) -> list[Target]:
    """The `[[watch]]` channels of the config file, each once; an entry that is no channel is stepped over.

    Raises:
        LsDlpError: The config file names no channel to watch.
    """
    targets: list[Target] = []
    for watch in config.watch:
        try:
            target = parse_target(watch.url)
        except UnsupportedUrlError as exc:
            logger.warning("skip: %s", exc)
            continue
        if target.kind != "channel":
            logger.warning("skip: %s is a stream; give it on the command line.", watch.url)
        elif target not in targets:
            targets.append(target)
    if not targets:
        where = config.path or default_config_path()
        msg = f"nothing to watch; give channels with -S first, or add [[watch]] entries to {where}."
        raise LsDlpError(msg)
    return targets


def store(targets: list[Target], options: Options, path: Path | None) -> None:
    """Run `-S`: remember every channel among the targets in the config file.

    Raises:
        LsDlpError: A channel could not be read, or the file could not be written.
    """
    for target in targets:
        if target.kind != "channel":
            logger.warning("not stored: %s is a stream, which is recorded once.", target.url)
            continue
        watch = channel_watch(target, options)
        logger.info("stored: %s in %s", watch.title or watch.url, store_watch(watch, path))


@contextmanager
def signals(monitor: Monitor) -> Generator[None]:
    """Have an interrupt, a termination or a hang-up wind the watch down; a second one cuts it short."""
    asked: list[float] = []

    def handle(_signum: int, _frame: FrameType | None) -> None:
        now = time.monotonic()
        if not asked:
            asked.append(now)
            monitor.stop()
        elif now - asked[0] >= SAME_REQUEST:
            raise KeyboardInterrupt

    caught = [signal.SIGINT, signal.SIGTERM]
    if hasattr(signal, "SIGHUP"):
        caught.append(signal.SIGHUP)
    before = {signum: signal.signal(signum, handle) for signum in caught}
    try:
        yield
    finally:
        for signum, handler in before.items():
            signal.signal(signum, handler)


def record(targets: list[Target], options: Options, display: Display, *, interval: int) -> None:
    """Watch the targets until there is nothing left to watch, or until stopped.

    Raises:
        SystemExit: A stream given by its own URL was not recorded, or the watch was cut short.
    """
    channels = sum(target.kind == "channel" for target in targets)
    logger.info(
        "watching: %d channel%s, %d stream%s, every %d seconds.",
        channels,
        "" if channels == 1 else "s",
        len(targets) - channels,
        "" if len(targets) - channels == 1 else "s",
        interval,
    )
    monitor = Monitor(targets, options, display, interval=interval)
    try:
        with signals(monitor):
            ok = monitor.run()
    except KeyboardInterrupt:
        logger.error("killed.")
        raise SystemExit(130) from None
    if not ok:
        raise SystemExit(1)
    logger.info("done.")


def main(args: list[str] | None = None) -> None:
    """Run the command."""
    argv = sys.argv[1:] if args is None else args
    if argv and argv[0] == COMMAND:
        run(argv[1:])
        return
    if argv and argv[0] in CONFIG_COMMANDS:
        config_main(argv[1:])
        return
    watching = bool(argv) and argv[0] in WATCH_COMMANDS
    parsed = parse_args(argv[1:] if watching else argv, watch=watching)
    display = setup(quiet=parsed.quiet, verbose=parsed.verbose)
    try:
        config = load_config(parsed.config)
        apply_config(parsed, config)
        options = make_options(parsed)
        check(options)
        targets = watch_targets(config) if watching else url_targets(parsed.urls)
        if parsed.store:
            store(targets, options, parsed.config)
    except LsDlpError as exc:
        logger.error("%s", exc)
        raise SystemExit(1) from exc
    record(targets, options, display, interval=parsed.interval)


if __name__ == "__main__":
    main()
