"""Rule-based Expert System grounded on ML counterfactuals, Data Dragon archetypes & map telemetry."""

from __future__ import annotations

from backend.schemas import (
    ChampionStat,
    CoachChampionTip,
    CoachGapItem,
    CoachPlan,
    MetricComparison,
    MLInsights,
    MonteCarloComparison,
    PlayerMetrics,
    RankInfo,
    Role,
    TargetRankOption,
)
from backend.services.metrics_engine import (
    ROLE_LABELS,
    format_champion_name,
    get_champion_archetype,
    load_benchmarks,
)

_ARCHETYPE_TIPS_BY_ROLE: dict[tuple[str, Role], str] = {
    ("Fighter", "JUNGLE"): "Como luchador de jungla, busca escaramuzas 2v2 en río cuando tus líneas tengan prioridad y encadena campamentos completos entre ganks.",
    ("Fighter", "TOP"): "Aprovecha la presión 1v1 en calle lateral tras minuto 14 para forzar que el rival envíe dos defensores y abrir objetivos en el lado opuesto.",
    ("Tank", "JUNGLE"): "Prioriza limpiar rápido hacia tus carriles con más daño y reserva tu definitiva para asegurar el primer enganche sobre el carry rival en objetivos.",
    ("Tank", "UTILITY"): "Controla los arbustos clave antes de Dragón/Barón y decide cuándo iniciar o quedarte protegiendo a tu ADC según quién tenga Flash.",
    ("Assassin", "JUNGLE"): "Limpia visión con Lente del Oráculo antes de rodear ángulos de flanco; no entres primero en peleas 5v5 frontales sin esperar cooldowns rivales.",
    ("Assassin", "MIDDLE"): "Empuja rápido la oleada de medio y desaparece hacia el río para presionar al jungla o botlane rival antes de volver a tu torre.",
    ("Mage", "MIDDLE"): "Mantén distancia máxima de casteo, prioriza la limpieza de oleadas de cañón y llega con maná completo a las disputas de río.",
    ("Marksman", "BOTTOM"): "Prioriza farm constante en medio tras caer la primera torre de bot y mantente detrás de tu línea frontal atacando al objetivo más cercano seguro.",
    ("Support", "UTILITY"): "Sincroniza tus resets con tu jungla para colocar 2 Control Wards profundos 60 segundos antes de cada objetivo épico.",
}

_DISCIPLINE_TIPS_BY_ROLE: dict[Role, str] = {
    "JUNGLE": "Evita forzar invasiones o peleas de río sin prioridad en las líneas cercanas; entra como segundo iniciador o tras verificar dónde está el soporte rival.",
    "TOP": "No empujes más allá de mitad de calle sin visión del jungla enemigo y reserva tus herramientas de escape para tradear con seguridad.",
    "MIDDLE": "Juega pegado al lado del mapa donde tengas visión de tu jungla y evita gastar tu habilidad de movilidad ofensivamente sin información.",
    "BOTTOM": "Mantén distancia de amenazas de engage hasta que gasten su CC clave y prioriza sobrevivir en la pelea antes de perseguir bajas.",
    "UTILITY": "No limpies arbustos profundos en solitario sin tu jungla cerca y guarda tus habilidades de control para proteger a tu carry principal.",
}


