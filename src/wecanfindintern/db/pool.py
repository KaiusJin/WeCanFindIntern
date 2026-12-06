"""Dual-SQLite database manager (user.sqlite3 + catalog.sqlite3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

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
        await self.user.open(schema_sql=self._schema_sql("schema_user.sql"))
        await self.catalog.open(schema_sql=self._schema_sql("schema_catalog.sql"))
        await self._ensure_catalog_fts_upgraded()

    async def _ensure_catalog_fts_upgraded(self) -> None:
        """Upgrade legacy jobs_fts (without description/porter) in-place."""

        def _migrate(conn: Any) -> None:
            row = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='jobs_fts';"
            ).fetchone()
            sql = str(row["sql"] or "") if row else ""
            if "description" in sql and "porter" in sql:
                return
            statements = [
                "DROP TRIGGER IF EXISTS trg_jobs_fts_ai",
                "DROP TRIGGER IF EXISTS trg_jobs_fts_ad",
                "DROP TRIGGER IF EXISTS trg_jobs_fts_au",
                "DROP TABLE IF EXISTS jobs_fts_vocab",
                "DROP TABLE IF EXISTS jobs_fts",
                """CREATE VIRTUAL TABLE jobs_fts USING fts5(
                    title,
                    company_name,
                    location_text,
                    skill_tags_text,
                    description,
                    content='jobs',
                    content_rowid='id',
                    tokenize="porter unicode61 tokenchars '+#.'"
                )""",
                "CREATE VIRTUAL TABLE jobs_fts_vocab USING fts5vocab(jobs_fts, row)",
                """CREATE TRIGGER trg_jobs_fts_ai AFTER INSERT ON jobs BEGIN
                    INSERT INTO jobs_fts(
                        rowid, title, company_name, location_text, skill_tags_text, description
                    ) VALUES (
                        new.id, COALESCE(new.title, ''), COALESCE(new.company_name, ''),
                        COALESCE(new.location_text, ''), COALESCE(new.skill_tags_text, ''),
                        COALESCE(new.description, '')
                    );
                END""",
                """CREATE TRIGGER trg_jobs_fts_ad AFTER DELETE ON jobs BEGIN
                    INSERT INTO jobs_fts(
                        jobs_fts, rowid, title, company_name,
                        location_text, skill_tags_text, description
                    ) VALUES (
                        'delete', old.id, COALESCE(old.title, ''), COALESCE(old.company_name, ''),
                        COALESCE(old.location_text, ''), COALESCE(old.skill_tags_text, ''),
                        COALESCE(old.description, '')
                    );
                END""",
                """CREATE TRIGGER trg_jobs_fts_au
                AFTER UPDATE OF title, company_name, location_text, skill_tags_text, description
                ON jobs BEGIN
                    INSERT INTO jobs_fts(
                        jobs_fts, rowid, title, company_name,
                        location_text, skill_tags_text, description
                    ) VALUES (
                        'delete', old.id, COALESCE(old.title, ''), COALESCE(old.company_name, ''),
                        COALESCE(old.location_text, ''), COALESCE(old.skill_tags_text, ''),
                        COALESCE(old.description, '')
                    );
                    INSERT INTO jobs_fts(
                        rowid, title, company_name, location_text, skill_tags_text, description
                    ) VALUES (
                        new.id, COALESCE(new.title, ''), COALESCE(new.company_name, ''),
                        COALESCE(new.location_text, ''), COALESCE(new.skill_tags_text, ''),
                        COALESCE(new.description, '')
                    );
                END""",
                "INSERT INTO jobs_fts(jobs_fts) VALUES('rebuild')",
            ]
            for stmt in statements:
                conn.execute(stmt)

        await self.catalog.write(_migrate)

    async def close(self) -> None:
        await self.catalog.close()
        await self.user.close()
