"""Monte Carlo climb simulation engine powered by NumPy (1,000 trajectories)."""

from __future__ import annotations

import numpy as np

from backend.schemas import (
    MonteCarloComparison,
    MonteCarloHistogramBin,
    MonteCarloScenario,
)


def _build_histogram(successful_games: np.ndarray, num_bins: int = 8) -> list[MonteCarloHistogramBin]:
    """Bucket simulated games-to-goal into clean histogram ranges for frontend visualization."""
    if successful_games.size == 0:
        return []

    min_val = int(np.min(successful_games))
    max_val = int(np.max(successful_games))

    if min_val == max_val:
        return [
            MonteCarloHistogramBin(
                label=f"{min_val}",
                min_games=min_val,
                max_games=max_val,
                count=int(successful_games.size),
                pct=100.0,
            )
        ]

    span = max_val - min_val
    actual_bins = min(num_bins, max(3, span))
    counts, edges = np.histogram(successful_games, bins=actual_bins)
    total = float(successful_games.size)

    bins: list[MonteCarloHistogramBin] = []
    for idx, count in enumerate(counts):
        left = int(round(edges[idx]))
        right = int(round(edges[idx + 1]))
        if right < left:
            right = left
        label = f"{left}-{right}" if left != right else f"{left}"
        bins.append(
            MonteCarloHistogramBin(
                label=label,
                min_games=left,
                max_games=right,
                count=int(count),
                pct=round((int(count) / total) * 100.0, 1),
            )
        )
    return bins


def run_single_simulation(
    start_lp: int,
    goal_lp: int,
    winrate: float,
    lp_gain: int,
    lp_loss: int,
    deadline_days: int,
    label: str,
    n_simulations: int = 1000,
    max_games: int = 1500,
    seed: int | None = 42,
) -> MonteCarloScenario:
    """Simulate `n_simulations` ranked trajectories from `start_lp` to `goal_lp`."""
    clamped_wr = max(0.05, min(0.95, float(winrate)))
    safe_days = max(1, int(deadline_days))
    expected_lp = round(clamped_wr * lp_gain - (1.0 - clamped_wr) * lp_loss, 2)

    if goal_lp <= start_lp:
        return MonteCarloScenario(
            label=label,
            winrate_pct=round(clamped_wr * 100.0, 1),
            lp_gain=lp_gain,
            lp_loss=lp_loss,
            simulations=n_simulations,
            expected_lp_per_game=expected_lp,
            success_rate_overall_pct=100.0,
            success_rate_in_deadline_pct=100.0,
            games_p25=0,
            games_p50=0,
            games_p75=0,
            games_mean=0.0,
            games_per_day_p25=0.0,
            games_per_day_p50=0.0,
            games_per_day_p75=0.0,
            reachable=True,
            feasibility_label="Objetivo alcanzado",
            note="Tu rango actual ya iguala o supera el objetivo seleccionado.",
            histogram=[],
        )

    rng = np.random.default_rng(seed)
    wins_matrix = rng.random((n_simulations, max_games)) < clamped_wr
    steps = np.where(wins_matrix, lp_gain, -lp_loss)

    lp_state = np.full(n_simulations, float(start_lp), dtype=np.float64)
    games_to_goal = np.full(n_simulations, -1, dtype=np.int32)

    for game_idx in range(max_games):
        active = games_to_goal < 0
        if not np.any(active):
            break
        lp_state[active] = np.maximum(0.0, lp_state[active] + steps[active, game_idx])
        newly_reached = active & (lp_state >= goal_lp)
        if np.any(newly_reached):
            games_to_goal[newly_reached] = game_idx + 1

    reached_mask = games_to_goal > 0
    successful_games = games_to_goal[reached_mask]
    success_rate_overall = round(float(reached_mask.mean() * 100.0), 1)

    # Reasonable intense-player cap for deadline probability (up to 6 ranked games/day)
    deadline_game_budget = safe_days * 6
    in_deadline_mask = reached_mask & (games_to_goal <= deadline_game_budget)
    success_rate_deadline = round(float(in_deadline_mask.mean() * 100.0), 1)

    if successful_games.size == 0 or success_rate_overall < 20.0:
        p25 = int(np.percentile(successful_games, 25)) if successful_games.size > 0 else None
        p50 = int(np.percentile(successful_games, 50)) if successful_games.size > 0 else None
        p75 = int(np.percentile(successful_games, 75)) if successful_games.size > 0 else None
        mean_val = round(float(np.mean(successful_games)), 1) if successful_games.size > 0 else None
        return MonteCarloScenario(
            label=label,
            winrate_pct=round(clamped_wr * 100.0, 1),
            lp_gain=lp_gain,
            lp_loss=lp_loss,
            simulations=n_simulations,
            expected_lp_per_game=expected_lp,
            success_rate_overall_pct=success_rate_overall,
            success_rate_in_deadline_pct=success_rate_deadline,
            games_p25=p25,
            games_p50=p50,
            games_p75=p75,
            games_mean=mean_val,
            games_per_day_p25=round(p25 / safe_days, 1) if p25 is not None else None,
            games_per_day_p50=round(p50 / safe_days, 1) if p50 is not None else None,
            games_per_day_p75=round(p75 / safe_days, 1) if p75 is not None else None,
            reachable=False,
            feasibility_label="Estadísticamente inalcanzable",
            note=(
                f"Con un winrate del {round(clamped_wr * 100.0, 1)}% y ganancias +{lp_gain}/-{lp_loss} LP, "
                f"el valor esperado por partida es {expected_lp:+.2f} LP: solo {success_rate_overall}% de las "
                f"simulaciones alcanza el objetivo antes de {max_games} partidas."
            ),
            histogram=_build_histogram(successful_games),
        )

    p25 = int(np.percentile(successful_games, 25))
    p50 = int(np.percentile(successful_games, 50))
    p75 = int(np.percentile(successful_games, 75))
    mean_val = round(float(np.mean(successful_games)), 1)

    gpd_p25 = round(p25 / safe_days, 1)
    gpd_p50 = round(p50 / safe_days, 1)
    gpd_p75 = round(p75 / safe_days, 1)

    if gpd_p50 <= 2.5 and success_rate_overall >= 80.0:
        feasibility = "Muy realista"
    elif gpd_p50 <= 4.5 and success_rate_overall >= 60.0:
        feasibility = "Exigente pero viable"
    elif gpd_p50 <= 7.0:
        feasibility = "Ritmo intensivo"
    else:
        feasibility = "Poco realista en este plazo"

    note = (
        f"Mediana de {p50} partidas (rango P25-P75: {p25}-{p75}), equivalentes a {gpd_p50} partidas/día "
        f"durante {safe_days} días. {success_rate_deadline}% de simulaciones completan el ascenso dentro de "
        f"un ritmo máximo de 6 partidas/día."
    )

    return MonteCarloScenario(
        label=label,
        winrate_pct=round(clamped_wr * 100.0, 1),
        lp_gain=lp_gain,
        lp_loss=lp_loss,
        simulations=n_simulations,
        expected_lp_per_game=expected_lp,
        success_rate_overall_pct=success_rate_overall,
        success_rate_in_deadline_pct=success_rate_deadline,
        games_p25=p25,
        games_p50=p50,
        games_p75=p75,
        games_mean=mean_val,
        games_per_day_p25=gpd_p25,
        games_per_day_p50=gpd_p50,
        games_per_day_p75=gpd_p75,
        reachable=True,
        feasibility_label=feasibility,
        note=note,
        histogram=_build_histogram(successful_games),
    )


