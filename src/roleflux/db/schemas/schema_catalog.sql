-- SQLite schema for catalog.sqlite3 (rebuildable public jobs, FTS5, recommendation vectors, LLM cache).
-- Applied idempotently on startup.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    company_name TEXT,
    company_normalized TEXT NOT NULL DEFAULT '',
    location_text TEXT,
    city TEXT,
    region_code TEXT,
    country_code TEXT,
    work_mode TEXT NOT NULL DEFAULT 'unknown' CHECK (work_mode IN ('onsite', 'hybrid', 'remote', 'unknown')),
    job_category TEXT NOT NULL DEFAULT 'other' CHECK (job_category IN (
        'software_engineering', 'data_ai', 'cybersecurity', 'cloud_devops',
        'qa_testing', 'product_design', 'product_management', 'it_support',
        'hardware_embedded', 'research', 'business_operations', 'finance',
        'marketing_sales', 'human_resources', 'healthcare', 'education',
        'skilled_trades', 'engineering', 'architecture_planning', 'legal',
        'customer_service', 'supply_chain', 'administrative', 'other'
    )),
    job_subcategories TEXT NOT NULL DEFAULT '[]',
    skill_tags TEXT NOT NULL DEFAULT '[]',
    skill_tags_text TEXT NOT NULL DEFAULT '',
    date_posted TEXT,
    published_sort_at TEXT NOT NULL,
    description TEXT,
    salary_min REAL,
    salary_max REAL,
    recruiting_season TEXT CHECK (recruiting_season IS NULL OR recruiting_season IN ('winter', 'spring', 'summer', 'fall')),
    recruiting_year INTEGER CHECK (recruiting_year IS NULL OR (recruiting_year >= 2020 AND recruiting_year <= 2099)),
    source_count INTEGER NOT NULL DEFAULT 0 CHECK (source_count >= 0),
    sync_generation INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max)
);

