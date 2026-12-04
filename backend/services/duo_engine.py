"""DuoQ synergy detection, 1vs1 head-to-head comparison, joint Monte Carlo, and Duo Expert Coach."""

from __future__ import annotations

from typing import Any

from backend.schemas import (
    ChampionStat,
    DuoChampionCombo,
    DuoCoachPlan,
    DuoMonteCarloResult,
    DuoSharedMatchItem,
    DuoSynergyStats,
    HeadToHeadMetric,
    MatchSummary,
    MetricComparison,
    MLInsights,
    PlayerMetrics,
    RankInfo,
    Role,
    TargetRankOption,
)
from backend.services.metrics_engine import (
    LADDER_STEPS,
    ROLE_LABELS,
    format_champion_name,
    format_rank_display,
    get_champion_archetype,
)
from backend.services.montecarlo import run_comparative_montecarlo, run_single_simulation

_STANDARD_TIER_INDEX: dict[str, int] = {
    "IRON": 0,
    "BRONZE": 1,
    "SILVER": 2,
    "GOLD": 3,
    "PLATINUM": 4,
    "EMERALD": 5,
    "DIAMOND": 6,
}
_APEX_TIERS = ("MASTER", "GRANDMASTER", "CHALLENGER")

_ROLE_COMPATIBILITY: dict[frozenset[Role], tuple[int, int]] = {
    # (empirical bonus / 20, potential bonus / 45)
    frozenset(("JUNGLE", "MIDDLE")): (20, 45),
    frozenset(("BOTTOM", "UTILITY")): (20, 45),
    frozenset(("JUNGLE", "TOP")): (18, 40),
    frozenset(("JUNGLE", "UTILITY")): (18, 40),
    frozenset(("JUNGLE", "BOTTOM")): (15, 34),
    frozenset(("MIDDLE", "UTILITY")): (15, 34),
    frozenset(("TOP", "MIDDLE")): (13, 30),
    frozenset(("MIDDLE", "BOTTOM")): (13, 30),
    frozenset(("TOP", "UTILITY")): (12, 27),
    frozenset(("TOP", "BOTTOM")): (12, 27),
}

_ROLE_PAIR_PLAYBOOK: dict[frozenset[Role], tuple[str, str]] = {
    frozenset(("JUNGLE", "MIDDLE")): (
        "Control 2v2 Mid–Jungla y prioridad de río",
        "Pactad el primer empuje de oleada antes de minuto 3:15 para asegurar doble cangrejo o invasión coordinada. Con prioridad en mid, convertid cada ventaja en Larvas del Vacío y primer dragón sin pelear 3v2 a ciegas.",
    ),
    frozenset(("BOTTOM", "UTILITY")): (
        "Presión de línea Bot–Support y rotaciones a medio juego",
        "Sincronizad el nivel 2 en la segunda oleada y limpiad visión de río antes de cada back conjunto. Tras tirar la torre de bot, rotad juntos a mid para abrir el mapa y proteger al carry en objetivos.",
    ),
    frozenset(("JUNGLE", "TOP")): (
        "Fuerte lado superior y heraldo temprano",
        "Comunicad con antelación si la oleada de top rebota hacia vuestra torre o está en slow-push para preparar dives de 2 hombres. Cada ventaja en top debe traducirse en Larvas del Vacío o Heraldo para romper la primera torreta.",
    ),
    frozenset(("JUNGLE", "UTILITY")): (
        "Enjambre de visión y emboscadas coordinadas",
        "Encadenad backs simultáneos para colocar wards profundos juntos en la jungla rival y limpiar cada corredor con lente reveladora. Vuestro control de tiempos habilita gankeos 3v1 seguros sobre mid o bot.",
    ),
    frozenset(("JUNGLE", "BOTTOM")): (
        "Control del cuadrante inferior y alma de dragón",
        "Preparad ganks cuando la botlane tenga control de arbustos sin flash enemigo, asegurando placas y prioridad para acumular dragones tempranos sin regalar contraganks.",
    ),
    frozenset(("MIDDLE", "UTILITY")): (
        "Roamings cruzados y picks en medio juego",
        "Sincronizad los timings de ward profundo del support con el empuje del midlaner para atrapar rotaciones enemigas entre líneas y dominar el perímetro de Barón y Dragón.",
    ),
    frozenset(("TOP", "MIDDLE")): (
        "Doble amenaza en side-lane (1-3-1) y TP coordinado",
        "Alternad quién empuja la línea lateral con Teleport disponible mientras el otro ancla mid con visión. Evitad empujar más allá del río sin saber dónde están los rivales o sin respuesta en el lado opuesto.",
    ),
    frozenset(("MIDDLE", "BOTTOM")): (
        "Doble fuente de daño y escalado protegido",
        "Escalonad oleadas de oro sin pisaros el farm de mid en minuto 15+: el ADC toma mid con seguridad y el midlaner presiona lateral o flanquea con visión previa.",
    ),
    frozenset(("TOP", "UTILITY")): (
        "Iniciación frontal y protección al carry",
        "Definid antes de cada teamfight quién inicia sobre objetivos prioritarios y quién guarda CC para frenar al asesino rival.",
    ),
    frozenset(("TOP", "BOTTOM")): (
        "Presión opuesta y timing de pelea 5v5",
        "El toplaner absorbe presión en el lado opuesto al siguiente objetivo épico mientras el tirador farmea seguro hasta completar 2-3 objetos clave antes de forzar peleas.",
    ),
}


