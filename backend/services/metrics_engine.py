"""Metrics aggregation, role detection, ladder LP math, and benchmark gap analysis."""

from __future__ import annotations

import json
import re
from collections import Counter
from functools import lru_cache
from typing import Any

from backend.config import DATA_DIR
from backend.schemas import (
    ChampionStat,
    MatchSummary,
    MetricComparison,
    PlayerMetrics,
    RankInfo,
    Role,
    TargetRankOption,
    Tier,
)

ROLE_LABELS: dict[Role, str] = {
    "TOP": "Top",
    "JUNGLE": "Jungla",
    "MIDDLE": "Mid",
    "BOTTOM": "ADC / Bot",
    "UTILITY": "Support",
}

TIER_LABELS: dict[Tier, str] = {
    "UNRANKED": "Sin clasificar",
    "IRON": "Hierro",
    "BRONZE": "Bronce",
    "SILVER": "Plata",
    "GOLD": "Oro",
    "PLATINUM": "Platino",
    "EMERALD": "Esmeralda",
    "DIAMOND": "Diamante",
    "MASTER": "Master",
    "GRANDMASTER": "Grandmaster",
    "CHALLENGER": "Challenger",
}

_STANDARD_TIERS: tuple[Tier, ...] = (
    "IRON",
    "BRONZE",
    "SILVER",
    "GOLD",
    "PLATINUM",
    "EMERALD",
    "DIAMOND",
)
_DIVISIONS_ASC: tuple[str, ...] = ("IV", "III", "II", "I")

LADDER_STEPS: list[tuple[Tier, str | None, int]] = []
for _tier_idx, _tier in enumerate(_STANDARD_TIERS):
    for _div_idx, _div in enumerate(_DIVISIONS_ASC):
        LADDER_STEPS.append((_tier, _div, _tier_idx * 400 + _div_idx * 100))

LADDER_STEPS.extend(
    [
        ("MASTER", None, 2800),
        ("GRANDMASTER", None, 3050),
        ("CHALLENGER", None, 3450),
    ]
)

_STEP_LOOKUP: dict[tuple[str, str | None], int] = {
    (tier, div): lp for tier, div, lp in LADDER_STEPS
}

METRIC_DEFINITIONS: list[dict[str, Any]] = [
    {
        "key": "cs_per_min",
        "label": "CS / min",
        "unit": "/min",
        "higher_is_better": True,
    },
    {
        "key": "deaths_per_game",
        "label": "Muertes / partida",
        "unit": "/part.",
        "higher_is_better": False,
    },
    {
        "key": "vision_score",
        "label": "Puntuación de visión",
        "unit": "pts",
        "higher_is_better": True,
    },
    {
        "key": "kill_participation",
        "label": "Participación en kills",
        "unit": "%",
        "higher_is_better": True,
    },
    {
        "key": "damage_per_min",
        "label": "Daño / min",
        "unit": "/min",
        "higher_is_better": True,
    },
]

CHAMPION_DISPLAY_NAMES: dict[str, str] = {
    "monkeyking": "Wukong",
    "wukong": "Wukong",
    "xinzhao": "Xin Zhao",
    "leesin": "Lee Sin",
    "aurelionsol": "Aurelion Sol",
    "jarvaniv": "Jarvan IV",
    "masteryi": "Master Yi",
    "missfortune": "Miss Fortune",
    "drmundo": "Dr. Mundo",
    "tahmkench": "Tahm Kench",
    "twistedfate": "Twisted Fate",
    "khazix": "Kha'Zix",
    "chogath": "Cho'Gath",
    "velkoz": "Vel'Koz",
    "kogmaw": "Kog'Maw",
    "reksai": "Rek'Sai",
    "kaisa": "Kai'Sa",
    "belveth": "Bel'Veth",
    "ksante": "K'Sante",
    "renata": "Renata Glasc",
    "nunu": "Nunu & Willump",
    "fiddlesticks": "Fiddlesticks",
    "leblanc": "LeBlanc",
}


def format_champion_name(raw_name: str) -> str:
    """Convert Riot Match-V5 internal champion identifiers to clean display names."""
    cleaned = (raw_name or "").strip()
    if not cleaned:
        return "Desconocido"
    mapped = CHAMPION_DISPLAY_NAMES.get(cleaned.lower())
    if mapped:
        return mapped
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", cleaned)


@lru_cache(maxsize=1)
def load_benchmarks() -> dict[str, dict[str, dict[str, float]]]:
    """Load structured rank-and-role benchmarks from disk."""
    path = DATA_DIR / "benchmarks.json"
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def format_rank_display(tier: str, division: str | None, lp: int | None = None) -> str:
    """Format a human-readable Spanish rank label."""
    tier_upper = tier.upper()
    tier_label = TIER_LABELS.get(tier_upper, tier_upper.title())  # type: ignore[arg-type]
    if tier_upper == "UNRANKED":
        return tier_label
    if tier_upper in ("MASTER", "GRANDMASTER", "CHALLENGER") or not division:
        base = tier_label
    else:
        base = f"{tier_label} {division.upper()}"
    if lp is not None:
        return f"{base} ({lp} LP)"
    return base


