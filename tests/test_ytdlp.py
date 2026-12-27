from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yt_dlp
from yt_dlp.cookies import CookieLoadError
from yt_dlp.utils import DownloadError
from yt_dlp.version import __version__ as yt_dlp_version

from ls_dlp import ytdlp
from ls_dlp.errors import CookieError, ProbeError, YtDlpArgumentError
from ls_dlp.target import parse_target
from ls_dlp.ytdlp import FIRST_PAGE, Channel, Options, Stream, check, child_command, record_args, session, shared_args

CHANNEL = parse_target("@channel")
STREAM = parse_target("https://www.youtube.com/watch?v=stream00001")


def entry(video_id, live_status, title="Title"):
    return {"_type": "url", "id": video_id, "title": title, "live_status": live_status}


class FakeYoutubeDL:
    """Stands in for `yt_dlp.YoutubeDL`: answers by URL, an exception raised instead of returned."""

    answers: dict
    built: list

    def __init__(self, params):
        self.params = params
        self.asked = []
        self.built.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, *, download, process):
        assert not download
        assert not process
        self.asked.append(url)
        answer = self.answers[url]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def answers(monkeypatch):
    """What the fake yt-dlp extracts for each URL."""
    monkeypatch.setattr(FakeYoutubeDL, "answers", {}, raising=False)
    monkeypatch.setattr(FakeYoutubeDL, "built", [], raising=False)
    monkeypatch.setattr(ytdlp, "YoutubeDL", FakeYoutubeDL)
    return FakeYoutubeDL.answers


@pytest.fixture
def options(tmp_path):
    return Options(savedir=tmp_path)


def test_the_cookies_and_the_runtimes_are_given_the_way_yt_dlp_takes_them(tmp_path):
    options = Options(
        savedir=tmp_path,
        cookies_from_browser="chrome",
        cookies=Path("cookies.txt"),
        js_runtimes=("node", "bun:/opt/bun"),
    )

    assert shared_args(options) == [
        "--cookies-from-browser",
        "chrome",
        "--cookies",
        "cookies.txt",
        "--js-runtimes",
        "node",
        "--js-runtimes",
        "bun:/opt/bun",
    ]
    assert shared_args(Options(savedir=tmp_path)) == []


def test_a_recording_is_run_from_the_start_into_the_directory_with_the_extra_arguments_last(tmp_path):
    options = Options(savedir=tmp_path, output="%(id)s.%(ext)s", js_runtimes=("node",), args=("-f", "best"))

    args = record_args(options, "https://www.youtube.com/watch?v=stream00001")

    assert args[:3] == ["--js-runtimes", "node", "--live-from-start"]
    assert "--no-playlist" in args
    assert args[args.index("--paths") + 1] == str(tmp_path)
    assert args[args.index("--output") + 1] == "%(id)s.%(ext)s"
    assert args[-4:] == ["-f", "best", "--", "https://www.youtube.com/watch?v=stream00001"]


def test_a_recording_can_be_run_from_now_instead(tmp_path):
    args = record_args(Options(savedir=tmp_path, live_from_start=False), "https://www.youtube.com/watch?v=x")

    assert "--no-live-from-start" in args
    assert "--live-from-start" not in args


def test_yt_dlp_is_this_program_told_to_be_it(monkeypatch):
    assert child_command() == [sys.executable, "-m", "ls_dlp", "yt-dlp"]

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert child_command() == [sys.executable, "yt-dlp"]


def test_being_yt_dlp_hands_the_arguments_over_and_takes_interrupts(monkeypatch):
    import signal  # noqa: PLC0415

    handed = []
    monkeypatch.setattr(yt_dlp, "main", handed.append)
    before = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        ytdlp.run(["--version"])
        assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
    finally:
        signal.signal(signal.SIGINT, before)

    assert handed == [["--version"]]


def test_arguments_yt_dlp_takes_pass_the_check(options, tmp_path):
    check(options)
    check(Options(savedir=tmp_path, cookies_from_browser="chrome", js_runtimes=("node",), args=("-f", "bv*+ba")))


def test_arguments_yt_dlp_refuses_do_not(tmp_path):
    with pytest.raises(YtDlpArgumentError) as option:
        check(Options(savedir=tmp_path, args=("--no-such-option",)))
    with pytest.raises(YtDlpArgumentError) as browser:
        check(Options(savedir=tmp_path, cookies_from_browser="no-such-browser"))

    assert str(option.value) == "yt-dlp refuses its arguments: no such option: --no-such-option"
    assert str(browser.value).startswith(
        'yt-dlp refuses its arguments: unsupported browser specified for cookies: "no-'
    )


def test_arguments_that_make_yt_dlp_print_something_and_leave_do_not_either(tmp_path, capsys):
    with pytest.raises(YtDlpArgumentError, match="would record nothing"):
        check(Options(savedir=tmp_path, args=("--version",)))
    assert capsys.readouterr().out.strip() == yt_dlp_version


def test_a_session_is_a_yt_dlp_set_up_like_a_recording_that_raises_what_fails(answers, tmp_path):
    options = Options(savedir=tmp_path, cookies_from_browser="firefox", js_runtimes=("node",), args=("--proxy", "p:1"))

    with session(options):
        pass

    params = FakeYoutubeDL.built[0].params
    assert params["cookiesfrombrowser"][0] == "firefox"
    assert params["js_runtimes"]["node"] == {"path": None}
    assert params["proxy"] == "p:1"
    assert params["ignoreerrors"] is False
    assert params["ignore_no_formats_error"] is True
    assert params["quiet"] is True


