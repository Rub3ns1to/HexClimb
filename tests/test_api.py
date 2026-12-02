"""Integration tests for FastAPI endpoints using Demo Mode and isolated SQLite cache."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.config import get_settings
from backend.main import create_app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """Provide a TestClient configured with an isolated temporary SQLite file and empty keys."""
    monkeypatch.setenv("SQLITE_DB_PATH", str(tmp_path / "api_test_cache.db"))
    monkeypatch.setenv("RIOT_API_KEY", "")
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    monkeypatch.setenv("APP_PORT", "8001")
    get_settings.cache_clear()

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client

    get_settings.cache_clear()


def test_root_and_health_endpoints(client: TestClient) -> None:
    """Root serves HTML SPA with HexClimb assets and /api/health reports port 8001."""
    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "HexClimb" in root_resp.text

    js_resp = client.get("/static/js/app.js")
    assert js_resp.status_code == 200

    logo_resp = client.get("/static/img/logo.svg")
    assert logo_resp.status_code == 200
    assert "<svg" in logo_resp.text

    fav_resp = client.get("/static/img/favicon.svg")
    assert fav_resp.status_code == 200
    assert "<svg" in fav_resp.text

    ico_resp = client.get("/favicon.ico")
    assert ico_resp.status_code == 200
    assert "<svg" in ico_resp.text

    health = client.get("/api/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["app_port"] == 8001
    assert body["coach_mode"] == "expert"
    assert body["ml_model_ready"] is True
    assert body["riot_api_configured"] is False
    assert body["openrouter_configured"] is False


def test_metadata_and_demo_profile(client: TestClient) -> None:
    """Demo endpoint loads GOLD II player with 20 matches and only higher target ranks."""
    meta_resp = client.get("/api/metadata")
    assert meta_resp.status_code == 200
    meta = meta_resp.json()
    assert any(r["code"] == "EUW1" for r in meta["regions"])

    demo_resp = client.get("/api/demo")
    assert demo_resp.status_code == 200
    demo = demo_resp.json()
    assert demo["is_demo"] is True
    assert demo["game_name"] == "KairoEUW"
    assert demo["current_rank"]["tier"] == "GOLD"
    assert demo["detected_role"] == "MIDDLE"
    assert demo["recent_metrics"]["games_analyzed"] == 20
    assert all(
        opt["absolute_lp"] > demo["current_rank"]["absolute_lp"]
        for opt in demo["available_targets"]
    )


def test_analyze_demo_player_end_to_end(client: TestClient) -> None:
    """Analyzing Demo player produces 1,000 Monte Carlo sims, 5 radar axes, and Coach plan."""
    demo = client.get("/api/demo").json()

    resp = client.post(
        "/api/analyze",
        json={
            "puuid": demo["puuid"],
            "region": demo["region"],
            "is_demo": True,
            "role": "MIDDLE",
            "target_tier": "EMERALD",
            "target_division": "IV",
            "timeframe_value": 8,
            "timeframe_unit": "weeks",
        },
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["role"] == "MIDDLE"
    assert data["deadline_days"] == 56
    assert len(data["radar_comparisons"]) == 5
    assert data["montecarlo"]["current_scenario"]["simulations"] == 1000
    assert data["montecarlo"]["improved_scenario"]["simulations"] == 1000
    assert data["montecarlo"]["improved_scenario"]["winrate_pct"] > data["montecarlo"]["current_scenario"]["winrate_pct"]
    assert data["ml_insights"] is not None
    assert data["ml_insights"]["model_card"]["win_model_auc"] >= 0.5
    assert data["coach_plan"]["source"] == "expert_ml"
    assert len(data["coach_plan"]["priority_gaps"]) >= 2


def test_analyze_rejects_non_higher_target_rank(client: TestClient) -> None:
    """Selecting a target rank equal or below current rank returns HTTP 400."""
    demo = client.get("/api/demo").json()
    resp = client.post(
        "/api/analyze",
        json={
            "puuid": demo["puuid"],
            "region": demo["region"],
            "is_demo": True,
            "role": "MIDDLE",
            "target_tier": "SILVER",
            "target_division": "I",
            "timeframe_value": 4,
            "timeframe_unit": "weeks",
        },
    )
    assert resp.status_code == 400


def test_lookup_without_riot_key_returns_401(client: TestClient) -> None:
    """Lookup fails gracefully with RIOT_KEY_INVALID when RIOT_API_KEY is unset."""
    resp = client.post(
        "/api/player/lookup",
        json={"game_name": "Faker", "tag_line": "KR1", "region": "KR"},
    )
    assert resp.status_code == 401
    assert resp.json()["code"] == "RIOT_KEY_INVALID"