def check_duo_eligibility(
    rank_a: RankInfo,
    rank_b: RankInfo,
    region_a: str,
    region_b: str,
) -> tuple[bool, str]:
    """Check Solo/Duo ranked queue eligibility between two players."""
    reg_a = region_a.strip().upper()
    reg_b = region_b.strip().upper()
    if reg_a != reg_b:
        return (
            False,
            f"Jugadores en regiones distintas ({reg_a} vs {reg_b}): modo Comparador 1vs1 activo.",
        )

    if rank_a.tier in _APEX_TIERS or rank_b.tier in _APEX_TIERS:
        return (
            False,
            "En Master+ la cola Solo/Duo es estrictamente individual; comparativa 1vs1 activa.",
        )

    if rank_a.tier == "UNRANKED" or rank_b.tier == "UNRANKED":
        return (
            True,
            "Uno o ambos están sin clasificar; elegibilidad de DuoQ sujeta a MMR provisional.",
        )

    idx_a = _STANDARD_TIER_INDEX.get(rank_a.tier, 0)
    idx_b = _STANDARD_TIER_INDEX.get(rank_b.tier, 0)
    tiers_pair = {rank_a.tier, rank_b.tier}

    # Riot rules allow adjacent tiers plus Iron+Silver (tier 0 & 2)
    if abs(idx_a - idx_b) <= 1 or tiers_pair == {"IRON", "SILVER"}:
        return (
            True,
            f"Elegibles para Ranked Solo/Duo ({rank_a.display_name} + {rank_b.display_name}).",
        )

    return (
        False,
        f"Diferencia de liga demasiado alta ({rank_a.display_name} vs {rank_b.display_name}) para DuoQ; modo Comparador 1vs1 activo.",
    )


def get_common_higher_targets(rank_a: RankInfo, rank_b: RankInfo) -> list[TargetRankOption]:
    """Return all ladder targets strictly higher than both players' current ranks."""
    floor_lp = max(rank_a.absolute_lp, rank_b.absolute_lp)
    options = [
        TargetRankOption(
            tier=step_tier,
            division=step_div,
            display_name=format_rank_display(step_tier, step_div),
            absolute_lp=step_lp,
        )
        for step_tier, step_div, step_lp in LADDER_STEPS
        if step_lp > floor_lp
    ]
    if options:
        return options
    return [
        TargetRankOption(
            tier="CHALLENGER",
            division=None,
            display_name=format_rank_display("CHALLENGER", None),
            absolute_lp=3450,
        )
    ]


