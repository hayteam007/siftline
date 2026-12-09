"""SQLite-backed store so dedupe survives restarts."""
from __future__ import annotations

import sqlite3
import time
from typing import Iterable, Optional

from .base import SeenStore

_SCHEMA = """
CREATE TABLE IF NOT EXISTS seen (
    fingerprint TEXT PRIMARY KEY,
    first_seen  REAL NOT NULL
)
"""


class SqliteSeenStore(SeenStore):
    def __init__(self, path: str = ":memory:", clock=time.time) -> None:
        self._conn = sqlite3.connect(path)
        self._clock = clock
        with self._conn:
            self._conn.execute(_SCHEMA)

    def has(self, fingerprint: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM seen WHERE fingerprint = ?", (fingerprint,)
        ).fetchone()
        return row is not None

    def add_many(self, fingerprints: Iterable[str]) -> None:
        now = self._clock()
        with self._conn:
            self._conn.executemany(
                "INSERT OR IGNORE INTO seen (fingerprint, first_seen) VALUES (?, ?)",
                [(fp, now) for fp in fingerprints],
            )

    def prune(self, older_than_seconds: float) -> int:
        """Forget fingerprints first seen more than ``older_than_seconds`` ago."""
        cutoff = self._clock() - older_than_seconds
        with self._conn:
            cur = self._conn.execute("DELETE FROM seen WHERE first_seen < ?", (cutoff,))
        return cur.rowcount

    def __len__(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM seen").fetchone()[0]

    def close(self) -> None:
        self._conn.close()
