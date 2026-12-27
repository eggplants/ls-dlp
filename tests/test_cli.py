from __future__ import annotations

import logging
import signal
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from conftest import FakeAsked

from ls_dlp import cli
from ls_dlp.cli import (
    apply_config,
    check_config,
    config_options,
    main,
    make_options,
    parse_args,
    signals,
    split_extra,
    url_targets,
    watch_targets,
)
from ls_dlp.config import KEYS, Config, Watch, load_config
from ls_dlp.errors import LsDlpError, ProbeError, UnsupportedUrlError
from ls_dlp.target import parse_target
from ls_dlp.ytdlp import DEFAULT_OUTPUT, Channel, Options

if TYPE_CHECKING:
    from ls_dlp.monitor import Monitor

CHANNEL = "https://www.youtube.com/@channel"
STREAM = "https://www.youtube.com/watch?v=stream00001"


@pytest.fixture
def path(tmp_path):
    return tmp_path / "config.toml"


@pytest.fixture
def asked(monkeypatch):
    """The yt-dlp `ls-dlp` asks for a channel's name: a fake one, which knows `@channel` as Channel."""
    fake = FakeAsked(channels={CHANNEL: Channel("Channel")})
    monkeypatch.setattr(cli, "session", fake.open)
    return fake


class FakeMonitor:
    """Stands in for `Monitor`: notes what it was built with, and ends at once."""

    built: list
    outcome = True

    def __init__(self, targets, options, display, *, interval):
        self.targets, self.options, self.interval = targets, options, interval
        self.stopped = 0
        self.built.append(self)

    def run(self):
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome

    def stop(self):
        self.stopped += 1


@pytest.fixture
def monitors(monkeypatch):
    """Every monitor the command line built."""
    monkeypatch.setattr(FakeMonitor, "built", [], raising=False)
    monkeypatch.setattr(FakeMonitor, "outcome", True)
    monkeypatch.setattr(cli, "Monitor", FakeMonitor)
    return FakeMonitor.built


def test_the_command_line_is_cut_at_its_first_double_dash():
    assert split_extra(["-v", "@a"]) == (["-v", "@a"], [])
    assert split_extra(["@a", "--", "-f", "best", "--", "x"]) == (["@a"], ["-f", "best", "--", "x"])


def test_every_flag_is_left_to_the_config_file_unless_given():
    parsed = parse_args(["@a"])

    assert parsed.urls == ["@a"]
    assert (parsed.savedir, parsed.output, parsed.interval, parsed.live_from_start) == (None, None, None, None)
    assert (parsed.cookies_from_browser, parsed.cookies, parsed.js_runtimes) == (None, None, None)
    assert (parsed.store, parsed.quiet, parsed.verbose, parsed.args) == (False, False, False, [])


def test_every_flag_is_read():
    parsed = parse_args(
        [
            *("-S", "-d", "out", "-o", "%(id)s.%(ext)s", "-i", "30", "--no-live-from-start"),
            *("-b", "chrome", "--cookies", "c.txt", "-j", "node", "-j", "bun", "-c", "f.toml", "-v"),
            *("@a", "@b", "--", "-f", "best"),
        ]
    )

    assert parsed.urls == ["@a", "@b"]
    assert (parsed.savedir, parsed.output, parsed.interval) == (Path("out"), "%(id)s.%(ext)s", 30)
    assert parsed.live_from_start is False
    assert (parsed.cookies_from_browser, parsed.cookies, parsed.js_runtimes) == (
        "chrome",
        Path("c.txt"),
        ["node", "bun"],
    )
    assert (parsed.store, parsed.config, parsed.verbose, parsed.args) == (True, Path("f.toml"), True, ["-f", "best"])


def test_no_arguments_print_the_help(capsys):
    with pytest.raises(SystemExit) as raised:
        parse_args([])

    assert raised.value.code == 0
    assert "usage: ls-dlp" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["-v"], "the following arguments are required: url"),
        (["--", "-f", "best"], "the following arguments are required: url"),
        (["-i", "5", "@a"], "5 is too often; 15 seconds or more"),
        (["-i", "soon", "@a"], "'soon' is not a whole number of seconds"),
        (["-q", "-v", "@a"], "not allowed with argument"),
    ],
)
def test_what_does_not_make_sense_is_refused(capsys, args, said):
    with pytest.raises(SystemExit) as raised:
        parse_args(args)

    assert raised.value.code == 2
    assert said in capsys.readouterr().err


