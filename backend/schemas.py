"""Pydantic data contracts for API requests, analytics, Monte Carlo, and AI coaching."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Tier = Literal[
    "UNRANKED",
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

Role = Literal["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
TimeframeUnit = Literal["weeks", "months"]


class PlayerLookupRequest(BaseModel):
    """Input payload for looking up a Riot account."""

    game_name: str = Field(..., min_length=1, max_length=32, description="Riot ID game name")
    tag_line: str = Field(..., min_length=1, max_length=10, description="Riot ID tag line without #")
    region: str = Field(default="EUW1", min_length=2, max_length=8, description="Platform routing code")


class AnalyzeRequest(BaseModel):
    """Input payload to run prescriptive analysis for a target rank and timeframe."""

    puuid: str = Field(..., min_length=3, max_length=128)
    region: str = Field(default="EUW1", min_length=2, max_length=8)
    is_demo: bool = False
    role: Role
    target_tier: Tier
    target_division: str | None = Field(default=None, max_length=4)
    timeframe_value: int = Field(..., ge=1, le=52)
    timeframe_unit: TimeframeUnit = "weeks"
    lp_gain: int | None = Field(default=None, ge=10, le=50)
    lp_loss: int | None = Field(default=None, ge=10, le=50)


class MatchSummary(BaseModel):
    """Normalized per-match statistics for Ranked Solo/Duo (queue=420)."""

    match_id: str
    champion_name: str
    role: Role
    win: bool
    kills: int = Field(..., ge=0)
    deaths: int = Field(..., ge=0)
    assists: int = Field(..., ge=0)
    cs: int = Field(..., ge=0)
    cs_per_min: float = Field(..., ge=0.0)
    vision_score: float = Field(..., ge=0.0)
    kill_participation: float = Field(..., ge=0.0, le=100.0)
    damage_dealt: int = Field(..., ge=0)
    damage_per_min: float = Field(..., ge=0.0)
    game_duration_sec: int = Field(..., ge=0)
    game_creation: int = 0
    is_remake: bool = False
    team_id: int = 0
    # Extended map/objective telemetry (retrocompatible defaults)
    gold_per_min: float = Field(default=0.0, ge=0.0)
    control_wards: int = Field(default=0, ge=0)
    wards_placed: int = Field(default=0, ge=0)
    wards_killed: int = Field(default=0, ge=0)
    objective_damage: int = Field(default=0, ge=0)
    turret_damage: int = Field(default=0, ge=0)
    cs_at_10: float = Field(default=0.0, ge=0.0)
    time_dead_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    solo_kills: int = Field(default=0, ge=0)
    epic_takedowns: int = Field(default=0, ge=0)


class ChampionStat(BaseModel):
    """Aggregated performance stats for a single champion across recent matches."""

    champion_name: str
    games: int
    wins: int
    losses: int
    winrate_pct: float
    avg_kda: float
    avg_cs_per_min: float
    avg_damage_per_min: float


class RankInfo(BaseModel):
    """Current Ranked Solo/Duo rank snapshot."""

    tier: Tier
    division: str | None = None
    lp: int = 0
    wins: int = 0
    losses: int = 0
    winrate_pct: float = 50.0
    display_name: str
    absolute_lp: int


class TargetRankOption(BaseModel):
    """Selectable target rank option strictly higher than the player's current rank."""

    tier: Tier
    division: str | None = None
    display_name: str
    absolute_lp: int


class PlayerMetrics(BaseModel):
    """Aggregated player performance over up to 20 valid Ranked Solo/Duo games."""

    games_analyzed: int
    recent_winrate_pct: float
    cs_per_min: float
    deaths_per_game: float
    vision_score: float
    kill_participation: float
    damage_per_min: float
    avg_kda: float
    gold_per_min: float = 0.0
    control_wards_per_game: float = 0.0
    objective_damage_per_game: float = 0.0
    turret_damage_per_game: float = 0.0
    cs_at_10: float = 0.0
    time_dead_pct: float = 0.0
    epic_takedowns_per_game: float = 0.0


class MetricComparison(BaseModel):
    """Comparison of a player metric against the target rank & role benchmark."""

    metric_key: str
    label: str
    unit: str
    player_value: float
    benchmark_value: float
    gap_value: float
    gap_pct: float
    radar_player_score: float
    radar_benchmark_score: float = 100.0
    higher_is_better: bool = True
    status: Literal["above", "on_par", "below"]


class PlayerSummaryResponse(BaseModel):
    """Response returned on Screen 2 (Goal definition) after player lookup or demo load."""

    puuid: str
    game_name: str
    tag_line: str
    region: str
    region_label: str
    summoner_level: int
    profile_icon_id: int
    is_demo: bool
    current_rank: RankInfo
    detected_role: Role
    role_counts: dict[str, int]
    recent_metrics: PlayerMetrics
    top_champions: list[ChampionStat]
    available_targets: list[TargetRankOption]
    estimated_lp_gain: int
    estimated_lp_loss: int
    cache_hit: bool = False
    notice: str | None = None


