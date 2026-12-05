"""SQLite persistence for the single-user Profile workspace."""

from __future__ import annotations

import sqlite3
from hashlib import sha256
from typing import Any
from uuid import UUID

from wecanfindintern.db.helpers import (
    dumps_json,
    in_clause,
    loads_json,
    new_uuid,
    parse_dt,
    parse_uuid,
    utc_now_iso,
)
from wecanfindintern.db.sqlite import WRITE_PRIORITY_USER, SqliteStore
from wecanfindintern.profile.models import (
    AwardEntry,
    CertificationEntry,
    EducationEntry,
    LanguageEntry,
    ProfileBasics,
    ProfilePayload,
    ProjectEntry,
    ResumeDocumentSummary,
    SkillEntry,
    UserProfile,
    WorkEntry,
)

SECTION_TABLES = {
    "education": ("profile_education", EducationEntry),
    "work_experience": ("profile_work_experience", WorkEntry),
    "projects": ("profile_projects", ProjectEntry),
    "skills": ("profile_skills", SkillEntry),
    "certifications": ("profile_certifications", CertificationEntry),
    "languages": ("profile_languages", LanguageEntry),
    "awards": ("profile_awards", AwardEntry),
}


class ProfileRepository:
    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    @staticmethod
    def _ensure_profile_row(conn: sqlite3.Connection) -> dict[str, Any]:
        row = conn.execute(
            "SELECT * FROM user_profiles WHERE profile_key = 'default';"
        ).fetchone()
        if row is not None:
            return row
        now = utc_now_iso()
        return conn.execute(
            """INSERT INTO user_profiles (public_id, profile_key, created_at, updated_at)
            VALUES (?, 'default', ?, ?)
            ON CONFLICT (profile_key) DO UPDATE SET profile_key = excluded.profile_key
            RETURNING *;""",
            (new_uuid(), now, now),
        ).fetchone()

    @staticmethod
    def _completion(payload: ProfilePayload) -> int:
        checks = [
            bool(payload.basics.full_name),
            bool(payload.basics.email),
            bool(payload.education),
            bool(payload.work_experience),
            bool(payload.projects),
            bool(payload.skills),
            bool(payload.certifications),
            bool(payload.languages),
            bool(payload.awards),
        ]
        return round(sum(checks) / len(checks) * 100)

    def _build_profile(self, conn: sqlite3.Connection, row: dict[str, Any]) -> UserProfile:
        sections: dict[str, list[Any]] = {}
        for name, (table, model) in SECTION_TABLES.items():
            items = conn.execute(
                f"SELECT public_id, payload FROM {table} "
                "WHERE profile_id = ? ORDER BY position, id;",
                (row["id"],),
            ).fetchall()
            entries = []
            for item in items:
                decoded = loads_json(item["payload"], {})
                entries.append(model.model_validate({**decoded, "id": item["public_id"]}))
            sections[name] = entries
        payload = ProfilePayload(basics=ProfileBasics.model_validate(row), **sections)
        return UserProfile(
            id=row["public_id"],
            **payload.model_dump(),
            completion_percent=self._completion(payload),
            created_at=parse_dt(row["created_at"]),
            updated_at=parse_dt(row["updated_at"]),
        )

    async def get_profile(self) -> UserProfile:
        def _read(conn: sqlite3.Connection) -> UserProfile | None:
            row = conn.execute(
                "SELECT * FROM user_profiles WHERE profile_key = 'default';"
            ).fetchone()
            if row is None:
                return None
            return self._build_profile(conn, row)

        profile = await self.store.read(_read)
        if profile is not None:
            return profile

        def _init_and_read(conn: sqlite3.Connection) -> UserProfile:
            row = self._ensure_profile_row(conn)
            return self._build_profile(conn, row)

        return await self.store.write(_init_and_read, priority=WRITE_PRIORITY_USER)

    def _save_profile_on_connection(
        self, conn: sqlite3.Connection, payload: ProfilePayload
    ) -> None:
        """Replace the current profile while preserving stable section UUIDs."""

        row = self._ensure_profile_row(conn)
        basics = payload.basics
        now = utc_now_iso()
        conn.execute(
            """UPDATE user_profiles SET full_name=?, preferred_name=?,
            email=?, phone=?, city=?, region=?, country=?,
            linkedin_url=?, github_url=?, portfolio_url=?, schema_version=?,
            updated_at=? WHERE id=?;""",
            (
                basics.full_name,
                basics.preferred_name,
                basics.email,
                basics.phone,
                basics.city,
                basics.region,
                basics.country,
                basics.linkedin_url,
                basics.github_url,
                basics.portfolio_url,
                payload.schema_version,
                now,
                row["id"],
            ),
        )
        for name, (table, _) in SECTION_TABLES.items():
            retained_ids: list[str] = []
            for position, item in enumerate(getattr(payload, name)):
                item_data = dumps_json(item.model_dump(mode="json", exclude={"id"}))
                item_id = getattr(item, "id", None)
                updated = None
                if item_id is not None:
                    updated = conn.execute(
                        f"""UPDATE {table}
                        SET position=?, payload=?, updated_at=?
                        WHERE profile_id=? AND public_id=?
                        RETURNING public_id;""",
                        (position, item_data, now, row["id"], str(item_id)),
                    ).fetchone()
                if updated is None:
                    updated = conn.execute(
                        f"""INSERT INTO {table} (
                            public_id, profile_id, position, payload, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?) RETURNING public_id;""",
                        (new_uuid(), row["id"], position, item_data, now, now),
                    ).fetchone()
                retained_ids.append(updated["public_id"])
            if retained_ids:
                clause, params = in_clause(retained_ids)
                conn.execute(
                    f"DELETE FROM {table} WHERE profile_id=? AND public_id NOT IN {clause};",
                    [row["id"], *params],
                )
            else:
                conn.execute(f"DELETE FROM {table} WHERE profile_id=?;", (row["id"],))

    async def save_profile(self, payload: ProfilePayload) -> UserProfile:
        def _op(conn: sqlite3.Connection) -> UserProfile:
            self._save_profile_on_connection(conn, payload)
            row = self._ensure_profile_row(conn)
            return self._build_profile(conn, row)

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def create_resume_import(
        self,
        *,
        filename: str,
        source_type: str,
        media_type: str,
        content: bytes,
        extracted_text: str,
        parser_version: str,
        payload: ProfilePayload,
        warnings: list[str],
    ) -> tuple[ResumeDocumentSummary, UUID]:
        digest = sha256(content).hexdigest()
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> tuple[ResumeDocumentSummary, UUID]:
            profile = self._ensure_profile_row(conn)
            resume = conn.execute(
                """INSERT INTO resume_documents
                (public_id, profile_id, filename, source_type, media_type, size_bytes,
                 sha256, content, extracted_text, parser_version, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?)
                ON CONFLICT (profile_id, sha256) DO UPDATE SET
                    filename=excluded.filename,
                    source_type=excluded.source_type,
                    media_type=excluded.media_type,
                    size_bytes=excluded.size_bytes,
                    content=excluded.content,
                    extracted_text=excluded.extracted_text,
                    parser_version=excluded.parser_version,
                    status='draft',
                    confirmed_at=NULL
                RETURNING id, public_id, filename, source_type, media_type, size_bytes,
                          sha256, parser_version, status, created_at, confirmed_at;""",
                (
                    new_uuid(),
                    profile["id"],
                    filename,
                    source_type,
                    media_type,
                    len(content),
                    digest,
                    content,
                    extracted_text,
                    parser_version,
                    now,
                ),
            ).fetchone()
            import_row = conn.execute(
                """INSERT INTO profile_imports
                (public_id, profile_id, resume_id, parser_version, parsed_payload,
                 warnings, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'draft', ?) RETURNING public_id;""",
                (
                    new_uuid(),
                    profile["id"],
                    resume["id"],
                    parser_version,
                    dumps_json(payload.model_dump(mode="json")),
                    dumps_json(warnings),
                    now,
                ),
            ).fetchone()
            summary = ResumeDocumentSummary.model_validate(
                {
                    **resume,
                    "id": resume["public_id"],
                    "created_at": parse_dt(resume["created_at"]),
                    "confirmed_at": parse_dt(resume["confirmed_at"]),
                }
            )
            return summary, parse_uuid(import_row["public_id"])

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def list_resumes(self) -> list[ResumeDocumentSummary]:
        def _read(conn: sqlite3.Connection) -> list[ResumeDocumentSummary]:
            profile = conn.execute(
                "SELECT id FROM user_profiles WHERE profile_key = 'default';"
            ).fetchone()
            if profile is None:
                return []
            rows = conn.execute(
                """SELECT public_id AS id, filename, source_type, media_type, size_bytes,
                          sha256, parser_version, status, created_at, confirmed_at
                FROM resume_documents
                WHERE profile_id = ?
                ORDER BY created_at DESC;""",
                (profile["id"],),
            ).fetchall()
            return [
                ResumeDocumentSummary.model_validate(
                    {
                        **row,
                        "created_at": parse_dt(row["created_at"]),
                        "confirmed_at": parse_dt(row["confirmed_at"]),
                    }
                )
                for row in rows
            ]

        return await self.store.read(_read)

    async def update_import_draft(
        self, import_id: UUID, payload: ProfilePayload
    ) -> ProfilePayload | None:
        """Autosave an import review without applying it to the live profile."""

        def _op(conn: sqlite3.Connection) -> ProfilePayload | None:
            row = conn.execute(
                """UPDATE profile_imports SET parsed_payload = ?
                WHERE public_id = ? AND status = 'draft'
                RETURNING public_id;""",
                (dumps_json(payload.model_dump(mode="json")), str(import_id)),
            ).fetchone()
            return payload if row else None

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def confirm_import(
        self, import_id: UUID, payload: ProfilePayload | None
    ) -> UserProfile | None:
        def _op(conn: sqlite3.Connection) -> UserProfile | None:
            imported = conn.execute(
                """SELECT id, resume_id, parsed_payload FROM profile_imports
                WHERE public_id = ? AND status = 'draft';""",
                (str(import_id),),
            ).fetchone()
            if not imported:
                return None
            final_payload = payload or ProfilePayload.model_validate(
                loads_json(imported["parsed_payload"], {})
            )
            self._save_profile_on_connection(conn, final_payload)
            now = utc_now_iso()
            conn.execute(
                "UPDATE profile_imports SET status='confirmed', confirmed_at=? WHERE id=?;",
                (now, imported["id"]),
            )
            conn.execute(
                "UPDATE resume_documents SET status='confirmed', confirmed_at=? WHERE id=?;",
                (now, imported["resume_id"]),
            )
            row = self._ensure_profile_row(conn)
            return self._build_profile(conn, row)

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def delete_resume(self, resume_id: UUID) -> bool:
        def _op(conn: sqlite3.Connection) -> bool:
            row = conn.execute(
                "DELETE FROM resume_documents WHERE public_id = ? RETURNING id;",
                (str(resume_id),),
            ).fetchone()
            return row is not None

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)
