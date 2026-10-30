"""SQLite storage. The schema is created on startup, so there are no migrations to run."""

import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    page_count INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pages (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    page_index INTEGER NOT NULL,
    width_px INTEGER NOT NULL,
    height_px INTEGER NOT NULL,
    metres_per_pixel REAL,
    scale_json TEXT
);

CREATE TABLE IF NOT EXISTS storeys (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    level_m REAL NOT NULL,
    position INTEGER NOT NULL,
    PRIMARY KEY (project_id, name)
);

CREATE TABLE IF NOT EXISTS frames (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    input_hash TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, version)
);

CREATE TABLE IF NOT EXISTS observations (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    element TEXT NOT NULL,
    frame_version INTEGER NOT NULL,
    storey TEXT,
    source TEXT NOT NULL,
    geometry_json TEXT,
    values_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    source_page_id TEXT,
    provenance_status TEXT NOT NULL DEFAULT 'unresolved',
    provenance_evidence TEXT,
    agent_scope_json TEXT,
    lifecycle_status TEXT NOT NULL DEFAULT 'active',
    retirement_reason TEXT,
    retired_at TEXT
);

CREATE TABLE IF NOT EXISTS confirmations (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    element TEXT NOT NULL,
    frame_version INTEGER NOT NULL,
    observations_hash TEXT NOT NULL,
    confirmed_at TEXT NOT NULL,
    PRIMARY KEY (project_id, element)
);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    # Backward-compatible migration for existing observations table
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(observations)").fetchall()]
    if "source_page_id" not in cols:
        conn.execute("ALTER TABLE observations ADD COLUMN source_page_id TEXT")
    if "provenance_status" not in cols:
        conn.execute("ALTER TABLE observations ADD COLUMN provenance_status TEXT NOT NULL DEFAULT 'unresolved'")
    if "provenance_evidence" not in cols:
        conn.execute("ALTER TABLE observations ADD COLUMN provenance_evidence TEXT")
    if "agent_scope_json" not in cols:
        conn.execute("ALTER TABLE observations ADD COLUMN agent_scope_json TEXT")
    if "lifecycle_status" not in cols:
        conn.execute("ALTER TABLE observations ADD COLUMN lifecycle_status TEXT NOT NULL DEFAULT 'active'")
    if "retirement_reason" not in cols:
        conn.execute("ALTER TABLE observations ADD COLUMN retirement_reason TEXT")
    if "retired_at" not in cols:
        conn.execute("ALTER TABLE observations ADD COLUMN retired_at TEXT")

    # 1. Backfill source_page_id from geometry_json if present
    conn.execute(
        "UPDATE observations "
        "SET source_page_id = json_extract(geometry_json, '$.page_id') "
        "WHERE source_page_id IS NULL AND geometry_json IS NOT NULL"
    )
    conn.execute(
        "UPDATE observations "
        "SET source_page_id = json_extract(agent_scope_json, '$.page_id') "
        "WHERE source_page_id IS NULL AND agent_scope_json IS NOT NULL"
    )
    conn.execute(
        "UPDATE observations "
        "SET provenance_status = 'verified', "
        "provenance_evidence = 'Observation geometry on source page ' || source_page_id "
        "WHERE geometry_json IS NOT NULL AND source_page_id IS NOT NULL "
        "AND provenance_status = 'unresolved'"
    )
    conn.execute(
        "UPDATE observations "
        "SET provenance_status = 'verified', "
        "provenance_evidence = 'Agent target scope on page ' || source_page_id || '; storey ' || storey "
        "WHERE agent_scope_json IS NOT NULL AND source_page_id IS NOT NULL AND storey IS NOT NULL "
        "AND provenance_status = 'unresolved'"
    )
    conn.commit()


def new_id() -> str:
    return uuid.uuid4().hex


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