def rank_to_absolute_lp(tier: str, division: str | None, lp: int = 0) -> int:
    """Map current rank + LP onto a continuous linear LP scale."""
    tier_upper = tier.upper()
    if tier_upper == "UNRANKED":
        return 400  # Baseline equivalent to Bronze IV 0 LP for target simulation
    if tier_upper in ("MASTER", "GRANDMASTER", "CHALLENGER"):
        return 2800 + max(0, int(lp))
    div_upper = (division or "IV").upper()
    base = _STEP_LOOKUP.get((tier_upper, div_upper), 400)
    return base + max(0, min(int(lp), 100))


def target_rank_to_absolute_lp(tier: str, division: str | None) -> int:
    """Resolve target rank into linear ladder LP."""
    tier_upper = tier.upper()
    if tier_upper in ("MASTER", "GRANDMASTER", "CHALLENGER"):
        return _STEP_LOOKUP[(tier_upper, None)]
    div_upper = (division or "IV").upper()
    if (tier_upper, div_upper) not in _STEP_LOOKUP:
        raise ValueError(f"Rango objetivo inválido: {tier_upper} {div_upper}")
    return _STEP_LOOKUP[(tier_upper, div_upper)]


def build_rank_info(rank_data: dict[str, Any]) -> RankInfo:
    """Build a RankInfo object from raw rank dictionary."""
    tier: Tier = str(rank_data.get("tier", "UNRANKED")).upper()  # type: ignore[assignment]
    division = rank_data.get("division")
    if tier in ("UNRANKED", "MASTER", "GRANDMASTER", "CHALLENGER"):
        division = None
    elif division:
        division = str(division).upper()

    lp = int(rank_data.get("lp", 0))
    wins = int(rank_data.get("wins", 0))
    losses = int(rank_data.get("losses", 0))
    total = wins + losses
    winrate_pct = round((wins / total) * 100.0, 1) if total > 0 else 50.0
    abs_lp = rank_to_absolute_lp(tier, division, lp)

    return RankInfo(
        tier=tier,
        division=division,
        lp=lp,
        wins=wins,
        losses=losses,
        winrate_pct=winrate_pct,
        display_name=format_rank_display(tier, division),
        absolute_lp=abs_lp,
    )


def get_higher_target_options(tier: str, division: str | None, lp: int = 0) -> list[TargetRankOption]:
    """Return all ladder ranks strictly higher than the player's current rank."""
    current_abs = rank_to_absolute_lp(tier, division, lp)
    options: list[TargetRankOption] = []
    for step_tier, step_div, step_lp in LADDER_STEPS:
        if step_lp > current_abs:
            options.append(
                TargetRankOption(
                    tier=step_tier,
                    division=step_div,
                    display_name=format_rank_display(step_tier, step_div),
                    absolute_lp=step_lp,
                )
            )
    return options


def estimate_lp_gains(winrate_pct: float, total_games: int) -> tuple[int, int]:
    """Estimate realistic (+LP, -LP) based on season winrate when exact MMR is unknown."""
    if total_games < 20:
        return 25, 25
    delta = round((winrate_pct - 50.0) / 3.0)
    delta = max(-4, min(4, int(delta)))
    lp_gain = max(20, min(30, 25 + delta))
    lp_loss = max(20, min(30, 25 - delta))
    return lp_gain, lp_loss


def filter_valid_matches(
    raw_matches: list[dict[str, Any] | MatchSummary],
    limit: int = 20,
) -> list[MatchSummary]:
    """Filter out remakes (< 300s) and validate up to `limit` matches."""
    valid: list[MatchSummary] = []
    for item in raw_matches:
        match = item if isinstance(item, MatchSummary) else MatchSummary(**item)
        if match.is_remake or match.game_duration_sec < 300:
            continue
        valid.append(match)
        if len(valid) >= limit:
            break
    return valid


def detect_primary_role(matches: list[MatchSummary]) -> tuple[Role, dict[str, int]]:
    """Detect the player's most played role and return per-role game counts."""
    counts: dict[str, int] = {role: 0 for role in ROLE_LABELS}
    if not matches:
        return "MIDDLE", counts

    counter = Counter(match.role for match in matches)
    for role in counts:
        counts[role] = counter.get(role, 0)

    primary_role: Role = max(counter.items(), key=lambda item: item[1])[0]  # type: ignore[assignment]
    return primary_role, counts