class MonteCarloHistogramBin(BaseModel):
    """Distribution bin for Monte Carlo simulated games."""

    label: str
    min_games: int
    max_games: int
    count: int
    pct: float


class MonteCarloScenario(BaseModel):
    """Results of running 1,000 Monte Carlo trajectories for one winrate scenario."""

    label: str
    winrate_pct: float
    lp_gain: int
    lp_loss: int
    simulations: int
    expected_lp_per_game: float
    success_rate_overall_pct: float
    success_rate_in_deadline_pct: float
    games_p25: int | None = None
    games_p50: int | None = None
    games_p75: int | None = None
    games_mean: float | None = None
    games_per_day_p25: float | None = None
    games_per_day_p50: float | None = None
    games_per_day_p75: float | None = None
    reachable: bool
    feasibility_label: str
    note: str
    histogram: list[MonteCarloHistogramBin]


class MonteCarloComparison(BaseModel):
    """Comparison between current winrate trajectory and +3% winrate improvement."""

    start_lp: int
    goal_lp: int
    lp_needed: int
    deadline_days: int
    current_scenario: MonteCarloScenario
    improved_scenario: MonteCarloScenario
    games_saved_p50: int | None = None
    games_per_day_saved_p50: float | None = None
    recommended_min_winrate_pct: float


class CoachGapItem(BaseModel):
    """Structured coaching insight for one priority performance gap."""

    metric_key: str
    metric_label: str
    diagnosis: str
    actionable_drill: str
    target_benchmark: str


class CoachChampionTip(BaseModel):
    """Champion-specific improvement tip."""

    champion_name: str
    tip: str


class MLMetricImpact(BaseModel):
    """Counterfactual ML impact estimating winrate gain if a gap reaches target benchmark."""

    metric_key: str
    label: str
    estimated_wr_gain_pct: float
    current_value: float
    target_value: float


class MLModelCard(BaseModel):
    """Metadata and validation scores for the trained scikit-learn artifacts."""

    source: str
    samples_trained: int
    real_matches_count: int
    win_model_auc: float
    win_model_accuracy: float
    elo_model_mae_lp: float
    elo_model_r2: float
    patch: str
    trained_at: str


class TiltAnalysis(BaseModel):
    """Session-grouping and post-loss behavior analysis."""

    sessions_detected: int
    avg_games_per_session: float
    winrate_after_win_pct: float | None = None
    winrate_after_loss_pct: float | None = None
    longest_loss_streak: int
    tilt_risk: Literal["bajo", "moderado", "alto"]
    recommendation: str


class MLInsights(BaseModel):
    """Explainable ML predictions, counterfactuals, and tilt telemetry."""

    equivalent_tier: Tier
    equivalent_division: str | None = None
    equivalent_rank_display: str
    equivalent_lp: int
    lp_delta_vs_current: int
    predicted_winrate_pct: float
    combined_wr_gain_pct: float
    metric_impacts: list[MLMetricImpact]
    tilt_analysis: TiltAnalysis
    model_card: MLModelCard


class CoachPlan(BaseModel):
    """Prescriptive coaching report produced by Expert System+ML, OpenRouter, or fallback."""

    source: Literal["expert_ml", "openrouter", "fallback"]
    model_used: str
    headline: str
    summary: str
    priority_gaps: list[CoachGapItem]
    champion_tips: list[CoachChampionTip]
    weekly_focus: list[str]
    reality_check: str


class AnalysisResponse(BaseModel):
    """Full prescriptive dashboard payload returned to Screen 3."""

    player_name: str
    tag_line: str
    region: str
    is_demo: bool
    role: Role
    role_label: str
    current_rank: RankInfo
    target_rank: TargetRankOption
    timeframe_value: int
    timeframe_unit: TimeframeUnit
    deadline_days: int
    recent_metrics: PlayerMetrics
    top_champions: list[ChampionStat]
    radar_comparisons: list[MetricComparison]
    priority_gaps: list[MetricComparison]
    montecarlo: MonteCarloComparison
    ml_insights: MLInsights | None = None
    coach_plan: CoachPlan


class HealthResponse(BaseModel):
    """Health & operational observability response."""

    status: str
    app_port: int
    coach_mode: str
    ml_model_ready: bool
    riot_api_configured: bool
    openrouter_configured: bool
    openrouter_model: str
    demo_use_live_ai: bool
    cache_stats: dict[str, int]


class DuoLookupRequest(BaseModel):
    """Input payload for looking up two Riot accounts together."""

    player_a: PlayerLookupRequest
    player_b: PlayerLookupRequest


