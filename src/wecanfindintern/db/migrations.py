"""One-way schema steps that ``CREATE TABLE IF NOT EXISTS`` cannot express.

Each step runs once, before the schema script, and is recorded in
``PRAGMA user_version``. The schema files stay the complete definition.
"""

from __future__ import annotations

import sqlite3

USER_SCHEMA_VERSION = 2

# Agent v2 replaces the planner, approvals, tool-call log and long-term memory.
# Old conversations cannot be replayed by the new runtime, so they are dropped
# and recreated by the schema script.
_AGENT_V1_TABLES = (
    "agent_tool_calls",
    "agent_approvals",
    "agent_audit_log",
    "agent_memories",
    "agent_user_preferences",
    "agent_conversation_summaries",
    "agent_messages",
    "agent_sessions",
)


def migrate_user_store(conn: sqlite3.Connection) -> None:
    row = conn.execute("PRAGMA user_version").fetchone()
    version = int(next(iter(row.values())) if isinstance(row, dict) else row[0])
    if version >= USER_SCHEMA_VERSION:
        return
    if version < 2:
        conn.execute("PRAGMA foreign_keys = OFF")
        for table in _AGENT_V1_TABLES:
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA user_version = {USER_SCHEMA_VERSION}")