def test_watch_takes_the_same_flags_but_no_url(capsys):
    parsed = parse_args(["-i", "30", "--", "-f", "best"], watch=True)
    assert (parsed.urls, parsed.store, parsed.interval, parsed.args) == ([], False, 30, ["-f", "best"])
    assert parse_args([], watch=True).urls == []

    with pytest.raises(SystemExit):
        parse_args(["@a"], watch=True)
    assert "unrecognized arguments: @a" in capsys.readouterr().err


def test_the_version_names_the_yt_dlp_that_records(capsys):
    with pytest.raises(SystemExit):
        parse_args(["-V"])

    assert capsys.readouterr().out.startswith("ls-dlp ")


def test_the_config_file_fills_in_what_the_command_line_left_out():
    config = Config(
        savedir=Path("/videos"),
        output="%(id)s.%(ext)s",
        interval=120,
        live_from_start=False,
        cookies_from_browser="chrome",
        cookies=Path("c.txt"),
        js_runtimes=("node",),
        args=("--embed-thumbnail",),
    )

    left_out = parse_args(["@a", "--", "-f", "best"])
    apply_config(left_out, config)
    given = parse_args(
        [
            "-d",
            "out",
            "-o",
            "o",
            "-i",
            "30",
            "--live-from-start",
            "-b",
            "firefox",
            "--cookies",
            "d.txt",
            "-j",
            "bun",
            "@a",
        ]
    )
    apply_config(given, config)

    assert make_options(left_out) == Options(
        savedir=Path("/videos"),
        output="%(id)s.%(ext)s",
        cookies_from_browser="chrome",
        cookies=Path("c.txt"),
        js_runtimes=("node",),
        live_from_start=False,
        args=("--embed-thumbnail", "-f", "best"),
    )
    assert left_out.interval == 120
    assert make_options(given) == Options(
        savedir=Path("out"),
        output="o",
        cookies_from_browser="firefox",
        cookies=Path("d.txt"),
        js_runtimes=("bun",),
        live_from_start=True,
        args=("--embed-thumbnail",),
    )
    assert given.interval == 30


def test_with_neither_a_flag_nor_a_config_file_the_defaults_stand():
    parsed = parse_args(["-d", "~/videos", "@a"])
    apply_config(parsed, Config())

    assert make_options(parsed) == Options(savedir=Path.home() / "videos", output=DEFAULT_OUTPUT)
    assert parsed.interval == 60
    assert config_options(Config()) == Options(savedir=Path())


def test_what_the_command_line_names_is_watched_once_each():
    assert url_targets(["@channel", STREAM, f"{CHANNEL}/live"]) == [parse_target(CHANNEL), parse_target(STREAM)]

    with pytest.raises(UnsupportedUrlError):
        url_targets(["@channel", "https://example.com/"])


def test_the_config_files_channels_are_watched_and_what_is_no_channel_is_stepped_over(caplog):
    config = Config(watch=(Watch("@channel", "Channel"), Watch(STREAM), Watch("nonsense"), Watch(f"{CHANNEL}/live")))

    with caplog.at_level(logging.WARNING, logger="ls_dlp"):
        assert watch_targets(config) == [parse_target(CHANNEL)]

    assert caplog.messages[0] == f"skip: {STREAM} is a stream; give it on the command line."
    assert caplog.messages[1].startswith("skip: nonsense is neither a YouTube channel")


def test_a_config_file_with_no_channel_leaves_nothing_to_watch(path):
    with pytest.raises(LsDlpError, match=f"nothing to watch; .* add \\[\\[watch\\]\\] entries to {path}"):
        watch_targets(Config(path=path))


def test_main_watches_what_it_is_given_with_what_the_flags_and_the_config_file_say(monitors, path, capsys):
    path.write_text('cookies_from_browser = "chrome"\njs_runtimes = ["node"]\ninterval = 30\n', encoding="utf-8")

    main(["-c", str(path), "-d", "out", "@channel", STREAM, "--", "-f", "best"])

    (monitor,) = monitors
    assert monitor.targets == [parse_target(CHANNEL), parse_target(STREAM)]
    assert monitor.options == Options(
        savedir=Path("out"), cookies_from_browser="chrome", js_runtimes=("node",), args=("-f", "best")
    )
    assert monitor.interval == 30
    assert capsys.readouterr().out == "watching: 1 channel, 1 stream, every 30 seconds.\ndone.\n"