def _build_expert_gap_item(
    *,
    gap: MetricComparison,
    role: Role,
    target_display: str,
    metrics: PlayerMetrics,
    wr_gain_pct: float | None,
) -> CoachGapItem:
    """Produce a data-grounded diagnostic combining benchmark gap, map telemetry, and ML impact."""
    key = gap.metric_key
    p_val = gap.player_value
    b_val = gap.benchmark_value
    ml_note = f" (impacto ML estimado: +{wr_gain_pct:.1f}% WR)" if wr_gain_pct and wr_gain_pct > 0 else ""

    if key == "cs_per_min":
        early_info = f" Tu CS al min 10 es {metrics.cs_at_10}." if metrics.cs_at_10 > 0 else ""
        if role == "JUNGLE":
            diagnosis = (
                f"Promedias {p_val} CS/min frente a {b_val} en {target_display} ({gap.gap_pct:+.1f}%).{early_info}{ml_note} "
                "Perder ciclos de campamentos en mid-game retrasa tu nivel frente al jungla enemigo."
            )
            drill = (
                "Encadena cuadrantes completos antes de forzar ganks de bajo porcentaje y sincroniza tus resets "
                "45s antes de cada Dragón o Vacuolarvas para limpiar de salida hacia el objetivo."
            )
        else:
            diagnosis = (
                f"Promedias {p_val} CS/min frente a {b_val} en {target_display} ({gap.gap_pct:+.1f}%).{early_info}{ml_note} "
                "Cada minuto por debajo del estándar retrasa tu segundo objeto clave en las peleas decisivas."
            )
            drill = (
                "Tras minuto 14 rota a la calle lateral libre en lugar de compartir farm en medio y aplica "
                "la regla de reset justo tras limpiar la oleada de cañón."
            )
        target_str = f"Subir de {p_val} a {b_val} CS/min"

    elif key == "deaths_per_game":
        dead_info = (
            f" Pasas el {metrics.time_dead_pct}% de la partida muerto." if metrics.time_dead_pct > 0 else ""
        )
        diagnosis = (
            f"Registras {p_val} muertes/partida frente al estándar de {b_val} en {target_display} ({gap.gap_pct:+.1f}%).{dead_info}{ml_note} "
            "Morir antes de objetivos neutrales regala tempo, torres y control de mapa."
        )
        if role == "JUNGLE":
            drill = (
                "No invadas ni contestes objetivos sin prioridad en las líneas cercanas. Tras ganar una escaramuza, "
                "resetea con tu oro en lugar de alargar jugadas sin definitivas ni visión."
            )
        else:
            drill = (
                "Antes de cruzar el río sin ver al jungla rival, verifica si tienes Flash disponible; "
                "si ya cobraste ventaja en línea, resetea a base en vez de quedarte a poca vida."
            )
        target_str = f"Reducir de {p_val} a ≤ {b_val} muertes/part."

    elif key == "vision_score":
        cw_info = (
            f" Compras {metrics.control_wards_per_game} Control Wards/part."
            if metrics.control_wards_per_game >= 0
            else ""
        )
        diagnosis = (
            f"Tu puntuación de visión es {p_val} frente a {b_val} en {target_display} ({gap.gap_pct:+.1f}%).{cw_info}{ml_note} "
            "Falta control preventivo en accesos de jungla y río antes de rotar."
        )
        if role == "UTILITY":
            drill = (
                "Cambia a Lente del Oráculo al completar tu objeto de soporte, lleva siempre 2 Control Wards "
                "en mochila desde el min 12 y limpia visión 60s antes de Dragón/Barón."
            )
        elif role == "JUNGLE":
            drill = (
                "Cambia a Lente del Oráculo en tu segundo reset para limpiar centinelas antes de gankear y "
                "planta 1 Control Ward en el foso antes de iniciar Vacuolarvas o Dragón."
            )
        else:
            drill = (
                "Compra al menos 1 Control Ward en tus primeros 3 resets para proteger tu flanco débil "
                "y usa tu trinket en el acceso al río antes de presionar torre rival."
            )
        target_str = f"Subir de {p_val} a {b_val} pts de visión"

    elif key == "kill_participation":
        epic_info = (
            f" Participas en {metrics.epic_takedowns_per_game} objetivos épicos/part."
            if metrics.epic_takedowns_per_game > 0
            else ""
        )
        diagnosis = (
            f"Tu participación en kills es {p_val}% frente al {b_val}% de {target_display} ({gap.gap_pct:+.1f}%).{epic_info}{ml_note} "
            "Llegas tarde a las primeras escaramuzas que deciden la ventaja del equipo."
        )
        if role == "JUNGLE":
            drill = (
                "Orienta tu ruta inicial hacia el carril con mejor setup de CC y sincroniza tus ganks con "
                "los timers de Escurridizo, Vacuolarvas y primer Dragón."
            )
        else:
            drill = (
                "Empuja prioridad antes de cada objetivo neutral, mira el minimapa cada 4 segundos cuando "
                "tengas ventaja y acompaña a tu jungla en invasiones o peleas de río."
            )
        target_str = f"Subir KP del {p_val}% al {b_val}%"

    else:
        obj_info = (
            f" (daño a objetivos: {int(metrics.objective_damage_per_game):,}/part.).".replace(",", ".")
            if metrics.objective_damage_per_game > 0
            else ""
        )
        diagnosis = (
            f"Tu daño/min es {p_val} frente a {b_val} en {target_display} ({gap.gap_pct:+.1f}%).{obj_info}{ml_note} "
            "Necesitas convertir tu tiempo vivo en más daño efectivo en peleas de objetivos."
        )
        if role == "JUNGLE":
            drill = (
                "Llega con vida completa y definitiva disponible a las peleas del min 10 al 22 y evita perder "
                "tiempo en ganks improductivos que frenan tu segundo objeto."
            )
        else:
            drill = (
                "Castiga en línea cuando el rival gaste su habilidad principal de farmeo y llega posicionado "
                "con recursos completos a las peleas 5v5 por el tercer Dragón o Barón."
            )
        target_str = f"Subir de {p_val} a {b_val} daño/min"

    return CoachGapItem(
        metric_key=key,
        metric_label=gap.label,
        diagnosis=diagnosis,
        actionable_drill=drill,
        target_benchmark=target_str,
    )


