"""Public-feed indexing, recall and tracker snapshots against dual SQLite."""

from uuid import UUID, uuid4

import pytest

from tests.integration.test_job_sync import apply, feed_row, query_catalog, reset_cursor
from wecanfindintern.catalog.features.browse_jobs.queries import JobReadRepository
from wecanfindintern.db.helpers import loads_json
from wecanfindintern.recommendations.documents import DOCUMENT_VERSION
from wecanfindintern.recommendations.embeddings import EmbeddingConfig
from wecanfindintern.recommendations.indexer import RecommendationIndexer
from wecanfindintern.recommendations.repository import (
    RecommendationFilters,
    RecommendationRepository,
)
from wecanfindintern.tracker.repository import TrackerRepository

pytestmark = pytest.mark.db


class LocalEmbedder:
    """Exercise vector storage and NumPy retrieval without calling an embedding provider."""

    config = EmbeddingConfig(provider="Ollama", model="test-embedding", dimensions=3)

    def embed_texts(self, texts):
        return [[1.0, 0.0, 0.0] for _ in texts]


@pytest.mark.parametrize("index_mode", ["scan", "queue"])
def test_public_feed_indexes_recalls_and_deletes_without_losing_bookmark(
    database, run, index_mode
):
    reset_cursor(database)
    job_id, excluded_id = str(uuid4()), str(uuid4())
    row = feed_row(job_id)
    row["location_text"] = "Remote, CA"
    row["sources"][0]["direct_url"] = "https://example.com/apply"
    run(apply(database, [row, feed_row(excluded_id)], 1, snapshot=True))

    from wecanfindintern.catalog.facade import CatalogFacade

    tracker = TrackerRepository(database.user, public_job_lookup=CatalogFacade(database.catalog))
    bookmarked = run(tracker.bookmark_job(UUID(job_id)))
    indexer = RecommendationIndexer(database.catalog, embedder=LocalEmbedder(), page_size=1)
    assert run(indexer.enqueue_stale_public_documents()) == 2
    report = run(indexer.index_public_jobs() if index_mode == "scan" else indexer.index_pending())
    assert (report.scanned, report.updated, report.chunks_embedded) == (2, 2, 2)
    assert report.indexing_errors == report.embedding_errors == 0
    assert query_catalog(database, "SELECT count(*) AS c FROM recommendation_index_queue;")[0][
        "c"
    ] == 0

    document = query_catalog(
        database,
        "SELECT public_job_id, requirement_tags, metadata, document_text, index_version "
        "FROM recommendation_documents WHERE source='public' AND source_job_id = ?;",
        (job_id,),
    )[0]
    assert document["public_job_id"] == job_id
    assert loads_json(document["requirement_tags"], []) == []
    metadata = loads_json(document["metadata"], {})
    assert metadata["location"] == row["location_text"]
    assert "opportunity_type" not in metadata
    assert document["document_text"].endswith(row["description"])
    assert document["index_version"] == DOCUMENT_VERSION
    assert run(indexer.enqueue_stale_public_documents()) == 0

    repository = RecommendationRepository(database.catalog)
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
    run(apply(database, [updated], 2, snapshot=False, from_version=1))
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

    # Deletion cascades through catalog retrieval index while tracker snapshot in user.sqlite3
    # survives intact.
    run(apply(database, [{"job_id": job_id, "deleted": True}], 3, snapshot=False, from_version=2))
    saved = run(tracker.get_application(bookmarked.id))
    assert saved is not None
    assert saved.title == row["title"]
    assert saved.company_name == row["company_name"]
    assert saved.location_text == row["location_text"]
    assert saved.job_description == row["description"]
    assert saved.job_url == "https://example.com/apply"
    assert saved.salary_text == "$30.00–$45.50/hr"
    assert run(JobReadRepository(database.catalog).get_job(UUID(job_id))) is None
    assert run(tracker.bookmark_job(UUID(job_id))) is None
    docs_left = query_catalog(
        database, "SELECT source_job_id FROM recommendation_documents WHERE source='public';"
    )
    assert [r["source_job_id"] for r in docs_left] == [excluded_id]
    assert query_catalog(database, "SELECT count(*) AS c FROM recommendation_chunks;")[0]["c"] == 1
    assert (
        query_catalog(database, "SELECT count(*) AS c FROM recommendation_chunk_embeddings;")[0][
            "c"
        ]
        == 1
    )
    assert (
        query_catalog(database, "SELECT count(*) AS c FROM recommendation_index_queue;")[0]["c"]
        == 0
    )
