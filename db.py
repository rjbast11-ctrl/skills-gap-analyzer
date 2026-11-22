"""Database schema and connection helper for the Career Skills-Gap Analyzer.

The schema follows the proposal's database design, adjusted for what the
feasibility test found (seniority, public eligibility, and a text-length
measure per posting). User profile and saved-report tables are added later,
when the interface is built.
"""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS postings (
    posting_id            TEXT PRIMARY KEY,
    title                 TEXT,
    organization          TEXT,
    department            TEXT,
    url                   TEXT,
    pay_plan              TEXT,
    low_grade             TEXT,
    high_grade            TEXT,
    location              TEXT,
    open_date             TEXT,
    close_date            TEXT,
    hiring_path           TEXT,     -- JSON list as returned by USAJOBS
    open_to_public        INTEGER,  -- 1 yes, 0 no, NULL unknown
    qualification_summary TEXT,
    job_summary           TEXT,
    major_duties          TEXT,
    education             TEXT,
    requirements          TEXT,
    text_for_extraction   TEXT,     -- qualification summary + duties
    text_length           INTEGER,
    raw_json              TEXT,     -- the full item, so nothing is lost
    first_seen            TEXT,
    last_seen             TEXT
);

CREATE TABLE IF NOT EXISTS posting_roles (
    posting_id TEXT NOT NULL REFERENCES postings(posting_id),
    role       TEXT NOT NULL,
    PRIMARY KEY (posting_id, role)
);

CREATE TABLE IF NOT EXISTS collection_runs (
    run_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at   TEXT    NOT NULL,
    role         TEXT    NOT NULL,
    fetched      INTEGER NOT NULL DEFAULT 0,
    new_postings INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS extractions (
    posting_id  TEXT PRIMARY KEY REFERENCES postings(posting_id),
    model       TEXT,
    prompt_file TEXT,
    result_json TEXT,
    status      TEXT,               -- 'ok' or 'invalid'
    created_at  TEXT
);

CREATE TABLE IF NOT EXISTS skills (
    skill_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_name TEXT NOT NULL UNIQUE,
    skill_type     TEXT             -- 'technical' or 'soft'
);

CREATE TABLE IF NOT EXISTS skill_aliases (
    alias    TEXT PRIMARY KEY,
    skill_id INTEGER NOT NULL REFERENCES skills(skill_id)
);

CREATE TABLE IF NOT EXISTS posting_skills (
    posting_id TEXT    NOT NULL REFERENCES postings(posting_id),
    skill_id   INTEGER NOT NULL REFERENCES skills(skill_id),
    level      TEXT    NOT NULL,    -- 'required' or 'preferred'
    raw_phrase TEXT,
    PRIMARY KEY (posting_id, skill_id, level)
);
"""


def connect(path="skills.db"):
    """Open the database, creating any missing tables."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn
