from __future__ import annotations

import pytest

from ls_dlp.errors import UnsupportedUrlError
from ls_dlp.target import Target, parse_target


@pytest.mark.parametrize(
    ("text", "url"),
    [
        ("https://www.youtube.com/@LofiGirl", "https://www.youtube.com/@LofiGirl"),
        ("https://www.youtube.com/@LofiGirl/", "https://www.youtube.com/@LofiGirl"),
        ("https://www.youtube.com/@LofiGirl/live", "https://www.youtube.com/@LofiGirl"),
        ("https://www.youtube.com/@LofiGirl/streams?view=2", "https://www.youtube.com/@LofiGirl"),
        ("http://m.youtube.com/@LofiGirl/videos", "https://www.youtube.com/@LofiGirl"),
        ("youtube.com/@LofiGirl", "https://www.youtube.com/@LofiGirl"),
        ("@LofiGirl", "https://www.youtube.com/@LofiGirl"),
        ("https://www.youtube.com/@さくらみこ", "https://www.youtube.com/@さくらみこ"),
        (
            "https://www.youtube.com/channel/UCSJ4gkVC6NrvII8umztf0Ow/live",
            "https://www.youtube.com/channel/UCSJ4gkVC6NrvII8umztf0Ow",
        ),
        ("UCSJ4gkVC6NrvII8umztf0Ow", "https://www.youtube.com/channel/UCSJ4gkVC6NrvII8umztf0Ow"),
        ("https://www.youtube.com/c/NASA", "https://www.youtube.com/c/NASA"),
        ("https://www.youtube.com/user/numberphile/live", "https://www.youtube.com/user/numberphile"),
    ],
)
def test_a_channel_is_taken_in_every_shape_its_url_comes_in(text, url):
    target = parse_target(text)
    assert target == Target("channel", url)
    assert target.streams_url == f"{url}/streams"


@pytest.mark.parametrize(
    "text",
    [
        "https://www.youtube.com/watch?v=jfKfPfyJRdk",
        "https://www.youtube.com/watch?feature=share&v=jfKfPfyJRdk&t=10s",
        "https://www.youtube.com/watch?v=jfKfPfyJRdk&list=PL0123456789",
        "https://youtu.be/jfKfPfyJRdk?si=abc",
        "https://www.youtube.com/live/jfKfPfyJRdk",
        "https://www.youtube.com/shorts/jfKfPfyJRdk",
        "https://www.youtube.com/embed/jfKfPfyJRdk",
        "  https://m.youtube.com/watch?v=jfKfPfyJRdk\n",
    ],
)
def test_a_stream_is_named_by_its_watch_page_whatever_else_the_url_carries(text):
    assert parse_target(text) == Target("stream", "https://www.youtube.com/watch?v=jfKfPfyJRdk", "jfKfPfyJRdk")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "LofiGirl",
        "https://www.youtube.com/",
        "https://www.youtube.com/playlist?list=PL0123456789",
        "https://www.youtube.com/TheYoungTurks",
        "https://www.youtube.com/feed/subscriptions",
        "https://www.youtube.com/watch?v=tooshort",
        "https://www.twitch.tv/somebody",
        "https://example.com/@LofiGirl",
    ],
)
def test_anything_else_is_refused_rather_than_handed_to_yt_dlp(text):
    with pytest.raises(UnsupportedUrlError):
        parse_target(text)
