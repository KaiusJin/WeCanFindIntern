"""End-to-end integration tests for the dual-SQLite stack, NumPy retrieval, and TaskScheduler."""

from __future__ import annotations

import asyncio
import hashlib
import sqlite3
from pathlib import Path
from uuid import UUID, uuid4

import numpy as np

from wecanfindintern.agent.memory.models import ConversationSummary
from wecanfindintern.agent.memory.store import AgentMemoryStore
from wecanfindintern.agent.repository import AgentRepository
from wecanfindintern.catalog.features.browse_jobs.queries import (
    JobReadRepository,
    invalidate_facets_cache,
)
from wecanfindintern.catalog.features.sync_feed.sync import apply_package
from wecanfindintern.catalog.models import JobListFilters
from wecanfindintern.db.pool import DEFAULT_SCHEMA_DIR, Database
from wecanfindintern.interview.repository import InterviewRepository
from wecanfindintern.llm import cache as llm_cache
from wecanfindintern.platform.config import Settings
from wecanfindintern.platform.scheduler import TaskScheduler
from wecanfindintern.profile.models import ProfileBasics, ProfilePayload, SkillEntry
from wecanfindintern.profile.repository import ProfileRepository
from wecanfindintern.recommendations.embeddings import EmbeddingConfig
from wecanfindintern.recommendations.indexer import RecommendationIndexer
from wecanfindintern.recommendations.repository import (
    RecommendationFilters,
    RecommendationRepository,
)
from wecanfindintern.recommendations.vector_cache import vector_matrix_cache
from wecanfindintern.tracker.models import ApplicationStage, TrackerUpdateRequest
from wecanfindintern.tracker.repository import TrackerRepository

SCHEMA_DIR = DEFAULT_SCHEMA_DIR


def _sample_job(
    job_id: str,
    *,
    title: str,
    company: str,
    location: str,
    city: str,
    region: str,
    country: str,
    work_mode: str,
    skills: list[str],
    description: str,
    published: str = "2026-12-01T12:00:00.000000Z",
) -> dict:
    fp = hashlib.sha256(f"{job_id}:{company}:{title}".encode()).hexdigest()
    return {
        "job_id": job_id,
        "title": title,
        "company_name": company,
        "company_normalized": company.lower(),
        "location_text": location,
        "city": city,
        "region_code": region,
        "country_code": country,
        "work_mode": work_mode,
        "job_category": "software_engineering",
        "job_subcategories": ["backend"],
        "skill_tags": skills,
        "date_posted": "2026-12-01",
        "published_sort_at": published,
        "description": description,
        "salary_min": 45.0,
        "salary_max": 60.0,
        "recruiting_season": "summer",
        "recruiting_year": 2027,
        "sources": [
            {
                "source": "linkedin",
                "source_job_id": f"li-{job_id[:8]}",
                "source_url": f"https://linkedin.com/jobs/{job_id}",
                "direct_url": f"https://careers.example.com/{job_id}",
                "source_fingerprint": f"\\x{fp}",
            }
        ],
    }


class _FakeEmbedder:
    def __init__(self, dims: int = 8) -> None:
        self.config = EmbeddingConfig(
            provider="Ollama", model="test-embed", dimensions=dims
        )

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            lower = text.lower()
            vec = np.array(
                [
                    1.0 if "c++" in lower else 0.1,
                    1.0 if "python" in lower else 0.1,
                    1.0 if "rust" in lower else 0.1,
                    1.0 if "frontend" in lower else 0.1,
                    0.5,
                    0.2,
                    0.1,
                    0.1,
                ],
                dtype=np.float32,
            )
            vec /= np.linalg.norm(vec)
            out.append(vec.tolist())
        return out


