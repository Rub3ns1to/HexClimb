"""Unit tests for explainable ML inference, counterfactual impacts, tilt analysis, and Expert System."""

from __future__ import annotations

import pytest

from backend.config import Settings
from backend.schemas import (
    ChampionStat,
    MatchSummary,
    PlayerMetrics,
    RankInfo,
    TargetRankOption,
)
from backend.services.ai_coach import generate_coach_plan
from backend.services.expert_system import build_expert_coach_plan
from backend.services.metrics_engine import (
    analyze_tilt_and_sessions,
    compare_against_benchmark,
    get_champion_archetype,
)
from backend.services.ml_predictor import is_ml_model_ready, predict_player_insights
from backend.services.montecarlo import run_comparative_montecarlo


def _build_matches_with_tilt() -> list[MatchSummary]:
    base_ts = 1764000000000
    outcomes = [True, True, False, False, False, False, True, False]
    matches: list[MatchSummary] = []
    for idx, win in enumerate(outcomes):
        matches.append(
            MatchSummary(
                match_id=f"TILT_{idx}",
                champion_name="MonkeyKing" if idx % 2 == 0 else "XinZhao",
                role="JUNGLE",
                win=win,
                kills=6 if win else 3,
                deaths=3 if win else 8,
                assists=8,
                cs=180,
                cs_per_min=6.1,
                vision_score=20.0,
                kill_participation=52.0,
                damage_dealt=16000,
                damage_per_min=520.0,
                game_duration_sec=1800,
                game_creation=base_ts + idx * 1_800_000,  # 30 min apart -> same session
                gold_per_min=390.0,
                control_wards=1,
                objective_damage=11500,
                turret_damage=1800,
                cs_at_10=56.0,
                time_dead_pct=12.0,
                epic_takedowns=2,
            )
        )
    return matches


def test_ml_inference_and_counterfactual_impacts() -> None:
    """Trained joblib artifacts predict equivalent Elo and positive WR gains for deficits."""
    assert is_ml_model_ready() is True

    current_rank = RankInfo(
        tier="GOLD",
        division="II",
        lp=50,
        wins=55,
        losses=50,
        winrate_pct=52.4,
        display_name="Oro II",
        absolute_lp=1450,
    )
    metrics = PlayerMetrics(
        games_analyzed=20,
        recent_winrate_pct=52.0,
        cs_per_min=5.8,
        deaths_per_game=7.2,
        vision_score=18.0,
        kill_participation=49.0,
        damage_per_min=520.0,
        avg_kda=2.1,
        gold_per_min=385.0,
        control_wards_per_game=1.1,
        objective_damage_per_game=11000.0,
        turret_damage_per_game=1900.0,
        cs_at_10=55.0,
        time_dead_pct=13.5,
        epic_takedowns_per_game=2.2,
    )
    radar, _ = compare_against_benchmark(metrics, "EMERALD", "JUNGLE")
    insights = predict_player_insights(
        metrics=metrics,
        role="JUNGLE",
        current_rank=current_rank,
        radar_comparisons=radar,
        matches=_build_matches_with_tilt(),
    )

    assert insights is not None
    assert insights.model_card.win_model_auc >= 0.5
    assert 0 <= insights.equivalent_lp <= 3500
    assert len(insights.metric_impacts) >= 2
    assert insights.combined_wr_gain_pct >= 0.0
    assert insights.tilt_analysis.longest_loss_streak == 4
    assert insights.tilt_analysis.tilt_risk == "alto"


def test_tilt_detector_groups_multiple_sessions() -> None:
    """Gaps larger than 90 minutes split ranked matches into separate sessions."""
    matches = _build_matches_with_tilt()
    matches[4] = matches[4].model_copy(
        update={"game_creation": matches[3].game_creation + 10_000_000}
    )
    for i in range(5, len(matches)):
        matches[i] = matches[i].model_copy(
            update={"game_creation": matches[4].game_creation + (i - 4) * 1_800_000}
        )
    tilt = analyze_tilt_and_sessions(matches)
    assert tilt.sessions_detected == 2


@pytest.mark.asyncio
async def test_expert_system_mode_uses_archetypes_and_costs_zero() -> None:
    """COACH_MODE=expert generates a complete plan using Data Dragon archetypes without OpenRouter."""
    arch = get_champion_archetype("MonkeyKing")
    assert arch["display_name"] == "Wukong"
    assert arch["primary_archetype"] == "Fighter"

    current_rank = RankInfo(
        tier="GOLD",
        division="II",
        lp=50,
        wins=55,
        losses=50,
        winrate_pct=52.4,
        display_name="Oro II",
        absolute_lp=1450,
    )
    target_rank = TargetRankOption(
        tier="EMERALD",
        division="IV",
        display_name="Esmeralda IV",
        absolute_lp=2000,
    )
    metrics = PlayerMetrics(
        games_analyzed=20,
        recent_winrate_pct=52.0,
        cs_per_min=5.8,
        deaths_per_game=7.0,
        vision_score=20.0,
        kill_participation=48.0,
        damage_per_min=530.0,
        avg_kda=2.1,
        control_wards_per_game=1.0,
        objective_damage_per_game=11000.0,
        cs_at_10=56.0,
        time_dead_pct=13.0,
        epic_takedowns_per_game=2.2,
    )
    champs = [
        ChampionStat(
            champion_name="Wukong",
            games=8,
            wins=6,
            losses=2,
            winrate_pct=75.0,
            avg_kda=3.2,
            avg_cs_per_min=6.5,
            avg_damage_per_min=610.0,
        ),
        ChampionStat(
            champion_name="Xin Zhao",
            games=4,
            wins=1,
            losses=3,
            winrate_pct=25.0,
            avg_kda=1.4,
            avg_cs_per_min=5.8,
            avg_damage_per_min=440.0,
        ),
    ]
    radar, gaps = compare_against_benchmark(metrics, "EMERALD", "JUNGLE")
    mc = run_comparative_montecarlo(1450, 2000, 0.524, 24, 21, 60, seed=42)
    insights = predict_player_insights(
        metrics=metrics,
        role="JUNGLE",
        current_rank=current_rank,
        radar_comparisons=radar,
        matches=_build_matches_with_tilt(),
    )

    plan = await generate_coach_plan(
        settings=Settings(coach_mode="expert", openrouter_api_key=""),
        is_demo=False,
        player_name="Rub3ns1to",
        tag_line="Nano",
        role="JUNGLE",
        current_rank=current_rank,
        target_rank=target_rank,
        deadline_days=60,
        recent_metrics=metrics,
        top_champions=champs,
        radar_comparisons=radar,
        priority_gaps=gaps,
        montecarlo=mc,
        ml_insights=insights,
    )

    assert plan.source == "expert_ml"
    assert len(plan.champion_tips) == 2
    assert plan.champion_tips[0].tip != plan.champion_tips[1].tip
    assert any("Control Wards" in item for item in plan.weekly_focus)
    assert build_expert_coach_plan(
        role="JUNGLE",
        current_rank=current_rank,
        target_rank=target_rank,
        deadline_days=60,
        recent_metrics=metrics,
        top_champions=champs,
        priority_gaps=gaps,
        montecarlo=mc,
        ml_insights=insights,
    ).source == "expert_ml"