def test_a_channel_reads_as_its_name_and_what_is_live_or_coming_up(answers, options):
    answers["https://www.youtube.com/@channel/streams"] = {
        "_type": "playlist",
        "channel": "Channel",
        "entries": iter(
            [
                entry("soon0000001", "is_upcoming", "Later"),
                entry("live0000001", "is_live", "Now"),
                entry("over0000001", "was_live"),
                entry("what0000001", None),
            ]
        ),
    }

    with session(options) as asked:
        channel = asked.channel(CHANNEL)

    assert channel == Channel(
        "Channel",
        (
            Stream("soon0000001", "https://www.youtube.com/watch?v=soon0000001", "Later", "Channel", "is_upcoming"),
            Stream("live0000001", "https://www.youtube.com/watch?v=live0000001", "Now", "Channel", "is_live"),
        ),
    )
    assert channel.streams[1].label == "Channel · Now [live0000001]"


def test_only_the_first_page_of_a_streams_tab_is_asked_for(answers, options):
    def entries():
        for number in range(FIRST_PAGE):
            yield entry(f"over{number:07}", "was_live")
        pytest.fail("the second page was asked for")

    answers["https://www.youtube.com/@channel/streams"] = {"_type": "playlist", "entries": entries()}

    with session(options) as asked:
        assert asked.channel(CHANNEL) == Channel("")


def test_a_channel_that_has_never_streamed_has_nothing_live(answers, options):
    answers["https://www.youtube.com/@channel/streams"] = DownloadError(
        "ERROR: [youtube:tab] @channel: This channel does not have a streams tab"
    )

    with session(options) as asked:
        assert asked.channel(CHANNEL) == Channel("")


def test_what_yt_dlp_cannot_read_is_said_in_one_line(answers, options):
    answers["https://www.youtube.com/@channel/streams"] = DownloadError(
        "ERROR: [youtube:tab] @channel: Unable to download API page: HTTP Error 404: Not Found\nand more"
    )
    answers["https://www.youtube.com/watch?v=stream00001"] = DownloadError(
        "ERROR: [youtube] stream00001: Private video"
    )

    with session(options) as asked:
        with pytest.raises(ProbeError) as channel:
            asked.channel(CHANNEL)
        with pytest.raises(ProbeError) as stream:
            asked.stream(STREAM)

    assert str(channel.value) == "[youtube:tab] @channel: Unable to download API page: HTTP Error 404: Not Found"
    assert str(stream.value) == "[youtube] stream00001: Private video"


def test_a_page_that_is_no_channel_is_not_read_as_one(answers, options):
    answers["https://www.youtube.com/@channel/streams"] = {"_type": "url", "url": "https://www.youtube.com/watch?v=x"}

    with session(options) as asked, pytest.raises(ProbeError, match="did not read as a channel"):
        asked.channel(CHANNEL)


def test_cookies_that_cannot_be_loaded_are_told_apart(answers, options):
    answers["https://www.youtube.com/@channel/streams"] = CookieLoadError("could not find chrome cookies database")

    with session(options) as asked, pytest.raises(CookieError, match="could not find chrome cookies database"):
        asked.channel(CHANNEL)


def test_a_stream_reads_as_how_it_is_doing(answers, options):
    answers["https://www.youtube.com/watch?v=stream00001"] = {
        "id": "stream00001",
        "title": "Title",
        "channel": "Channel",
        "live_status": "is_upcoming",
        "release_timestamp": 1798455600,
    }

    with session(options) as asked:
        stream = asked.stream(STREAM)

    assert stream == Stream(
        "stream00001", "https://www.youtube.com/watch?v=stream00001", "Title", "Channel", "is_upcoming", 1798455600.0
    )


def test_a_video_yt_dlp_cannot_place_is_refused_with_what_it_said(answers, options):
    answers["https://www.youtube.com/watch?v=stream00001"] = {"id": "stream00001", "title": "", "live_status": None}

    with session(options) as asked:
        FakeYoutubeDL.built[0].params["logger"].warning("[youtube] This video is unavailable")
        with pytest.raises(ProbeError) as silent:
            asked.stream(STREAM)
        original = FakeYoutubeDL.extract_info

        def warns(self, url, **kwargs):
            self.params["logger"].warning("[youtube] This video is unavailable")
            return original(self, url, **kwargs)

        FakeYoutubeDL.extract_info = warns
        try:
            with pytest.raises(ProbeError) as said:
                asked.stream(STREAM)
        finally:
            FakeYoutubeDL.extract_info = original

    assert str(silent.value) == "[stream00001] yt-dlp could not tell how it is doing"
    assert str(said.value) == "[stream00001] [youtube] This video is unavailable"


@pytest.mark.network
def test_a_real_channel_that_is_always_live_reads_as_live(tmp_path):
    with session(Options(savedir=tmp_path)) as asked:
        channel = asked.channel(parse_target("https://www.youtube.com/@LofiGirl"))

    assert channel.name == "Lofi Girl"
    assert any(stream.status == "is_live" for stream in channel.streams)


@pytest.mark.network
def test_a_real_channel_that_does_not_exist_cannot_be_read(tmp_path):
    with session(Options(savedir=tmp_path)) as asked, pytest.raises(ProbeError, match="404"):
        asked.channel(parse_target("@this-channel-does-not-exist-zzzq9"))