def _build_expert_champion_tip(
    *,
    champ: ChampionStat,
    index: int,
    role: Role,
    role_label: str,
    role_bench: dict[str, float],
    anchor_champ: ChampionStat | None,
    used_angles: set[str],
) -> CoachChampionTip:
    """Generate a unique, archetype-aware tip for each champion using Data Dragon tags."""
    arch = get_champion_archetype(champ.champion_name)
    name = arch["display_name"]
    primary_arch = str(arch.get("primary_archetype", "Fighter"))
    archetype_rule = _ARCHETYPE_TIPS_BY_ROLE.get(
        (primary_arch, role),
        f"Adapta tu ritmo de {role_label} aprovechando los picos de poder de {name} ({primary_arch}) alrededor de objetivos neutrales.",
    )
    bench_cs = float(role_bench.get("cs_per_min", 6.2))
    bench_dpm = float(role_bench.get("damage_per_min", 600.0))

    if champ.games >= 3 and champ.winrate_pct >= 55.0 and "core_carry" not in used_angles:
        used_angles.add("core_carry")
        return CoachChampionTip(
            champion_name=name,
            tip=(
                f"{name} [{primary_arch}] es tu ancla más rentable ({champ.games} part., {champ.winrate_pct}% WR, "
                f"{champ.avg_kda} KDA). {archetype_rule}"
            ),
        )

    if champ.games <= 2 and champ.winrate_pct < 50.0 and "trim_pool" not in used_angles:
        used_angles.add("trim_pool")
        anchor_hint = (
            f" y prioriza {format_champion_name(anchor_champ.champion_name)} ({anchor_champ.winrate_pct}% WR)"
            if anchor_champ and format_champion_name(anchor_champ.champion_name) != name
            else ""
        )
        return CoachChampionTip(
            champion_name=name,
            tip=(
                f"Muestra corta con {name} [{primary_arch}] ({champ.games} part., {champ.winrate_pct}% WR). "
                f"Evita picks circunstanciales en Solo/Duo{anchor_hint}; resérvalo para normales hasta dominar sus picos."
            ),
        )

    if (champ.avg_kda < 2.2 or champ.winrate_pct < 45.0) and "discipline_kda" not in used_angles:
        used_angles.add("discipline_kda")
        discipline_rule = _DISCIPLINE_TIPS_BY_ROLE.get(
            role,
            "reduce riesgos innecesarios sin visión y juega alrededor de tus ventanas de definitiva.",
        )
        return CoachChampionTip(
            champion_name=name,
            tip=(
                f"Con {name} [{primary_arch}] ({champ.games} part., {champ.winrate_pct}% WR, {champ.avg_kda} KDA) "
                f"estás asumiendo peleas desfavorables. {discipline_rule}"
            ),
        )

    if role != "UTILITY" and champ.avg_cs_per_min < bench_cs - 0.25 and "tempo_cs" not in used_angles:
        used_angles.add("tempo_cs")
        return CoachChampionTip(
            champion_name=name,
            tip=(
                f"En {champ.games} partidas con {name} [{primary_arch}] promedias {champ.avg_cs_per_min} CS/min "
                f"(objetivo del rol: {bench_cs}). Mejora tu eficiencia de farm antes de forzar rotaciones largas."
            ),
        )

    if champ.avg_damage_per_min < bench_dpm * 0.88 and "impact_dpm" not in used_angles:
        used_angles.add("impact_dpm")
        return CoachChampionTip(
            champion_name=name,
            tip=(
                f"Con {name} [{primary_arch}] registras {champ.avg_damage_per_min} daño/min (meta ~{round(bench_dpm)}/min). "
                f"{archetype_rule}"
            ),
        )

    backup_variants = [
        f"Con {name} [{primary_arch}] ({champ.games} part., {champ.winrate_pct}% WR, {champ.avg_kda} KDA), {archetype_rule}",
        f"{name} [{primary_arch}] suma {champ.avg_damage_per_min} daño/min y {champ.avg_cs_per_min} CS/min: revisa tus resets 45s antes de cada Dragón.",
        f"Con {name} ({champ.winrate_pct}% WR), coordina tus peleas alrededor de tu aliado con mayor ventaja en mid-game.",
    ]
    return CoachChampionTip(champion_name=name, tip=backup_variants[index % len(backup_variants)])


