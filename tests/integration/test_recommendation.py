"""Public-feed indexing, recall and tracker snapshots against the current schema."""

from uuid import UUID, uuid4

import pytest

from tests.integration.test_job_sync import apply, feed_row, query, reset_cursor
from wecanfindintern.agent.recommend.documents import DOCUMENT_VERSION
from wecanfindintern.agent.recommend.embeddings import EmbeddingConfig
from wecanfindintern.agent.recommend.indexer import RecommendationIndexer
from wecanfindintern.agent.recommend.repository import (
    RecommendationFilters,
    RecommendationRepository,
)
from wecanfindintern.db.read_repository import JobReadRepository
from wecanfindintern.tracker.repository import TrackerRepository

pytestmark = pytest.mark.db


class LocalEmbedder:
    """Exercise vector storage and SQL without calling an embedding provider."""

    config = EmbeddingConfig(provider="Ollama", model="test-embedding", dimensions=3)

    def embed_texts(self, texts):
        return [[1.0, 0.0, 0.0] for _ in texts]


@pytest.mark.parametrize("index_mode", ["scan", "queue"])
def test_public_feed_indexes_recalls_and_deletes_without_losing_bookmark(database, run, index_mode):
    reset_cursor()
    job_id, excluded_id = str(uuid4()), str(uuid4())
    row = feed_row(job_id)
    row["location_text"] = "Remote, CA"
    row["sources"][0]["direct_url"] = "https://example.com/apply"
    run(apply([row, feed_row(excluded_id)], 1, snapshot=True))

    tracker = TrackerRepository(database.pool)
    bookmarked = run(tracker.bookmark_job(UUID(job_id)))
    indexer = RecommendationIndexer(database.pool, embedder=LocalEmbedder(), page_size=1)
    assert run(indexer.enqueue_stale_public_documents()) == 2
    report = run(indexer.index_public_jobs() if index_mode == "scan" else indexer.index_pending())
    assert (report.scanned, report.updated, report.chunks_embedded) == (2, 2, 2)
    assert report.indexing_errors == report.embedding_errors == 0
    assert query("SELECT count(*) FROM recommendation_index_queue") == [(0,)]

    document = query(
        "SELECT public_job_id::text, requirement_tags, metadata, document_text, index_version "
        "FROM recommendation_documents WHERE source='public' AND source_job_id=%s",
        (job_id,),
    )[0]
    assert document[0] == job_id
    assert document[1] == []
    assert document[2]["location"] == row["location_text"]
    assert "opportunity_type" not in document[2]
    assert document[3].endswith(row["description"])
    assert document[4] == DOCUMENT_VERSION
    assert run(indexer.enqueue_stale_public_documents()) == 0

    repository = RecommendationRepository(database.pool)
    assert run(repository.has_embeddings(LocalEmbedder.config, source="public")) is True
    filters = RecommendationFilters(
        target_roles=("intern",), locations=("Remote, CA",), work_modes=("hybrid",)
    )
    for semantic in (False, True):
        recalled = run(
            repository.recall_public(
                query_text="Skills: python",
                skills=["python"],
                exclude_public_ids=[UUID(excluded_id)],
                query_embedding=[1.0, 0.0, 0.0] if semantic else None,
                embedding_config=LocalEmbedder.config if semantic else None,
                filters=filters,
                limit=10,
            )
        )
        assert [str(candidate["item"].id) for candidate in recalled] == [job_id]
        assert recalled[0]["item"].location.text == row["location_text"]
        assert recalled[0]["description"] == row["description"]
        assert recalled[0]["url"] == "https://example.com/apply"
        assert recalled[0]["retrieval_sources"] == (
            ["full_text", "vector"] if semantic else ["full_text"]
        )

    unchanged = run(indexer.index_public_jobs())
    assert (unchanged.updated, unchanged.skipped, unchanged.chunks_embedded) == (0, 2, 0)

    updated = {
        **row,
        "title": "Rust Backend Intern",
        "skill_tags": ["rust"],
        "description": "## Updated role\n\n- Rust\n  - Async services",
    }
    run(apply([updated], 2, snapshot=False, from_version=1))
    report = run(indexer.index_pending())
    assert (report.scanned, report.updated, report.chunks_embedded) == (1, 1, 1)
    assert report.indexing_errors == report.embedding_errors == 0
    recalled = run(
        repository.recall_public(
            query_text="Skills: rust",
            skills=["rust"],
            exclude_public_ids=[],
            query_embedding=None,
            limit=10,
        )
    )
    assert [str(candidate["item"].id) for candidate in recalled] == [job_id]
    assert recalled[0]["item"].title == updated["title"]
    assert recalled[0]["item"].skill_tags == ["rust"]
    assert recalled[0]["description"] == updated["description"]

    # Deletion must cascade through the retrieval index but retain the saved snapshot.
    run(apply([{"job_id": job_id, "deleted": True}], 3, snapshot=False, from_version=2))
    saved = run(tracker.get_application(bookmarked.id))
    assert saved.job_id is None
    assert saved.title == row["title"]
    assert saved.company_name == row["company_name"]
    assert saved.location_text == row["location_text"]
    assert saved.job_description == row["description"]
    assert saved.job_url == "https://example.com/apply"
    assert saved.salary_text == "$30.00–$45.50/hr"
    assert run(JobReadRepository(database.pool).get_job(UUID(job_id))) is None
    assert run(tracker.bookmark_job(UUID(job_id))) is None
    assert query("SELECT source_job_id FROM recommendation_documents WHERE source='public'") == [
        (excluded_id,)
    ]
    assert query("SELECT count(*) FROM recommendation_chunks") == [(1,)]
    assert query("SELECT count(*) FROM recommendation_chunk_embeddings") == [(1,)]
    assert query("SELECT count(*) FROM recommendation_index_queue") == [(0,)]
