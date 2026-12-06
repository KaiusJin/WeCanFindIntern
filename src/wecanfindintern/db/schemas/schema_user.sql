-- SQLite schema for user.sqlite3 (core user data, backed up daily).
-- Applied idempotently on startup.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS user_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    profile_key TEXT NOT NULL UNIQUE DEFAULT 'default',
    full_name TEXT NOT NULL DEFAULT '',
    preferred_name TEXT,
    email TEXT,
    phone TEXT,
    city TEXT,
    region TEXT,
    country TEXT,
    linkedin_url TEXT,
    github_url TEXT,
    portfolio_url TEXT,
    schema_version TEXT NOT NULL DEFAULT 'profile.v1',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_education (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    profile_id INTEGER NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_work_experience (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    profile_id INTEGER NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    profile_id INTEGER NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    profile_id INTEGER NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_certifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    profile_id INTEGER NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_languages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    profile_id INTEGER NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_awards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    profile_id INTEGER NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resume_documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    profile_id INTEGER NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('pdf', 'latex')),
    media_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 8388608),
    sha256 TEXT NOT NULL,
    content BLOB NOT NULL,
    extracted_text TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'confirmed', 'failed')),
    created_at TEXT NOT NULL,
    confirmed_at TEXT,
    UNIQUE (profile_id, sha256)
);

CREATE TABLE IF NOT EXISTS profile_imports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    profile_id INTEGER NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
    resume_id INTEGER NOT NULL REFERENCES resume_documents(id) ON DELETE CASCADE,
    parser_version TEXT NOT NULL,
    parsed_payload TEXT NOT NULL,
    warnings TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'confirmed', 'failed')),
    created_at TEXT NOT NULL,
    confirmed_at TEXT
);

CREATE TABLE IF NOT EXISTS application_tracker (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    job_id TEXT,
    company_name TEXT NOT NULL,
    title TEXT NOT NULL,
    location_text TEXT,
    work_mode TEXT,
    job_url TEXT,
    job_description TEXT,
    salary_text TEXT,
    origin_type TEXT NOT NULL DEFAULT 'custom' CHECK (origin_type IN ('platform_bookmark', 'custom')),
    source_type TEXT NOT NULL DEFAULT 'other' CHECK (source_type IN (
        'wecanfindintern', 'linkedin', 'indeed', 'glassdoor',
        'zip_recruiter', 'google', 'waterloo_work', 'other'
    )),
    stage TEXT NOT NULL DEFAULT 'interested',
    applied_at TEXT,
    interview_at TEXT,
    offer_at TEXT,
    rejected_at TEXT,
    application_deadline TEXT,
    priority TEXT NOT NULL DEFAULT 'normal',
    archived_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    external_job_id TEXT,
    external_stage TEXT CHECK (external_stage IS NULL OR external_stage IN ('interested', 'applied', 'interview', 'offer', 'rejected')),
    external_status TEXT
);

CREATE TABLE IF NOT EXISTS application_tracker_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    application_id INTEGER NOT NULL REFERENCES application_tracker(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL CHECK (event_type <> 'note'),
    title TEXT NOT NULL,
    details TEXT,
    occurred_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL DEFAULT 'New conversation',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    summary_text TEXT,
    summary_json TEXT,
    summary_version INTEGER NOT NULL DEFAULT 0,
    summary_token_count INTEGER NOT NULL DEFAULT 0,
    summary_covers_through_message_id TEXT,
    extraction_covers_through_message_id TEXT,
    last_message_at TEXT
);

CREATE TABLE IF NOT EXISTS agent_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    session_id INTEGER NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    turn_id TEXT,
    cards TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    token_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS agent_conversation_summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    summary_text TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    token_count INTEGER NOT NULL DEFAULT 0,
    covered_message_count INTEGER NOT NULL DEFAULT 0,
    covers_through_message_id TEXT,
    provider TEXT,
    model TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (session_id, version)
);

