"""Dual-SQLite database manager (user.sqlite3 + catalog.sqlite3)."""

from __future__ import annotations

from pathlib import Path

from wecanfindintern.db.migrations import migrate_user_store
from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.platform.config import Settings

DEFAULT_SCHEMA_DIR = Path(__file__).resolve().parent / "schemas"


class Database:
    """Owns the two local SQLite stores and initializes their schemas."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.user = SqliteStore(
            settings.user_db_path,
            name="user",
            read_pool_size=4,
            cache_size_kb=8000,
            mmap_size_bytes=33554432,
        )
        self.catalog = SqliteStore(
            settings.catalog_db_path,
            name="catalog",
            read_pool_size=6,
            cache_size_kb=32000,
            mmap_size_bytes=134217728,
        )

    def _schema_sql(self, filename: str) -> str:
        schema_dir = self.settings.schema_dir or DEFAULT_SCHEMA_DIR
        return (schema_dir / filename).read_text(encoding="utf-8")

    async def open(self) -> None:
        await self.user.open(
            schema_sql=self._schema_sql("schema_user.sql"), migrate=migrate_user_store
        )
        await self.catalog.open(schema_sql=self._schema_sql("schema_catalog.sql"))

    async def close(self) -> None:
        await self.catalog.close()
        await self.user.close()