def test_main_watch_watches_the_channels_of_the_config_file(monitors, path):
    path.write_text(f'[[watch]]\nurl = "{CHANNEL}"\n\n[[watch]]\nurl = "@other"\n', encoding="utf-8")

    main(["w", "-c", str(path), "-q"])

    assert monitors[0].targets == [parse_target(CHANNEL), parse_target("@other")]


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["https://example.com/"], "error: https://example.com/ is neither a YouTube channel"),
        (["@channel", "--", "--no-such-option"], "error: yt-dlp refuses its arguments: no such option"),
        (["watch"], "error: nothing to watch;"),
    ],
)
def test_main_ends_with_an_error_before_watching_anything(monitors, path, capsys, args, said):
    with pytest.raises(SystemExit) as raised:
        main([*args[:1], "-c", str(path), *args[1:]] if args[0] == "watch" else ["-c", str(path), *args])

    assert raised.value.code == 1
    assert capsys.readouterr().err.startswith(said)
    assert monitors == []


def test_main_ends_with_an_error_over_a_config_file_it_cannot_read(monitors, path, capsys):
    path.write_text("interval = 1\n", encoding="utf-8")

    with pytest.raises(SystemExit) as raised:
        main(["-c", str(path), "@channel"])

    assert raised.value.code == 1
    assert "interval must be a whole number of seconds" in capsys.readouterr().err


def test_main_fails_when_a_stream_it_was_given_was_not_recorded(monitors, path, monkeypatch, capsys):
    monkeypatch.setattr(FakeMonitor, "outcome", False)

    with pytest.raises(SystemExit) as raised:
        main(["-c", str(path), STREAM])

    assert raised.value.code == 1
    assert "done." not in capsys.readouterr().out


def test_main_cut_short_says_so(monitors, path, monkeypatch, capsys):
    monkeypatch.setattr(FakeMonitor, "outcome", KeyboardInterrupt())

    with pytest.raises(SystemExit) as raised:
        main(["-c", str(path), "@channel"])

    assert raised.value.code == 130
    assert capsys.readouterr().err == "error: killed.\n"


def test_main_stores_the_channels_it_is_given_with_their_names(monitors, asked, path, capsys):
    main(["-c", str(path), "-S", "@channel", STREAM])

    assert load_config(path).watch == (Watch(CHANNEL, "Channel"),)
    out, err = capsys.readouterr()
    assert f"stored: Channel in {path}\n" in out
    assert err == f"not stored: {STREAM} is a stream, which is recorded once.\n"
    assert len(monitors) == 1


def test_main_does_not_watch_a_channel_it_could_not_store(monitors, asked, path, capsys):
    asked.channels[CHANNEL] = ProbeError("HTTP Error 404: Not Found")

    with pytest.raises(SystemExit):
        main(["-c", str(path), "-S", "@channel"])

    assert capsys.readouterr().err == "error: HTTP Error 404: Not Found\n"
    assert not path.exists()
    assert monitors == []


def test_main_told_to_be_yt_dlp_hands_everything_over(monkeypatch):
    handed = []
    monkeypatch.setattr(cli, "run", handed.append)

    main(["yt-dlp", "-F", "--", "https://www.youtube.com/watch?v=x"])

    assert handed == [["-F", "--", "https://www.youtube.com/watch?v=x"]]


