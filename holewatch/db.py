"""
holewatch.db
--------------
SQLite connection + schema bootstrap.

The schema is owned by this module — every install gets the same tables,
the same indexes, the same WAL settings. If we ever change the schema,
we'll add migrations here.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

# The full schema. Imported from the v1 schema.sql and embedded here
# so the package is self-contained.
SCHEMA_SQL = """
-- EVE Online Tracker Schema (v2)
-- Single character tracker. One row per "thing that happened" with timestamps
-- so we can build time-series charts of any granularity.

PRAGMA journal_mode = WAL;     -- ignored on SMB shares, fine on local disk
PRAGMA foreign_keys = ON;

-- A single "run" is one full sweep of the collector. Lets us know when
-- the data was last refreshed and lets us query "what was the state
-- after the latest run?"
CREATE TABLE IF NOT EXISTS run (
    run_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    run_ts     TEXT NOT NULL,
    kind       TEXT NOT NULL,             -- 'collect' | 'backfill' | 'wh_intel' | ...
    success    INTEGER NOT NULL DEFAULT 1,
    notes      TEXT
);
CREATE INDEX IF NOT EXISTS idx_run_ts ON run(run_ts);

-- Point-in-time wallet + SP + character state.
CREATE TABLE IF NOT EXISTS snapshot (
    run_id      INTEGER NOT NULL,
    run_ts      TEXT NOT NULL,
    wallet      REAL,
    sp_total    INTEGER,
    sp_unalloc  INTEGER,
    location    TEXT,
    ship_type   TEXT
);
CREATE INDEX IF NOT EXISTS idx_snapshot_ts ON snapshot(run_ts);

-- Wallet journal entries (income/expense). The collector pulls the last
-- 30 days; new entries on each subsequent run.
CREATE TABLE IF NOT EXISTS journal (
    journal_id  INTEGER PRIMARY KEY,         -- ESI's ref_id
    date        TEXT NOT NULL,               -- ISO 8601
    ref_type    TEXT NOT NULL,               -- 'player_donation', 'bounty', etc.
    amount      REAL NOT NULL,               -- positive = income, negative = expense
    balance     REAL,
    reason      TEXT,
    first_party_id   INTEGER,                -- who paid
    first_party_name TEXT,
    second_party_id  INTEGER,
    second_party_name TEXT,
    run_id      INTEGER
);
CREATE INDEX IF NOT EXISTS idx_journal_date ON journal(date);
CREATE INDEX IF NOT EXISTS idx_journal_ref  ON journal(ref_type);

-- Market transactions (your buys/sells). Idempotent on journal_ref_id.
CREATE TABLE IF NOT EXISTS tx (
    tx_id        INTEGER PRIMARY KEY,        -- ESI's transaction_id
    journal_ref_id INTEGER,                 -- links to journal if applicable
    date         TEXT NOT NULL,
    type_name    TEXT NOT NULL,
    is_buy       INTEGER NOT NULL,           -- 1 = buy, 0 = sell
    unit_price   REAL NOT NULL,
    quantity     INTEGER NOT NULL,
    total        REAL NOT NULL,
    location     TEXT,
    run_id       INTEGER
);
CREATE INDEX IF NOT EXISTS idx_tx_date ON tx(date);
CREATE INDEX IF NOT EXISTS idx_tx_type ON tx(type_name);

-- Character skills (all known). Updated on each run.
CREATE TABLE IF NOT EXISTS skill (
    run_id     INTEGER NOT NULL,
    skill_id   INTEGER NOT NULL,
    name       TEXT NOT NULL,
    level      INTEGER NOT NULL,
    trained_sp INTEGER NOT NULL,
    rank       INTEGER,
    PRIMARY KEY (run_id, skill_id)
);

-- Active skill queue. Same row layout as v1.
CREATE TABLE IF NOT EXISTS skill_queue (
    run_id   INTEGER NOT NULL,
    position INTEGER NOT NULL,
    name     TEXT NOT NULL,
    level    INTEGER NOT NULL,
    start_sp INTEGER,
    end_sp   INTEGER,
    start_ts TEXT,
    end_ts   TEXT,
    PRIMARY KEY (run_id, position)
);

-- Market orders (personal + corp). `source` distinguishes them.
CREATE TABLE IF NOT EXISTS market_order (
    order_id      INTEGER PRIMARY KEY,
    run_id        INTEGER NOT NULL,
    type_name     TEXT NOT NULL,
    is_buy        INTEGER NOT NULL,
    price         REAL NOT NULL,
    volume_remain INTEGER NOT NULL,
    volume_total  INTEGER,
    issued        TEXT,
    duration      INTEGER,
    location      TEXT,
    source        TEXT NOT NULL DEFAULT 'personal'  -- 'personal' | 'corp'
);
CREATE INDEX IF NOT EXISTS idx_market_order_run ON market_order(run_id);

