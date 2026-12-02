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
from backend.services.ml_predictor import (
    clear_ml_cache,
    is_ml_model_ready,
    predict_player_insights,
)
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


def test_jungle_profile_regression_no_saturation_or_bad_anchor() -> None:
    """Real Jungle profile produces non-saturated ML counterfactuals and sane Expert tips."""
    clear_ml_cache()
    current_rank = RankInfo(
        tier="GOLD",
        division="II",
        lp=50,
        wins=53,
        losses=47,
        winrate_pct=53.2,
        display_name="Oro II",
        absolute_lp=1450,
    )
    target_rank = TargetRankOption(
        tier="PLATINUM",
        division="IV",
        display_name="Platino IV",
        absolute_lp=1600,
    )
    metrics = PlayerMetrics(
        games_analyzed=20,
        recent_winrate_pct=53.2,
        cs_per_min=6.1,
        deaths_per_game=7.0,
        vision_score=38.2,
        kill_participation=44.3,
        damage_per_min=556.2,
        avg_kda=2.1,
        gold_per_min=395.0,
        control_wards_per_game=6.95,
        objective_damage_per_game=26490.0,
        turret_damage_per_game=1600.0,
        cs_at_10=62.6,
        time_dead_pct=11.6,
        epic_takedowns_per_game=3.1,
    )
    champs = [
        ChampionStat(
            champion_name="Wukong",
            games=7,
            wins=5,
            losses=2,
            winrate_pct=71.4,
            avg_kda=3.09,
            avg_cs_per_min=6.4,
            avg_damage_per_min=600.0,
        ),
        ChampionStat(
            champion_name="Xin Zhao",
            games=3,
            wins=1,
            losses=2,
            winrate_pct=33.3,
            avg_kda=1.0,
            avg_cs_per_min=5.8,
            avg_damage_per_min=490.0,
        ),
        ChampionStat(
            champion_name="Malphite",
            games=2,
            wins=0,
            losses=2,
            winrate_pct=0.0,
            avg_kda=1.2,
            avg_cs_per_min=5.5,
            avg_damage_per_min=430.0,
        ),
        ChampionStat(
            champion_name="Alistar",
            games=1,
            wins=1,
            losses=0,
            winrate_pct=100.0,
            avg_kda=4.0,
            avg_cs_per_min=1.2,
            avg_damage_per_min=260.0,
        ),
    ]

    radar, gaps = compare_against_benchmark(metrics, "PLATINUM", "JUNGLE")
    insights = predict_player_insights(
        metrics=metrics,
        role="JUNGLE",
        current_rank=current_rank,
        radar_comparisons=radar,
        matches=_build_matches_with_tilt(),
    )
    assert insights is not None
    assert 30.0 <= insights.predicted_winrate_pct <= 70.0
    assert insights.metric_impacts
    assert all(imp.estimated_wr_gain_pct > 0.0 for imp in insights.metric_impacts)
    assert 1.5 <= insights.combined_wr_gain_pct <= 8.0

    mc = run_comparative_montecarlo(
        1450,
        1600,
        0.532,
        26,
        24,
        70,
        seed=42,
        wr_boost_pct=insights.combined_wr_gain_pct,
        improved_label=f"Escenario ML (+{insights.combined_wr_gain_pct:g}% WR)",
    )
    assert "Escenario ML" in mc.improved_scenario.label
    assert mc.improved_scenario.winrate_pct > mc.current_scenario.winrate_pct + 1.0

    plan = build_expert_coach_plan(
        role="JUNGLE",
        current_rank=current_rank,
        target_rank=target_rank,
        deadline_days=70,
        recent_metrics=metrics,
        top_champions=champs,
        priority_gaps=gaps,
        montecarlo=mc,
        ml_insights=insights,
    )

    tips_by_champ = {tip.champion_name: tip.tip for tip in plan.champion_tips}
    assert "Wukong" in tips_by_champ["Malphite"]
    assert "Alistar" not in tips_by_champ["Malphite"]
    assert tips_by_champ["Wukong"].split(". ", 1)[1] != tips_by_champ["Xin Zhao"].split(". ", 1)[1]
    assert not any("Compra al menos 2 Control Wards" in item for item in plan.weekly_focus)
    assert not any(".." in item for item in plan.weekly_focus)
