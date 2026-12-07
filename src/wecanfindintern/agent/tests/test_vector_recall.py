"""§6.2 vector recall: Rocchio taste vector, scope enforcement, merge, and fallback."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from wecanfindintern.agent.contracts import AgentDeps
from wecanfindintern.agent.workflows.recall import (
    merge_recall,
    recall_in_locations,
    rocchio_examples,
    scoped_recall,
    taste_query_vector,
)
from wecanfindintern.db.pool import DEFAULT_SCHEMA_DIR, Database
from wecanfindintern.feedback.models import InteractionEventRecord
from wecanfindintern.llm.embeddings import EmbeddingConfig
from wecanfindintern.platform.config import Settings
from wecanfindintern.recommendations.indexer import RecommendationIndexer
from wecanfindintern.recommendations.repository import RecommendationRepository
from wecanfindintern.recommendations.scoped import SearchScope

EMBEDDING = EmbeddingConfig(provider="Ollama", model="test-embed", dimensions=3)
NOW = datetime(2026, 12, 1, tzinfo=UTC)


def _event(event_type: str, job_id: str, *, days_ago: float = 0, source: str = "public"):
    return InteractionEventRecord(
        id=f"{event_type}-{job_id}-{days_ago}",
        occurred_at=NOW - timedelta(days=days_ago),
        event_type=event_type,
        job_source=source,
        job_id=job_id,
        surface="assistant",
    )


def _ww(job_id: str, **overrides):
    item = {
        "source_job_id": job_id,
        "title": "Software Engineer Intern",
        "organization": "Acme",
        "location_text": "Toronto, ON",
        "work_mode": "hybrid",
        "skill_tags": ["python"],
    }
    item.update(overrides)
    return item


class FakeJobRepo:
    def __init__(self, items=()):
        self.items = list(items)

    async def list_jobs(self, filters):
        return SimpleNamespace(items=list(self.items))


class FakeWaterlooWorks:
    def __init__(self, items):
        self.items = items

    async def list_jobs(self, **kwargs):
        return {"items": list(self.items)}


class FakeKnowledge:
    def __init__(self, vector):
        self.vector = vector
        self.calls = 0

    async def candidate_query_vector(self, config):
        self.calls += 1
        return list(self.vector) if config is not None else None


class FakeFeedback:
    def __init__(self, events):
        self.events = events

    async def list_events(self, *, limit=200, event_types=None):
        return [e for e in self.events if not event_types or e.event_type in event_types]


class FakeVectorRepo:
    """Recommendations index stand-in that records the query vector it receives."""

    def __init__(self, hits_by_source, embeddings=None):
        self.hits_by_source = hits_by_source
        self.embeddings = embeddings or {}
        self.queries: list[list[float]] = []
        self.filters = []

    async def semantic_recall(self, *, source, query_embedding, filters, **kwargs):
        self.queries.append(list(query_embedding))
        self.filters.append(filters)
        return [dict(hit) for hit in self.hits_by_source.get(source, [])]

    async def document_embeddings(self, keys, config):
        return {key: self.embeddings[key] for key in keys if key in self.embeddings}


def _deps(*, ww_items=(), embedding=EMBEDDING, knowledge=None, feedback=None, repo=None):
    services = {}
    if knowledge is not None:
        services["knowledge"] = knowledge
    if feedback is not None:
        services["feedback"] = feedback
    return AgentDeps(
        job_repo=FakeJobRepo(),
        tracker_repo=None,
        profile_repo=None,
        waterlooworks=FakeWaterlooWorks(list(ww_items)),
        embedding_config=embedding,
        recommendation_repo=repo,
        services=services,
    )


# ---------------------------------------------------------------- Rocchio examples


def test_rocchio_examples_net_events_per_job_and_split_by_sign():
    pos, neg = rocchio_examples(
        [
            _event("save", "liked"),
            _event("apply", "liked"),
            _event("save", "changed-mind"),
            _event("unsave", "changed-mind"),
            _event("less_like", "changed-mind"),
            _event("dismiss", "disliked"),
            _event("open", "only-opened"),
            _event("more_like", "old", days_ago=60),
        ],
        now=NOW,
    )
    assert set(pos) == {("public", "liked"), ("public", "old")}
    assert pos[("public", "liked")] == 3.0
    assert pos[("public", "old")] == 1.5 * 0.25  # two half-lives
    assert set(neg) == {("public", "changed-mind"), ("public", "disliked")}
    assert neg[("public", "disliked")] == 2.0
    assert ("public", "only-opened") not in pos | neg


def test_taste_vector_moves_toward_liked_jobs():
    liked = {("waterloo_work", f"L{i}"): [0.0, 1.0, 0.0] for i in range(3)}
    disliked = {("waterloo_work", "D"): [0.0, 0.0, 1.0]}
    events = [_event("save", jid, source=src) for src, jid in liked]
    events.append(_event("dismiss", "D", source="waterloo_work"))
    deps = _deps(
        knowledge=FakeKnowledge([1.0, 0.0, 0.0]),
        feedback=FakeFeedback(events),
        repo=FakeVectorRepo({}, embeddings={**liked, **disliked}),
    )
    vec = asyncio.run(taste_query_vector(deps))
    assert vec is not None
    assert vec[1] > 0  # pulled toward liked
    assert vec[2] < 0  # pushed from disliked
    assert abs(float(np.linalg.norm(vec)) - 1.0) < 1e-5


def test_taste_vector_without_enough_likes_is_the_wiki_vector():
    deps = _deps(
        knowledge=FakeKnowledge([1.0, 0.0, 0.0]),
        feedback=FakeFeedback([_event("save", "only-one")]),
        repo=FakeVectorRepo({}, embeddings={("public", "only-one"): [0.0, 1.0, 0.0]}),
    )
    assert asyncio.run(taste_query_vector(deps)) == [1.0, 0.0, 0.0]


# ---------------------------------------------------------------- merge


def test_merge_keeps_keyword_rows_and_adds_vector_only_hits():
    keyword = [
        {"source": "public", "job_id": "a", "title": "A keyword"},
        {"source": "waterloo_work", "job_id": "b", "title": "B keyword"},
    ]
    vector = [
        {"source": "public", "job_id": "a", "title": "A vector", "semantic_score": 0.9},
        {"source": "public", "job_id": "c", "title": "C vector", "semantic_score": 0.8},
        {"source": "public", "job_id": "c", "title": "C dup", "semantic_score": 0.7},
    ]
    merged = merge_recall(keyword, vector)
    by_key = {(m["source"], m["job_id"]): m for m in merged}
    assert [m["job_id"] for m in merged] == ["a", "b", "c"]
    assert by_key[("public", "a")]["title"] == "A keyword"
    assert by_key[("public", "a")]["retrieval_sources"] == ["full_text", "vector"]
    assert by_key[("public", "a")]["semantic_score"] == 0.9
    assert by_key[("waterloo_work", "b")]["retrieval_sources"] == ["full_text"]
    assert by_key[("public", "c")]["retrieval_sources"] == ["vector"]
    assert by_key[("public", "c")]["title"] == "C vector"
    assert "retrieval_sources" not in keyword[0]  # inputs untouched


# ---------------------------------------------------------------- scope enforcement


def test_vector_hits_outside_hard_scope_are_never_returned():
    hits = [
        _ww("in-scope", semantic_score=0.9),
        _ww("excluded-co", organization="BadCorp", semantic_score=0.9),
        _ww("wrong-city", location_text="Vancouver, BC", semantic_score=0.9),
        _ww("wrong-mode", work_mode="onsite", semantic_score=0.9),
        _ww("banned-co", organization="Banned Inc", semantic_score=0.9),
    ]
    repo = FakeVectorRepo({"waterloo_work": hits, "public": [{"id": "pub-1", "title": "Engineer"}]})
    deps = _deps(knowledge=FakeKnowledge([1.0, 0.0, 0.0]), repo=repo)
    scope = SearchScope(
        sources=["waterloo_work"],
        locations=["toronto"],
        work_modes=["hybrid", "remote"],
        excluded_companies=["badcorp"],
    )
    out = asyncio.run(
        scoped_recall(deps, query=None, scope=scope, banned={("company", "banned inc")})
    )
    assert [(c["source"], c["job_id"]) for c in out] == [("waterloo_work", "in-scope")]
    assert out[0]["retrieval_sources"] == ["vector"]
    # Only in-scope sources are searched, with the location pre-filter.
    assert len(repo.queries) == 1
    assert repo.filters[0].locations == ("toronto",)


def test_vector_and_keyword_hits_merge_in_scoped_recall():
    deps = _deps(
        ww_items=[_ww("both"), _ww("kw-only")],
        knowledge=FakeKnowledge([1.0, 0.0, 0.0]),
        repo=FakeVectorRepo({"waterloo_work": [_ww("both", semantic_score=0.8), _ww("vec-only")]}),
    )
    out = asyncio.run(
        scoped_recall(deps, query="python", scope=SearchScope(sources=["waterloo_work"]))
    )
    sources = {c["job_id"]: c["retrieval_sources"] for c in out}
    assert sources == {
        "both": ["full_text", "vector"],
        "kw-only": ["full_text"],
        "vec-only": ["vector"],
    }


# ---------------------------------------------------------------- fallback


def test_without_embedding_provider_recall_is_keyword_only_and_unchanged():
    knowledge = FakeKnowledge([1.0, 0.0, 0.0])
    repo = FakeVectorRepo({"waterloo_work": [_ww("vec-only")]})
    deps = _deps(ww_items=[_ww("kw")], embedding=None, knowledge=knowledge, repo=repo)
    scope = SearchScope(sources=["waterloo_work"])

    out = asyncio.run(scoped_recall(deps, query="python", scope=scope))
    baseline = asyncio.run(
        recall_in_locations(deps, query="python", sources=scope.sources, locations=[])
    )
    assert out == baseline
    assert [c["job_id"] for c in out] == ["kw"]
    assert knowledge.calls == 0
    assert repo.queries == []


def test_vector_recall_failure_falls_back_to_keyword():
    class BrokenRepo(FakeVectorRepo):
        async def semantic_recall(self, **kwargs):
            raise RuntimeError("index unavailable")

    deps = _deps(
        ww_items=[_ww("kw")],
        knowledge=FakeKnowledge([1.0, 0.0, 0.0]),
        repo=BrokenRepo({}),
    )
    out = asyncio.run(
        scoped_recall(deps, query="python", scope=SearchScope(sources=["waterloo_work"]))
    )
    assert [c["job_id"] for c in out] == ["kw"]


# ---------------------------------------------------------------- real index


class _KeywordEmbedder:
    """Deterministic 3-d embeddings: python / marketing / finance axes."""

    config = EMBEDDING

    def embed_texts(self, texts):
        out = []
        for text in texts:
            low = text.lower()
            vec = [
                1.0 if "python" in low else 0.0,
                1.0 if "marketing" in low else 0.0,
                1.0 if "finance" in low else 0.0,
            ]
            norm = float(np.linalg.norm(vec)) or 1.0
            out.append([v / norm for v in vec])
        return out


def test_repository_semantic_recall_and_document_embeddings(tmp_path: Path):
    async def scenario():
        db = Database(
            Settings(
                user_db_path=tmp_path / "user.sqlite3",
                catalog_db_path=tmp_path / "catalog.sqlite3",
                schema_dir=DEFAULT_SCHEMA_DIR,
            )
        )
        await db.open()
        try:
            indexer = RecommendationIndexer(db.catalog, embedder=_KeywordEmbedder())
            await indexer.index_waterloo_jobs(
                [
                    _ww("PY", title="Python Developer", skill_tags=["python"]),
                    _ww(
                        "MK",
                        title="Marketing Analyst",
                        skill_tags=["marketing"],
                        location_text="Vancouver, BC",
                    ),
                    _ww("FN", title="Finance Associate", skill_tags=["finance"]),
                ]
            )
            repo = RecommendationRepository(db.catalog)
            hits = await repo.semantic_recall(
                source="waterloo_work",
                query_embedding=[1.0, 0.0, 0.0],
                embedding_config=EMBEDDING,
                limit=5,
                min_similarity=0.5,
            )
            vectors = await repo.document_embeddings(
                [("waterloo_work", "MK"), ("waterloo_work", "missing")], EMBEDDING
            )
            return hits, vectors
        finally:
            await db.close()

    hits, vectors = asyncio.run(scenario())
    assert [h["source_job_id"] for h in hits] == ["PY"]
    assert hits[0]["organization"] == "Acme"
    assert hits[0]["semantic_score"] > 0.99
    assert list(vectors) == [("waterloo_work", "MK")]
    assert np.allclose(vectors[("waterloo_work", "MK")], [0.0, 1.0, 0.0])


class _DownEmbedder:
    config = EMBEDDING

    def embed_texts(self, texts):
        raise ConnectionError("Ollama is not running")


def test_indexer_status_reports_progress_and_embedding_errors(tmp_path: Path):
    async def scenario():
        db = Database(
            Settings(
                user_db_path=tmp_path / "user.sqlite3",
                catalog_db_path=tmp_path / "catalog.sqlite3",
                schema_dir=DEFAULT_SCHEMA_DIR,
            )
        )
        await db.open()
        try:
            indexer = RecommendationIndexer(db.catalog, embedder=_DownEmbedder())
            await indexer.index_waterloo_jobs(
                [_ww("PY", title="Python Developer"), _ww("FN", title="Finance Associate")]
            )
            failed = await indexer.status()
            indexer.embedder = _KeywordEmbedder()
            await indexer.embed_missing_primary_chunks()
            ready = await indexer.status()
            return failed, ready
        finally:
            await db.close()

    failed, ready = asyncio.run(scenario())
    assert failed["state"] == "error"
    assert "Ollama is not running" in failed["last_error"]
    assert (failed["documents"], failed["embedded"]) == (2, 0)
    assert ready["state"] == "ready"
    assert ready["embedded"] == 2 and ready["last_error"] is None