class DuoAnalyzeRequest(BaseModel):
    """Input payload for DuoQ synergy analysis, 1vs1 comparison, and shared climb simulation."""

    puuid_a: str = Field(..., min_length=3, max_length=128)
    region_a: str = Field(default="EUW1", min_length=2, max_length=8)
    role_a: Role
    puuid_b: str = Field(..., min_length=3, max_length=128)
    region_b: str = Field(default="EUW1", min_length=2, max_length=8)
    role_b: Role
    is_demo: bool = False
    target_tier: Tier
    target_division: str | None = Field(default=None, max_length=4)
    timeframe_value: int = Field(..., ge=1, le=52)
    timeframe_unit: TimeframeUnit = "weeks"
    lp_gain_a: int | None = Field(default=None, ge=10, le=50)
    lp_loss_a: int | None = Field(default=None, ge=10, le=50)
    lp_gain_b: int | None = Field(default=None, ge=10, le=50)
    lp_loss_b: int | None = Field(default=None, ge=10, le=50)


class DuoSummaryResponse(BaseModel):
    """Summary returned on Screen 2 (DuoQ Goal & Comparison setup)."""

    player_a: PlayerSummaryResponse
    player_b: PlayerSummaryResponse
    is_demo: bool
    duo_eligible: bool
    duo_eligibility_note: str
    shared_games_preview: int
    common_available_targets: list[TargetRankOption]
    notice: str | None = None


class DuoChampionCombo(BaseModel):
    """Performance stats for a specific champion pairing played together."""

    champion_a: str
    champion_b: str
    games: int
    wins: int
    losses: int
    winrate_pct: float
    combined_kda: float


class DuoSharedMatchItem(BaseModel):
    """Compact summary of a match played together on the same team."""

    match_id: str
    win: bool
    champion_a: str
    role_a: Role
    kda_a: str
    champion_b: str
    role_b: Role
    kda_b: str
    duration_min: int


class DuoSynergyStats(BaseModel):
    """Empirical DuoQ synergy metrics (or potential synergy when 0 shared games)."""

    shared_games: int
    shared_wins: int
    shared_losses: int
    shared_winrate_pct: float | None = None
    player_a_solo_games: int
    player_a_solo_winrate_pct: float | None = None
    player_a_duo_lift_pct: float | None = None
    player_b_solo_games: int
    player_b_solo_winrate_pct: float | None = None
    player_b_duo_lift_pct: float | None = None
    shared_avg_combined_kp_pct: float | None = None
    shared_avg_combined_deaths: float | None = None
    shared_avg_vision_combined: float | None = None
    synergy_score: int
    synergy_basis: Literal["empirical", "potential"]
    synergy_verdict: str
    role_pair_label: str
    best_combos: list[DuoChampionCombo]
    recent_shared_matches: list[DuoSharedMatchItem]


class HeadToHeadMetric(BaseModel):
    """One head-to-head comparison row between Player A and Player B."""

    metric_key: str
    label: str
    unit: str
    value_a: float
    value_b: float
    score_a: float | None = None
    score_b: float | None = None
    higher_is_better: bool = True
    winner: Literal["A", "B", "tie"]
    comparison_basis: Literal["role_adjusted", "raw"]


class DuoMonteCarloResult(BaseModel):
    """Joint Monte Carlo climb projection using bottleneck LP and Bayesian duo winrate."""

    duo_comparison: MonteCarloComparison
    duo_wr_used_pct: float
    duo_wr_source: Literal["bayesiano_partidas_juntos", "promedio_individual"]
    bottleneck_player: Literal["A", "B", "tie"]
    player_a_solo_p50: int | None = None
    player_b_solo_p50: int | None = None
    duo_p50: int | None = None
    summary_note: str


class DuoCoachPlan(BaseModel):
    """Prescriptive DuoQ & 1vs1 strategy report."""

    source: Literal["expert_ml"] = "expert_ml"
    model_used: str
    headline: str
    summary: str
    role_playbook_title: str
    role_playbook_body: str
    pool_synergy_note: str
    strengths_split: list[str]
    duo_rules: list[str]
    reality_check: str


class DuoPlayerSnapshot(BaseModel):
    """Individual dashboard snapshot for one player inside DuoAnalysisResponse."""

    puuid: str
    player_name: str
    tag_line: str
    region: str
    role: Role
    role_label: str
    current_rank: RankInfo
    recent_metrics: PlayerMetrics
    top_champions: list[ChampionStat]
    radar_comparisons: list[MetricComparison]
    priority_gaps: list[MetricComparison]
    ml_insights: MLInsights | None = None


class DuoAnalysisResponse(BaseModel):
    """Full DuoQ synergy, 1vs1 comparator, joint Monte Carlo, ML, and Duo Coach payload."""

    is_demo: bool
    duo_eligible: bool
    duo_eligibility_note: str
    target_rank: TargetRankOption
    timeframe_value: int
    timeframe_unit: TimeframeUnit
    deadline_days: int
    player_a: DuoPlayerSnapshot
    player_b: DuoPlayerSnapshot
    synergy: DuoSynergyStats
    head_to_head: list[HeadToHeadMetric]
    montecarlo: DuoMonteCarloResult
    coach_plan: DuoCoachPlan
