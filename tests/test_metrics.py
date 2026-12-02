"""Unit tests for match filtering, role detection, metrics, and inverse deaths polarity."""

from __future__ import annotations

from backend.schemas import MatchSummary, PlayerMetrics
from backend.services.metrics_engine import (
    compare_against_benchmark,
    compute_champion_stats,
    compute_player_metrics,
    detect_primary_role,
    filter_valid_matches,
    format_champion_name,
)


def _sample_match(
    match_id: str,
    *,
    role: str = "MIDDLE",
    duration: int = 1800,
    is_remake: bool = False,
    cs_per_min: float = 7.0,
    deaths: int = 5,
    vision_score: float = 20.0,
    kp: float = 60.0,
    dpm: float = 650.0,
    win: bool = True,
) -> dict:
    return {
        "match_id": match_id,
        "champion_name": "Orianna",
        "role": role,
        "win": win,
        "kills": 7,
        "deaths": deaths,
        "assists": 8,
        "cs": int(cs_per_min * (duration / 60)),
        "cs_per_min": cs_per_min,
        "vision_score": vision_score,
        "kill_participation": kp,
        "damage_dealt": int(dpm * (duration / 60)),
        "damage_per_min": dpm,
        "game_duration_sec": duration,
        "game_creation": 1763900000000,
        "is_remake": is_remake,
    }


def test_filter_remakes_and_detect_role() -> None:
    """Remakes (< 300s or flagged) are discarded before role detection and averages."""
    raw = [
        _sample_match("M1", role="TOP", duration=180, is_remake=True, cs_per_min=1.0),
        _sample_match("M2", role="MIDDLE", duration=1800, cs_per_min=7.2),
        _sample_match("M3", role="MIDDLE", duration=1900, cs_per_min=6.8),
        _sample_match("M4", role="TOP", duration=1700, cs_per_min=6.0),
    ]

    valid = filter_valid_matches(raw, limit=20)
    assert len(valid) == 3
    assert all(m.match_id != "M1" for m in valid)

    primary_role, counts = detect_primary_role(valid)
    assert primary_role == "MIDDLE"
    assert counts["MIDDLE"] == 2
    assert counts["TOP"] == 1

    metrics = compute_player_metrics(valid)
    assert metrics.games_analyzed == 3
    assert metrics.cs_per_min == round((7.2 + 6.8 + 6.0) / 3, 2)


def test_deaths_polarity_is_inverted_on_radar() -> None:
    """Fewer deaths than benchmark must yield positive gap_pct and radar score > 100."""
    # Platinum MIDDLE benchmark deaths_per_game = 5.2
    low_death_metrics = PlayerMetrics(
        games_analyzed=20,
        recent_winrate_pct=55.0,
        cs_per_min=7.1,
        deaths_per_game=3.5,
        vision_score=20.5,
        kill_participation=56.5,
        damage_per_min=670.0,
        avg_kda=4.2,
    )
    comparisons_low, _ = compare_against_benchmark(low_death_metrics, "PLATINUM", "MIDDLE")
    deaths_low = next(c for c in comparisons_low if c.metric_key == "deaths_per_game")
    assert deaths_low.gap_pct > 0
    assert deaths_low.radar_player_score > 100.0
    assert deaths_low.status == "above"

    high_death_metrics = low_death_metrics.model_copy(update={"deaths_per_game": 8.0})
    comparisons_high, _ = compare_against_benchmark(high_death_metrics, "PLATINUM", "MIDDLE")
    deaths_high = next(c for c in comparisons_high if c.metric_key == "deaths_per_game")
    assert deaths_high.gap_pct < 0
    assert deaths_high.radar_player_score < 100.0
    assert deaths_high.status == "below"


def test_utility_support_excludes_cs_from_priority_gaps() -> None:
    """Supports should receive vision/deaths/KP gaps instead of CS/min warnings."""
    support_metrics = PlayerMetrics(
        games_analyzed=20,
        recent_winrate_pct=50.0,
        cs_per_min=0.9,
        deaths_per_game=7.2,
        vision_score=34.0,
        kill_participation=52.0,
        damage_per_min=310.0,
        avg_kda=2.5,
    )
    _, priority_gaps = compare_against_benchmark(support_metrics, "EMERALD", "UTILITY")
    gap_keys = [g.metric_key for g in priority_gaps]
    assert "cs_per_min" not in gap_keys
    assert "vision_score" in gap_keys
    assert "deaths_per_game" in gap_keys


def test_format_champion_name_and_stats_aggregation() -> None:
    """Internal Riot champion identifiers map cleanly to human-readable display names."""
    assert format_champion_name("MonkeyKing") == "Wukong"
    assert format_champion_name("XinZhao") == "Xin Zhao"
    assert format_champion_name("KhaZix") == "Kha'Zix"
    assert format_champion_name("LeeSin") == "Lee Sin"
    assert format_champion_name("MasterYi") in ("Maestro Yi", "Master Yi")

    matches = [
        MatchSummary(
            match_id="M10",
            champion_name="MonkeyKing",
            role="JUNGLE",
            win=True,
            kills=8,
            deaths=3,
            assists=9,
            cs=190,
            cs_per_min=6.8,
            vision_score=22.0,
            kill_participation=62.0,
            damage_dealt=18000,
            damage_per_min=640.0,
            game_duration_sec=1680,
        ),
        MatchSummary(
            match_id="M11",
            champion_name="XinZhao",
            role="JUNGLE",
            win=False,
            kills=3,
            deaths=6,
            assists=3,
            cs=175,
            cs_per_min=6.2,
            vision_score=19.0,
            kill_participation=50.0,
            damage_dealt=12000,
            damage_per_min=407.3,
            game_duration_sec=1770,
        ),
    ]
    champ_stats = compute_champion_stats(matches)
    names = {c.champion_name for c in champ_stats}
    assert names == {"Wukong", "Xin Zhao"}
