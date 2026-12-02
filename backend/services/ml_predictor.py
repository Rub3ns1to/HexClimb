"""Explainable ML inference service (Elo Estimator, Win Predictor & What-If Counterfactuals)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import numpy as np

from backend.config import BASE_DIR
from backend.schemas import (
    MatchSummary,
    MetricComparison,
    MLInsights,
    MLMetricImpact,
    MLModelCard,
    PlayerMetrics,
    RankInfo,
    Role,
)
from backend.services.metrics_engine import (
    absolute_lp_to_rank,
    analyze_tilt_and_sessions,
)

ARTIFACTS_DIR = BASE_DIR / "ml" / "artifacts"

NUMERIC_FEATURES = [
    "cs_per_min",
    "deaths_per_game",
    "vision_score",
    "kill_participation",
    "damage_per_min",
    "gold_per_min",
    "control_wards",
    "objective_damage",
    "turret_damage",
    "cs_at_10",
    "time_dead_pct",
    "epic_takedowns",
]

ROLE_MACRO_DEFAULTS: dict[str, dict[str, float]] = {
    "TOP": {"gold_per_min": 405.0, "control_wards": 1.2, "objective_damage": 6200.0, "turret_damage": 4100.0, "cs_at_10": 68.0, "time_dead_pct": 10.5, "epic_takedowns": 1.8},
    "JUNGLE": {"gold_per_min": 395.0, "control_wards": 2.0, "objective_damage": 14500.0, "turret_damage": 2100.0, "cs_at_10": 60.0, "time_dead_pct": 10.0, "epic_takedowns": 3.4},
    "MIDDLE": {"gold_per_min": 410.0, "control_wards": 1.4, "objective_damage": 5900.0, "turret_damage": 3200.0, "cs_at_10": 70.0, "time_dead_pct": 10.2, "epic_takedowns": 2.1},
    "BOTTOM": {"gold_per_min": 430.0, "control_wards": 1.1, "objective_damage": 8900.0, "turret_damage": 4600.0, "cs_at_10": 72.0, "time_dead_pct": 10.4, "epic_takedowns": 2.3},
    "UTILITY": {"gold_per_min": 285.0, "control_wards": 3.8, "objective_damage": 3100.0, "turret_damage": 1300.0, "cs_at_10": 14.0, "time_dead_pct": 10.8, "epic_takedowns": 2.6},
}


def is_ml_model_ready(artifacts_dir: Path | None = None) -> bool:
    """Return True if all trained scikit-learn artifacts exist on disk."""
    target = artifacts_dir or ARTIFACTS_DIR
    return (
        (target / "win_predictor.joblib").exists()
        and (target / "elo_estimator.joblib").exists()
        and (target / "model_card.json").exists()
    )


@lru_cache(maxsize=2)
def _load_artifacts(artifacts_dir_str: str) -> tuple[Any, Any, dict[str, Any]]:
    target = Path(artifacts_dir_str)
    win_model = joblib.load(target / "win_predictor.joblib")
    elo_model = joblib.load(target / "elo_estimator.joblib")
    with (target / "model_card.json").open("r", encoding="utf-8") as fh:
        card = json.load(fh)
    return win_model, elo_model, card


def clear_ml_cache() -> None:
    """Clear cached joblib models (useful after retraining or in tests)."""
    _load_artifacts.cache_clear()


def _metrics_to_feature_dict(metrics: PlayerMetrics, role: Role) -> dict[str, float]:
    defaults = ROLE_MACRO_DEFAULTS.get(role, ROLE_MACRO_DEFAULTS["MIDDLE"])
    return {
        "cs_per_min": float(metrics.cs_per_min),
        "deaths_per_game": float(metrics.deaths_per_game),
        "vision_score": float(metrics.vision_score),
        "kill_participation": float(metrics.kill_participation),
        "damage_per_min": float(metrics.damage_per_min),
        "gold_per_min": float(metrics.gold_per_min) if metrics.gold_per_min > 0 else defaults["gold_per_min"],
        "control_wards": float(metrics.control_wards_per_game) if metrics.control_wards_per_game > 0 else defaults["control_wards"],
        "objective_damage": float(metrics.objective_damage_per_game) if metrics.objective_damage_per_game > 0 else defaults["objective_damage"],
        "turret_damage": float(metrics.turret_damage_per_game) if metrics.turret_damage_per_game > 0 else defaults["turret_damage"],
        "cs_at_10": float(metrics.cs_at_10) if metrics.cs_at_10 > 0 else defaults["cs_at_10"],
        "time_dead_pct": float(metrics.time_dead_pct) if metrics.time_dead_pct > 0 else defaults["time_dead_pct"],
        "epic_takedowns": float(metrics.epic_takedowns_per_game) if metrics.epic_takedowns_per_game > 0 else defaults["epic_takedowns"],
    }


def _to_model_array(role: Role, feat_dict: dict[str, float]) -> np.ndarray:
    row = [role] + [feat_dict[col] for col in NUMERIC_FEATURES]
    return np.array([row], dtype=object)


def predict_player_insights(
    *,
    metrics: PlayerMetrics,
    role: Role,
    current_rank: RankInfo,
    radar_comparisons: list[MetricComparison],
    matches: list[MatchSummary],
    artifacts_dir: Path | None = None,
) -> MLInsights | None:
    """Run ML inference (Equivalent Elo + What-If counterfactual WR impact + Tilt analysis)."""
    target_dir = artifacts_dir or ARTIFACTS_DIR
    if not is_ml_model_ready(target_dir):
        return None

    win_model, elo_model, raw_card = _load_artifacts(str(target_dir.resolve()))
    base_feats = _metrics_to_feature_dict(metrics, role)
    x_base = _to_model_array(role, base_feats)

    prob_base = float(win_model.predict_proba(x_base)[0, 1])
    pred_lp = int(round(float(elo_model.predict(x_base)[0])))
    pred_lp = max(0, min(3500, pred_lp))

    eq_tier, eq_div, eq_display = absolute_lp_to_rank(pred_lp)
    lp_delta = pred_lp - current_rank.absolute_lp

    metric_impacts: list[MLMetricImpact] = []
    combined_feats = dict(base_feats)

    for comp in radar_comparisons:
        if comp.gap_pct >= 0:
            continue
        if role == "UTILITY" and comp.metric_key == "cs_per_min":
            continue
        if comp.metric_key not in base_feats:
            continue

        cf_feats = dict(base_feats)
        cf_feats[comp.metric_key] = float(comp.benchmark_value)
        combined_feats[comp.metric_key] = float(comp.benchmark_value)

        prob_cf = float(win_model.predict_proba(_to_model_array(role, cf_feats))[0, 1])
        gain_pct = max(0.0, round((prob_cf - prob_base) * 100.0, 2))
        metric_impacts.append(
            MLMetricImpact(
                metric_key=comp.metric_key,
                label=comp.label,
                estimated_wr_gain_pct=gain_pct,
                current_value=comp.player_value,
                target_value=comp.benchmark_value,
            )
        )

    metric_impacts.sort(key=lambda item: item.estimated_wr_gain_pct, reverse=True)

    prob_combined = float(win_model.predict_proba(_to_model_array(role, combined_feats))[0, 1])
    combined_gain = max(0.0, round((prob_combined - prob_base) * 100.0, 1))
    if combined_gain == 0.0 and metric_impacts:
        combined_gain = round(sum(item.estimated_wr_gain_pct for item in metric_impacts[:3]), 1)

    tilt = analyze_tilt_and_sessions(matches)

    return MLInsights(
        equivalent_tier=eq_tier,
        equivalent_division=eq_div,
        equivalent_rank_display=eq_display,
        equivalent_lp=pred_lp,
        lp_delta_vs_current=lp_delta,
        predicted_winrate_pct=round(prob_base * 100.0, 1),
        combined_wr_gain_pct=combined_gain,
        metric_impacts=metric_impacts,
        tilt_analysis=tilt,
        model_card=MLModelCard(**raw_card),
    )