def build_expert_coach_plan(
    *,
    role: Role,
    current_rank: RankInfo,
    target_rank: TargetRankOption,
    deadline_days: int,
    recent_metrics: PlayerMetrics,
    top_champions: list[ChampionStat],
    priority_gaps: list[MetricComparison],
    montecarlo: MonteCarloComparison,
    ml_insights: MLInsights | None = None,
    plan_source: str = "expert_ml",
    model_label: str | None = None,
) -> CoachPlan:
    """Generate the full Expert System + ML prescriptive plan at zero external API cost."""
    role_label = ROLE_LABELS[role]
    impact_by_key = (
        {imp.metric_key: imp.estimated_wr_gain_pct for imp in ml_insights.metric_impacts}
        if ml_insights
        else {}
    )

    gap_items = [
        _build_expert_gap_item(
            gap=gap,
            role=role,
            target_display=target_rank.display_name,
            metrics=recent_metrics,
            wr_gain_pct=impact_by_key.get(gap.metric_key),
        )
        for gap in priority_gaps[:3]
    ]

    benchmarks = load_benchmarks()
    tier_key = target_rank.tier if target_rank.tier in benchmarks else "PLATINUM"
    role_bench = benchmarks[tier_key].get(role) or benchmarks[tier_key]["MIDDLE"]

    anchor_champ = max(
        top_champions,
        key=lambda c: (c.games >= 3, c.wins, c.winrate_pct),
        default=None,
    )
    used_angles: set[str] = set()
    champion_tips = [
        _build_expert_champion_tip(
            champ=champ,
            index=idx,
            role=role,
            role_label=role_label,
            role_bench=role_bench,
            anchor_champ=anchor_champ,
            used_angles=used_angles,
        )
        for idx, champ in enumerate(top_champions[:3])
    ]

    curr_mc = montecarlo.current_scenario
    imp_mc = montecarlo.improved_scenario
    top_impact_label = (
        f"{ml_insights.metric_impacts[0].label.lower()} (+{ml_insights.metric_impacts[0].estimated_wr_gain_pct:.1f}% WR ML)"
        if ml_insights and ml_insights.metric_impacts
        else (gap_items[0].metric_label.lower() if gap_items else "consistencia")
    )

    ml_equiv_note = ""
    if ml_insights:
        delta = ml_insights.lp_delta_vs_current
        if delta >= 100:
            ml_equiv_note = (
                f"El modelo ML evalúa tu rendimiento reciente al nivel de {ml_insights.equivalent_rank_display} "
                f"(+{delta} LP por encima de tu rango actual). "
            )
        elif delta <= -100:
            ml_equiv_note = (
                f"El modelo ML sitúa tus últimas 20 partidas alrededor de {ml_insights.equivalent_rank_display} "
                f"({delta} LP respecto a tu liga actual). "
            )
        else:
            ml_equiv_note = (
                f"El modelo ML estima un nivel equivalente a {ml_insights.equivalent_rank_display}, en línea con tu liga actual. "
            )

    if curr_mc.reachable and curr_mc.games_p50 is not None:
        headline = (
            f"Ruta {current_rank.display_name} -> {target_rank.display_name} ({role_label}): "
            f"~{curr_mc.games_p50} partidas estimadas"
        )
        summary = (
            f"{ml_equiv_note}Con un {curr_mc.winrate_pct}% de winrate necesitas unas {curr_mc.games_p50} partidas "
            f"({curr_mc.games_per_day_p50}/día). Tu mayor palanca estadística está en {top_impact_label}."
        )
        ml_wr_boost = (
            f" El análisis contrafactual ML estima +{ml_insights.combined_wr_gain_pct}% WR si cierras tus brechas."
            if ml_insights and ml_insights.combined_wr_gain_pct > 0
            else ""
        )
        saved_text = (
            f" Con {imp_mc.label} ({imp_mc.winrate_pct}%) ahorrarías {montecarlo.games_saved_p50} partidas."
            if montecarlo.games_saved_p50 is not None
            else ""
        )
        reality_check = (
            f"Ritmo '{curr_mc.feasibility_label}' para {deadline_days} días "
            f"(rango P25–P75: {curr_mc.games_p25}–{curr_mc.games_p75} partidas).{saved_text}{ml_wr_boost}"
        ).strip()
    else:
        headline = f"Corrige rendimiento antes de buscar {target_rank.display_name} en {role_label}"
        summary = (
            f"{ml_equiv_note}Con {curr_mc.winrate_pct}% de winrate (valor esperado {curr_mc.expected_lp_per_game:+.2f} LP/part.), "
            f"subir por puro volumen no converge. Prioriza corregir {top_impact_label}."
        )
        reality_check = (
            f"Necesitas al menos {montecarlo.recommended_min_winrate_pct}% de winrate para que el objetivo sea viable "
            f"en {deadline_days} días."
        )

    top_names = ", ".join(format_champion_name(c.champion_name) for c in top_champions[:2]) or role_label
    cw_threshold = 3.0 if role == "UTILITY" else 1.5
    if recent_metrics.control_wards_per_game < cw_threshold:
        vision_focus = (
            f"Compra al menos 2 Control Wards por partida (media actual: {recent_metrics.control_wards_per_game}) "
            f"y céntrate en tu pool principal ({top_names})."
        )
    else:
        vision_focus = (
            f"Gran uso de Control Wards ({recent_metrics.control_wards_per_game}/part.): traduce esa ventaja de visión "
            f"en objetivos seguros con tu pool principal ({top_names})."
        )

    clean_target_benchmark = gap_items[0].target_benchmark.rstrip(".") if gap_items else ""
    weekly_focus = [
        f"Objetivo numérico prioritario: {clean_target_benchmark}." if clean_target_benchmark else "Mantener consistencia en tu rol.",
        (
            ml_insights.tilt_analysis.recommendation
            if ml_insights
            else f"Juega en bloques de 3 rankeds de {role_label} revisando errores al terminar."
        ),
        vision_focus,
    ]

    if model_label is None:
        patch_tag = f"parche {ml_insights.model_card.patch}" if ml_insights else "motor local"
        model_label = f"HexClimb ML + Sistema Experto ({patch_tag})"

    return CoachPlan(
        source=plan_source,  # type: ignore[arg-type]
        model_used=model_label,
        headline=headline,
        summary=summary,
        priority_gaps=gap_items,
        champion_tips=champion_tips,
        weekly_focus=weekly_focus,
        reality_check=reality_check,
    )