def find_shared_match_pairs(
    matches_a: list[MatchSummary],
    matches_b: list[MatchSummary],
) -> list[tuple[MatchSummary, MatchSummary]]:
    """Return pairs of MatchSummary records where both players were on the same team."""
    by_id_b = {m.match_id: m for m in matches_b if m.match_id}
    pairs: list[tuple[MatchSummary, MatchSummary]] = []
    for match_a in matches_a:
        match_b = by_id_b.get(match_a.match_id)
        if match_b is None:
            continue
        if match_a.team_id > 0 and match_b.team_id > 0:
            same_team = match_a.team_id == match_b.team_id
        else:
            # Retrocompatible fallback for historical cache/demo fixtures without team_id
            same_team = match_a.win == match_b.win
        if same_team:
            pairs.append((match_a, match_b))
    return pairs


def _format_role_pair_label(role_a: Role, role_b: Role) -> str:
    label_a = ROLE_LABELS[role_a]
    label_b = ROLE_LABELS[role_b]
    if role_a == role_b:
        return f"Mismo rol ({label_a} vs {label_b})"
    return f"{label_a} + {label_b}"


def _build_duo_verdict(score: int, basis: str) -> str:
    if basis == "empirical":
        if score >= 75:
            return "Sinergia muy sólida con resultados demostrados juntos"
        if score >= 55:
            return "Buena sintonía de dúo con margen claro de optimización"
        return "Resultados irregulares juntos: revisad tiempos y objetivos"
    if score >= 75:
        return "Alta compatibilidad de roles y perfiles complementarios"
    if score >= 55:
        return "Sinergia potencial equilibrada para construir en partidas juntos"
    return "Roles o métricas solapadas: exigirá mucha coordinación"