CREATE TABLE IF NOT EXISTS job_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    source_job_id TEXT,
    source_url TEXT NOT NULL,
    direct_url TEXT,
    source_fingerprint BLOB NOT NULL CHECK (length(source_fingerprint) = 32),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_skill_tags (
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    PRIMARY KEY (tag, job_id)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS job_subcategories (
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    subcategory TEXT NOT NULL,
    PRIMARY KEY (subcategory, job_id)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS public_job_sync (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    version INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
    synced_at TEXT
);

INSERT OR IGNORE INTO public_job_sync (singleton, version, synced_at) VALUES (1, 0, NULL);

CREATE TABLE IF NOT EXISTS recommendation_corpus_state (
    state_key TEXT PRIMARY KEY,
    corpus_version INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

INSERT OR IGNORE INTO recommendation_corpus_state (state_key, corpus_version, updated_at)
VALUES ('default', 0, '1970-01-01T00:00:00.000000Z');

CREATE TABLE IF NOT EXISTS recommendation_documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL CHECK (source IN ('public', 'waterloo_work')),
    source_job_id TEXT NOT NULL,
    public_job_id TEXT REFERENCES jobs(job_id) ON DELETE CASCADE,
    content_hash TEXT NOT NULL,
    title TEXT NOT NULL,
    role_family TEXT,
    normalized_skills TEXT NOT NULL DEFAULT '[]',
    requirement_tags TEXT NOT NULL DEFAULT '[]',
    document_text TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    index_version TEXT NOT NULL DEFAULT 'recommend-document.v1',
    indexed_at TEXT NOT NULL,
    UNIQUE (source, source_job_id),
    CHECK (
        (source = 'public' AND public_job_id IS NOT NULL AND source_job_id = public_job_id)
        OR (source = 'waterloo_work' AND public_job_id IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS recommendation_document_skills (
    document_id INTEGER NOT NULL REFERENCES recommendation_documents(id) ON DELETE CASCADE,
    skill TEXT NOT NULL,
    PRIMARY KEY (skill, document_id)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS recommendation_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES recommendation_documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    chunk_type TEXT NOT NULL DEFAULT 'description',
    chunk_text TEXT NOT NULL,
    chunk_hash TEXT NOT NULL,
    UNIQUE (document_id, chunk_index)
);

CREATE TABLE IF NOT EXISTS recommendation_chunk_embeddings (
    chunk_id INTEGER NOT NULL REFERENCES recommendation_chunks(id) ON DELETE CASCADE,
    provider TEXT NOT NULL CHECK (provider IN ('OpenAI', 'Gemini', 'Ollama')),
    model TEXT NOT NULL,
    dimensions INTEGER NOT NULL CHECK (dimensions >= 1 AND dimensions <= 4096),
    embedding BLOB NOT NULL,
    embedding_version TEXT NOT NULL,
    embedded_at TEXT NOT NULL,
    PRIMARY KEY (chunk_id, provider, model, dimensions)
);

CREATE TABLE IF NOT EXISTS recommendation_index_queue (
    public_job_id TEXT PRIMARY KEY REFERENCES jobs(job_id) ON DELETE CASCADE,
    queued_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS llm_cache (
    cache_key TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    response TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_jobs_feed ON jobs(published_sort_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_category_feed ON jobs(job_category, published_sort_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_company_feed ON jobs(company_normalized, published_sort_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_location_feed ON jobs(country_code, region_code, city, published_sort_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_posted ON jobs(date_posted DESC, id DESC) WHERE date_posted IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_jobs_recruiting_term ON jobs(recruiting_year, recruiting_season, published_sort_at DESC, id DESC) WHERE recruiting_season IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_jobs_salary ON jobs(salary_max, published_sort_at DESC, id DESC) WHERE salary_max IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_jobs_work_mode_feed ON jobs(work_mode, published_sort_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_job_sources_job ON job_sources(job_id, id);
CREATE INDEX IF NOT EXISTS idx_job_sources_source_job ON job_sources(source, job_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_job_sources_fingerprint ON job_sources(source_fingerprint);
CREATE UNIQUE INDEX IF NOT EXISTS uq_job_sources_source_job_id ON job_sources(source, source_job_id) WHERE source_job_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_job_skill_tags_job ON job_skill_tags(job_id);
CREATE INDEX IF NOT EXISTS idx_job_subcategories_job ON job_subcategories(job_id);

CREATE INDEX IF NOT EXISTS idx_recommendation_chunks_document ON recommendation_chunks(document_id, chunk_index);
CREATE INDEX IF NOT EXISTS idx_recommendation_documents_public_job ON recommendation_documents(public_job_id) WHERE public_job_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_recommendation_documents_source_updated ON recommendation_documents(source, indexed_at DESC, source_job_id);
CREATE INDEX IF NOT EXISTS idx_recommendation_document_skills_doc ON recommendation_document_skills(document_id);
CREATE INDEX IF NOT EXISTS idx_recommendation_embeddings_profile ON recommendation_chunk_embeddings(provider, model, dimensions, chunk_id);
CREATE INDEX IF NOT EXISTS idx_recommendation_index_queue_order ON recommendation_index_queue(queued_at, public_job_id);
CREATE INDEX IF NOT EXISTS idx_llm_cache_created ON llm_cache(created_at);

-- FTS5 external content tables & triggers
CREATE VIRTUAL TABLE IF NOT EXISTS jobs_fts USING fts5(
    title,
    company_name,
    location_text,
    skill_tags_text,
    description,
    content='jobs',
    content_rowid='id',
    tokenize="porter unicode61 tokenchars '+#.'"
);

CREATE VIRTUAL TABLE IF NOT EXISTS jobs_fts_vocab USING fts5vocab(jobs_fts, row);

CREATE TRIGGER IF NOT EXISTS trg_jobs_fts_ai AFTER INSERT ON jobs BEGIN
    INSERT INTO jobs_fts(rowid, title, company_name, location_text, skill_tags_text, description)
    VALUES (
        new.id,
        COALESCE(new.title, ''),
        COALESCE(new.company_name, ''),
        COALESCE(new.location_text, ''),
        COALESCE(new.skill_tags_text, ''),
        COALESCE(new.description, '')
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_jobs_fts_ad AFTER DELETE ON jobs BEGIN
    INSERT INTO jobs_fts(jobs_fts, rowid, title, company_name, location_text, skill_tags_text, description)
    VALUES (
        'delete',
        old.id,
        COALESCE(old.title, ''),
        COALESCE(old.company_name, ''),
        COALESCE(old.location_text, ''),
        COALESCE(old.skill_tags_text, ''),
        COALESCE(old.description, '')
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_jobs_fts_au AFTER UPDATE OF title, company_name, location_text, skill_tags_text, description ON jobs BEGIN
    INSERT INTO jobs_fts(jobs_fts, rowid, title, company_name, location_text, skill_tags_text, description)
    VALUES (
        'delete',
        old.id,
        COALESCE(old.title, ''),
        COALESCE(old.company_name, ''),
        COALESCE(old.location_text, ''),
        COALESCE(old.skill_tags_text, ''),
        COALESCE(old.description, '')
    );
    INSERT INTO jobs_fts(rowid, title, company_name, location_text, skill_tags_text, description)
    VALUES (
        new.id,
        COALESCE(new.title, ''),
        COALESCE(new.company_name, ''),
        COALESCE(new.location_text, ''),
        COALESCE(new.skill_tags_text, ''),
        COALESCE(new.description, '')
    );
END;

-- Enqueue recommendation indexing whenever a job is inserted or relevant fields change.
CREATE TRIGGER IF NOT EXISTS trg_jobs_rec_queue_ai AFTER INSERT ON jobs BEGIN
    INSERT INTO recommendation_index_queue (public_job_id, queued_at, attempts, last_error)
    VALUES (new.job_id, new.updated_at, 0, NULL)
    ON CONFLICT (public_job_id) DO UPDATE SET
        queued_at = excluded.queued_at,
        attempts = 0,
        last_error = NULL;
END;

CREATE TRIGGER IF NOT EXISTS trg_jobs_rec_queue_au
AFTER UPDATE OF title, company_name, location_text, work_mode, job_category, skill_tags, date_posted, description ON jobs BEGIN
    INSERT INTO recommendation_index_queue (public_job_id, queued_at, attempts, last_error)
    VALUES (new.job_id, new.updated_at, 0, NULL)
    ON CONFLICT (public_job_id) DO UPDATE SET
        queued_at = excluded.queued_at,
        attempts = 0,
        last_error = NULL;
END;

CREATE VIRTUAL TABLE IF NOT EXISTS recommendation_documents_fts USING fts5(
    title,
    role_family,
    document_text,
    content='recommendation_documents',
    content_rowid='id',
    tokenize="unicode61 tokenchars '+#.'"
);

CREATE TRIGGER IF NOT EXISTS trg_rec_docs_fts_ai AFTER INSERT ON recommendation_documents BEGIN
    INSERT INTO recommendation_documents_fts(rowid, title, role_family, document_text)
    VALUES (
        new.id,
        COALESCE(new.title, ''),
        COALESCE(new.role_family, ''),
        COALESCE(new.document_text, '')
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_rec_docs_fts_ad AFTER DELETE ON recommendation_documents BEGIN
    INSERT INTO recommendation_documents_fts(recommendation_documents_fts, rowid, title, role_family, document_text)
    VALUES (
        'delete',
        old.id,
        COALESCE(old.title, ''),
        COALESCE(old.role_family, ''),
        COALESCE(old.document_text, '')
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_rec_docs_fts_au AFTER UPDATE OF title, role_family, document_text ON recommendation_documents BEGIN
    INSERT INTO recommendation_documents_fts(recommendation_documents_fts, rowid, title, role_family, document_text)
    VALUES (
        'delete',
        old.id,
        COALESCE(old.title, ''),
        COALESCE(old.role_family, ''),
        COALESCE(old.document_text, '')
    );
    INSERT INTO recommendation_documents_fts(rowid, title, role_family, document_text)
    VALUES (
        new.id,
        COALESCE(new.title, ''),
        COALESCE(new.role_family, ''),
        COALESCE(new.document_text, '')
    );
END;
