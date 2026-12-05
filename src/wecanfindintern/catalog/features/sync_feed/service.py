"""Resident public-job synchronization service driven by TaskScheduler."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from wecanfindintern.catalog.features.sync_feed.sync import sync_feed
from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.platform.process_lock import acquire_process_lock

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class JobSyncStatus:
    enabled: bool
    running: bool = False
    last_started_at: datetime | None = None
    last_finished_at: datetime | None = None
    last_error: str | None = None
    last_result: dict[str, Any] | None = None
    run_count: int = 0

    def payload(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "running": self.running,
            "last_started_at": (self.last_started_at.isoformat() if self.last_started_at else None),
            "last_finished_at": (
                self.last_finished_at.isoformat() if self.last_finished_at else None
            ),
            "last_error": self.last_error,
            "last_result": self.last_result,
            "run_count": self.run_count,
        }


class BackgroundJobSyncService:
    def __init__(
        self,
        *,
        manifest_url: str,
        lock_path: Path,
        catalog_store: SqliteStore,
        on_synced: Callable[[], None] | None = None,
    ) -> None:
        self.interval_seconds = max(
            300, int(os.getenv("WCFI_JOB_SYNC_INTERVAL_SECONDS", "14400"))
        )
        self.manifest_url = manifest_url
        self.lock_path = lock_path
        self.catalog_store = catalog_store
        self.on_synced = on_synced
        self.state_path = lock_path.with_name("job-sync-status.json")
        enabled = os.getenv("WCFI_JOB_SYNC_ENABLED", "0").lower()
        self.status = self._load_status(enabled=enabled in {"1", "true", "yes"})
        self._trigger_cb: Callable[[], bool] | None = None

    def bind_trigger(self, trigger_cb: Callable[[], bool]) -> None:
        self._trigger_cb = trigger_cb

    def trigger(self) -> bool:
        if not self.status.enabled or self.status.running:
            return False
        if self._trigger_cb is not None:
            return self._trigger_cb()
        return False

    def next_delay_seconds(self) -> float:
        return 300.0 if self.status.last_error else float(self.interval_seconds)

    async def run_once(self) -> dict[str, Any] | None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock_file:
            try:
                acquire_process_lock(lock_file)
            except BlockingIOError:
                logger.info("Skipping public job sync because another run owns the lock")
                return None
            self.status.running = True
            self.status.last_started_at = datetime.now(UTC)
            self.status.last_error = None
            self._persist_status()
            cancelled = False
            try:
                result = await sync_feed(
                    self.manifest_url,
                    self.lock_path.parent / "job-packages",
                    catalog_store=self.catalog_store,
                )
                self.status.last_result = result
                self.status.run_count += 1
                if self.on_synced is not None and result.get("records_applied", 0) > 0:
                    self.on_synced()
                return result
            except asyncio.CancelledError:
                cancelled = True
                self.status.last_error = "Job sync was interrupted during app shutdown."
                self.status.last_result = {
                    "status": "interrupted",
                    "completed_at": None,
                    "error_summary": self.status.last_error,
                }
                self.status.last_finished_at = None
                raise
            except Exception as error:
                self.status.last_error = f"{type(error).__name__}: {error}"
                self.status.last_result = {
                    "status": "failed",
                    "completed_at": datetime.now(UTC).isoformat(),
                    "error_summary": self.status.last_error,
                }
                logger.exception("Public job sync failed")
                return self.status.last_result
            finally:
                self.status.running = False
                if not cancelled:
                    self.status.last_finished_at = datetime.now(UTC)
                self._persist_status()

    def _load_status(self, *, enabled: bool) -> JobSyncStatus:
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
            status = JobSyncStatus(
                enabled=enabled,
                running=False,
                last_started_at=self._parse_datetime(payload.get("last_started_at")),
                last_finished_at=self._parse_datetime(payload.get("last_finished_at")),
                last_error=payload.get("last_error"),
                last_result=(
                    payload.get("last_result")
                    if isinstance(payload.get("last_result"), dict)
                    else None
                ),
                run_count=max(0, int(payload.get("run_count", 0))),
            )
            if payload.get("running"):
                status.last_error = "Previous job sync was interrupted; it will retry."
                status.last_result = {
                    "status": "interrupted",
                    "completed_at": None,
                    "error_summary": status.last_error,
                }
                status.last_finished_at = None
            return status
        except FileNotFoundError:
            return JobSyncStatus(enabled=enabled)
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
            logger.warning("Ignoring invalid job sync status file: %s", error)
            return JobSyncStatus(enabled=enabled)

    @staticmethod
    def _parse_datetime(value: object) -> datetime | None:
        if not isinstance(value, str) or not value:
            return None
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)

    def _persist_status(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = self.state_path.with_suffix(".tmp")
        temporary_path.write_text(
            json.dumps(self.status.payload(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if os.name != "nt":
            temporary_path.chmod(0o600)
        temporary_path.replace(self.state_path)
