from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from niche_radar.models import ExtractedItem, RawPost

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS raw_posts (
    id            TEXT PRIMARY KEY,
    source        TEXT NOT NULL,
    url           TEXT NOT NULL,
    author_hash   TEXT NOT NULL,
    posted_at     TEXT NOT NULL,
    raw_text      TEXT NOT NULL,
    collected_at  TEXT NOT NULL
);

-- One row per raw_post once processed, including irrelevant ones
-- (is_relevant = 0). Presence of a row here is what makes `extract`
-- idempotent: we never re-spend an LLM call on an already-processed post.
CREATE TABLE IF NOT EXISTS extracted_items (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_post_id          TEXT NOT NULL UNIQUE REFERENCES raw_posts(id),
    is_relevant          INTEGER NOT NULL,
    problem              TEXT,
    workaround           TEXT,
    desired_outcome      TEXT,
    mentioned_software   TEXT,  -- JSON array
    extracted_at         TEXT NOT NULL
);

-- Populated starting at the Cluster step (not yet).
CREATE TABLE IF NOT EXISTS clusters (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_problem  TEXT NOT NULL,
    created_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cluster_members (
    cluster_id         INTEGER NOT NULL REFERENCES clusters(id),
    extracted_item_id  INTEGER NOT NULL REFERENCES extracted_items(id),
    similarity_score   REAL,
    PRIMARY KEY (cluster_id, extracted_item_id)
);

CREATE TABLE IF NOT EXISTS cluster_scores (
    cluster_id                   INTEGER PRIMARY KEY REFERENCES clusters(id),
    pain_frequency               INTEGER,
    cross_source_recurrence      INTEGER,
    workaround_severity          INTEGER,
    commercial_intent            INTEGER,
    existing_solution_weakness   INTEGER,
    build_simplicity             INTEGER,
    red_flags                    TEXT,  -- JSON array
    founder_advantage            INTEGER,  -- left NULL, filled in by hand
    scored_at                    TEXT
);

CREATE TABLE IF NOT EXISTS cards (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    cluster_id           INTEGER NOT NULL REFERENCES clusters(id),
    problem              TEXT,
    evidence_summary     TEXT,
    typical_workaround   TEXT,
    existing_solutions   TEXT,
    gap                  TEXT,
    intent               TEXT,
    build_estimate       TEXT,
    biggest_risk         TEXT,
    evidence_links       TEXT,  -- JSON array
    verdict              TEXT DEFAULT 'TEST',
    generated_at         TEXT
);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_SQL)
    return conn


@contextmanager
def open_db(db_path: Path):
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def insert_raw_post(conn: sqlite3.Connection, post: RawPost) -> bool:
    """Returns True if a new row was inserted, False if it already existed."""
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO raw_posts (id, source, url, author_hash, posted_at, raw_text, collected_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            post.id,
            post.source,
            post.url,
            post.author_hash,
            post.posted_at,
            post.raw_text,
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    return cur.rowcount > 0


def fetch_unextracted_raw_posts(conn: sqlite3.Connection, limit: int | None = None) -> list[sqlite3.Row]:
    sql = """
        SELECT rp.* FROM raw_posts rp
        LEFT JOIN extracted_items ei ON ei.raw_post_id = rp.id
        WHERE ei.id IS NULL
        ORDER BY rp.posted_at ASC
    """
    if limit is not None:
        sql += " LIMIT ?"
        return conn.execute(sql, (limit,)).fetchall()
    return conn.execute(sql).fetchall()


def insert_extracted_item(conn: sqlite3.Connection, item: ExtractedItem) -> None:
    conn.execute(
        """
        INSERT INTO extracted_items
            (raw_post_id, is_relevant, problem, workaround, desired_outcome, mentioned_software, extracted_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(raw_post_id) DO UPDATE SET
            is_relevant=excluded.is_relevant,
            problem=excluded.problem,
            workaround=excluded.workaround,
            desired_outcome=excluded.desired_outcome,
            mentioned_software=excluded.mentioned_software,
            extracted_at=excluded.extracted_at
        """,
        (
            item.raw_post_id,
            int(item.is_relevant),
            item.problem,
            item.workaround,
            item.desired_outcome,
            json.dumps(item.mentioned_software, ensure_ascii=False),
            datetime.now(timezone.utc).isoformat(),
        ),
    )


def fetch_extracted_for_review(conn: sqlite3.Connection, limit: int, relevant_only: bool = True) -> list[sqlite3.Row]:
    sql = """
        SELECT rp.source, rp.url, rp.posted_at, rp.author_hash, rp.raw_text,
               ei.is_relevant, ei.problem, ei.workaround, ei.desired_outcome, ei.mentioned_software
        FROM extracted_items ei
        JOIN raw_posts rp ON rp.id = ei.raw_post_id
    """
    if relevant_only:
        sql += " WHERE ei.is_relevant = 1"
    sql += " ORDER BY rp.posted_at DESC LIMIT ?"
    return conn.execute(sql, (limit,)).fetchall()
