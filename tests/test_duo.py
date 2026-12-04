"""Tests for DuoQ synergy detection, 1vs1 comparator, joint Monte Carlo, and Duo API routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.config import get_settings
from backend.main import create_app
from backend.schemas import MatchSummary, PlayerMetrics, RankInfo
from backend.services.duo_engine import (
    analyze_shared_matches,
    check_duo_eligibility,
    find_shared_match_pairs,
)
from backend.services.metrics_engine import compare_against_benchmark
from backend.services.riot_client import parse_all_match_summaries


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient backed by isolated temporary SQLite cache and empty Riot/OpenRouter keys."""
    monkeypatch.setenv("SQLITE_DB_PATH", str(tmp_path / "duo_test_cache.db"))
    monkeypatch.setenv("RIOT_API_KEY", "")
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    monkeypatch.setenv("APP_PORT", "8001")
    get_settings.cache_clear()

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client

    get_settings.cache_clear()


def _make_rank(tier: str, division: str | None = "II", lp: int = 50, abs_lp: int = 1450) -> RankInfo:
    return RankInfo(
        tier=tier,  # type: ignore[arg-type]
        division=division,
        lp=lp,
        wins=40,
        losses=36,
        winrate_pct=52.6,
        display_name=f"{tier.title()} {division or ''}".strip(),
        absolute_lp=abs_lp,
    )


def _make_match(match_id: str, team_id: int, win: bool, role: str = "MIDDLE") -> MatchSummary:
    return MatchSummary(
        match_id=match_id,
        team_id=team_id,
        champion_name="Orianna" if role == "MIDDLE" else "JarvanIV",
        role=role,  # type: ignore[arg-type]
        win=win,
        kills=6,
        deaths=3,
        assists=9,
        cs=190,
        cs_per_min=6.3,
        vision_score=22.0,
        kill_participation=62.0,
        damage_dealt=18000,
        damage_per_min=600.0,
        game_duration_sec=1800,
        game_creation=1763990000000,
    )


def test_duo_demo_and_analyze_end_to_end(client: TestClient) -> None:
    """GET /api/duo/demo and POST /api/duo/analyze run full DuoQ analytics end-to-end."""
    demo_resp = client.get("/api/duo/demo")
    assert demo_resp.status_code == 200
    summary = demo_resp.json()

    assert summary["is_demo"] is True
    assert summary["duo_eligible"] is True
    assert summary["shared_games_preview"] == 12
    assert summary["player_a"]["game_name"] == "KairoEUW"
    assert summary["player_b"]["game_name"] == "VexenEUW"
    assert all(
        opt["absolute_lp"] > max(
            summary["player_a"]["current_rank"]["absolute_lp"],
            summary["player_b"]["current_rank"]["absolute_lp"],
        )
        for opt in summary["common_available_targets"]
    )

    analyze_resp = client.post(
        "/api/duo/analyze",
        json={
            "puuid_a": summary["player_a"]["puuid"],
            "region_a": "EUW1",
            "role_a": "MIDDLE",
            "puuid_b": summary["player_b"]["puuid"],
            "region_b": "EUW1",
            "role_b": "JUNGLE",
            "is_demo": True,
            "target_tier": "EMERALD",
            "target_division": "IV",
            "timeframe_value": 8,
            "timeframe_unit": "weeks",
        },
    )
    assert analyze_resp.status_code == 200
    data = analyze_resp.json()

    synergy = data["synergy"]
    assert synergy["synergy_basis"] == "empirical"
    assert synergy["shared_games"] == 12
    assert synergy["shared_wins"] == 8
    assert synergy["shared_losses"] == 4
    assert synergy["shared_winrate_pct"] == 66.7
    assert synergy["player_a_duo_lift_pct"] > 0.0
    assert synergy["player_b_duo_lift_pct"] > 0.0
    assert len(synergy["best_combos"]) >= 1
    assert len(data["head_to_head"]) == 10
    assert data["montecarlo"]["duo_wr_source"] == "bayesiano_partidas_juntos"
    assert data["montecarlo"]["duo_comparison"]["current_scenario"]["simulations"] == 1000
    assert data["player_a"]["ml_insights"] is not None
    assert data["player_b"]["ml_insights"] is not None
    assert data["coach_plan"]["source"] == "expert_ml"
    assert len(data["coach_plan"]["duo_rules"]) == 4