def compute_champion_stats(matches: list[MatchSummary], limit: int = 5) -> list[ChampionStat]:
    """Aggregate recent performance per champion ordered by frequency and winrate."""
    grouped: dict[str, list[MatchSummary]] = {}
    for match in matches:
        display_name = format_champion_name(match.champion_name)
        grouped.setdefault(display_name, []).append(match)

    stats: list[ChampionStat] = []
    for champ, games in grouped.items():
        total = len(games)
        wins = sum(1 for g in games if g.win)
        losses = total - wins
        total_kills = sum(g.kills for g in games)
        total_deaths = sum(g.deaths for g in games)
        total_assists = sum(g.assists for g in games)
        avg_kda = round((total_kills + total_assists) / max(total_deaths, 1), 2)
        stats.append(
            ChampionStat(
                champion_name=champ,
                games=total,
                wins=wins,
                losses=losses,
                winrate_pct=round((wins / total) * 100.0, 1),
                avg_kda=avg_kda,
                avg_cs_per_min=round(sum(g.cs_per_min for g in games) / total, 2),
                avg_damage_per_min=round(sum(g.damage_per_min for g in games) / total, 1),
            )
        )

    stats.sort(key=lambda item: (item.games, item.winrate_pct, item.avg_kda), reverse=True)
    return stats[:limit]


def compute_player_metrics(matches: list[MatchSummary]) -> PlayerMetrics:
    """Compute averages for the 5 radar metrics across the valid match sample."""
    n = len(matches)
    if n == 0:
        return PlayerMetrics(
            games_analyzed=0,
            recent_winrate_pct=50.0,
            cs_per_min=0.0,
            deaths_per_game=0.0,
            vision_score=0.0,
            kill_participation=0.0,
            damage_per_min=0.0,
            avg_kda=0.0,
        )

    wins = sum(1 for m in matches if m.win)
    total_kills = sum(m.kills for m in matches)
    total_deaths = sum(m.deaths for m in matches)
    total_assists = sum(m.assists for m in matches)

    return PlayerMetrics(
        games_analyzed=n,
        recent_winrate_pct=round((wins / n) * 100.0, 1),
        cs_per_min=round(sum(m.cs_per_min for m in matches) / n, 2),
        deaths_per_game=round(sum(m.deaths for m in matches) / n, 2),
        vision_score=round(sum(m.vision_score for m in matches) / n, 1),
        kill_participation=round(sum(m.kill_participation for m in matches) / n, 1),
        damage_per_min=round(sum(m.damage_per_min for m in matches) / n, 1),
        avg_kda=round((total_kills + total_assists) / max(total_deaths, 1), 2),
    )


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def compare_against_benchmark(
    metrics: PlayerMetrics,
    target_tier: str,
    role: Role,
) -> tuple[list[MetricComparison], list[MetricComparison]]:
    """Compare player metrics to target rank & role benchmarks and rank priority gaps."""
    benchmarks = load_benchmarks()
    tier_key = target_tier.upper()
    if tier_key == "UNRANKED" or tier_key not in benchmarks:
        tier_key = "BRONZE"

    role_benchmarks = benchmarks[tier_key].get(role) or benchmarks[tier_key]["MIDDLE"]

    comparisons: list[MetricComparison] = []
    for meta in METRIC_DEFINITIONS:
        key = meta["key"]
        higher_is_better = bool(meta["higher_is_better"])
        player_val = float(getattr(metrics, key))
        bench_val = float(role_benchmarks[key])

        if higher_is_better:
            gap_val = round(player_val - bench_val, 2)
            gap_pct = round(((player_val - bench_val) / max(bench_val, 0.01)) * 100.0, 1)
            radar_score = round(_clamp((player_val / max(bench_val, 0.01)) * 100.0, 25.0, 145.0), 1)
        else:
            # Polarity inversion for deaths_per_game: fewer deaths = positive gap & higher radar score
            gap_val = round(bench_val - player_val, 2)
            gap_pct = round(((bench_val - player_val) / max(bench_val, 0.1)) * 100.0, 1)
            radar_score = round(_clamp((bench_val / max(player_val, 0.5)) * 100.0, 25.0, 145.0), 1)

        if gap_pct >= 3.0:
            status = "above"
        elif gap_pct <= -3.0:
            status = "below"
        else:
            status = "on_par"

        comparisons.append(
            MetricComparison(
                metric_key=key,
                label=meta["label"],
                unit=meta["unit"],
                player_value=round(player_val, 2),
                benchmark_value=round(bench_val, 2),
                gap_value=gap_val,
                gap_pct=gap_pct,
                radar_player_score=radar_score,
                radar_benchmark_score=100.0,
                higher_is_better=higher_is_better,
                status=status,  # type: ignore[arg-type]
            )
        )

    candidates = comparisons
    if role == "UTILITY":
        non_cs = [c for c in comparisons if c.metric_key != "cs_per_min"]
        if any(c.gap_pct < 0 for c in non_cs) or len(non_cs) >= 3:
            candidates = non_cs

    sorted_by_need = sorted(candidates, key=lambda item: item.gap_pct)
    negative_gaps = [item for item in sorted_by_need if item.gap_pct < 0]
    if len(negative_gaps) >= 2:
        priority_gaps = negative_gaps[:3]
    else:
        priority_gaps = sorted_by_need[:3]

    return comparisons, priority_gaps
