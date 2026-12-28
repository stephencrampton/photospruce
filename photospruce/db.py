"""SQLite storage for local run history. Collection queues live in orchestration.queue."""

import json
import os
import sqlite3

from .config import data_directory


def connect() -> sqlite3.Connection:
    """Open or initialize the local metrics database. The caller owns the connection."""
    folder = data_directory()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "metrics.sqlite", timeout=2)
    db.row_factory = sqlite3.Row
    try:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value BLOB);
        CREATE TABLE IF NOT EXISTS runs(
          id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, version TEXT, system TEXT,
          mode TEXT, logging TEXT, hardware TEXT, status TEXT, wall REAL, totals TEXT);
        CREATE TABLE IF NOT EXISTS observations(
          run INTEGER, ordinal INTEGER, image TEXT, status TEXT, method TEXT,
          detail TEXT, stages TEXT, PRIMARY KEY(run,ordinal));
        """)
        with db:
            db.execute("INSERT OR IGNORE INTO settings VALUES('salt',?)", (os.urandom(32),))
        return db
    except Exception:
        db.close()
        raise


def start_run(
    db: sqlite3.Connection, started: str, release: str, system: str, mode: str, level: str
) -> tuple[int, bytes]:
    """Create a run and return its ID and the installation's private image salt."""
    salt = db.execute("SELECT value FROM settings WHERE key='salt'").fetchone()[0]
    with db:
        row = db.execute(
            "INSERT INTO runs(started,version,system,mode,logging,status) VALUES(?,?,?,?,?,?)",
            (started, release, system, mode, level, "running"),
        )
    if row.lastrowid is None:
        raise sqlite3.DatabaseError("Missing run ID after insert")
    return row.lastrowid, salt


def save_observations(db: sqlite3.Connection, rows: list[tuple]) -> None:
    """Commit a batch of sanitized photo measurements together."""
    with db:
        db.executemany("INSERT INTO observations VALUES(?,?,?,?,?,?,?)", rows)


def finish_run(
    db: sqlite3.Connection,
    run_id: int,
    status: str,
    hardware: dict[str, object],
    wall: float,
    totals: dict[str, float],
) -> None:
    with db:
        db.execute(
            "UPDATE runs SET status=?,hardware=?,wall=?,totals=? WHERE id=?",
            (status, json.dumps(hardware), wall, json.dumps(totals), run_id),
        )


def history(db: sqlite3.Connection) -> sqlite3.Cursor:
    return db.execute(
        "SELECT id,started,version,mode,status,round(wall,3) FROM runs ORDER BY id DESC"
    )


def clear(db: sqlite3.Connection) -> None:
    """Remove observations, run history and the salt used to match images."""
    with db:
        db.execute("DELETE FROM observations")
        db.execute("DELETE FROM runs")
        db.execute("DELETE FROM settings")


def observations(db: sqlite3.Connection, run: int) -> sqlite3.Cursor:
    return db.execute("SELECT * FROM observations WHERE run=? ORDER BY ordinal", (run,))


def load_run(db: sqlite3.Connection, run: int | None) -> sqlite3.Row:
    """Look up a run by ID, defaulting to the last completed run."""
    if run is None:
        row = db.execute(
            "SELECT * FROM runs WHERE status='finished' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    else:
        row = db.execute("SELECT * FROM runs WHERE id=?", (run,)).fetchone()
    if not row:
        raise ValueError("No matching run")
    return row
