"""SQLite cache layer for Riot API responses and immutable match histories."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any


class CacheDB:
    """Lightweight SQLite cache separating TTL-bounded profile data from permanent match records."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self) -> None:
        """Create cache tables and configure WAL journaling."""
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kv_cache (
                    cache_key TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS matches_cache (
                    match_id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.commit()
        finally:
            conn.close()

    def get_kv(self, cache_key: str, ttl_seconds: int) -> Any | None:
        """Fetch a cached JSON payload if it exists and has not exceeded ttl_seconds."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT payload, updated_at FROM kv_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if row is None:
                return None
            age = time.time() - float(row["updated_at"])
            if ttl_seconds >= 0 and age > ttl_seconds:
                conn.execute("DELETE FROM kv_cache WHERE cache_key = ?", (cache_key,))
                conn.commit()
                return None
            return json.loads(row["payload"])
        finally:
            conn.close()

    def set_kv(self, cache_key: str, value: Any) -> None:
        """Store or overwrite a JSON payload in kv_cache."""
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO kv_cache (cache_key, payload, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    payload = excluded.payload,
                    updated_at = excluded.updated_at
                """,
                (cache_key, json.dumps(value, ensure_ascii=False), time.time()),
            )
            conn.commit()
        finally:
            conn.close()

    def get_match(self, match_id: str) -> dict[str, Any] | None:
        """Retrieve an immutable normalized match summary by match_id."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT payload FROM matches_cache WHERE match_id = ?",
                (match_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["payload"])
        finally:
            conn.close()

    def set_match(self, match_id: str, value: dict[str, Any]) -> None:
        """Persist a normalized match summary permanently."""
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO matches_cache (match_id, payload, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(match_id) DO UPDATE SET
                    payload = excluded.payload
                """,
                (match_id, json.dumps(value, ensure_ascii=False), time.time()),
            )
            conn.commit()
        finally:
            conn.close()

    def get_stats(self) -> dict[str, int]:
        """Return entry counts for operational health reporting."""
        if not self.db_path.exists():
            return {"kv_entries": 0, "cached_matches": 0}
        conn = self._connect()
        try:
            kv_count = conn.execute("SELECT COUNT(*) FROM kv_cache").fetchone()[0]
            match_count = conn.execute("SELECT COUNT(*) FROM matches_cache").fetchone()[0]
            return {
                "kv_entries": int(kv_count),
                "cached_matches": int(match_count),
            }
        except sqlite3.Error:
            return {"kv_entries": 0, "cached_matches": 0}
        finally:
            conn.close()
