"""Entry point frozen into the standalone binary by `packaging/ls-dlp.spec`.

The console script declared in `pyproject.toml` is not usable here: PyInstaller
analyses a source file, not an installed entry point, and the project itself is
imported from the repo tree rather than pip-installed during the build.

The binary is its own yt-dlp too: a recording is this very file run again as
`ls-dlp yt-dlp ...`, which `ls_dlp.cli.main` hands over to yt-dlp.
"""

from __future__ import annotations

import sys

from ls_dlp.cli import main

if __name__ == "__main__":
    sys.exit(main())
