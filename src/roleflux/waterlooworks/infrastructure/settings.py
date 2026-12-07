"""Shared filesystem configuration for WaterlooWorks local state."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

DEFAULT_WATERLOOWORKS_DATA_DIR = Path.home() / ".roleflux"
_OLD_DATA_DIR = Path.home() / ".wecanfindintern"


def _adopt_old_data_dir() -> None:
    """Move local state left under the app's old name into the new folder."""
    if _OLD_DATA_DIR.is_dir() and not DEFAULT_WATERLOOWORKS_DATA_DIR.exists():
        with contextlib.suppress(OSError):
            _OLD_DATA_DIR.rename(DEFAULT_WATERLOOWORKS_DATA_DIR)


_adopt_old_data_dir()
DEFAULT_WATERLOOWORKS_DB_PATH = DEFAULT_WATERLOOWORKS_DATA_DIR / "waterlooworks.sqlite3"
DEFAULT_WATERLOOWORKS_PROFILE_PATH = DEFAULT_WATERLOOWORKS_DATA_DIR / "chrome-waterlooworks"


def waterlooworks_database_path() -> Path:
    return Path(os.getenv("WATERLOOWORKS_DB_PATH", str(DEFAULT_WATERLOOWORKS_DB_PATH))).expanduser()


def waterlooworks_profile_path() -> Path:
    return Path(
        os.getenv("WATERLOOWORKS_CHROME_PROFILE", str(DEFAULT_WATERLOOWORKS_PROFILE_PATH))
    ).expanduser()