def compute_recommended_min_winrate(
    lp_needed: int,
    deadline_days: int,
    lp_gain: int,
    lp_loss: int,
) -> float:
    """Estimate minimum winrate to reach `lp_needed` at ~4 games/day within `deadline_days`."""
    breakeven_wr = lp_loss / max(lp_gain + lp_loss, 1)
    target_games = max(deadline_days * 4.0, 20.0)
    needed_ev = max(lp_needed, 0) / target_games
    required_wr = (needed_ev + lp_loss) / max(lp_gain + lp_loss, 1)
    min_positive_wr = breakeven_wr + 0.015
    recommended = max(required_wr, min_positive_wr)
    return round(max(50.5, min(75.0, recommended * 100.0)), 1)


def run_comparative_montecarlo(
    start_lp: int,
    goal_lp: int,
    winrate: float,
    lp_gain: int,
    lp_loss: int,
    deadline_days: int,
    n_simulations: int = 1000,
    seed: int | None = 42,
    wr_boost_pct: float = 3.0,
    improved_label: str | None = None,
) -> MonteCarloComparison:
    """Run 1,000-trajectory Monte Carlo at current WR and at improved WR (+wr_boost_pct)."""
    current = run_single_simulation(
        start_lp=start_lp,
        goal_lp=goal_lp,
        winrate=winrate,
        lp_gain=lp_gain,
        lp_loss=lp_loss,
        deadline_days=deadline_days,
        label="Escenario Actual",
        n_simulations=n_simulations,
        seed=seed,
    )

    boost_decimal = max(0.005, float(wr_boost_pct) / 100.0)
    improved_wr = min(winrate + boost_decimal, 0.85)
    improved_seed = None if seed is None else seed + 1
    target_label = improved_label or f"Escenario +{wr_boost_pct:g}% Winrate"
    improved = run_single_simulation(
        start_lp=start_lp,
        goal_lp=goal_lp,
        winrate=improved_wr,
        lp_gain=lp_gain,
        lp_loss=lp_loss,
        deadline_days=deadline_days,
        label=target_label,
        n_simulations=n_simulations,
        seed=improved_seed,
    )

    games_saved: int | None = None
    gpd_saved: float | None = None
    if current.games_p50 is not None and improved.games_p50 is not None:
        games_saved = max(0, current.games_p50 - improved.games_p50)
        if current.games_per_day_p50 is not None and improved.games_per_day_p50 is not None:
            gpd_saved = round(max(0.0, current.games_per_day_p50 - improved.games_per_day_p50), 1)

    lp_needed = max(0, goal_lp - start_lp)
    rec_wr = compute_recommended_min_winrate(lp_needed, deadline_days, lp_gain, lp_loss)

    return MonteCarloComparison(
        start_lp=start_lp,
        goal_lp=goal_lp,
        lp_needed=lp_needed,
        deadline_days=max(1, int(deadline_days)),
        current_scenario=current,
        improved_scenario=improved,
        games_saved_p50=games_saved,
        games_per_day_saved_p50=gpd_saved,
        recommended_min_winrate_pct=rec_wr,
    )
