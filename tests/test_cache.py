"""Unit tests for SQLite cache TTL expiration and permanent match storage."""

from __future__ import annotations

import sqlite3
import time

from backend.services.cache_db import CacheDB


def test_sqlite_cache_permanent_matches_and_ttl_kv(tmp_path) -> None:
    """Matches persist permanently while kv entries respect TTL expiration."""
    db_file = tmp_path / "cache_test.db"
    cache = CacheDB(db_file)
    cache.init_db()

    sample_match = {"match_id": "EUW1_999", "champion_name": "Ahri", "win": True}
    cache.set_match("EUW1_999:puuid-1", sample_match)
    assert cache.get_match("EUW1_999:puuid-1") == sample_match

    cache.set_kv("player_bundle:EUW1:puuid-1", {"game_name": "KairoEUW"})
    assert cache.get_kv("player_bundle:EUW1:puuid-1", ttl_seconds=60) == {"game_name": "KairoEUW"}

    # Simulate an aged entry directly in SQLite to avoid flaky sleeps
    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute(
            "UPDATE kv_cache SET updated_at = ? WHERE cache_key = ?",
            (time.time() - 1200, "player_bundle:EUW1:puuid-1"),
        )
        conn.commit()
    finally:
        conn.close()

    assert cache.get_kv("player_bundle:EUW1:puuid-1", ttl_seconds=300) is None
    # Match record remains unaffected
    assert cache.get_match("EUW1_999:puuid-1") == sample_match

    stats = cache.get_stats()
    assert stats["cached_matches"] == 1
    assert stats["kv_entries"] == 0
