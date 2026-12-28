"""Durable job state, pending paths and per-photo reports for one destination."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Generator, Iterator, Sequence
from contextlib import closing, contextmanager
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING

from .files import linked, scan

if TYPE_CHECKING:
    from ..ai.worker import Worker


@contextmanager
def connect(folder: Path, root: Path, *, create: bool) -> Generator[sqlite3.Connection, None, None]:
    """Open the queue for this source, refusing links or a missing job for control actions."""
    file = folder / "queue.sqlite"
    if linked(folder) or linked(file) or linked(folder / "worker.lock"):
        raise ValueError("Linked queue path")
    if not create and not file.is_file():
        raise ValueError("No existing collection")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(file, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        initialise(db, root)
        yield db


def initialise(db: sqlite3.Connection, root: Path) -> None:
    db.executescript("""
        CREATE TABLE IF NOT EXISTS job (id INTEGER PRIMARY KEY, root TEXT, state TEXT);
        CREATE TABLE IF NOT EXISTS queue (path TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS photos (
          path TEXT PRIMARY KEY, fingerprint TEXT, status TEXT, output TEXT,
          output_sig TEXT, report TEXT, choice TEXT);
    """)
    db.execute("INSERT OR IGNORE INTO job VALUES(1,?,'ready')", (str(root),))
    if db.execute("SELECT root FROM job").fetchone()[0] != str(root):
        raise ValueError("This destination belongs to a different source.")
    db.commit()


def state(db: sqlite3.Connection, value: str | None = None) -> str:
    if value:
        with db:
            db.execute("UPDATE job SET state=?", (value,))
    return db.execute("SELECT state FROM job").fetchone()[0]


def summary(db: sqlite3.Connection) -> dict[str, int]:
    return dict(db.execute("SELECT status,count(*) FROM photos GROUP BY status"))


def inventory(
    db: sqlite3.Connection, root: Path, worker: Worker, only: str | None
) -> Iterator[Path]:
    """Rebuild the queue from disk, then yield paths until cancellation or completion."""
    # Keep the pending list on disk. A restart reconciles it with the filesystem.
    with db:
        db.execute("DELETE FROM queue")
    files = scan(root)
    while checkpoint(db, worker):
        batch = list(islice(files, 512))
        if not batch:
            break
        with db:
            db.executemany(
                "INSERT INTO queue VALUES (?)",
                [(str(p),) for p in batch if not only or str(p) == only],
            )
    total = db.execute("SELECT count(*) FROM queue").fetchone()[0]
    print(json.dumps(dict(total=total)), flush=True)
    if only and not total:
        raise ValueError("Review input is no longer available")
    while checkpoint(db, worker):
        rows = db.execute("SELECT path FROM queue ORDER BY rowid LIMIT 128").fetchall()
        if not rows:
            break
        for row in rows:
            if not checkpoint(db, worker):
                return
            yield Path(row[0])


def checkpoint(db: sqlite3.Connection, worker: Worker) -> bool:
    """Release the GPU on pause and resume when another process updates job state."""
    current = state(db)
    while current == "paused":
        worker.close()
        time.sleep(0.3)
        current = state(db)
    return current == "running"


def control(db: sqlite3.Connection, action: str) -> dict[str, object]:
    """Apply a pause, resume or cancel request and return the current queue counts."""
    desired = {"pause": "paused", "resume": "running", "cancel": "cancelled"}
    if action in desired and state(db) in ("running", "paused"):
        state(db, desired[action])
    remaining = db.execute("SELECT count(*) FROM queue").fetchone()[0]
    return dict(state=state(db), queue=summary(db), remaining=remaining)


def prepare(db: sqlite3.Connection, recipe: str, choose: Sequence[str] | None) -> None:
    """Check the previous recipe before accepting any manual review choice."""
    previous = db.execute(
        "SELECT fingerprint FROM photos WHERE fingerprint IS NOT NULL LIMIT 1"
    ).fetchone()
    if previous and previous[0].split(":", 2)[-1] != recipe:
        raise ValueError(
            "Different processing settings. Use the previous mode/options or a fresh destination."
        )
    if choose:
        key, method = choose
        row = db.execute("SELECT * FROM photos WHERE path=? AND status='review'", (key,)).fetchone()
        if not row or method not in json.loads(row["report"])["scores"]:
            raise ValueError("Choose a review path and a listed method")
        with db:
            db.execute("UPDATE photos SET choice=? WHERE path=?", (method, key))


def photo(db: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM photos WHERE path=?", (key,)).fetchone()


def start_photo(db: sqlite3.Connection, key: str, fingerprint: str, choice: str | None) -> None:
    with db:
        db.execute(
            "INSERT OR REPLACE INTO photos VALUES(?,?,'running',NULL,NULL,'{}',?)",
            (key, fingerprint, choice),
        )


def skip(db: sqlite3.Connection, key: str) -> None:
    with db:
        db.execute("DELETE FROM queue WHERE path=?", (key,))


def finish_photo(
    db: sqlite3.Connection,
    key: str,
    fingerprint: str | None,
    status: str,
    output: str | None,
    output_sig: str | None,
    report: dict[str, object],
    choice: str | None,
) -> None:
    """Save the outcome and remove its pending path in a single transaction."""
    with db:
        db.execute("DELETE FROM queue WHERE path=?", (key,))
        db.execute(
            "INSERT OR REPLACE INTO photos VALUES(?,?,?,?,?,?,?)",
            (key, fingerprint, status, output, output_sig, json.dumps(report), choice),
        )


def finish(db: sqlite3.Connection) -> str:
    with db:
        db.execute("UPDATE job SET state='finished' WHERE state!='cancelled'")
    return state(db)


def reviews(db: sqlite3.Connection) -> sqlite3.Cursor:
    return db.execute("SELECT * FROM photos WHERE status='review' ORDER BY path")


def reports(db: sqlite3.Connection) -> Iterator[dict[str, object]]:
    for row in db.execute("SELECT * FROM photos ORDER BY path"):
        yield dict(
            path=row["path"],
            status=row["status"],
            output=row["output"],
            **json.loads(row["report"]),
        )