-- One execution started by a message, a resume, or a page button; owns an event log.
CREATE TABLE IF NOT EXISTS agent_turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    session_id INTEGER NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('message', 'resume', 'start')),
    status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'completed', 'failed', 'cancelled')),
    error TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS agent_turn_events (
    turn_id INTEGER NOT NULL REFERENCES agent_turns(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    type TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    PRIMARY KEY (turn_id, seq)
);

-- A long-lived LangGraph thread (public_id is the thread id); its graph state
-- lives in checkpoints.sqlite3, this row is the queryable index.
CREATE TABLE IF NOT EXISTS agent_workflows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    session_id INTEGER NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'waiting', 'completed', 'failed', 'cancelled')),
    waiting TEXT,
    result TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS interview_sessions (
    id TEXT PRIMARY KEY,
    job_description TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    questions TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS interview_answers (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES interview_sessions(id) ON DELETE CASCADE,
    question_index INTEGER NOT NULL CHECK (question_index >= 0),
    question_text TEXT NOT NULL DEFAULT '',
    answer_text TEXT NOT NULL DEFAULT '',
    transcript TEXT NOT NULL DEFAULT '',
    transcript_language TEXT NOT NULL DEFAULT '',
    duration_seconds REAL NOT NULL DEFAULT 0,
    score INTEGER NOT NULL DEFAULT 0 CHECK (score >= 0 AND score <= 100),
    summary TEXT NOT NULL DEFAULT '',
    star_feedback TEXT NOT NULL DEFAULT '',
    timeline TEXT NOT NULL DEFAULT '[]',
    advice TEXT NOT NULL DEFAULT '[]',
    provider TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    criteria_results TEXT NOT NULL DEFAULT '[]',
    UNIQUE (session_id, question_index)
);

-- Feedback learning & explicit preferences (Agent v2 §5)
CREATE TABLE IF NOT EXISTS recommendation_requests (
    id TEXT PRIMARY KEY,
    surface TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT '{}',
    ranker_version TEXT NOT NULL DEFAULT '',
    model_version INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS interaction_events (
    id TEXT PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    event_type TEXT NOT NULL CHECK (
        event_type IN (
            'impression', 'open', 'dwell', 'save', 'unsave', 'dismiss',
            'apply', 'interview', 'offer', 'reject', 'more_like', 'less_like'
        )
    ),
    job_source TEXT NOT NULL DEFAULT 'public',
    job_id TEXT NOT NULL,
    surface TEXT NOT NULL CHECK (
        surface IN ('jobs_board', 'waterlooworks_board', 'assistant', 'plan', 'tracker')
    ),
    request_id TEXT,
    rank INTEGER,
    dwell_ms INTEGER,
    reason TEXT,
    reason_text TEXT,
    features TEXT NOT NULL DEFAULT '{}',
    origin TEXT NOT NULL DEFAULT 'user' CHECK (origin IN ('user', 'sync'))
);

CREATE TABLE IF NOT EXISTS career_preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT 'null',
    hard INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feedback_overrides (
    feature TEXT NOT NULL,
    value TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('pin', 'ban', 'reset')),
    created_at TEXT NOT NULL,
    PRIMARY KEY (feature, value)
);

CREATE TABLE IF NOT EXISTS feedback_models (
    version INTEGER PRIMARY KEY AUTOINCREMENT,
    computed_at TEXT NOT NULL,
    event_count INTEGER NOT NULL DEFAULT 0,
    affinities TEXT NOT NULL DEFAULT '{}',
    competitiveness TEXT NOT NULL DEFAULT '{}',
    taste_pos BLOB,
    taste_neg BLOB,
    embedding_version TEXT NOT NULL DEFAULT ''
);

-- Knowledge Wiki (Agent v2 §3)
CREATE TABLE IF NOT EXISTS knowledge_claims (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (
        kind IN (
            'identity', 'education', 'experience', 'project', 'skill',
            'achievement', 'interest', 'goal', 'constraint', 'work_style'
        )
    ),
    subject_key TEXT NOT NULL,
    statement TEXT NOT NULL,
    attributes TEXT NOT NULL DEFAULT '{}',
    evidence TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL CHECK (
        source_type IN (
            'profile', 'resume', 'user_statement', 'interview',
            'plan_task', 'user_edit', 'inference'
        )
    ),
    source_ref TEXT,
    confidence REAL NOT NULL DEFAULT 0.8,
    status TEXT NOT NULL DEFAULT 'active' CHECK (
        status IN ('active', 'pending', 'superseded', 'rejected')
    ),
    superseded_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_pages (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    body_md TEXT NOT NULL DEFAULT '',
    claim_ids TEXT NOT NULL DEFAULT '[]',
    version INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_page_versions (
    page_id TEXT NOT NULL REFERENCES knowledge_pages(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    body_md TEXT NOT NULL,
    claim_ids TEXT NOT NULL DEFAULT '[]',
    change_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (page_id, version)
);

CREATE TABLE IF NOT EXISTS knowledge_skills (
    skill_key TEXT PRIMARY KEY,
    display TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    level INTEGER NOT NULL DEFAULT 1 CHECK (level >= 0 AND level <= 4),
    evidence_count INTEGER NOT NULL DEFAULT 1,
    last_used TEXT,
    claim_ids TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_chunks (
    page_id TEXT NOT NULL REFERENCES knowledge_pages(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    text TEXT NOT NULL,
    embedding BLOB,
    embedding_version TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (page_id, chunk_index)
);

CREATE TABLE IF NOT EXISTS knowledge_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Gap Analysis & Growth Plans (Agent v2 §4)
CREATE TABLE IF NOT EXISTS gap_reports (
    id TEXT PRIMARY KEY,
    target_kind TEXT NOT NULL CHECK (target_kind IN ('job', 'job_set', 'role_family')),
    target TEXT NOT NULL DEFAULT '{}',
    job_refs TEXT NOT NULL DEFAULT '[]',
    requirement_matrix TEXT NOT NULL DEFAULT '[]',
    gaps TEXT NOT NULL DEFAULT '[]',
    readiness REAL NOT NULL DEFAULT 0.0,
    wiki_version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS growth_plans (
    id TEXT PRIMARY KEY,
    gap_report_id TEXT REFERENCES gap_reports(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (
        status IN ('active', 'paused', 'completed', 'abandoned')
    ),
    hours_per_week REAL NOT NULL DEFAULT 6.0,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    cadence TEXT NOT NULL DEFAULT 'weekly',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plan_tasks (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL REFERENCES growth_plans(id) ON DELETE CASCADE,
    gap_keys TEXT NOT NULL DEFAULT '[]',
    week_index INTEGER NOT NULL DEFAULT 1,
    due_date TEXT,
    title TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    deliverable TEXT NOT NULL DEFAULT '',
    est_hours REAL NOT NULL DEFAULT 1.0,
    status TEXT NOT NULL DEFAULT 'todo' CHECK (
        status IN ('todo', 'doing', 'done', 'skipped')
    ),
    completed_at TEXT,
    note TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS plan_checkins (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL REFERENCES growth_plans(id) ON DELETE CASCADE,
    week_index INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'due' CHECK (status IN ('due', 'done', 'dismissed')),
    summary TEXT NOT NULL DEFAULT '',
    adjustments TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    completed_at TEXT
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_profile_awards_order ON profile_awards(profile_id, position);
CREATE INDEX IF NOT EXISTS idx_profile_certifications_order ON profile_certifications(profile_id, position);
CREATE INDEX IF NOT EXISTS idx_profile_education_order ON profile_education(profile_id, position);
CREATE INDEX IF NOT EXISTS idx_profile_imports_resume ON profile_imports(resume_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_profile_languages_order ON profile_languages(profile_id, position);
CREATE INDEX IF NOT EXISTS idx_profile_projects_order ON profile_projects(profile_id, position);
CREATE INDEX IF NOT EXISTS idx_profile_skills_order ON profile_skills(profile_id, position);
CREATE INDEX IF NOT EXISTS idx_profile_work_order ON profile_work_experience(profile_id, position);
CREATE INDEX IF NOT EXISTS idx_resume_documents_created ON resume_documents(profile_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_tracker_active_updated ON application_tracker(updated_at DESC) WHERE archived_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_tracker_applied_at ON application_tracker(applied_at DESC);
CREATE INDEX IF NOT EXISTS idx_tracker_deadline ON application_tracker(application_deadline) WHERE archived_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_tracker_events_application ON application_tracker_events(application_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_tracker_external_stage ON application_tracker(source_type, external_stage) WHERE external_stage IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_tracker_job_id ON application_tracker(job_id);
CREATE INDEX IF NOT EXISTS idx_tracker_stage ON application_tracker(stage);
CREATE INDEX IF NOT EXISTS idx_tracker_updated_at ON application_tracker(updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_tracker_external_source ON application_tracker(source_type, external_job_id) WHERE external_job_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_tracker_platform_job ON application_tracker(job_id) WHERE job_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_agent_messages_session ON agent_messages(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_agent_messages_session_token ON agent_messages(session_id, created_at, id);
CREATE INDEX IF NOT EXISTS idx_agent_turns_session ON agent_turns(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_agent_workflows_session ON agent_workflows(session_id, status, updated_at);

CREATE INDEX IF NOT EXISTS idx_interview_answers_session ON interview_answers(session_id, question_index);
CREATE INDEX IF NOT EXISTS idx_interview_sessions_created ON interview_sessions(created_at DESC);

CREATE INDEX IF NOT EXISTS idx_interaction_events_occurred ON interaction_events(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_interaction_events_type ON interaction_events(event_type, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_interaction_events_job ON interaction_events(job_source, job_id);

CREATE INDEX IF NOT EXISTS idx_knowledge_claims_status ON knowledge_claims(status, kind);
CREATE INDEX IF NOT EXISTS idx_knowledge_claims_subject ON knowledge_claims(subject_key);

CREATE INDEX IF NOT EXISTS idx_plan_tasks_plan ON plan_tasks(plan_id, week_index, sort_order);
CREATE INDEX IF NOT EXISTS idx_plan_checkins_plan ON plan_checkins(plan_id, status);
