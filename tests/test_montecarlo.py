"""Unit tests for the NumPy Monte Carlo climb simulator."""

from __future__ import annotations

from backend.services.montecarlo import (
    run_comparative_montecarlo,
    run_single_simulation,
)


def test_montecarlo_percentiles_and_games_per_day() -> None:
    """Realistic positive winrate produces ordered percentiles and exact games/day."""
    scenario = run_single_simulation(
        start_lp=1458,   # Gold II 58 LP
        goal_lp=1600,    # Platinum IV 0 LP (+142 LP)
        winrate=0.55,
        lp_gain=25,
        lp_loss=25,
        deadline_days=30,
        label="Test",
        n_simulations=1000,
        seed=42,
    )

    assert scenario.simulations == 1000
    assert scenario.reachable is True
    assert scenario.games_p25 is not None
    assert scenario.games_p50 is not None
    assert scenario.games_p75 is not None
    assert scenario.games_p25 <= scenario.games_p50 <= scenario.games_p75
    assert scenario.games_per_day_p50 == round(scenario.games_p50 / 30, 1)
    assert len(scenario.histogram) > 0


def test_montecarlo_plus_3_percent_saves_games() -> None:
    """Increasing winrate by +3% reduces median games needed."""
    comparison = run_comparative_montecarlo(
        start_lp=1400,
        goal_lp=1800,
        winrate=0.53,
        lp_gain=25,
        lp_loss=25,
        deadline_days=60,
        n_simulations=1000,
        seed=123,
    )

    assert comparison.lp_needed == 400
    assert comparison.current_scenario.reachable is True
    assert comparison.improved_scenario.reachable is True
    assert comparison.current_scenario.games_p50 is not None
    assert comparison.improved_scenario.games_p50 is not None
    assert comparison.improved_scenario.games_p50 < comparison.current_scenario.games_p50
    assert comparison.games_saved_p50 is not None
    assert comparison.games_saved_p50 > 0


def test_montecarlo_handles_non_convergent_winrate_cleanly() -> None:
    """Winrate <= 45% with symmetric LP terminates cleanly without hanging."""
    comparison = run_comparative_montecarlo(
        start_lp=1200,
        goal_lp=2000,  # +800 LP
        winrate=0.44,
        lp_gain=24,
        lp_loss=25,
        deadline_days=30,
        n_simulations=1000,
        seed=7,
    )

    assert comparison.current_scenario.reachable is False
    assert comparison.current_scenario.expected_lp_per_game < 0
    assert comparison.recommended_min_winrate_pct > 50.0
