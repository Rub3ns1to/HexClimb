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
    TiltAnalysis,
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


@lru_cache(maxsize=1)
def load_champion_archetypes() -> dict[str, Any]:
    """Load official champion tags & archetypes synced from Data Dragon."""
    path = DATA_DIR / "champion_archetypes.json"
    if not path.exists():
        return {"patch": "unknown", "champions": {}}
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def get_champion_archetype(raw_name: str) -> dict[str, Any]:
    """Return champion display name, primary archetype, and tags with safe fallback."""
    cleaned = (raw_name or "").strip()
    catalog = load_champion_archetypes().get("champions", {})
    key = cleaned.lower()
    compact_key = key.replace(" ", "").replace("'", "").replace(".", "")
    entry = catalog.get(key) or catalog.get(compact_key)
    if entry:
        return entry
    return {
        "id": cleaned or "Unknown",
        "display_name": format_champion_name(cleaned),
        "title": "",
        "tags": ["Fighter"],
        "primary_archetype": "Fighter",
        "info": {},
    }


def format_champion_name(raw_name: str) -> str:
    """Convert Riot Match-V5 internal champion identifiers to clean display names."""
    cleaned = (raw_name or "").strip()
    if not cleaned:
        return "Desconocido"
    catalog = load_champion_archetypes().get("champions", {})
    key = cleaned.lower()
    if key in catalog and catalog[key].get("display_name"):
        return str(catalog[key]["display_name"])
    mapped = CHAMPION_DISPLAY_NAMES.get(key)
    if mapped:
        return mapped
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", cleaned)


def absolute_lp_to_rank(absolute_lp: float) -> tuple[Tier, str | None, str]:
    """Convert a continuous ladder LP score into nearest (tier, division, display_name)."""
    clamped = max(0, int(round(absolute_lp)))
    if clamped >= 3450:
        return "CHALLENGER", None, format_rank_display("CHALLENGER", None)
    if clamped >= 3050:
        return "GRANDMASTER", None, format_rank_display("GRANDMASTER", None)
    if clamped >= 2800:
        return "MASTER", None, format_rank_display("MASTER", None)

    tier_idx = min(clamped // 400, len(_STANDARD_TIERS) - 1)
    div_idx = min((clamped % 400) // 100, len(_DIVISIONS_ASC) - 1)
    tier = _STANDARD_TIERS[tier_idx]
    division = _DIVISIONS_ASC[div_idx]
    return tier, division, format_rank_display(tier, division)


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
        gold_per_min=round(sum(m.gold_per_min for m in matches) / n, 1),
        control_wards_per_game=round(sum(m.control_wards for m in matches) / n, 2),
        objective_damage_per_game=round(sum(m.objective_damage for m in matches) / n, 0),
        turret_damage_per_game=round(sum(m.turret_damage for m in matches) / n, 0),
        cs_at_10=round(sum(m.cs_at_10 for m in matches) / n, 1),
        time_dead_pct=round(sum(m.time_dead_pct for m in matches) / n, 1),
        epic_takedowns_per_game=round(sum(m.epic_takedowns for m in matches) / n, 2),
    )


def analyze_tilt_and_sessions(matches: list[MatchSummary]) -> TiltAnalysis:
    """Group consecutive matches into ranked sessions and detect post-loss winrate drops."""
    if not matches:
        return TiltAnalysis(
            sessions_detected=0,
            avg_games_per_session=0.0,
            winrate_after_win_pct=None,
            winrate_after_loss_pct=None,
            longest_loss_streak=0,
            tilt_risk="bajo",
            recommendation="Sin suficientes partidas para evaluar patrones de sesión.",
        )

    has_timestamps = all(m.game_creation > 0 for m in matches)
    ordered = (
        sorted(matches, key=lambda m: m.game_creation)
        if has_timestamps
        else list(reversed(matches))
    )

    sessions = 1
    after_win: list[bool] = []
    after_loss: list[bool] = []
    current_loss_streak = 0
    longest_loss_streak = 0

    for idx, match in enumerate(ordered):
        if not match.win:
            current_loss_streak += 1
            longest_loss_streak = max(longest_loss_streak, current_loss_streak)
        else:
            current_loss_streak = 0

        if idx == 0:
            continue

        prev = ordered[idx - 1]
        if has_timestamps:
            gap_ms = match.game_creation - prev.game_creation
            if gap_ms > 5_400_000:  # > 90 min between game starts = new session
                sessions += 1
        if prev.win:
            after_win.append(match.win)
        else:
            after_loss.append(match.win)

    wr_after_win = round((sum(after_win) / len(after_win)) * 100.0, 1) if after_win else None
    wr_after_loss = round((sum(after_loss) / len(after_loss)) * 100.0, 1) if after_loss else None
    avg_games = round(len(ordered) / max(sessions, 1), 1)

    drop = (wr_after_win - wr_after_loss) if (wr_after_win is not None and wr_after_loss is not None) else 0.0
    if longest_loss_streak >= 4 or (wr_after_loss is not None and wr_after_loss < 35.0 and drop >= 15.0):
        risk = "alto"
        rec = (
            f"Riesgo alto de tilt: tras derrota tu WR baja a {wr_after_loss}% (racha máxima {longest_loss_streak}D). "
            "Aplica la regla estricta de parar 20 min si pierdes 2 seguidas."
        )
    elif longest_loss_streak >= 3 or (drop >= 10.0 and avg_games >= 3.5):
        risk = "moderado"
        rec = (
            f"Sesiones medias de {avg_games} partidas con señales moderadas tras derrota "
            f"({wr_after_loss if wr_after_loss is not None else 'N/D'}% WR). Juega en bloques cortos de 3 rankeds."
        )
    else:
        risk = "bajo"
        rec = (
            f"Buena estabilidad mental ({sessions} sesiones, media {avg_games} part./sesión). "
            "Mantén bloques de 3-4 partidas para conservar frescura."
        )

    return TiltAnalysis(
        sessions_detected=sessions,
        avg_games_per_session=avg_games,
        winrate_after_win_pct=wr_after_win,
        winrate_after_loss_pct=wr_after_loss,
        longest_loss_streak=longest_loss_streak,
        tilt_risk=risk,  # type: ignore[arg-type]
        recommendation=rec,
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
