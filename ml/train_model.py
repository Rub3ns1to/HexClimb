"""Train explainable scikit-learn models (Win Predictor & Elo Estimator) and refresh benchmarks."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import accuracy_score, mean_absolute_error, r2_score, roc_auc_score
from sklearn.model_selection import KFold, StratifiedKFold, cross_val_predict
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from backend.config import BASE_DIR, DATA_DIR
from backend.services.metrics_engine import LADDER_STEPS, ROLE_LABELS, load_benchmarks
from backend.services.ml_models import MonotonicLogisticClassifier

ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"

FEATURE_ROLE = ["role"]
WIN_NUMERIC_FEATURES = [
    "absolute_lp",
    "cs_per_min",
    "deaths_per_game",
    "vision_score",
    "kill_participation",
    "damage_per_min",
]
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
ALL_FEATURES = FEATURE_ROLE + NUMERIC_FEATURES

TIER_ORDER = [
    "IRON",
    "BRONZE",
    "SILVER",
    "GOLD",
    "PLATINUM",
    "EMERALD",
    "DIAMOND",
    "MASTER",
    "GRANDMASTER",
    "CHALLENGER",
]

TIER_MID_LP: dict[str, int] = {
    "IRON": 150,
    "BRONZE": 550,
    "SILVER": 950,
    "GOLD": 1350,
    "PLATINUM": 1750,
    "EMERALD": 2150,
    "DIAMOND": 2550,
    "MASTER": 2850,
    "GRANDMASTER": 3150,
    "CHALLENGER": 3500,
}

ROLE_MACRO_DEFAULTS: dict[str, dict[str, float]] = {
    "TOP": {"gold_per_min": 405.0, "control_wards": 1.2, "objective_damage": 6200.0, "turret_damage": 4100.0, "cs_at_10": 68.0, "time_dead_pct": 10.5, "epic_takedowns": 1.8},
    "JUNGLE": {"gold_per_min": 395.0, "control_wards": 2.0, "objective_damage": 14500.0, "turret_damage": 2100.0, "cs_at_10": 60.0, "time_dead_pct": 10.0, "epic_takedowns": 3.4},
    "MIDDLE": {"gold_per_min": 410.0, "control_wards": 1.4, "objective_damage": 5900.0, "turret_damage": 3200.0, "cs_at_10": 70.0, "time_dead_pct": 10.2, "epic_takedowns": 2.1},
    "BOTTOM": {"gold_per_min": 430.0, "control_wards": 1.1, "objective_damage": 8900.0, "turret_damage": 4600.0, "cs_at_10": 72.0, "time_dead_pct": 10.4, "epic_takedowns": 2.3},
    "UTILITY": {"gold_per_min": 285.0, "control_wards": 3.8, "objective_damage": 3100.0, "turret_damage": 1300.0, "cs_at_10": 14.0, "time_dead_pct": 10.8, "epic_takedowns": 2.6},
}


def _build_preprocessor(numeric_cols: list[str], *, scale_numeric: bool = False) -> ColumnTransformer:
    num_transformer: Any = StandardScaler() if scale_numeric else "passthrough"
    return ColumnTransformer(
        transformers=[
            (
                "role_ohe",
                OneHotEncoder(
                    categories=[list(ROLE_LABELS.keys())],
                    handle_unknown="ignore",
                    sparse_output=False,
                ),
                [0],
            ),
            ("num", num_transformer, list(range(1, 1 + len(numeric_cols)))),
        ]
    )


def _rows_to_arrays(rows: list[dict[str, Any]]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    x_win_rows: list[list[Any]] = []
    x_elo_rows: list[list[Any]] = []
    y_win: list[int] = []
    y_lp: list[float] = []
    for row in rows:
        x_win_rows.append([row["role"]] + [float(row[col]) for col in WIN_NUMERIC_FEATURES])
        x_elo_rows.append([row["role"]] + [float(row[col]) for col in NUMERIC_FEATURES])
        y_win.append(int(row["win"]))
        y_lp.append(float(row["absolute_lp"]))
    return (
        np.array(x_win_rows, dtype=object),
        np.array(x_elo_rows, dtype=object),
        np.array(y_win, dtype=np.int32),
        np.array(y_lp, dtype=np.float64),
    )


def generate_bootstrap_rows(samples_per_cell: int = 130, seed: int = 42) -> list[dict[str, Any]]:
    """Create a realistic benchmark-grounded bootstrap dataset until real ETL data is collected."""
    rng = np.random.default_rng(seed)
    benchmarks = load_benchmarks()
    rows: list[dict[str, Any]] = []

    for tier_idx, tier in enumerate(TIER_ORDER):
        mid_lp = TIER_MID_LP[tier]
        tier_scale = 0.88 + tier_idx * 0.032

        for role in ROLE_LABELS:
            bench = benchmarks[tier][role]
            macro = ROLE_MACRO_DEFAULTS[role]

            for _ in range(samples_per_cell):
                # Relative player skill delta around tier benchmark
                z_cs = float(rng.normal(0.0, 0.9))
                z_deaths = float(rng.normal(0.0, 1.35))
                z_vision = float(rng.normal(0.0, 4.5))
                z_kp = float(rng.normal(0.0, 8.0))
                z_dpm = float(rng.normal(0.0, 75.0))

                cs_scale = 0.25 if role == "UTILITY" else 0.75
                cs_val = max(0.4, bench["cs_per_min"] + z_cs * cs_scale)
                deaths_val = max(0.5, bench["deaths_per_game"] + z_deaths)
                vision_val = max(3.0, bench["vision_score"] + z_vision * (1.6 if role == "UTILITY" else 1.0))
                kp_val = float(np.clip(bench["kill_participation"] + z_kp, 15.0, 92.0))
                dpm_val = max(160.0, bench["damage_per_min"] + z_dpm)

                # Calibrated performance score around peer benchmark (Bernoulli draw supplies match noise)
                vision_delta = np.clip(vision_val - bench["vision_score"], -10.0, 12.0)
                perf_logit = 1.50 * (
                    (0.0 if role == "UTILITY" else (cs_val - bench["cs_per_min"]) * 0.30)
                    - (deaths_val - bench["deaths_per_game"]) * 0.36
                    + vision_delta * (0.025 if role == "UTILITY" else 0.032)
                    + (kp_val - bench["kill_participation"]) * 0.028
                    + (dpm_val - bench["damage_per_min"]) * 0.0030
                )
                win_prob = 1.0 / (1.0 + np.exp(-perf_logit))
                win_label = int(rng.random() < win_prob)

                gold_pm = max(210.0, macro["gold_per_min"] * tier_scale + (cs_val - bench["cs_per_min"]) * 20.0 + (18.0 if win_label else -18.0) + float(rng.normal(0.0, 22.0)))
                cw = max(0.0, round(macro["control_wards"] * tier_scale + (vision_val - bench["vision_score"]) * 0.12 + float(rng.normal(0.0, 0.9))))
                obj_dmg = max(500.0, macro["objective_damage"] * tier_scale * (1.22 if win_label else 0.78) + float(rng.normal(0.0, 1800.0)))
                tur_dmg = max(100.0, macro["turret_damage"] * tier_scale * (1.35 if win_label else 0.65) + float(rng.normal(0.0, 950.0)))
                cs10 = max(5.0, macro["cs_at_10"] * (0.92 + tier_idx * 0.02) + (cs_val - bench["cs_per_min"]) * 4.5 + float(rng.normal(0.0, 5.0)))
                dead_pct = float(np.clip(deaths_val * 1.85 + float(rng.normal(0.0, 1.5)), 1.0, 32.0))
                epics = max(0.0, macro["epic_takedowns"] * (1.25 if win_label else 0.7) + float(rng.normal(0.0, 0.9)))

                lp_noise = float(rng.normal(0.0, 110.0))
                sample_lp = float(np.clip(mid_lp + lp_noise, 50.0, 3550.0))

                rows.append(
                    {
                        "match_id": f"BOOT_{tier}_{role}_{len(rows)}",
                        "tier": tier,
                        "absolute_lp": sample_lp,
                        "role": role,
                        "win": win_label,
                        "cs_per_min": round(cs_val, 2),
                        "deaths_per_game": round(deaths_val, 2),
                        "vision_score": round(vision_val, 1),
                        "kill_participation": round(kp_val, 1),
                        "damage_per_min": round(dpm_val, 1),
                        "gold_per_min": round(gold_pm, 1),
                        "control_wards": float(cw),
                        "objective_damage": round(obj_dmg, 0),
                        "turret_damage": round(tur_dmg, 0),
                        "cs_at_10": round(cs10, 1),
                        "time_dead_pct": round(dead_pct, 1),
                        "epic_takedowns": round(epics, 1),
                    }
                )
    return rows


def load_real_dataset(csv_path: Path) -> tuple[list[dict[str, Any]], int, str]:
    """Read anonymized Match-V5 CSV rows collected by ml.collect_dataset."""
    rows: list[dict[str, Any]] = []
    match_ids: set[str] = set()
    patches: list[str] = []

    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for raw in reader:
            if raw.get("role") not in ROLE_LABELS:
                continue
            match_ids.add(str(raw.get("match_id", "")))
            if raw.get("patch"):
                patches.append(str(raw["patch"]))
            rows.append(
                {
                    "match_id": str(raw.get("match_id", "")),
                    "tier": str(raw.get("tier", "GOLD")).upper(),
                    "absolute_lp": float(raw.get("absolute_lp", 1350.0)),
                    "role": str(raw["role"]),
                    "win": int(float(raw["win"])),
                    "cs_per_min": float(raw["cs_per_min"]),
                    "deaths_per_game": float(raw["deaths_per_game"]),
                    "vision_score": float(raw["vision_score"]),
                    "kill_participation": float(raw["kill_participation"]),
                    "damage_per_min": float(raw["damage_per_min"]),
                    "gold_per_min": float(raw.get("gold_per_min", 380.0)),
                    "control_wards": float(raw.get("control_wards", 1.0)),
                    "objective_damage": float(raw.get("objective_damage", 5000.0)),
                    "turret_damage": float(raw.get("turret_damage", 2500.0)),
                    "cs_at_10": float(raw.get("cs_at_10", 60.0)),
                    "time_dead_pct": float(raw.get("time_dead_pct", 10.0)),
                    "epic_takedowns": float(raw.get("epic_takedowns", 2.0)),
                }
            )

    patch_label = patches[-1] if patches else "live_patch"
    return rows, len(match_ids), patch_label


def refresh_empirical_benchmarks(rows: list[dict[str, Any]]) -> None:
    """Update backend/data/benchmarks.json with monotonic isotonic-smoothed real medians."""
    current_benchmarks = load_benchmarks()
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault((row["tier"], row["role"]), []).append(row)

    metric_specs: list[tuple[str, bool, int]] = [
        ("cs_per_min", True, 2),
        ("deaths_per_game", False, 2),
        ("vision_score", True, 1),
        ("kill_participation", True, 1),
        ("damage_per_min", True, 1),
    ]
    updated: dict[str, dict[str, dict[str, float]]] = {tier: {} for tier in TIER_ORDER}
    x_idx = np.arange(len(TIER_ORDER), dtype=float)

    for role in ROLE_LABELS:
        role_curves: dict[str, np.ndarray] = {}
        for key, increasing, _ in metric_specs:
            tier_medians: list[float] = []
            for tier in TIER_ORDER:
                cell_rows = grouped.get((tier, role), [])
                if cell_rows:
                    tier_medians.append(float(np.median([r[key] for r in cell_rows])))
                else:
                    tier_medians.append(float(current_benchmarks[tier][role][key]))

            y_vals = np.array(tier_medians, dtype=float)
            iso_vals = IsotonicRegression(increasing=increasing).fit_transform(x_idx, y_vals)
            slope, intercept = np.polyfit(x_idx, y_vals, 1)
            if (increasing and slope < 0.0) or (not increasing and slope > 0.0):
                slope = 0.0
                intercept = float(np.mean(y_vals))
            lin_vals = intercept + slope * x_idx
            role_curves[key] = 0.65 * iso_vals + 0.35 * lin_vals

        for tier_i, tier in enumerate(TIER_ORDER):
            updated[tier][role] = {
                key: round(float(role_curves[key][tier_i]), ndigits)
                for key, _, ndigits in metric_specs
            }

    bench_path = DATA_DIR / "benchmarks.json"
    with bench_path.open("w", encoding="utf-8") as fh:
        json.dump(updated, fh, ensure_ascii=False, indent=2)
    load_benchmarks.cache_clear()


def train_and_save(
    *,
    dataset_path: Path | None = None,
    bootstrap: bool = False,
    artifacts_dir: Path | None = None,
) -> dict[str, Any]:
    """Train Win Predictor & Elo Estimator pipelines and persist joblib + model_card.json."""
    out_dir = artifacts_dir or ARTIFACTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    arch_path = DATA_DIR / "champion_archetypes.json"
    patch_str = "15.x"
    if arch_path.exists():
        with arch_path.open("r", encoding="utf-8") as fh:
            patch_str = str(json.load(fh).get("patch", patch_str))

    if not bootstrap and dataset_path is not None and dataset_path.exists():
        rows, real_matches_count, detected_patch = load_real_dataset(dataset_path)
        if len(rows) < 200:
            raise ValueError(
                f"El dataset {dataset_path} solo tiene {len(rows)} filas; recolecta al menos 200 filas antes de entrenar."
            )
        source_label = "real_riot_api"
        if detected_patch:
            patch_str = detected_patch
        refresh_empirical_benchmarks(rows)
    else:
        rows = generate_bootstrap_rows(samples_per_cell=130, seed=42)
        real_matches_count = 0
        source_label = "bootstrap_benchmarks"

    x_win_arr, x_elo_arr, y_win, y_lp = _rows_to_arrays(rows)

    win_pipeline = Pipeline(
        [
            ("pre", _build_preprocessor(WIN_NUMERIC_FEATURES, scale_numeric=True)),
            (
                "clf",
                MonotonicLogisticClassifier(
                    C=0.5,
                    # 5 role OHE cols (0) + absolute_lp (0) + [cs_per_min(+1), deaths(-1), vision(+1), kp(+1), dpm(+1)]
                    direction_signs=(0, 0, 0, 0, 0, 0, 1, -1, 1, 1, 1),
                    min_directional_weight=0.12,
                ),
            ),
        ]
    )
    elo_pipeline = Pipeline(
        [
            ("pre", _build_preprocessor(NUMERIC_FEATURES, scale_numeric=False)),
            (
                "reg",
                HistGradientBoostingRegressor(
                    max_iter=120,
                    max_depth=3,
                    learning_rate=0.05,
                    min_samples_leaf=30,
                    l2_regularization=5.0,
                    random_state=42,
                ),
            ),
        ]
    )

    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    oof_probs = cross_val_predict(win_pipeline, x_win_arr, y_win, cv=skf, method="predict_proba")[:, 1]
    win_auc = round(float(roc_auc_score(y_win, oof_probs)), 3)
    win_acc = round(float(accuracy_score(y_win, (oof_probs >= 0.5).astype(int))), 3)

    kf = KFold(n_splits=5, shuffle=True, random_state=42)
    oof_lp = cross_val_predict(elo_pipeline, x_elo_arr, y_lp, cv=kf)
    elo_mae = round(float(mean_absolute_error(y_lp, oof_lp)), 1)
    elo_r2 = round(float(r2_score(y_lp, oof_lp)), 3)

    win_pipeline.fit(x_win_arr, y_win)
    elo_pipeline.fit(x_elo_arr, y_lp)

    joblib.dump(win_pipeline, out_dir / "win_predictor.joblib")
    joblib.dump(elo_pipeline, out_dir / "elo_estimator.joblib")

    model_card = {
        "source": source_label,
        "samples_trained": len(rows),
        "real_matches_count": real_matches_count,
        "win_model_auc": win_auc,
        "win_model_accuracy": win_acc,
        "elo_model_mae_lp": elo_mae,
        "elo_model_r2": elo_r2,
        "patch": patch_str,
        "trained_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    with (out_dir / "model_card.json").open("w", encoding="utf-8") as fh:
        json.dump(model_card, fh, ensure_ascii=False, indent=2)

    return model_card


def main() -> None:
    parser = argparse.ArgumentParser(description="Train HexClimb ML models and update benchmarks.")
    parser.add_argument(
        "--dataset",
        default=str(BASE_DIR / "data" / "ml_dataset.csv"),
        help="Path to CSV produced by ml.collect_dataset",
    )
    parser.add_argument(
        "--bootstrap",
        action="store_true",
        help="Force training initial bootstrap model from benchmarks.json",
    )
    args = parser.parse_args()

    card = train_and_save(
        dataset_path=Path(args.dataset),
        bootstrap=args.bootstrap,
    )
    print(json.dumps(card, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