def analyze_shared_matches(
    matches_a: list[MatchSummary],
    matches_b: list[MatchSummary],
    role_a: Role,
    role_b: Role,
    rank_a: RankInfo,
    rank_b: RankInfo,
    radar_a: list[MetricComparison],
    radar_b: list[MetricComparison],
) -> DuoSynergyStats:
    """Compute empirical DuoQ synergy from shared matches or potential synergy when none exist."""
    pairs = find_shared_match_pairs(matches_a, matches_b)
    shared_ids = {m_a.match_id for m_a, _ in pairs}

    solo_a = [m for m in matches_a if m.match_id not in shared_ids]
    solo_b = [m for m in matches_b if m.match_id not in shared_ids]

    solo_a_wr = round((sum(1 for m in solo_a if m.win) / len(solo_a)) * 100.0, 1) if solo_a else None
    solo_b_wr = round((sum(1 for m in solo_b if m.win) / len(solo_b)) * 100.0, 1) if solo_b else None

    role_pair_label = _format_role_pair_label(role_a, role_b)
    emp_role_bonus, pot_role_bonus = _ROLE_COMPATIBILITY.get(
        frozenset((role_a, role_b)),
        (6, 16) if role_a == role_b else (12, 28),
    )

    if pairs:
        shared_games = len(pairs)
        shared_wins = sum(1 for m_a, _ in pairs if m_a.win)
        shared_losses = shared_games - shared_wins
        shared_wr = round((shared_wins / shared_games) * 100.0, 1)

        lift_a = round(shared_wr - solo_a_wr, 1) if solo_a_wr is not None else None
        lift_b = round(shared_wr - solo_b_wr, 1) if solo_b_wr is not None else None

        avg_kp = round(
            sum((m_a.kill_participation + m_b.kill_participation) / 2.0 for m_a, m_b in pairs) / shared_games,
            1,
        )
        avg_deaths = round(
            sum(m_a.deaths + m_b.deaths for m_a, m_b in pairs) / shared_games,
            1,
        )
        avg_vision = round(
            sum(m_a.vision_score + m_b.vision_score for m_a, m_b in pairs) / shared_games,
            1,
        )

        # Aggregate champion combos
        combo_groups: dict[tuple[str, str], list[tuple[MatchSummary, MatchSummary]]] = {}
        for m_a, m_b in pairs:
            c_a = format_champion_name(m_a.champion_name)
            c_b = format_champion_name(m_b.champion_name)
            combo_groups.setdefault((c_a, c_b), []).append((m_a, m_b))

        best_combos: list[DuoChampionCombo] = []
        for (c_a, c_b), grp in combo_groups.items():
            wins = sum(1 for m_a, _ in grp if m_a.win)
            total = len(grp)
            k_sum = sum(m_a.kills + m_b.kills + m_a.assists + m_b.assists for m_a, m_b in grp)
            d_sum = sum(m_a.deaths + m_b.deaths for m_a, m_b in grp)
            best_combos.append(
                DuoChampionCombo(
                    champion_a=c_a,
                    champion_b=c_b,
                    games=total,
                    wins=wins,
                    losses=total - wins,
                    winrate_pct=round((wins / total) * 100.0, 1),
                    combined_kda=round(k_sum / max(d_sum, 1), 2),
                )
            )
        best_combos.sort(key=lambda c: (c.games, c.winrate_pct, c.combined_kda), reverse=True)

        recent_shared = [
            DuoSharedMatchItem(
                match_id=m_a.match_id,
                win=m_a.win,
                champion_a=format_champion_name(m_a.champion_name),
                role_a=m_a.role,
                kda_a=f"{m_a.kills}/{m_a.deaths}/{m_a.assists}",
                champion_b=format_champion_name(m_b.champion_name),
                role_b=m_b.role,
                kda_b=f"{m_b.kills}/{m_b.deaths}/{m_b.assists}",
                duration_min=max(1, round(m_a.game_duration_sec / 60)),
            )
            for m_a, m_b in pairs[:8]
        ]

        bayes_wr = (shared_wins + 2.0) / (shared_games + 4.0)
        wr_pts = bayes_wr * 60.0
        deaths_pts = max(0.0, min(12.0, (13.0 - avg_deaths) * 2.0))
        lifts = [v for v in (lift_a, lift_b) if v is not None]
        avg_lift = sum(lifts) / len(lifts) if lifts else 0.0
        lift_pts = max(0.0, min(8.0, 4.0 + avg_lift * 0.25))
        synergy_score = max(15, min(98, int(round(wr_pts + emp_role_bonus + deaths_pts + lift_pts))))
        synergy_basis: str = "empirical"
    else:
        shared_games = 0
        shared_wins = 0
        shared_losses = 0
        shared_wr = None
        lift_a = None
        lift_b = None
        avg_kp = None
        avg_deaths = None
        avg_vision = None
        best_combos = []
        recent_shared = []

        radar_b_map = {c.metric_key: c for c in radar_b}
        covered_axes = sum(
            1
            for comp_a in radar_a
            if comp_a.radar_player_score >= 100.0
            or (comp_a.metric_key in radar_b_map and radar_b_map[comp_a.metric_key].radar_player_score >= 100.0)
        )
        complement_pts = min(30.0, covered_axes * 6.0)
        lp_diff = abs(rank_a.absolute_lp - rank_b.absolute_lp)
        proximity_pts = max(5.0, 25.0 - (lp_diff / 40.0))
        synergy_score = max(20, min(92, int(round(pot_role_bonus + complement_pts + proximity_pts))))
        synergy_basis = "potential"

    return DuoSynergyStats(
        shared_games=shared_games,
        shared_wins=shared_wins,
        shared_losses=shared_losses,
        shared_winrate_pct=shared_wr,
        player_a_solo_games=len(solo_a),
        player_a_solo_winrate_pct=solo_a_wr,
        player_a_duo_lift_pct=lift_a,
        player_b_solo_games=len(solo_b),
        player_b_solo_winrate_pct=solo_b_wr,
        player_b_duo_lift_pct=lift_b,
        shared_avg_combined_kp_pct=avg_kp,
        shared_avg_combined_deaths=avg_deaths,
        shared_avg_vision_combined=avg_vision,
        synergy_score=synergy_score,
        synergy_basis=synergy_basis,  # type: ignore[arg-type]
        synergy_verdict=_build_duo_verdict(synergy_score, synergy_basis),
        role_pair_label=role_pair_label,
        best_combos=best_combos[:4],
        recent_shared_matches=recent_shared,
    )