def test_zero_shared_matches_falls_back_to_1v1_potential() -> None:
    """When two players share 0 match_ids, synergy switches cleanly to potential 1vs1 mode."""
    metrics = PlayerMetrics(
        games_analyzed=10,
        recent_winrate_pct=50.0,
        cs_per_min=6.2,
        deaths_per_game=4.8,
        vision_score=22.0,
        kill_participation=58.0,
        damage_per_min=575.0,
        avg_kda=3.1,
    )
    rank_a = _make_rank("GOLD", "II", 50, 1450)
    rank_b = _make_rank("PLATINUM", "IV", 20, 1620)
    radar_a, _ = compare_against_benchmark(metrics, "EMERALD", "BOTTOM")
    radar_b, _ = compare_against_benchmark(metrics, "EMERALD", "UTILITY")

    matches_a = [_make_match(f"EUW_A_{i}", 100, i % 2 == 0, "BOTTOM") for i in range(6)]
    matches_b = [_make_match(f"EUW_B_{i}", 100, i % 2 == 0, "UTILITY") for i in range(6)]

    synergy = analyze_shared_matches(
        matches_a,
        matches_b,
        "BOTTOM",
        "UTILITY",
        rank_a,
        rank_b,
        radar_a,
        radar_b,
    )
    assert synergy.synergy_basis == "potential"
    assert synergy.shared_games == 0
    assert synergy.shared_winrate_pct is None
    assert synergy.player_a_solo_games == 6
    assert synergy.player_b_solo_games == 6
    assert 20 <= synergy.synergy_score <= 92


def test_opposite_team_matches_are_excluded_from_duo() -> None:
    """A shared match_id where players faced each other (team 100 vs 200) is not DuoQ."""
    m_a = [
        _make_match("EUW_SAME_TEAM", team_id=100, win=True, role="MIDDLE"),
        _make_match("EUW_ENEMY_TEAM", team_id=100, win=True, role="MIDDLE"),
    ]
    m_b = [
        _make_match("EUW_SAME_TEAM", team_id=100, win=True, role="JUNGLE"),
        _make_match("EUW_ENEMY_TEAM", team_id=200, win=False, role="JUNGLE"),
    ]
    pairs = find_shared_match_pairs(m_a, m_b)
    assert len(pairs) == 1
    assert pairs[0][0].match_id == "EUW_SAME_TEAM"


def test_duo_eligibility_rules() -> None:
    """Riot Solo/Duo rank & cross-region eligibility constraints are enforced accurately."""
    gold = _make_rank("GOLD", "II", 50, 1450)
    plat = _make_rank("PLATINUM", "III", 40, 1740)
    bronze = _make_rank("BRONZE", "I", 20, 720)
    diamond = _make_rank("DIAMOND", "IV", 10, 2410)
    master = _make_rank("MASTER", None, 120, 2920)

    assert check_duo_eligibility(gold, plat, "EUW1", "EUW1")[0] is True
    assert check_duo_eligibility(gold, plat, "EUW1", "NA1")[0] is False
    assert check_duo_eligibility(bronze, diamond, "EUW1", "EUW1")[0] is False
    assert check_duo_eligibility(diamond, master, "EUW1", "EUW1")[0] is False


def test_duo_error_responses(client: TestClient) -> None:
    """Duo lookup without Riot key returns 401 and invalid target rank returns 400."""
    lookup_resp = client.post(
        "/api/duo/lookup",
        json={
            "player_a": {"game_name": "KairoEUW", "tag_line": "EUW", "region": "EUW1"},
            "player_b": {"game_name": "VexenEUW", "tag_line": "EUW", "region": "EUW1"},
        },
    )
    assert lookup_resp.status_code == 401
    assert lookup_resp.json()["code"] == "RIOT_KEY_INVALID"

    summary = client.get("/api/duo/demo").json()
    bad_target_resp = client.post(
        "/api/duo/analyze",
        json={
            "puuid_a": summary["player_a"]["puuid"],
            "region_a": "EUW1",
            "role_a": "MIDDLE",
            "puuid_b": summary["player_b"]["puuid"],
            "region_b": "EUW1",
            "role_b": "JUNGLE",
            "is_demo": True,
            "target_tier": "GOLD",
            "target_division": "II",
            "timeframe_value": 4,
            "timeframe_unit": "weeks",
        },
    )
    assert bad_target_resp.status_code == 400


def test_parse_all_match_summaries_preserves_team_id() -> None:
    """parse_all_match_summaries caches every participant with team_id for Duo match sharing."""
    raw_match = {
        "metadata": {"matchId": "EUW1_MULTI_1"},
        "info": {
            "gameDuration": 1800,
            "gameCreation": 1763990000000,
            "participants": [
                {
                    "puuid": "p-a",
                    "teamId": 100,
                    "championName": "Orianna",
                    "teamPosition": "MIDDLE",
                    "win": True,
                    "kills": 8,
                    "deaths": 2,
                    "assists": 10,
                    "totalMinionsKilled": 180,
                    "neutralMinionsKilled": 12,
                    "visionScore": 20,
                    "totalDamageDealtToChampions": 22000,
                    "goldEarned": 13000,
                },
                {
                    "puuid": "p-b",
                    "teamId": 200,
                    "championName": "JarvanIV",
                    "teamPosition": "JUNGLE",
                    "win": False,
                    "kills": 3,
                    "deaths": 6,
                    "assists": 7,
                    "totalMinionsKilled": 25,
                    "neutralMinionsKilled": 135,
                    "visionScore": 24,
                    "totalDamageDealtToChampions": 12000,
                    "goldEarned": 9800,
                },
            ],
        },
    }
    parsed = parse_all_match_summaries(raw_match)
    assert set(parsed.keys()) == {"p-a", "p-b"}
    assert parsed["p-a"]["team_id"] == 100
    assert parsed["p-b"]["team_id"] == 200
