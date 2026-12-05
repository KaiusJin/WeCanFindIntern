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
    follow_up_at TEXT,
    source_text TEXT,
    priority TEXT NOT NULL DEFAULT 'normal',
    next_step TEXT,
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
    created_at TEXT NOT NULL,
    token_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS agent_tool_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    session_id INTEGER NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
    message_id INTEGER REFERENCES agent_messages(id) ON DELETE CASCADE,
    tool_name TEXT NOT NULL,
    arguments TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'succeeded' CHECK (status IN ('succeeded', 'failed', 'awaiting_approval')),
    result TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    session_id INTEGER NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
    tool_name TEXT NOT NULL,
    arguments TEXT NOT NULL DEFAULT '{}',
    preview TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'denied')),
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS agent_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES agent_sessions(id) ON DELETE SET NULL,
    user_intent TEXT,
    tool_name TEXT,
    arguments_summary TEXT,
    approval_status TEXT,
    result_summary TEXT,
    error TEXT,
    created_at TEXT NOT NULL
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

CREATE TABLE IF NOT EXISTS agent_memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    session_id INTEGER REFERENCES agent_sessions(id) ON DELETE CASCADE,
    memory_type TEXT NOT NULL CHECK (memory_type IN (
        'USER_PREFERENCE', 'CAREER_CONTEXT', 'JOB_TARGET', 'EXPLICIT_FACT',
        'SKILL_PROFILE', 'EDUCATION_PROFILE', 'WORK_EXPERIENCE', 'APPLICATION_PLAN'
    )),
    content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 1.0,
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'SUPERSEDED', 'EXPIRED')),
    source_message_id TEXT,
    superseded_by TEXT,
    access_count INTEGER NOT NULL DEFAULT 0,
    last_accessed_at TEXT,
    expires_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_user_preferences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    preference_key TEXT NOT NULL UNIQUE,
    preference_value TEXT NOT NULL,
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
CREATE INDEX IF NOT EXISTS idx_tracker_follow_up_at ON application_tracker(follow_up_at) WHERE archived_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_tracker_job_id ON application_tracker(job_id);
CREATE INDEX IF NOT EXISTS idx_tracker_stage ON application_tracker(stage);
CREATE INDEX IF NOT EXISTS idx_tracker_updated_at ON application_tracker(updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_tracker_external_source ON application_tracker(source_type, external_job_id) WHERE external_job_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_tracker_platform_job ON application_tracker(job_id) WHERE job_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_agent_approvals_session_pending ON agent_approvals(session_id, status) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS idx_agent_memories_status ON agent_memories(status, updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_agent_memories_active_hash ON agent_memories(content_hash) WHERE status = 'ACTIVE';
CREATE INDEX IF NOT EXISTS idx_agent_messages_session ON agent_messages(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_agent_messages_session_token ON agent_messages(session_id, created_at, id);
CREATE INDEX IF NOT EXISTS idx_agent_tool_calls_session ON agent_tool_calls(session_id, created_at);

CREATE INDEX IF NOT EXISTS idx_interview_answers_session ON interview_answers(session_id, question_index);
CREATE INDEX IF NOT EXISTS idx_interview_sessions_created ON interview_sessions(created_at DESC);