def build_head_to_head_comparison(
    metrics_a: PlayerMetrics,
    metrics_b: PlayerMetrics,
    radar_a: list[MetricComparison],
    radar_b: list[MetricComparison],
) -> list[HeadToHeadMetric]:
    """Build 10-row 1vs1 head-to-head table: 5 role-adjusted radar axes + 5 telemetry metrics."""
    rows: list[HeadToHeadMetric] = []
    map_b = {item.metric_key: item for item in radar_b}

    for comp_a in radar_a:
        comp_b = map_b[comp_a.metric_key]
        score_diff = comp_a.radar_player_score - comp_b.radar_player_score
        if abs(score_diff) < 2.0:
            winner = "tie"
        elif score_diff > 0:
            winner = "A"
        else:
            winner = "B"

        rows.append(
            HeadToHeadMetric(
                metric_key=comp_a.metric_key,
                label=comp_a.label,
                unit=comp_a.unit,
                value_a=comp_a.player_value,
                value_b=comp_b.player_value,
                score_a=comp_a.radar_player_score,
                score_b=comp_b.radar_player_score,
                higher_is_better=comp_a.higher_is_better,
                winner=winner,  # type: ignore[arg-type]
                comparison_basis="role_adjusted",
            )
        )

    raw_specs: list[tuple[str, str, str, bool, float]] = [
        ("avg_kda", "KDA medio", "", True, 0.1),
        ("control_wards_per_game", "Control Wards / part.", "", True, 0.2),
        ("objective_damage_per_game", "Daño a objetivos", "", True, 500.0),
        ("cs_at_10", "CS al min 10", "", True, 2.0),
        ("time_dead_pct", "% tiempo muerto", "%", False, 0.5),
    ]

    for key, label, unit, higher_is_better, tie_eps in raw_specs:
        val_a = float(getattr(metrics_a, key))
        val_b = float(getattr(metrics_b, key))
        diff = val_a - val_b
        if abs(diff) <= tie_eps:
            winner = "tie"
        elif (diff > 0 and higher_is_better) or (diff < 0 and not higher_is_better):
            winner = "A"
        else:
            winner = "B"

        rows.append(
            HeadToHeadMetric(
                metric_key=key,
                label=label,
                unit=unit,
                value_a=round(val_a, 2 if key != "objective_damage_per_game" else 0),
                value_b=round(val_b, 2 if key != "objective_damage_per_game" else 0),
                score_a=None,
                score_b=None,
                higher_is_better=higher_is_better,
                winner=winner,  # type: ignore[arg-type]
                comparison_basis="raw",
            )
        )

    return rows


