"""SQLite helpers for the webhook service.

Every function opens its OWN short-lived connection. SQLite connections
should not be shared between threads, and FastAPI runs normal (non-async)
route functions in a thread pool.
"""

import json
import sqlite3
import time
from contextlib import closing

STATUSES = ("pending", "delivered", "failed")


def get_conn(db_path):
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    # WAL lets readers and a writer work at the same time.
    conn.execute("PRAGMA journal_mode=WAL")
    # If another connection holds the write lock, wait up to 5 s instead of
    # failing straight away with "database is locked".
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_db(db_path):
    with closing(get_conn(db_path)) as conn:
        with conn:  # commits on success
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id              TEXT PRIMARY KEY,          -- the idempotency key
                    type            TEXT NOT NULL,
                    payload         TEXT NOT NULL,             -- JSON text
                    status          TEXT NOT NULL DEFAULT 'pending'
                                    CHECK (status IN ('pending', 'delivered', 'failed')),
                    attempts        INTEGER NOT NULL DEFAULT 0,
                    last_error      TEXT,
                    next_attempt_at REAL NOT NULL,             -- unix time; survives restarts
                    created_at      REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_due "
                "ON events (status, next_attempt_at)"
            )


def insert_event(db_path, event_id, event_type, payload):
    """Store a new event. Returns True if it was new, False if it already existed.

    PRIMARY KEY + INSERT OR IGNORE makes the database decide, atomically,
    who wins when two identical requests arrive together. There is NO
    "check first, then insert" step, so there is no race.
    """
    now = time.time()
    with closing(get_conn(db_path)) as conn:
        with conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO events "
                "(id, type, payload, status, attempts, next_attempt_at, created_at) "
                "VALUES (?, ?, ?, 'pending', 0, ?, ?)",
                (event_id, event_type, json.dumps(payload), now, now),
            )
            return cursor.rowcount == 1  # 1 = inserted, 0 = ignored (duplicate)


def get_event(db_path, event_id):
    with closing(get_conn(db_path)) as conn:
        row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "type": row["type"],
        "payload": json.loads(row["payload"]),
        "status": row["status"],
        "attempts": row["attempts"],
        "last_error": row["last_error"],
        "next_attempt_at": row["next_attempt_at"],
        "created_at": row["created_at"],
    }


def get_stats(db_path):
    # Start with zeros so all three statuses are always present.
    stats = {status: 0 for status in STATUSES}
    with closing(get_conn(db_path)) as conn:
        rows = conn.execute("SELECT status, COUNT(*) AS n FROM events GROUP BY status")
        for row in rows:
            stats[row["status"]] = row["n"]
    return stats


def get_due_events(db_path, now, limit=20):
    """Pending events whose next_attempt_at has arrived."""
    with closing(get_conn(db_path)) as conn:
        rows = conn.execute(
            "SELECT id, type, payload, attempts FROM events "
            "WHERE status = 'pending' AND next_attempt_at <= ? "
            "ORDER BY next_attempt_at LIMIT ?",
            (now, limit),
        ).fetchall()
    return [
        {
            "id": row["id"],
            "type": row["type"],
            "payload": json.loads(row["payload"]),
            "attempts": row["attempts"],
        }
        for row in rows
    ]


def mark_delivered(db_path, event_id, attempts):
    with closing(get_conn(db_path)) as conn:
        with conn:
            conn.execute(
                "UPDATE events SET status = 'delivered', attempts = ?, last_error = NULL "
                "WHERE id = ?",
                (attempts, event_id),
            )


def mark_retry(db_path, event_id, attempts, error, next_attempt_at):
    """Failed, but we still have attempts left: stay pending, try again later."""
    with closing(get_conn(db_path)) as conn:
        with conn:
            conn.execute(
                "UPDATE events SET attempts = ?, last_error = ?, next_attempt_at = ? "
                "WHERE id = ?",
                (attempts, error, next_attempt_at, event_id),
            )


def mark_failed(db_path, event_id, attempts, error):
    """Out of attempts: give up for good."""
    with closing(get_conn(db_path)) as conn:
        with conn:
            conn.execute(
                "UPDATE events SET status = 'failed', attempts = ?, last_error = ? "
                "WHERE id = ?",
                (attempts, error, event_id),
            )
