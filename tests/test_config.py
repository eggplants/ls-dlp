from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from ls_dlp.config import (
    TEMPLATE,
    Config,
    ConfigError,
    Watch,
    default_config_path,
    init_config,
    load_config,
    set_option,
    store_watch,
    unset_option,
)


@pytest.fixture
def path(tmp_path):
    return tmp_path / "config.toml"


def test_the_default_path_follows_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert default_config_path() == tmp_path / "xdg" / "ls-dlp" / "config.toml"

    monkeypatch.setenv("XDG_CONFIG_HOME", "relative")
    assert default_config_path() == Path.home() / ".config" / "ls-dlp" / "config.toml"


def test_a_missing_file_is_an_empty_config(path):
    assert load_config(path) == Config()


def test_every_key_is_read(path):
    path.write_text(
        """
        savedir = "~/Videos"
        output = "%(id)s.%(ext)s"
        interval = 120
        live_from_start = false
        cookies_from_browser = "chrome"
        cookies = "~/cookies.txt"
        js_runtimes = ["node"]
        args = ["-f", "best"]
        tyop = 1

        [[watch]]
        url = "https://www.youtube.com/@LofiGirl"
        title = "Lofi Girl"

        [[watch]]
        url = "@NASA"
        """,
        encoding="utf-8",
    )

    assert load_config(path) == Config(
        watch=(Watch("https://www.youtube.com/@LofiGirl", "Lofi Girl"), Watch("@NASA")),
        path=path,
        savedir=Path.home() / "Videos",
        output="%(id)s.%(ext)s",
        interval=120,
        live_from_start=False,
        cookies_from_browser="chrome",
        cookies=Path.home() / "cookies.txt",
        js_runtimes=("node",),
        args=("-f", "best"),
        unknown=("tyop",),
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("savedir = [", "is not valid TOML"),
        ("savedir = 1", "savedir must be a string"),
        ("output = true", "output must be a string"),
        ("interval = 5", "interval must be a whole number of seconds, 15 or more"),
        ('interval = "60"', "interval must be a whole number of seconds"),
        ("interval = true", "interval must be a whole number of seconds"),
        ('live_from_start = "yes"', "live_from_start must be a boolean"),
        ('js_runtimes = "node"', "js_runtimes must be an array of strings"),
        ("args = [1]", "args must be an array of strings"),
        ('watch = "x"', "watch must be an array"),
        ("watch = [{ title = 'x' }]", "every [[watch]] entry needs a url"),
        ("watch = [{ url = 'x', title = 1 }]", "[[watch]] title must be a string"),
    ],
)
def test_what_is_not_shaped_as_expected_is_refused(path, text, message):
    path.write_text(text, encoding="utf-8")

    with pytest.raises(ConfigError) as raised:
        load_config(path)

    assert message in str(raised.value)


def test_init_lays_down_a_template_that_reads_as_the_defaults_and_leaves_a_file_alone(path):
    assert init_config(path) == path

    assert path.read_text(encoding="utf-8") == TEMPLATE
    config = load_config(path)
    assert (config.savedir, config.interval, config.live_from_start, config.watch) == (Path(), 60, True, ())
    assert config.unknown == ()
    with pytest.raises(ConfigError, match="already exists"):
        init_config(path)


def test_an_option_is_set_in_place_and_the_comments_survive(path):
    init_config(path)

    set_option("interval", 120, path)
    set_option("savedir", "/videos", path)

    text = path.read_text(encoding="utf-8")
    assert text == TEMPLATE.replace("interval = 60", "interval = 120").replace('savedir = "."', 'savedir = "/videos"')


def test_an_option_set_in_a_file_that_ends_in_tables_stays_at_the_top(path):
    path.write_text('[[watch]]\nurl = "@a"\n\n[[watch]]\nurl = "@b"\n', encoding="utf-8")

    set_option("cookies_from_browser", "chrome", path)
    set_option("js_runtimes", ["node"], path)
    set_option("live_from_start", False, path)

    config = load_config(path)
    assert (config.cookies_from_browser, config.js_runtimes, config.live_from_start) == ("chrome", ("node",), False)
    assert config.watch == (Watch("@a"), Watch("@b"))


def test_an_option_is_set_in_a_file_that_is_not_there_yet(path):
    set_option("args", ["--embed-thumbnail"], path)

    assert load_config(path).args == ("--embed-thumbnail",)


def test_an_option_is_taken_out_again(path):
    path.write_text('cookies = "c.txt"\ninterval = 30\n', encoding="utf-8")

    unset_option("cookies", path)
    unset_option("output", path)

    assert path.read_text(encoding="utf-8") == "interval = 30\n"


def test_a_channel_is_added_to_the_templates_array_one_per_line(path):
    init_config(path)

    store_watch(Watch("https://www.youtube.com/@LofiGirl", "Lofi Girl"), path)
    store_watch(Watch("https://www.youtube.com/@NASA"), path)

    assert load_config(path).watch == (
        Watch("https://www.youtube.com/@LofiGirl", "Lofi Girl"),
        Watch("https://www.youtube.com/@NASA"),
    )
    lines = path.read_text(encoding="utf-8").splitlines()
    assert '    {url = "https://www.youtube.com/@NASA"},' in lines


def test_a_channel_is_added_as_a_table_where_there_is_no_array(path):
    path.write_text("interval = 30\n", encoding="utf-8")

    store_watch(Watch("https://www.youtube.com/@LofiGirl", "Lofi Girl"), path)
    store_watch(Watch("https://www.youtube.com/@NASA", "NASA"), path)

    assert path.read_text(encoding="utf-8") == (
        "interval = 30\n"
        "\n[[watch]]\n"
        'url = "https://www.youtube.com/@LofiGirl"\n'
        'title = "Lofi Girl"\n'
        "\n[[watch]]\n"
        'url = "https://www.youtube.com/@NASA"\n'
        'title = "NASA"\n'
    )


def test_a_channel_that_is_there_already_is_brought_up_to_date_not_added_twice(path):
    store_watch(Watch("https://www.youtube.com/@LofiGirl"), path)

    store_watch(Watch("https://www.youtube.com/@LofiGirl", "Lofi Girl"), path)

    assert load_config(path).watch == (Watch("https://www.youtube.com/@LofiGirl", "Lofi Girl"),)


def test_a_file_that_does_not_parse_is_not_written_over(path):
    path.write_text("savedir = [", encoding="utf-8")

    with pytest.raises(ConfigError, match="is not valid TOML"):
        set_option("interval", 120, path)

    assert path.read_text(encoding="utf-8") == "savedir = ["


def test_the_template_is_valid_toml_with_every_line_a_key_something_reads():
    assert set(tomllib.loads(TEMPLATE)) == {"savedir", "output", "interval", "live_from_start", "watch"}
