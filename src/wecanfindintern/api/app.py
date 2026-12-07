"""FastAPI application factory exposing the stable job data contract and web UI."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from wecanfindintern.agent.api import agent_router
from wecanfindintern.agent.memory.manager import AgentMemoryManager
from wecanfindintern.agent.memory.store import AgentMemoryStore
from wecanfindintern.agent.repository import AgentRepository
from wecanfindintern.agent.runtime.checkpoint import CheckpointStore
from wecanfindintern.agent.runtime.driver import WorkflowDriver
from wecanfindintern.agent.runtime.manager import TurnManager
from wecanfindintern.agent.workflows import workflow_registry
from wecanfindintern.api.middleware import apply_frontend_and_security_headers
from wecanfindintern.ats.api import ats_router
from wecanfindintern.ats.resumes_api import resumes_router
from wecanfindintern.catalog.api import jobs_router
from wecanfindintern.catalog.facade import CatalogFacade
from wecanfindintern.catalog.features.browse_jobs.queries import JobReadRepository
from wecanfindintern.cover_letter.api import cover_letter_router
from wecanfindintern.db.pool import Database
from wecanfindintern.feedback.api import feedback_router
from wecanfindintern.feedback.public import FeedbackFacade
from wecanfindintern.growth.api import growth_router
from wecanfindintern.growth.public import GrowthFacade
from wecanfindintern.interview.api import interview_router
from wecanfindintern.knowledge.api import knowledge_router
from wecanfindintern.knowledge.public import KnowledgeFacade
from wecanfindintern.llm import cache as llm_cache
from wecanfindintern.llm.api import llm_router
from wecanfindintern.llm.embeddings import (
    EmbeddingConfig,
    EmbeddingGateway,
)
from wecanfindintern.platform.config import Settings
from wecanfindintern.platform.events import event_bus
from wecanfindintern.platform.scheduler import ScheduledTaskStatus, TaskScheduler
from wecanfindintern.profile.api import profile_router
from wecanfindintern.recommendations.indexer import RecommendationIndexer
from wecanfindintern.recommendations.semantic_search import SemanticSearchService
from wecanfindintern.recommendations.vector_cache import vector_matrix_cache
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


class _BackupRequest(BaseModel):
    destination: str


def _resolve_desktop_sync_config(
    manifest_url: str | None, sync_lock_path: Path | None
) -> tuple[str, Path] | None:
    if manifest_url and sync_lock_path is not None:
        return manifest_url, sync_lock_path
    user_data = os.getenv("WCFI_USER_DATA_DIR")
    resource_dir = os.getenv("WCFI_RESOURCE_DIR")
    if not (user_data and resource_dir):
        return None
    resolved_manifest = os.getenv("WCFI_PUBLIC_JOBS_MANIFEST_URL", "").strip()
    if not resolved_manifest:
        cfg_file = Path(resource_dir).expanduser().resolve() / "public-job-manifest.txt"
        resolved_manifest = (
            cfg_file.read_text(encoding="utf-8").strip() if cfg_file.is_file() else ""
        )
    lock = Path(user_data).expanduser().resolve() / "runtime" / "job-sync.lock"
    return resolved_manifest, lock


EMBED_STEP_LIMIT = 256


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
        embed_report = await indexer.embed_missing_primary_chunks(limit=EMBED_STEP_LIMIT)
        iteration += 1
        return {
            "scanned": report.scanned,
            "updated": report.updated,
            "chunks_embedded": report.chunks_embedded + embed_report.chunks_embedded,
            "embed_backlog": embed_report.chunks_embedded >= EMBED_STEP_LIMIT,
        }

    def _next_interval(status: ScheduledTaskStatus) -> float:
        if status.last_error:
            return 30.0
        result = status.last_result if isinstance(status.last_result, dict) else {}
        # Keep going quickly while documents or embeddings are still behind.
        busy = int(result.get("scanned", 0)) >= 100 or bool(result.get("embed_backlog"))
        return 2.0 if busy else 30.0

    return _step, _next_interval


def create_app(
    *,
    manifest_url: str | None = None,
    sync_lock_path: Path | None = None,
    desktop_token: str | None = None,
) -> FastAPI:
    """Build the application with its routes, dependencies and static mount."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings = Settings.from_env()
        database = Database(settings)
        await database.open()
        llm_cache.configure(database.catalog)

        app.state.database = database
        app.state.public_job_lookup = CatalogFacade(database.catalog)
        knowledge = KnowledgeFacade(database.user)
        app.state.knowledge = knowledge
        app.state.agent_memory = AgentMemoryManager(
            AgentMemoryStore(database.user),
            knowledge_sink=knowledge.extract_pending_from_messages,
        )
        os.environ.setdefault("LANGSMITH_TRACING", "false")
        agent_repo = AgentRepository(database.user)
        await agent_repo.fail_running_turns("Interrupted by an app restart.")
        checkpoints = CheckpointStore(settings.checkpoint_db_path)
        await checkpoints.open()
        app.state.agent_checkpoints = checkpoints
        app.state.agent_turns = TurnManager(agent_repo)
        app.state.agent_workflows = WorkflowDriver(workflow_registry(), checkpoints)
        app.state.waterlooworks = create_waterlooworks_service()

        job_reader = JobReadRepository(database.catalog)

        async def _load_job_for_feedback(source: str, job_id: str) -> dict[str, Any] | None:
            if source == "waterloo_work":
                return await app.state.waterlooworks.get_job(job_id)
            try:
                detail = await job_reader.get_job(UUID(job_id))
            except ValueError:
                return None
            return detail.model_dump() if detail is not None else None

        feedback = FeedbackFacade(database.user, job_loader=_load_job_for_feedback)
        growth = GrowthFacade(database.user, knowledge=knowledge)
        app.state.feedback = feedback
        app.state.growth = growth
        app.state.agent_services = {
            "feedback": feedback,
            "growth": growth,
            "knowledge": knowledge,
            "preferences": feedback.legacy_preferences_dict,
        }
        event_bus.subscribe("tracker.application_created", feedback.handle_tracker_event)
        event_bus.subscribe("tracker.application_deleted", feedback.handle_tracker_event)
        event_bus.subscribe("tracker.stage_changed", feedback.handle_tracker_event)
        embedding_config = EmbeddingConfig.from_env()
        embedder = EmbeddingGateway(embedding_config) if embedding_config is not None else None
        app.state.recommendation_indexer = RecommendationIndexer(
            database.catalog,
            embedder=embedder,
        )
        app.state.semantic_search = SemanticSearchService(
            database.catalog,
            embedder=embedder,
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
        app.state.recommendation_indexer.bind_trigger(
            lambda: scheduler.trigger("recommendation_index")
        )

        sync_cfg = _resolve_desktop_sync_config(manifest_url, sync_lock_path)
        if sync_cfg is not None:
            from wecanfindintern.catalog.features.sync_feed.service import (
                BackgroundJobSyncService,
            )

            resolved_manifest, resolved_lock = sync_cfg
            sync_service = BackgroundJobSyncService(
                manifest_url=resolved_manifest,
                lock_path=resolved_lock,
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

        async def _workflow_cleanup() -> dict[str, Any]:
            cutoff = (datetime.now(UTC) - timedelta(days=7)).isoformat()
            thread_ids = await agent_repo.finished_workflow_ids(older_than_iso=cutoff)
            await checkpoints.delete_threads(thread_ids)
            return {"deleted_threads": len(thread_ids)}

        scheduler.register(
            "agent_workflow_cleanup",
            _workflow_cleanup,
            interval_seconds=6 * 3600.0,
            initial_delay_seconds=120.0,
        )

        async def _growth_checkin_check() -> dict[str, Any]:
            created = await growth.ensure_due_checkins()
            return {"due_checkins_created": created}

        scheduler.register(
            "growth_checkin_check",
            _growth_checkin_check,
            interval_seconds=12 * 3600.0,
            initial_delay_seconds=60.0,
        )

        async def _feedback_model_recompute() -> dict[str, Any]:
            model = await feedback.recompute_model()
            return {"event_count": model.event_count}

        scheduler.register(
            "feedback_model_recompute",
            _feedback_model_recompute,
            interval_seconds=3600.0,
            initial_delay_seconds=180.0,
        )

        scheduler.start()
        try:
            yield
        finally:
            event_bus.clear()
            await scheduler.stop()
            await app.state.agent_turns.shutdown()
            await app.state.agent_memory.shutdown()
            await checkpoints.close()
            await app.state.waterlooworks.close()
            llm_cache.configure(None)
            vector_matrix_cache.invalidate()
            await database.close()

    app = FastAPI(
        title="WeCanFindIntern Job Data API",
        version="1.1.0",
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
    app.include_router(feedback_router)
    app.include_router(growth_router)
    app.include_router(knowledge_router)
    app.include_router(llm_router)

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
        return await apply_frontend_and_security_headers(
            request, call_next, expected_token=desktop_token
        )

    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True, check_dir=False), name="web")
    return app


app = create_app()