def compute_duo_montecarlo(
    *,
    name_a: str,
    name_b: str,
    rank_a: RankInfo,
    rank_b: RankInfo,
    wr_a_pct: float,
    wr_b_pct: float,
    lp_gain_a: int,
    lp_loss_a: int,
    lp_gain_b: int,
    lp_loss_b: int,
    target_lp: int,
    deadline_days: int,
    synergy: DuoSynergyStats,
    ml_a: MLInsights | None,
    ml_b: MLInsights | None,
    seed: int = 42,
) -> DuoMonteCarloResult:
    """Simulate joint climb pace using bottleneck LP and Empirical-Bayes duo winrate."""
    solo_a_sim = run_single_simulation(
        start_lp=rank_a.absolute_lp,
        goal_lp=target_lp,
        winrate=wr_a_pct / 100.0,
        lp_gain=lp_gain_a,
        lp_loss=lp_loss_a,
        deadline_days=deadline_days,
        label=f"{name_a} en solitario",
        n_simulations=1000,
        seed=seed,
    )
    solo_b_sim = run_single_simulation(
        start_lp=rank_b.absolute_lp,
        goal_lp=target_lp,
        winrate=wr_b_pct / 100.0,
        lp_gain=lp_gain_b,
        lp_loss=lp_loss_b,
        deadline_days=deadline_days,
        label=f"{name_b} en solitario",
        n_simulations=1000,
        seed=seed,
    )

    base_avg_wr = ((wr_a_pct + wr_b_pct) / 2.0) / 100.0
    if synergy.shared_games >= 3 and synergy.shared_winrate_pct is not None:
        weight = synergy.shared_games / (synergy.shared_games + 8.0)
        raw_duo_wr = weight * (synergy.shared_winrate_pct / 100.0) + (1.0 - weight) * base_avg_wr
        duo_wr_source: str = "bayesiano_partidas_juntos"
    else:
        raw_duo_wr = base_avg_wr
        duo_wr_source = "promedio_individual"

    duo_wr = max(0.35, min(0.72, raw_duo_wr))

    if rank_a.absolute_lp < rank_b.absolute_lp:
        bottleneck = "A"
        start_lp = rank_a.absolute_lp
        eff_gain, eff_loss = lp_gain_a, lp_loss_a
    elif rank_b.absolute_lp < rank_a.absolute_lp:
        bottleneck = "B"
        start_lp = rank_b.absolute_lp
        eff_gain, eff_loss = lp_gain_b, lp_loss_b
    else:
        bottleneck = "tie"
        start_lp = rank_a.absolute_lp
        eff_gain = int(round((lp_gain_a + lp_gain_b) / 2.0))
        eff_loss = int(round((lp_loss_a + lp_loss_b) / 2.0))

    gains = [
        ml.combined_wr_gain_pct
        for ml in (ml_a, ml_b)
        if ml is not None and ml.combined_wr_gain_pct > 0.0
    ]
    duo_boost = round(max(1.5, min(8.0, sum(gains) / len(gains))), 1) if gains else 3.0

    duo_comparison = run_comparative_montecarlo(
        start_lp=start_lp,
        goal_lp=target_lp,
        winrate=duo_wr,
        lp_gain=eff_gain,
        lp_loss=eff_loss,
        deadline_days=deadline_days,
        n_simulations=1000,
        seed=seed,
        wr_boost_pct=duo_boost,
        improved_label=f"Escenario Dúo ML (+{duo_boost:g}% WR)",
    )

    duo_p50 = duo_comparison.current_scenario.games_p50
    bottleneck_name = name_a if bottleneck == "A" else name_b if bottleneck == "B" else "ambos"
    source_desc = (
        f"mezcla bayesiana de {synergy.shared_games} partidas juntos ({synergy.shared_winrate_pct}% WR) + base individual"
        if duo_wr_source == "bayesiano_partidas_juntos"
        else "promedio de ambos winrates individuales (sin muestra suficiente juntos)"
    )
    if duo_p50 is not None:
        summary_note = (
            f"Partiendo desde {bottleneck_name} como referencia de LP, necesitáis una mediana de {duo_p50} partidas en dúo "
            f"con {round(duo_wr * 100.0, 1)}% WR ({source_desc})."
        )
    else:
        summary_note = (
            f"Con {round(duo_wr * 100.0, 1)}% WR ({source_desc}), alcanzar el objetivo conjunto en {deadline_days} días "
            "exige aplicar primero las mejoras ML del plan."
        )

    return DuoMonteCarloResult(
        duo_comparison=duo_comparison,
        duo_wr_used_pct=round(duo_wr * 100.0, 1),
        duo_wr_source=duo_wr_source,  # type: ignore[arg-type]
        bottleneck_player=bottleneck,  # type: ignore[arg-type]
        player_a_solo_p50=solo_a_sim.games_p50,
        player_b_solo_p50=solo_b_sim.games_p50,
        duo_p50=duo_p50,
        summary_note=summary_note,
    )


