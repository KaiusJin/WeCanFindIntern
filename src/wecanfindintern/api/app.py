"""FastAPI application factory exposing the stable job data contract and web UI."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from wecanfindintern.agent.api import agent_router
from wecanfindintern.agent.memory.manager import AgentMemoryManager
from wecanfindintern.agent.memory.store import AgentMemoryStore
from wecanfindintern.ats.api import ats_router
from wecanfindintern.ats.resumes_api import resumes_router
from wecanfindintern.catalog.api import jobs_router
from wecanfindintern.catalog.features.recommend_jobs.embeddings import (
    EmbeddingConfig,
    EmbeddingGateway,
)
from wecanfindintern.catalog.features.recommend_jobs.indexer import RecommendationIndexer
from wecanfindintern.catalog.features.recommend_jobs.vector_cache import vector_matrix_cache
from wecanfindintern.config import Settings
from wecanfindintern.cover_letter.api import cover_letter_router
from wecanfindintern.db.pool import Database
from wecanfindintern.interview.api import interview_router
from wecanfindintern.llm import cache as llm_cache
from wecanfindintern.profile.api import profile_router
from wecanfindintern.scheduler import ScheduledTaskStatus, TaskScheduler
from wecanfindintern.tracker.api import tracker_router
from wecanfindintern.waterlooworks.api import waterlooworks_router
from wecanfindintern.waterlooworks.bootstrap import create_waterlooworks_service
from wecanfindintern.waterlooworks.integrations.tracker_api import (
    waterlooworks_tracker_router,
)
from wecanfindintern.waterlooworks.service import WaterlooWorksService

DEFAULT_WEB_DIR = Path(__file__).resolve().parents[3] / "frontend" / "dist"
WEB_DIR = Path(os.getenv("WCFI_WEB_DIR", str(DEFAULT_WEB_DIR)))
logger = logging.getLogger(__name__)

DESKTOP_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; media-src 'self' blob:; "
    "font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)


class _BackupRequest(BaseModel):
    destination: str


def _make_recommendation_index_task(
    indexer: RecommendationIndexer,
    waterlooworks: WaterlooWorksService,
):
    initialized = False
    iteration = 0

    async def _step() -> dict[str, Any]:
        nonlocal initialized, iteration
        if not initialized:
            await indexer.enqueue_stale_public_documents()
            initialized = True
        report = await indexer.index_pending(limit=100)
        if iteration % 10 == 0:
            waterloo_cursor: str | None = None
            while True:
                waterloo_page = await waterlooworks.list_jobs(
                    limit=500,
                    cursor=waterloo_cursor,
                    include_description=True,
                )
                await indexer.index_waterloo_jobs(waterloo_page["items"])
                waterloo_cursor = waterloo_page.get("next_cursor")
                if not waterloo_page.get("has_more") or not waterloo_cursor:
                    break
        embed_report = await indexer.embed_missing_primary_chunks(limit=100)
        iteration += 1
        return {
            "scanned": report.scanned,
            "updated": report.updated,
            "chunks_embedded": report.chunks_embedded + embed_report.chunks_embedded,
        }

    def _next_interval(status: ScheduledTaskStatus) -> float:
        if status.last_error:
            return 30.0
        result = status.last_result if isinstance(status.last_result, dict) else {}
        return 2.0 if int(result.get("scanned", 0)) >= 100 else 30.0

    return _step, _next_interval


def create_app() -> FastAPI:
    """Build the application with its routes, dependencies and static mount."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings = Settings.from_env()
        database = Database(settings)
        await database.open()
        llm_cache.configure(database.catalog)

        app.state.database = database
        app.state.agent_memory = AgentMemoryManager(AgentMemoryStore(database.user))
        app.state.waterlooworks = create_waterlooworks_service()
        embedding_config = EmbeddingConfig.from_env()
        app.state.recommendation_indexer = RecommendationIndexer(
            database.catalog,
            embedder=(
                EmbeddingGateway(embedding_config)
                if embedding_config is not None
                else None
            ),
        )

        scheduler = TaskScheduler()
        app.state.scheduler = scheduler
        app.state.background_job_sync = None

        rec_step, rec_interval = _make_recommendation_index_task(
            app.state.recommendation_indexer,
            app.state.waterlooworks,
        )
        scheduler.register(
            "recommendation_index",
            rec_step,
            interval_seconds=rec_interval,
            initial_delay_seconds=1.0,
        )

        if os.getenv("WCFI_USER_DATA_DIR") and os.getenv("WCFI_RESOURCE_DIR"):
            from wecanfindintern.catalog.features.sync_feed.service import BackgroundJobSyncService
            from wecanfindintern.desktop.runtime import DesktopPaths

            desktop_paths = DesktopPaths.from_env()
            sync_service = BackgroundJobSyncService(
                manifest_url=desktop_paths.public_job_manifest,
                lock_path=desktop_paths.runtime / "job-sync.lock",
                catalog_store=database.catalog,
                on_synced=lambda: scheduler.trigger("recommendation_index"),
            )
            sync_service.bind_trigger(lambda: scheduler.trigger("public_job_sync"))
            app.state.background_job_sync = sync_service
            scheduler.register(
                "public_job_sync",
                sync_service.run_once,
                interval_seconds=lambda _s: sync_service.next_delay_seconds(),
                enabled=sync_service.status.enabled,
            )

        scheduler.register(
            "llm_cache_purge",
            lambda: asyncio.to_thread(llm_cache.purge_expired),
            interval_seconds=6 * 3600.0,
            initial_delay_seconds=300.0,
        )

        async def _db_maintenance() -> dict[str, Any]:
            user_cp = await database.user.checkpoint("PASSIVE")
            catalog_cp = await database.catalog.checkpoint("PASSIVE")
            evicted = vector_matrix_cache.evict_idle(max_idle_seconds=600.0)
            return {
                "user_wal_checkpoint": user_cp,
                "catalog_wal_checkpoint": catalog_cp,
                "vector_cache_evicted": evicted,
            }

        scheduler.register(
            "db_maintenance",
            _db_maintenance,
            interval_seconds=1800.0,
            initial_delay_seconds=600.0,
        )

        scheduler.start()
        try:
            yield
        finally:
            await scheduler.stop()
            await app.state.agent_memory.shutdown()
            await app.state.waterlooworks.close()
            llm_cache.configure(None)
            vector_matrix_cache.invalidate()
            await database.close()

    app = FastAPI(
        title="WeCanFindIntern Job Data API",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.include_router(ats_router)
    app.include_router(interview_router)
    app.include_router(cover_letter_router)
    app.include_router(jobs_router)
    app.include_router(waterlooworks_tracker_router)
    app.include_router(tracker_router)
    app.include_router(profile_router)
    app.include_router(resumes_router)
    app.include_router(waterlooworks_router)
    app.include_router(agent_router)

    @app.get("/health")
    async def health(request: Request) -> dict[str, str]:
        await request.app.state.database.user.read(lambda c: c.execute("SELECT 1").fetchone())
        await request.app.state.database.catalog.read(lambda c: c.execute("SELECT 1").fetchone())
        return {"status": "ok"}

    @app.get("/desktop/status")
    async def desktop_status(request: Request) -> dict[str, Any]:
        service = request.app.state.background_job_sync
        sync = (
            service.status.payload()
            if service is not None
            else {"enabled": False, "running": False}
        )
        return {
            "status": "ready",
            "sync": sync,
            "tasks": request.app.state.scheduler.all_statuses(),
        }

    @app.post("/desktop/sync/run", status_code=202)
    async def run_desktop_sync(request: Request) -> dict[str, bool]:
        service = request.app.state.background_job_sync
        if service is None or not service.status.enabled:
            raise HTTPException(status_code=409, detail="Public job synchronization is disabled.")
        if not service.trigger():
            raise HTTPException(status_code=409, detail="Public job sync is already running.")
        return {"accepted": True}

    @app.post("/desktop/backup")
    async def create_desktop_backup(payload: _BackupRequest, request: Request) -> dict[str, str]:
        """Create a consistent online backup of user.sqlite3 via VACUUM INTO."""

        dest = Path(payload.destination).expanduser().resolve()
        user_data = os.getenv("WCFI_USER_DATA_DIR")
        if user_data:
            allowed_root = (Path(user_data).expanduser().resolve() / "backups").resolve()
            if not dest.is_relative_to(allowed_root):
                raise HTTPException(
                    status_code=403,
                    detail="Backup destination outside backups directory.",
                )
        saved = await request.app.state.database.user.backup_to(dest)
        return {"path": str(saved)}

    @app.middleware("http")
    async def frontend_cache_headers(request: Request, call_next):
        desktop_token = os.getenv("WCFI_DESKTOP_TOKEN")
        if desktop_token:
            from wecanfindintern.desktop.security import enforce_desktop_token

            response = await enforce_desktop_token(
                request, call_next, expected_token=desktop_token
            )
        else:
            response = await call_next(request)
        path = request.url.path
        response.headers["Content-Security-Policy"] = DESKTOP_CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if path in ("/", "/index.html"):
            response.headers["Cache-Control"] = "no-store"
        elif path.startswith("/assets/") and response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif path.startswith("/geo/") or path in (
            "/icons.svg", "/mark.svg", "/appearance.js", "/licenses.txt"
        ):
            response.headers["Cache-Control"] = "public, max-age=300"
        return response

    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True, check_dir=False), name="web")
    return app


app = create_app()
