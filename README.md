# ls-dlp

[![PyPI](
  <https://img.shields.io/pypi/v/ls-dlp?color=blue>
  )](
  <https://pypi.org/project/ls-dlp/>
) [![CI](
  <https://github.com/eggplants/ls-dlp/actions/workflows/ci.yml/badge.svg>
  )](
  <https://github.com/eggplants/ls-dlp/actions/workflows/ci.yml>
)

Watch YouTube channels and record their live streams from the start, with [yt-dlp](https://github.com/yt-dlp/yt-dlp).

Does what `ytarchive --monitor-channel` did before [Kethsar/ytarchive#272](https://github.com/Kethsar/ytarchive/issues/272).

_Do not redistribute the recordings. Keep them for private use._

## Requirements

- [FFmpeg](https://ffmpeg.org/)
- [Deno](https://deno.com/) or [Node.js](https://nodejs.org/) >= 22

## Installation

```bash
# mise via github release
mise use -g github:eggplants/ls-dlp

# mise via pipx
mise use -g pipx:ls-dlp

# pipx
pipx install ls-dlp

# pip
pip install ls-dlp
```

## Docker

[![ghcr size](
  <https://ghcr-badge.egpl.dev/eggplants/ls-dlp/size>
)](
  <https://github.com/eggplants/ls-dlp/pkgs/container/ls-dlp>
)

```bash
docker pull ghcr.io/eggplants/ls-dlp

# FFmpeg and Deno are in the image; a browser is not, so give it a cookies file
docker run --rm -it -v "$PWD:/work" -w /work \
  ghcr.io/eggplants/ls-dlp --cookies cookies.txt https://www.youtube.com/@LofiGirl
```

## CLI | `ls-dlp`

```bash
# watch channels, and record whatever goes live on them
ls-dlp https://www.youtube.com/@LofiGirl @NASA

# wait for one stream, record it, and leave
ls-dlp https://www.youtube.com/watch?v=jfKfPfyJRdk

# the cookies of a browser, and Node.js instead of Deno
ls-dlp -b chrome -j node @LofiGirl

# where to save, and how often to look, in seconds
ls-dlp -d ~/Videos -i 30 @LofiGirl

# what follows `--` is handed to yt-dlp
ls-dlp @LofiGirl -- -f "bv*[height<=1080]+ba"

# remember the channel, then watch every remembered channel
ls-dlp -S @LofiGirl
ls-dlp watch

# one timestamped log line per event and yt-dlp's own output, instead of the live display
ls-dlp -v @LofiGirl
# nothing but the warnings and the errors
ls-dlp -q @LofiGirl
```

What is being recorded is shown on a few lines that are redrawn in place,
leaving one line per event behind:

```text
live: NASA · U.S. Spacewalk 103 [HTJjdMPllkQ]
saved: /home/you/Videos/NASA/U.S. Spacewalk 103 [HTJjdMPllkQ].mp4
done.
```

Ctrl+C finishes the files of the recordings under way before leaving. A second one kills them.

## Configuration | `ls-dlp c`

Default: `~/.config/ls-dlp/config.toml`

Example: [config.example.toml](
  <https://github.com/eggplants/ls-dlp/blob/master/config.example.toml>
)

```bash
ls-dlp c init

ls-dlp c savedir ~/Videos/ls-dlp
ls-dlp c output "%(channel)s/%(title)s [%(id)s].%(ext)s"
ls-dlp c interval 60
ls-dlp c live-from-start true
ls-dlp c cookies-from-browser chrome
ls-dlp c cookies ~/cookies.txt
ls-dlp c js-runtimes node
ls-dlp c args -- -f "bv*[height<=1080]+ba"
ls-dlp c unset cookies

ls-dlp c watch @LofiGirl

ls-dlp c check
```

## Watch | `ls-dlp w`

`ls-dlp -S` adds the channels it is given to a list in the config file.

`ls-dlp c watch <url>` adds a channel to the list but does not watch it now.

`ls-dlp w` then watches every channel on the list.

```toml
watch = [
  { url = "https://www.youtube.com/@LofiGirl", title = "Lofi Girl" },
  { url = "https://www.youtube.com/@NASA", title = "NASA" },
  ...
]
```

## License

[MIT License](
  <https://github.com/eggplants/ls-dlp/blob/master/LICENSE.txt>
)
