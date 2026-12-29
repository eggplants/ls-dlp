# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

Dependencies are managed with [uv](https://docs.astral.sh/uv/) and every task is
defined in `mise.toml`, which is the canonical list.

```bash
uv sync --all-groups                   # install runtime + dev + docs groups
mise run pytest                        # run the test suite
uv run pytest tests/test_ls_dlp.py::test_version_is_available  # a single test
uv run pytest -m "not network"          # skip the tests that hit YouTube
mise run ruff                          # format + autofix (uv format)
mise run ty                            # type check (uvx ty check)
mise run pymarkdown                    # markdown lint
mise run pyproject-fmt                 # normalize pyproject.toml
mise run pre-commit                    # ruff + ty + pymarkdown + pyproject-fmt
mise run ci                            # pre-commit + pytest-cov -- what CI runs
mise run build                         # build sdist + wheel
mise run docs                          # pdoc API docs into ./site
mise run pinup                         # update the pinned action/image digests
mise run renovate-validate             # check .github/renovate.json
mise run renovate-dry-run              # report what Renovate would raise, changing nothing
mise run build-binary                  # PyInstaller standalone binary into ./dist
```

Renovate (`.github/renovate.json`) raises the action and image digests, the tools in
`mise.toml` and `uv.lock` once a month. The tool versions in `mise.toml` are exact for its
sake: it leaves a tool set to `latest` alone.

The venv is tied to the absolute repo path (`uv sync` bakes it into script shebangs). If the
repo directory gets renamed or moved, delete `.venv/` and `uv sync` again rather than debugging
"No such file or directory" / `ModuleNotFoundError` -- it is a stale interpreter path, not a
code bug.

Lint config lives in `pyproject.toml`: Ruff with `lint.select = ["ALL"]` and `line-length = 120`.
Prefer a targeted `lint.per-file-ignores` entry with a comment over a scattered `# noqa`.

## Versioning and releases

Versions come from git tags via `uv-dynamic-versioning`; nothing in the repo hard-codes one.
Pushing a `v*.*.*` tag runs `build-binaries.yml`, which builds one binary per OS/arch on native
runners (PyInstaller cannot cross-compile), attaches them to a **draft** release and publishes it
afterwards -- immutable releases lock the assets of an already published release. `release.yml`
then reacts to `release: [published]` and does the PyPI and GHCR publish.

## What is yt-dlp's and what is not

Nothing here reads YouTube itself, and nothing should start to: that is what
left ytarchive behind (Kethsar/ytarchive#272). What is live is asked of yt-dlp
as a library; a stream is recorded by yt-dlp as a child process. When YouTube
changes, the fix is a newer yt-dlp in `uv.lock`, not code in this repo.

yt-dlp forbids AI-written issues, pull requests and comments (`.NO_AI` in its
repository). Do not draft any for it; a problem that is yt-dlp's is the
user's to report in their own words.

## Layout

- `ls_dlp/ytdlp.py` -- the only module that imports `yt_dlp`. `session()`
  opens a `YoutubeDL` to ask (`Session.channel()` reads a streams tab,
  `Session.stream()` one video), built from the same arguments a recording
  gets, through `yt_dlp.parse_options`. `record_args()` is a recording's
  command line; `child_command()` is how the child is run: this very
  program as `ls-dlp yt-dlp ...`, which `run()` answers. That detour is what
  lets the standalone binary record, and what makes the child take `SIGINT`
  whatever started ls-dlp.
- `ls_dlp/recorder.py` -- `Recording`: one child, and what its output says
  (`feed()` reads the marked lines `record_args()` asks yt-dlp for: bytes
  written per format, a postprocessor at work, the finished file). `stop()`
  passes on one `SIGINT`, on which yt-dlp puts the file together.
- `ls_dlp/monitor.py` -- `Monitor`: the loop. `tick()` takes in the
  recordings that ended and reads what is due; everything it needs from
  outside -- the session, the launcher, both clocks -- is a keyword argument
  the tests replace.
- `ls_dlp/target.py` -- `parse_target()`: a channel or a stream out of what
  was typed. Anything else is refused, since yt-dlp would download a whole
  playlist or channel for it.
- `ls_dlp/config.py` -- the config file, read with `tomllib` and written
  with `tomlkit` so that comments survive.
- `ls_dlp/console.py` -- what the CLI shows: `logger` for every message, and
  a `Display` that is handed a `Snapshot` after every tick, of which
  `setup()` picks one -- the live lines (rich `Live`), `-v` (timestamped
  `logging`, yt-dlp's output included) or `-q` (the base class). Nothing
  else in the package prints, apart from `ls-dlp config`'s answers.
- `ls_dlp/cli.py` -- the three command lines (`ls-dlp`, `ls-dlp watch`,
  `ls-dlp config`), what the config file fills in, and the signal handling:
  the first `SIGINT`/`SIGTERM`/`SIGHUP` calls `Monitor.stop()`, a later one
  raises `KeyboardInterrupt`.
- `ls_dlp/errors.py` -- the exception hierarchy the CLI catches.

## Signals

A child is started in a session of its own, so the terminal's Ctrl+C reaches
ls-dlp only, and `Recording.stop()` sends exactly one `SIGINT`: yt-dlp takes
the first as "stop downloading and merge", and a second one would abort the
merge. A recording that is already merging is left alone for the same reason.

When trying this by hand, mind that a shell which runs commands with `SIGINT`
ignored (a non-interactive one starting a background job does) hands that on:
send the signal to ls-dlp itself, not to a wrapper such as `uv run`.

## Testing conventions

Tests live in `tests/` and mirror the module split 1:1. `tests/conftest.py`
provides what they share: `FakeAsked` (stands in for `ytdlp.Session`,
answering per channel URL and per video ID), `Launcher` and `FakeRecording`
(recordings that end when a test says so), and `Clock`. An autouse fixture
points `HOME` and `XDG_CONFIG_HOME` at a temporary directory, so neither the
config file of whoever runs the tests nor their yt-dlp configuration is read.

`tests/test_monitor.py` drives `Monitor.tick()` with the fake clock, one test
per thing the watch is meant to do; `tests/test_recorder.py` runs a small
script in place of yt-dlp for what needs a real child process. Only
`tests/test_ytdlp.py` has tests marked `@pytest.mark.network`, which read a
real channel through yt-dlp; `conftest.py` skips them when `GITHUB_ACTIONS`
is set, since YouTube takes GitHub's runners for bots, and `-m "not network"`
skips them locally.

Recording a real stream is not a test: try it by hand, with a low format and
a rate limit so as not to fetch gigabytes, e.g.
`ls-dlp -v -d /tmp/out <url> -- -f "bv*[height<=144]+ba/w" -r 300K`.
