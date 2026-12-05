"""Environment configuration for the dual-SQLite local desktop runtime."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _default_data_dir() -> Path:
    user_data = os.getenv("WCFI_USER_DATA_DIR")
    if user_data:
        return Path(user_data).expanduser().resolve() / "data"
    explicit = os.getenv("WCFI_DATA_DIR")
    if explicit:
        return Path(explicit).expanduser().resolve()
    return (Path.cwd() / ".runtime" / "data").resolve()


def _default_schema_dir() -> Path:
    resource_dir = os.getenv("WCFI_RESOURCE_DIR")
    if resource_dir:
        candidate = Path(resource_dir).expanduser().resolve() / "database"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parents[2] / "database"


@dataclass(frozen=True, slots=True)
class Settings:
    user_db_path: Path
    catalog_db_path: Path
    schema_dir: Path

    @classmethod
    def from_env(cls) -> Settings:
        data_dir = _default_data_dir()
        user_db = os.getenv("WCFI_USER_DB_PATH")
        catalog_db = os.getenv("WCFI_CATALOG_DB_PATH")
        return cls(
            user_db_path=(
                Path(user_db).expanduser().resolve() if user_db else data_dir / "user.sqlite3"
            ),
            catalog_db_path=(
                Path(catalog_db).expanduser().resolve()
                if catalog_db
                else data_dir / "catalog.sqlite3"
            ),
            schema_dir=_default_schema_dir(),
        )