def test_the_first_signal_winds_the_watch_down_and_a_later_one_cuts_it_short(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(cli.time, "monotonic", lambda: clock[0])
    before = signal.getsignal(signal.SIGINT)

    class Watched:
        stopped = 0

        def stop(self):
            self.stopped += 1

    monitor = Watched()
    with signals(cast("Monitor", monitor)):
        signal.raise_signal(signal.SIGINT)
        assert monitor.stopped == 1
        clock[0] += 0.5
        signal.raise_signal(signal.SIGTERM)
        assert monitor.stopped == 1
        clock[0] += 0.5
        with pytest.raises(KeyboardInterrupt):
            signal.raise_signal(signal.SIGINT)

    assert signal.getsignal(signal.SIGINT) is before


def test_config_without_arguments_prints_its_help(capsys):
    with pytest.raises(SystemExit) as raised:
        main(["config"])

    assert raised.value.code == 0
    assert "usage: ls-dlp config" in capsys.readouterr().out


def test_config_init_creates_the_file_once(path, capsys):
    main(["config", "-c", str(path), "init"])
    assert capsys.readouterr().out == f"created: {path}\n"

    with pytest.raises(SystemExit) as raised:
        main(["c", "-c", str(path), "init"])
    assert raised.value.code == 1
    assert capsys.readouterr().err == f"error: {path} already exists.\n"


def test_config_sets_every_option(path, capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for args in (
        ["savedir", "videos"],
        ["output", "%(id)s.%(ext)s"],
        ["interval", "120"],
        ["live-from-start", "false"],
        ["cookies-from-browser", "chrome"],
        ["cookies", "~/cookies.txt"],
        ["js-runtimes", "node", "bun"],
        ["args", "--", "-f", "best", "--embed-thumbnail"],
    ):
        main(["config", "-c", str(path), *args])

    assert load_config(path) == Config(
        path=path,
        savedir=tmp_path / "videos",
        output="%(id)s.%(ext)s",
        interval=120,
        live_from_start=False,
        cookies_from_browser="chrome",
        cookies=Path.home() / "cookies.txt",
        js_runtimes=("node", "bun"),
        args=("-f", "best", "--embed-thumbnail"),
    )
    assert capsys.readouterr().out.splitlines()[-1] == f"saved: args in {path}"


def test_config_refuses_a_value_an_option_cannot_take(path, capsys):
    with pytest.raises(SystemExit) as raised:
        main(["config", "-c", str(path), "interval", "5"])

    assert raised.value.code == 2
    assert not path.exists()


def test_config_unset_takes_an_option_out(path, capsys):
    path.write_text('cookies = "c.txt"\ninterval = 30\n', encoding="utf-8")

    main(["config", "-c", str(path), "unset", "cookies"])

    assert load_config(path) == Config(path=path, interval=30)
    assert capsys.readouterr().out == f"unset: cookies in {path}\n"


def test_config_watch_adds_a_channel_under_the_name_youtube_gives_it(asked, path, capsys):
    main(["config", "-c", str(path), "watch", "@channel"])

    assert load_config(path).watch == (Watch(CHANNEL, "Channel"),)
    assert capsys.readouterr().out == f"saved: Channel in {path}\n"
    assert asked.asked == [CHANNEL]


@pytest.mark.parametrize(
    ("url", "said"),
    [
        (STREAM, f"error: {STREAM} is a stream, which is recorded once; only a channel is kept to watch.\n"),
        ("@gone", "error: HTTP Error 404: Not Found\n"),
    ],
)
def test_config_watch_adds_nothing_it_cannot_watch(asked, path, capsys, url, said):
    asked.channels["https://www.youtube.com/@gone"] = ProbeError("HTTP Error 404: Not Found")

    with pytest.raises(SystemExit) as raised:
        main(["config", "-c", str(path), "watch", url])

    assert raised.value.code == 1
    assert capsys.readouterr().err == said
    assert not path.exists()


def test_config_check_passes_a_file_everything_in_which_is_acted_on(path, capsys):
    main(["config", "-c", str(path), "init"])
    main(["config", "-c", str(path), "cookies-from-browser", "chrome"])
    path.write_text(path.read_text(encoding="utf-8") + f'\n[[watch]]\nurl = "{CHANNEL}"\n', encoding="utf-8")
    path.write_text(path.read_text(encoding="utf-8").replace("watch = []\n", ""), encoding="utf-8")
    capsys.readouterr()

    main(["config", "-c", str(path), "check"])

    assert capsys.readouterr().out == f"ok: {path} (1 channels to watch)\n"


def test_config_check_points_out_what_nothing_would_act_on(path, tmp_path, capsys):
    (tmp_path / "file").write_text("", encoding="utf-8")
    config = Config(
        path=path,
        savedir=tmp_path / "file",
        cookies=tmp_path / "missing.txt",
        args=("--no-such-option",),
        watch=(Watch(CHANNEL), Watch(STREAM), Watch("nonsense"), Watch("@channel")),
        unknown=("tyop",),
    )

    assert check_config(config) == [
        f"tyop: nothing reads it; the keys are {', '.join(KEYS)}.",
        f"savedir: {tmp_path / 'file'} is not a directory.",
        f"cookies: {tmp_path / 'missing.txt'} is not a file.",
        "yt-dlp refuses its arguments: no such option: --no-such-option",
        f"[[watch]] {STREAM}: a stream, which is recorded once; give it on the command line.",
        "[[watch]] nonsense: not a channel.",
        "[[watch]] @channel: listed twice.",
    ]


def test_config_check_fails_on_a_problem_and_on_a_missing_file(path, capsys):
    with pytest.raises(SystemExit):
        main(["config", "-c", str(path), "check"])
    assert capsys.readouterr().err == f"error: {path} does not exist; `ls-dlp config init` creates it.\n"

    path.write_text("tyop = 1\n", encoding="utf-8")
    with pytest.raises(SystemExit) as raised:
        main(["config", "-c", str(path), "check"])
    assert raised.value.code == 1
    assert capsys.readouterr().err.startswith(f"{path}: tyop: nothing reads it;")