-- Industry jobs.
CREATE TABLE IF NOT EXISTS industry_job (
    job_id        INTEGER PRIMARY KEY,
    run_id        INTEGER NOT NULL,
    product_name  TEXT,
    activity      TEXT,
    runs          INTEGER,
    end_ts        TEXT,
    status        TEXT
);

-- Contracts (outstanding + in progress only).
CREATE TABLE IF NOT EXISTS contract (
    contract_id   INTEGER PRIMARY KEY,
    run_id        INTEGER NOT NULL,
    title         TEXT,
    type          TEXT,
    status        TEXT,
    price         REAL,
    reward        REAL,
    date_issued   TEXT
);

-- Asset summary (totals for the snapshot).
CREATE TABLE IF NOT EXISTS asset_summary (
    run_id           INTEGER PRIMARY KEY,
    total_value      REAL,
    location_count   INTEGER
);

-- Top-N asset items for the dashboard.
CREATE TABLE IF NOT EXISTS asset_item (
    run_id           INTEGER NOT NULL,
    type_name        TEXT NOT NULL,
    quantity         INTEGER,
    estimated_value  REAL
);

-- Mail. Empty in v1; left here for the future.
CREATE TABLE IF NOT EXISTS mail (
    mail_id  INTEGER PRIMARY KEY,
    run_id   INTEGER NOT NULL,
    sender   TEXT,
    subject  TEXT,
    date     TEXT,
    is_read  INTEGER DEFAULT 0
);

-- Item-type cache. Many ESI endpoints return type_id not type_name;
-- we cache the lookup so we don't hit ESI for every row.
CREATE TABLE IF NOT EXISTS type_cache (
    type_id  INTEGER PRIMARY KEY,
    name     TEXT NOT NULL
);

-- Cached names for any ID we need to display: characters, corps, alliances.
CREATE TABLE IF NOT EXISTS entity_cache (
    entity_id   INTEGER NOT NULL,
    entity_kind TEXT NOT NULL,                -- 'character' | 'corporation' | 'alliance'
    name        TEXT NOT NULL,
    resolved_ts TEXT,
    PRIMARY KEY (entity_id, entity_kind)
);

-- Wormhole killmails. system_id is a system we're watching; the dashboard
-- shows recent kills per system.
CREATE TABLE IF NOT EXISTS wh_kill (
    kill_id               INTEGER PRIMARY KEY,
    system_id             INTEGER NOT NULL,
    kill_time             TEXT NOT NULL,
    victim_char_id        INTEGER,
    victim_corp_id        INTEGER,
    victim_alliance_id    INTEGER,
    victim_ship_name      TEXT,
    final_blow_char_id    INTEGER,
    final_blow_corp_id    INTEGER,
    final_blow_alliance_id INTEGER,
    final_blow_ship_name  TEXT,
    attacker_count        INTEGER,
    is_solo               INTEGER,
    is_awox               INTEGER,
    total_value           REAL,
    points                INTEGER,
    labels                TEXT
);
CREATE INDEX IF NOT EXISTS idx_wh_kill_time           ON wh_kill(kill_time);
CREATE INDEX IF NOT EXISTS idx_wh_kill_system         ON wh_kill(system_id);
CREATE INDEX IF NOT EXISTS idx_wh_kill_victim_corp    ON wh_kill(victim_corp_id);
CREATE INDEX IF NOT EXISTS idx_wh_kill_fb_corp        ON wh_kill(final_blow_corp_id);
CREATE INDEX IF NOT EXISTS idx_wh_kill_victim_char    ON wh_kill(victim_char_id);
CREATE INDEX IF NOT EXISTS idx_wh_kill_fb_char        ON wh_kill(final_blow_char_id);
CREATE INDEX IF NOT EXISTS idx_wh_kill_fb_alliance    ON wh_kill(final_blow_alliance_id);

-- Arbitrary key/value store for run state (last-run timestamps, system IDs, etc.)
CREATE TABLE IF NOT EXISTS meta (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL,
    updated TEXT
);
"""


def connect(db_path: Path | str, *, timeout: float = 10.0) -> sqlite3.Connection:
    """Open a connection, ensuring the schema is in place.

    The schema is created on first connect — no separate ``init`` step
    needed. The DB file and its parent directory are created if missing.
    """
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=timeout)
    conn.row_factory = sqlite3.Row
    # Foreign keys are per-connection; enable explicitly.
    conn.execute("PRAGMA foreign_keys = ON")
    # Schema bootstrap. Idempotent thanks to IF NOT EXISTS.
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Context manager that commits on success, rolls back on error."""
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


# ----- meta helpers (used by many scripts) -----

def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value, updated) VALUES (?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated",
        (key, value, _now()),
    )
    conn.commit()


def _now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
