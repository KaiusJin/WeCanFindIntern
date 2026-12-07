"""Environment configuration for the dual-SQLite local desktop runtime."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

_DEFAULT_SCHEMA_DIR = Path(__file__).resolve().parent.parent / "db" / "schemas"


def _default_data_dir() -> Path:
    user_data = os.getenv("ROLEFLUX_USER_DATA_DIR")
    if user_data:
        return Path(user_data).expanduser().resolve() / "data"
    explicit = os.getenv("ROLEFLUX_DATA_DIR")
    if explicit:
        return Path(explicit).expanduser().resolve()
    return (Path.cwd() / ".runtime" / "data").resolve()


@dataclass(frozen=True, slots=True)
class Settings:
    user_db_path: Path
    catalog_db_path: Path
    schema_dir: Path = _DEFAULT_SCHEMA_DIR

    @classmethod
    def from_env(cls) -> Settings:
        data_dir = _default_data_dir()
        user_db = os.getenv("ROLEFLUX_USER_DB_PATH")
        catalog_db = os.getenv("ROLEFLUX_CATALOG_DB_PATH")
        return cls(
            user_db_path=(
                Path(user_db).expanduser().resolve() if user_db else data_dir / "user.sqlite3"
            ),
            catalog_db_path=(
                Path(catalog_db).expanduser().resolve()
                if catalog_db
                else data_dir / "catalog.sqlite3"
            ),
            schema_dir=_DEFAULT_SCHEMA_DIR,
        )

    @property
    def checkpoint_db_path(self) -> Path:
        """LangGraph workflow checkpoints, kept beside the user database."""

        explicit = os.getenv("ROLEFLUX_CHECKPOINT_DB_PATH")
        if explicit:
            return Path(explicit).expanduser().resolve()
        return self.user_db_path.parent / "checkpoints.sqlite3"