def _pick_anchor(champs: list[ChampionStat]) -> ChampionStat | None:
    if not champs:
        return None
    return max(champs, key=lambda c: (c.games >= 2, c.wins, c.winrate_pct))


def _top_gap_rule(player_name: str, ml: MLInsights | None, gaps: list[MetricComparison]) -> str:
    if ml and ml.metric_impacts:
        top = ml.metric_impacts[0]
        return (
            f"{player_name}: cerrar '{top.label}' ({top.current_value} -> {top.target_value}) "
            f"aporta +{top.estimated_wr_gain_pct}% WR estimado según el modelo ML."
        )
    if gaps:
        top_g = gaps[0]
        return (
            f"{player_name}: prioriza '{top_g.label}' ({top_g.player_value}{top_g.unit} frente a "
            f"{top_g.benchmark_value}{top_g.unit})."
        )
    return f"{player_name}: mantén tus métricas clave por encima del benchmark del rango objetivo."


def build_duo_expert_plan(
    *,
    name_a: str,
    name_b: str,
    role_a: Role,
    role_b: Role,
    rank_a: RankInfo,
    rank_b: RankInfo,
    target_rank: TargetRankOption,
    duo_eligible: bool,
    synergy: DuoSynergyStats,
    head_to_head: list[HeadToHeadMetric],
    champs_a: list[ChampionStat],
    champs_b: list[ChampionStat],
    gaps_a: list[MetricComparison],
    gaps_b: list[MetricComparison],
    ml_a: MLInsights | None,
    ml_b: MLInsights | None,
    montecarlo: DuoMonteCarloResult,
) -> DuoCoachPlan:
    """Generate a deterministic, role- and telemetry-grounded DuoQ / 1vs1 strategy report."""
    if role_a == role_b:
        playbook_title = f"Comparativa espejo en {ROLE_LABELS[role_a]}"
        playbook_body = (
            f"Ambos jugáis principalmente {ROLE_LABELS[role_a]}, por lo que no conviene hacer DuoQ en el mismo rol "
            "si buscáis maximizar LP salvo que uno adopte un rol secundario compatible. Usad esta tabla cara a cara "
            "para copiar las fortalezas del otro."
        )
    else:
        playbook_title, playbook_body = _ROLE_PAIR_PLAYBOOK.get(
            frozenset((role_a, role_b)),
            (
                f"Coordinación {synergy.role_pair_label}",
                "Pactad el plan de oleadas y objetivos cada 3 minutos por voz para convertir prioridades de línea en objetivos neutros.",
            ),
        )

    anchor_a = _pick_anchor(champs_a)
    anchor_b = _pick_anchor(champs_b)
    if anchor_a and anchor_b:
        arch_a = get_champion_archetype(anchor_a.champion_name)
        arch_b = get_champion_archetype(anchor_b.champion_name)
        pool_note = (
            f"Ancla principal de {name_a}: {arch_a['display_name']} [{arch_a['primary_archetype']}] "
            f"({anchor_a.games} part., {anchor_a.winrate_pct}% WR) junto a "
            f"{arch_b['display_name']} [{arch_b['primary_archetype']}] de {name_b} "
            f"({anchor_b.games} part., {anchor_b.winrate_pct}% WR)."
        )
        if synergy.best_combos:
            top_combo = synergy.best_combos[0]
            pool_note += (
                f" Vuestra mejor dupla jugada es {top_combo.champion_a} + {top_combo.champion_b} "
                f"({top_combo.wins}V-{top_combo.losses}D, {top_combo.winrate_pct}% WR)."
            )
    else:
        pool_note = "Aún no hay muestra suficiente de campeones ancla para cruzar arquetipos."

    a_wins = [h.label for h in head_to_head if h.winner == "A"]
    b_wins = [h.label for h in head_to_head if h.winner == "B"]
    strengths_split = [
        f"{name_a} lidera en {len(a_wins)} métricas ({', '.join(a_wins[:3]) or 'equilibrio general'}).",
        f"{name_b} lidera en {len(b_wins)} métricas ({', '.join(b_wins[:3]) or 'equilibrio general'}).",
    ]
    if ml_a and ml_b:
        strengths_split.append(
            f"Nivel ML equivalente: {name_a} rinde como {ml_a.equivalent_rank_display} y {name_b} como {ml_b.equivalent_rank_display}."
        )

    duo_rules = [
        _top_gap_rule(name_a, ml_a, gaps_a),
        _top_gap_rule(name_b, ml_b, gaps_b),
    ]
    if synergy.shared_avg_combined_deaths is not None:
        duo_rules.append(
            f"Techo conjunto de muertes: promediáis {synergy.shared_avg_combined_deaths} muertes entre los dos cuando jugáis juntos; "
            "fijaos un máximo de 8 muertes combinadas antes del minuto 20."
        )
    else:
        duo_rules.append(
            "Regla de primeros objetivos: evitad forzar Dragón o Larvas si alguno de los dos no tiene prioridad de oleada."
        )

    tilt_targets = [
        (name_a, ml_a.tilt_analysis if ml_a else None),
        (name_b, ml_b.tilt_analysis if ml_b else None),
    ]
    high_tilt = [
        f"{p_name} presenta riesgo {t.tilt_risk} de tilt (racha máx. {t.longest_loss_streak}D)"
        for p_name, t in tilt_targets
        if t is not None and t.tilt_risk in ("alto", "moderado")
    ]
    if high_tilt:
        duo_rules.append(f"Protocolo mental del dúo: {' y '.join(high_tilt)}. Pactad descanso obligatorio de 15 min tras 2 derrotas seguidas.")
    else:
        duo_rules.append("Buena estabilidad mental en ambos perfiles: jugad bloques de 3-4 rankeds antes de revisar repeticiones.")

    curr_mc = montecarlo.duo_comparison.current_scenario
    imp_mc = montecarlo.duo_comparison.improved_scenario
    reality_check = (
        f"Objetivo {target_rank.display_name} desde {rank_a.display_name} y {rank_b.display_name}: "
        f"probabilidad de lograrlo en plazo de {curr_mc.success_rate_in_deadline_pct}% con vuestro WR base ({curr_mc.winrate_pct}%) "
        f"y de {imp_mc.success_rate_in_deadline_pct}% en '{imp_mc.label}' ({imp_mc.winrate_pct}% WR)."
    )

    if synergy.shared_games > 0:
        headline = (
            f"Sinergia {synergy.synergy_score}/100 ({synergy.shared_wins}V-{synergy.shared_losses}D juntos) hacia {target_rank.display_name}"
        )
        summary = (
            f"{name_a} y {name_b} registran {synergy.shared_winrate_pct}% WR en {synergy.shared_games} partidas compartidas "
            f"({synergy.role_pair_label}). "
            + ("Lista de ruta DuoQ optimizada para subir juntos." if duo_eligible else "Análisis comparado 1vs1 activo (cola DuoQ restringida por liga o región).")
        )
    else:
        headline = f"Comparativa 1vs1 y potencial {synergy.synergy_score}/100 hacia {target_rank.display_name}"
        summary = (
            f"No hay partidas recientes compartidas entre {name_a} y {name_b}; "
            "el informe cruza sus radares por rol, nivel ML equivalente y proyección conjunta."
        )

    return DuoCoachPlan(
        source="expert_ml",
        model_used="Sistema Experto + ML DuoQ",
        headline=headline,
        summary=summary,
        role_playbook_title=playbook_title,
        role_playbook_body=playbook_body,
        pool_synergy_note=pool_note,
        strengths_split=strengths_split,
        duo_rules=duo_rules,
        reality_check=reality_check,
    )