def test_full_dual_sqlite_stack_end_to_end(tmp_path: Path) -> None:
    async def _run() -> None:
        invalidate_facets_cache()
        vector_matrix_cache.invalidate()

        settings = Settings(
            user_db_path=tmp_path / "user.sqlite3",
            catalog_db_path=tmp_path / "catalog.sqlite3",
            schema_dir=SCHEMA_DIR,
        )
        db = Database(settings)
        await db.open()
        llm_cache.configure(db.catalog)

        try:
            # 1. Feed sync: snapshot + delta + tombstone
            j1 = str(uuid4())
            j2 = str(uuid4())
            j3 = str(uuid4())
            snapshot_rows = [
                _sample_job(
                    j1,
                    title="Systems C++ Intern",
                    company="Acme Systems",
                    location="Toronto, ON, CA",
                    city="Toronto",
                    region="ON",
                    country="CA",
                    work_mode="hybrid",
                    skills=["c++", "linux"],
                    description="Low-latency C++ systems engineering.",
                    published="2026-12-03T12:00:00.000000Z",
                ),
                _sample_job(
                    j2,
                    title="Backend Python Engineer Intern",
                    company="Beta Cloud",
                    location="San Francisco, CA, US",
                    city="San Francisco",
                    region="CA",
                    country="US",
                    work_mode="remote",
                    skills=["python", "sql"],
                    description="Distributed Python backend services.",
                    published="2026-12-02T12:00:00.000000Z",
                ),
            ]
            applied = await apply_package(
                db.catalog, snapshot_rows, {"version": 1}, snapshot=True
            )
            assert applied == 2

            # Delta adds j3 and deletes j2
            delta_rows = [
                _sample_job(
                    j3,
                    title="Frontend React Intern",
                    company="Gamma UI",
                    location="Waterloo, ON, CA",
                    city="Waterloo",
                    region="ON",
                    country="CA",
                    work_mode="onsite",
                    skills=["react", "typescript"],
                    description="Modern React frontend apps.",
                    published="2026-12-04T12:00:00.000000Z",
                ),
                {"job_id": j2, "deleted": True},
            ]
            applied_delta = await apply_package(
                db.catalog,
                delta_rows,
                {"version": 2, "from_version": 1},
                snapshot=False,
            )
            assert applied_delta == 2

            # 2. JobReadRepository: FTS5 (including C++), skill tags, facets, geo
            job_repo = JobReadRepository(db.catalog)
            cpp_page = await job_repo.list_jobs(JobListFilters(query="C++", sort_by_relevance=True))
            assert cpp_page.total_count == 1
            assert str(cpp_page.items[0].id) == j1

            facets = await job_repo.job_facets()
            assert any(f.value == "c++" and f.count == 1 for f in facets.skills)
            assert any(f.value == "CA" and f.count == 2 for f in facets.countries)

            geo = await job_repo.geo_distribution()
            assert geo == [{"country": "CA", "region_code": "ON", "count": 2}]

            # 3. RecommendationIndexer + NumPy hybrid retrieval with pre-filtering
            embedder = _FakeEmbedder(dims=8)
            indexer = RecommendationIndexer(db.catalog, embedder=embedder)
            report = await indexer.index_pending(limit=50)
            assert report.updated == 2
            assert report.chunks_embedded == 2

            rec_repo = RecommendationRepository(db.catalog)
            assert await rec_repo.has_embeddings(embedder.config, source="public") is True

            q_vec = embedder.embed_texts(["C++ systems engineering"])[0]
            recalled = await rec_repo.recall_public(
                query_text="Target roles: Systems Engineer",
                skills=["c++"],
                exclude_public_ids=[],
                query_embedding=q_vec,
                limit=5,
                embedding_config=embedder.config,
                filters=RecommendationFilters(locations=("Toronto",)),
            )
            assert len(recalled) == 1
            assert str(recalled[0]["item"].id) == j1
            assert "vector" in recalled[0]["retrieval_sources"]

            # 4. Cross-DB bookmark_job (catalog -> user) + tracker updates
            from wecanfindintern.catalog.facade import CatalogFacade

            tracker = TrackerRepository(db.user, public_job_lookup=CatalogFacade(db.catalog))
            bm = await tracker.bookmark_job(UUID(j1))
            assert bm is not None
            assert bm.company_name == "Acme Systems"
            updated = await tracker.update_application(
                bm.id, TrackerUpdateRequest(stage=ApplicationStage.APPLIED)
            )
            assert updated is not None and updated.stage == ApplicationStage.APPLIED
            stats = await tracker.get_stats()
            assert stats.total == 1 and stats.applied_count == 1

            # 5. Profile, Agent, Memory, Interview, LLM Cache
            profile_repo = ProfileRepository(db.user)
            prof = await profile_repo.save_profile(
                ProfilePayload(
                    basics=ProfileBasics(full_name="Ada Lovelace", email="ada@example.com"),
                    skills=[SkillEntry(name="C++")],
                )
            )
            assert prof.basics.full_name == "Ada Lovelace"

            agent_repo = AgentRepository(db.user)
            session = await agent_repo.create_session(title="Job Search")
            msg = await agent_repo.add_message(session.id, "user", "Find C++ roles", token_count=4)
            assert msg.content == "Find C++ roles"

            mem_store = AgentMemoryStore(db.user)
            saved_sum = await mem_store.save_summary(
                ConversationSummary(
                    session_id=session.id,
                    version=1,
                    summary_text="Looking for C++ roles",
                    summary_json={"focus": "C++"},
                    token_count=5,
                    covered_message_count=1,
                    covers_through_message_id=msg.id,
                    provider="OpenAI",
                    model="gpt-4o-mini",
                ),
                expected_version=0,
            )
            assert saved_sum is True

            interview_repo = InterviewRepository(db.user)
            isess = await interview_repo.create_session(
                job_description="C++ Intern",
                provider="OpenAI",
                model_name="gpt-4o-mini",
                questions=[{"question": "Explain RAII"}],
            )
            assert isess["id"] is not None

            key = llm_cache.cache_key("OpenAI", "gpt-4o-mini", "sys", "usr")
            llm_cache.store(key, "OpenAI", "gpt-4o-mini", "cached-ok")
            assert llm_cache.lookup(key) == "cached-ok"

            # 6. Online VACUUM INTO backup of user.sqlite3
            backup_path = tmp_path / "backups" / "user-backup.sqlite3"
            await db.user.backup_to(backup_path)
            assert backup_path.exists()
            with sqlite3.connect(backup_path) as check_conn:
                cnt = check_conn.execute("SELECT count(*) FROM application_tracker;").fetchone()[0]
                assert cnt == 1

            # 7. Unified TaskScheduler trigger + stop
            runs: list[int] = []
            scheduler = TaskScheduler()
            scheduler.register(
                "heartbeat",
                lambda: _append_async(runs),
                interval_seconds=60.0,
                initial_delay_seconds=60.0,
            )
            scheduler.start()
            await asyncio.sleep(0.02)
            assert scheduler.trigger("heartbeat") is True
            await asyncio.sleep(0.05)
            await scheduler.stop()
            assert len(runs) == 1
        finally:
            llm_cache.configure(None)
            await db.close()

    asyncio.run(_run())


async def _append_async(bucket: list[int]) -> int:
    bucket.append(1)
    return len(bucket)
