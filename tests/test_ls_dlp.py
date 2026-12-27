from __future__ import annotations

import subprocess
import sys

import ls_dlp


def test_version_is_available():
    assert ls_dlp.__version__


def test_everything_exported_is_there():
    for name in ls_dlp.__all__:
        assert hasattr(ls_dlp, name)


def test_the_package_runs_as_a_module_and_as_the_yt_dlp_it_records_with():
    own = subprocess.run([sys.executable, "-m", "ls_dlp", "--version"], capture_output=True, text=True, check=True)
    child = subprocess.run(
        [sys.executable, "-m", "ls_dlp", "yt-dlp", "--version"], capture_output=True, text=True, check=True
    )

    assert own.stdout.startswith(f"ls-dlp {ls_dlp.__version__} (yt-dlp {child.stdout.strip()})")
