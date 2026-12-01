"""AI Coach integration via OpenRouter API with structured JSON output and deterministic fallback."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from backend.config import Settings
from backend.schemas import (
    ChampionStat,
    CoachChampionTip,
    CoachGapItem,
    CoachPlan,
    MetricComparison,
    MonteCarloComparison,
    PlayerMetrics,
    RankInfo,
    Role,
    TargetRankOption,
)
from backend.services.metrics_engine import (
    ROLE_LABELS,
    format_champion_name,
    load_benchmarks,
)

logger = logging.getLogger("uvicorn.error")

OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"

_SYSTEM_PROMPT = """Eres un coach analítico experto en League of Legends (orientado a datos y mejora prescriptiva).
Recibirás un JSON estructurado con el perfil de un jugador, su rango actual, rango objetivo, rol, plazo,
resultados de una simulación de Montecarlo (1.000 trayectorias) y las métricas de sus últimas 20 partidas
comparadas frente al benchmark de su rango objetivo.

Tu trabajo es devolver EXCLUSIVAMENTE un objeto JSON válido (sin texto adicional ni markdown) con este esquema exacto:
{
  "headline": "Frase corta y directa (máximo 12 palabras) que resuma el diagnóstico",
  "summary": "Análisis claro en 2-3 frases conectando el rendimiento actual, las brechas y la viabilidad del objetivo",
  "priority_gaps": [
    {
      "metric_key": "cs_per_min | deaths_per_game | vision_score | kill_participation | damage_per_min",
      "metric_label": "Nombre legible de la métrica",
      "diagnosis": "Explicación concreta de por qué esta brecha frena el ascenso citando los números reales del JSON",
      "actionable_drill": "Ejercicio o regla práctica concreta dentro de partida para el rol del jugador",
      "target_benchmark": "Meta numérica concreta a alcanzar (ej. pasar de 6.2 a 7.1 CS/min)"
    }
  ],
  "champion_tips": [
    {
      "champion_name": "Nombre del campeón del jugador",
      "tip": "Consejo único y práctico adaptado a ese campeón concreto, su rol real (ej. Jungla vs Carril) y sus números recientes"
    }
  ],
  "weekly_focus": [
    "Objetivo semanal medible 1",
    "Objetivo semanal medible 2",
    "Objetivo semanal medible 3"
  ],
  "reality_check": "Valoración honesta y concisa (2-3 frases, ~45 palabras) del plazo, volumen diario e impacto de subir +3% el winrate"
}

Reglas estrictas:
- Responde siempre en español natural y preciso de LoL.
- Prohibido citar nombres internos de campos JSON o expresiones técnicas en inglés (nunca escribas 'reachable=true', 'reachable=false', 'games', 'games_p50', 'p50', 'gap' ni 'benchmark' tal cual; redacta todo en español natural como 'es alcanzable', 'partidas', 'escenario central', 'diferencia' o 'media del rango objetivo').
- Cita solo cifras presentes en el JSON recibido; nunca inventes estadísticas.
- Incluye entre 2 y 3 elementos en priority_gaps correspondientes a las brechas principales del JSON.
- Incluye un consejo distinto y específico en champion_tips para cada campeón de top_champions (máximo 3).
- Respeta el rol real del jugador: si es Jungla, habla de pathing, campamentos, ganks y objetivos, nunca de farmear oleadas en línea; si es Support, no recomiendes robar farm.
- Evita consejos vacíos como "juega mejor" o "farmea más": da reglas accionables.
"""


def build_coach_payload(
    *,
    player_name: str,
    tag_line: str,
    role: Role,
    current_rank: RankInfo,
    target_rank: TargetRankOption,
    deadline_days: int,
    recent_metrics: PlayerMetrics,
    top_champions: list[ChampionStat],
    radar_comparisons: list[MetricComparison],
    priority_gaps: list[MetricComparison],
    montecarlo: MonteCarloComparison,
) -> dict[str, Any]:
    """Assemble the structured analytics context sent to OpenRouter."""
    return {
        "player": f"{player_name}#{tag_line}",
        "role": role,
        "role_label": ROLE_LABELS[role],
        "current_rank": {
            "display": current_rank.display_name,
            "lp": current_rank.lp,
            "season_winrate_pct": current_rank.winrate_pct,
            "wins": current_rank.wins,
            "losses": current_rank.losses,
        },
        "target_rank": target_rank.display_name,
        "deadline_days": deadline_days,
        "recent_20_games": recent_metrics.model_dump(),
        "top_champions": [c.model_dump() for c in top_champions[:3]],
        "benchmarks_comparison": [
            {
                "metric_key": m.metric_key,
                "label": m.label,
                "player_value": m.player_value,
                "benchmark_value": m.benchmark_value,
                "gap_pct": m.gap_pct,
                "status": m.status,
            }
            for m in radar_comparisons
        ],
        "priority_gaps": [
            {
                "metric_key": m.metric_key,
                "label": m.label,
                "player_value": m.player_value,
                "benchmark_value": m.benchmark_value,
                "gap_pct": m.gap_pct,
                "unit": m.unit,
            }
            for m in priority_gaps
        ],
        "montecarlo": {
            "lp_needed": montecarlo.lp_needed,
            "current": {
                "winrate_pct": montecarlo.current_scenario.winrate_pct,
                "expected_lp_per_game": montecarlo.current_scenario.expected_lp_per_game,
                "reachable": montecarlo.current_scenario.reachable,
                "games_p25": montecarlo.current_scenario.games_p25,
                "games_p50": montecarlo.current_scenario.games_p50,
                "games_p75": montecarlo.current_scenario.games_p75,
                "games_per_day_p50": montecarlo.current_scenario.games_per_day_p50,
                "feasibility": montecarlo.current_scenario.feasibility_label,
            },
            "plus_3_pct_winrate": {
                "winrate_pct": montecarlo.improved_scenario.winrate_pct,
                "games_p50": montecarlo.improved_scenario.games_p50,
                "games_per_day_p50": montecarlo.improved_scenario.games_per_day_p50,
                "games_saved_p50": montecarlo.games_saved_p50,
            },
            "recommended_min_winrate_pct": montecarlo.recommended_min_winrate_pct,
        },
    }


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse JSON even if wrapped in markdown fences."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def _drill_for_gap(gap: MetricComparison, role: Role, target_display: str) -> CoachGapItem:
    """Create a role-aware diagnostic and drill for a metric gap."""
    key = gap.metric_key
    p_val = gap.player_value
    b_val = gap.benchmark_value

    if key == "cs_per_min":
        if role == "JUNGLE":
            drill = (
                "Encadena campamentos por cuadrantes completos antes de gankear y prioriza resets "
                "sincronizados 45 segundos antes de cada Dragón o Vacuolarvas para no perder ciclos de granja."
            )
            impact = "Esa diferencia equivale a varios campamentos perdidos en mid-game, retrasando tu segundo objeto clave."
        else:
            drill = (
                "En mid-game (min 14+), asigna una calle lateral libre en lugar de compartir experiencia en mid "
                "y aplica la regla de reset en oleada de cañón para no perder súbditos bajo torre."
            )
            impact = "Esa diferencia equivale a ~15-25 súbditos menos al minuto 20, retrasando tu segundo objeto clave."
        diagnosis = (
            f"Promedias {p_val} CS/min frente a los {b_val} CS/min de {target_display} ({gap.gap_pct:+.1f}%). "
            + impact
        )
        target_str = f"Subir de {p_val} a {b_val} CS/min"
    elif key == "deaths_per_game":
        diagnosis = (
            f"Mueres {p_val} veces por partida frente a un máximo de {b_val} en {target_display} "
            f"({gap.gap_pct:+.1f}%). Cada muerte innecesaria en mid/late regala tiempo de mapa y presión de objetivos."
        )
        if role == "JUNGLE":
            drill = (
                "Evita invadir o contestar objetivos neutrales cuando tus líneas adyacentes no tengan prioridad. "
                "Si ya lograste un gank o robaste un cuadrante, resetea con el oro en lugar de forzar otra jugada."
            )
        else:
            drill = (
                "Antes de cruzar el río sin visión del jungla rival, verifica qué hechizos de invocador tienes disponibles. "
                "Si ya ganaste una escaramuza o tiraste torre, resetea de inmediato en vez de quedarte a poca vida."
            )
        target_str = f"Reducir de {p_val} a ≤ {b_val} muertes/partida"
    elif key == "vision_score":
        diagnosis = (
            f"Tu puntuación de visión media es {p_val} frente a {b_val} en {target_display} ({gap.gap_pct:+.1f}%). "
            "Jugar sin control de arbustos de río aumenta las emboscadas y reduce tu iniciativa en objetivos."
        )
        if role == "UTILITY":
            drill = (
                "Cambia a Lente del Oráculo al completar la mejora del objeto de soporte, compra 2 Control Wards "
                "en cada reset tras minuto 12 y coloca línea de visión profunda 60 segundos antes de Dragón/Barón."
            )
        elif role == "JUNGLE":
            drill = (
                "Cambia a Lente del Oráculo tras tu primer o segundo back para asegurar ganks limpios y compra "
                "1 Control Ward antes de cada Dragón, Vacuolarvas o Heraldo."
            )
        else:
            drill = (
                "Compra al menos 1 Control Ward en tus primeros 3 resets para cubrir el flanco de tu jungla "
                "y usa el trinket en los accesos a río antes de empujar oleadas profundas."
            )
        target_str = f"Subir de {p_val} a {b_val} pts de visión"
    elif key == "kill_participation":
        diagnosis = (
            f"Participas en el {p_val}% de las kills de tu equipo frente al {b_val}% esperado en {target_display} "
            f"({gap.gap_pct:+.1f}%). Estás llegando tarde a las rotaciones tempranas que deciden el ritmo."
        )
        if role == "JUNGLE":
            drill = (
                "Orienta tu primer pathing hacia el lado del mapa con mejor setup de CC y sincroniza tus ganks "
                "con las ventanas de Vacuolarvas/Dragón para estar presente en los primeros combates 2v2 o 3v3."
            )
        else:
            drill = (
                "Empuja la oleada previa a cada objetivo neutral y rota primero hacia el río con tu jungla. "
                "Mira el minimapa cada 4 segundos cuando tengas prioridad de línea para convertir ventaja en asistencias."
            )
        target_str = f"Subir KP del {p_val}% al {b_val}%"
    else:
        diagnosis = (
            f"Tu daño por minuto es {p_val} frente a {b_val} en {target_display} ({gap.gap_pct:+.1f}%). "
            "Necesitas aumentar tu impacto efectivo en escaramuzas clave y mejorar tu posicionamiento en peleas."
        )
        if role == "JUNGLE":
            drill = (
                "Llega con vida y definitivas listas a las peleas por objetivos del minuto 10 al 22, "
                "y evita perder tiempo en ganks sin ángulo que frenan tu nivel y tus objetos."
            )
        else:
            drill = (
                "Busca intercambios cortos cuando el rival gaste una habilidad clave de farm y llega con recursos "
                "completos a las peleas 5v5 por el tercer Dragón o Barón."
            )
        target_str = f"Subir de {p_val} a {b_val} daño/min"

    return CoachGapItem(
        metric_key=key,
        metric_label=gap.label,
        diagnosis=diagnosis,
        actionable_drill=drill,
        target_benchmark=target_str,
    )


def _build_champion_tip(
    *,
    champ: ChampionStat,
    index: int,
    role: Role,
    role_label: str,
    role_bench: dict[str, float],
    anchor_champ: ChampionStat | None,
    used_angles: set[str],
) -> CoachChampionTip:
    """Generate a unique, role-consistent coaching tip per champion without repeating templates."""
    name = format_champion_name(champ.champion_name)
    bench_cs = float(role_bench.get("cs_per_min", 6.2))
    bench_dpm = float(role_bench.get("damage_per_min", 600.0))

    # 1. Strong comfort pick (high volume & high winrate)
    if champ.games >= 3 and champ.winrate_pct >= 55.0 and "core_carry" not in used_angles:
        used_angles.add("core_carry")
        if role == "JUNGLE":
            action = (
                f"Úsalo como tu pick principal en {role_label}: prioriza pathing hacia tu línea con más control "
                "y convierte cada ventaja temprana en Vacuolarvas, torres y cierre antes del minuto 30."
            )
        elif role == "UTILITY":
            action = (
                f"Mantenlo como eje de tu pool en {role_label}, liderando rotaciones tempranas a medio "
                "y asegurando visión profunda antes de cada objetivo neutral."
            )
        else:
            action = (
                f"Mantenlo como pilar de tu pool en {role_label}, convirtiendo tu ventaja individual "
                "en rotaciones al río y presión de placas o torres antes del minuto 25."
            )
        return CoachChampionTip(
            champion_name=name,
            tip=f"{name} es tu pick más sólido ({champ.games} part., {champ.winrate_pct}% WR, {champ.avg_kda} KDA). {action}",
        )

    # 2. Low-sample losing pick -> trim or move to Normals
    if champ.games <= 2 and champ.winrate_pct < 50.0 and "trim_pool" not in used_angles:
        used_angles.add("trim_pool")
        anchor_hint = (
            f" y redirige esas partidas hacia {format_champion_name(anchor_champ.champion_name)} ({anchor_champ.winrate_pct}% WR)"
            if anchor_champ and format_champion_name(anchor_champ.champion_name) != name
            else ""
        )
        return CoachChampionTip(
            champion_name=name,
            tip=(
                f"Con {name} llevas una muestra corta ({champ.games} part., {champ.winrate_pct}% WR). "
                f"Evita picks situacionales en Solo/Duo mientras buscas consistencia{anchor_hint}; "
                "si quieres mantenerlo en tu rotación, practícalo primero en normales antes de llevarlo a ranked."
            ),
        )

    # 3. Poor KDA / over-forcing plays
    if (champ.avg_kda < 2.2 or champ.winrate_pct < 45.0) and "discipline_kda" not in used_angles:
        used_angles.add("discipline_kda")
        if role == "JUNGLE":
            rule = (
                "evita iniciar peleas 50/50 en el río o invadir sin saber dónde está el soporte enemigo; "
                "entra en el segundo tiempo de la pelea o cuando tus líneas tengan prioridad clara."
            )
        elif role == "UTILITY":
            rule = (
                "no entres en solitario a limpiar arbustos sin tu jungla cerca y guarda tus herramientas "
                "de control para proteger a tu carry principal en peleas 5v5."
            )
        else:
            rule = (
                "reduce duelos arriesgados sin visión lateral ni Flash disponible; juega alrededor de tus "
                "ventanas de objetos clave antes de buscar peleas largas."
            )
        return CoachChampionTip(
            champion_name=name,
            tip=(
                f"Con {name} ({champ.games} part., {champ.winrate_pct}% WR y {champ.avg_kda} KDA) estás asumiendo "
                f"demasiado riesgo innecesario: {rule}"
            ),
        )

    # 4. Farm / tempo efficiency vs role benchmark (non-Support)
    if role != "UTILITY" and champ.avg_cs_per_min < bench_cs - 0.25 and "tempo_cs" not in used_angles:
        used_angles.add("tempo_cs")
        if role == "JUNGLE":
            tempo_advice = (
                f"Tu media de {champ.avg_cs_per_min} CS/min con {name} queda por debajo de los {bench_cs} CS/min "
                "del rango objetivo. Limpia el cuadrante en ruta antes de intentar ganks largos para no quedarte atrás en nivel."
            )
        else:
            tempo_advice = (
                f"Tu media de {champ.avg_cs_per_min} CS/min con {name} queda por debajo de los {bench_cs} CS/min "
                "del rango objetivo. Recoge la calle lateral en mid-game tras cada reset en lugar de pelear sin motivo en medio."
            )
        return CoachChampionTip(
            champion_name=name,
            tip=f"En {champ.games} partidas con {name} ({champ.winrate_pct}% WR): {tempo_advice}",
        )

    # 5. Damage output gap vs role benchmark
    if champ.avg_damage_per_min < bench_dpm * 0.88 and "impact_dpm" not in used_angles:
        used_angles.add("impact_dpm")
        return CoachChampionTip(
            champion_name=name,
            tip=(
                f"Con {name} promedias {champ.avg_damage_per_min} daño/min (referencia del rol: ~{round(bench_dpm)}/min). "
                "Acompaña más las rotaciones a objetivos entre el minuto 12 y el 24 para convertir tu presencia en presión real."
            ),
        )

    # 6. Varied backup angle so no two cards ever share phrasing
    fallback_angles = [
        (
            f"Con {name} ({champ.games} part., {champ.winrate_pct}% WR y {champ.avg_kda} KDA), mantén una rutina "
            f"estable de resets 45s antes de cada Dragón o Barón para llegar siempre con pico de objetos y control del mapa."
        ),
        (
            f"{name} registra {champ.avg_damage_per_min} daño/min y {champ.avg_cs_per_min} CS/min en {champ.games} partidas. "
            "Revisa tus dos últimas derrotas con este campeón centrándote en qué muertes del minuto 15 al 25 eran evitables."
        ),
        (
            f"En tus partidas con {name} ({champ.winrate_pct}% WR), prioriza jugar alrededor de tu aliado con más ventaja "
            "en mid-game en lugar de dividir recursos por todo el mapa."
        ),
    ]
    return CoachChampionTip(
        champion_name=name,
        tip=fallback_angles[index % len(fallback_angles)],
    )


def build_fallback_coach_plan(
    *,
    role: Role,
    current_rank: RankInfo,
    target_rank: TargetRankOption,
    deadline_days: int,
    recent_metrics: PlayerMetrics,
    top_champions: list[ChampionStat],
    priority_gaps: list[MetricComparison],
    montecarlo: MonteCarloComparison,
    fallback_reason: str = "Modo Demo / Motor prescriptivo local",
) -> CoachPlan:
    """Build a deterministic, data-grounded coaching plan when OpenRouter is not used."""
    role_label = ROLE_LABELS[role]
    gap_items = [_drill_for_gap(gap, role, target_rank.display_name) for gap in priority_gaps[:3]]

    benchmarks = load_benchmarks()
    tier_key = target_rank.tier if target_rank.tier in benchmarks else "PLATINUM"
    role_bench = benchmarks[tier_key].get(role) or benchmarks[tier_key]["MIDDLE"]

    anchor_champ = max(
        top_champions,
        key=lambda c: (c.winrate_pct, c.games),
        default=None,
    )
    used_angles: set[str] = set()
    champion_tips = [
        _build_champion_tip(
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

    if curr_mc.reachable and curr_mc.games_p50 is not None:
        headline = (
            f"Ruta {current_rank.display_name} -> {target_rank.display_name} ({role_label}): "
            f"~{curr_mc.games_p50} partidas estimadas"
        )
        summary = (
            f"Con un {curr_mc.winrate_pct}% de winrate y {recent_metrics.games_analyzed} partidas recientes analizadas, "
            f"tu escenario mediano requiere {curr_mc.games_p50} partidas ({curr_mc.games_per_day_p50}/día). "
            f"Tu principal palanca de mejora está en {gap_items[0].metric_label.lower()} "
            f"para acercarte al estándar de {target_rank.display_name}."
        )
        saved_text = (
            f"Mejorar un +3% el winrate (hasta {imp_mc.winrate_pct}%) ahorraría unas {montecarlo.games_saved_p50} partidas."
            if montecarlo.games_saved_p50 is not None
            else ""
        )
        reality_check = (
            f"Plan calificado como '{curr_mc.feasibility_label}' para {deadline_days} días "
            f"(rango P25-P75: {curr_mc.games_p25}-{curr_mc.games_p75} partidas). {saved_text}"
        ).strip()
    else:
        headline = (
            f"Ajuste urgente antes de buscar {target_rank.display_name} en {role_label}"
        )
        summary = (
            f"Con un {curr_mc.winrate_pct}% de winrate actual (EV {curr_mc.expected_lp_per_game:+.2f} LP/partida), "
            f"alcanzar {target_rank.display_name} no es estadísticamente viable solo a base de volumen. "
            f"Necesitas corregir primero tus brechas en {', '.join(g.metric_label for g in gap_items[:2])}."
        )
        reality_check = (
            f"La simulación recomienda alcanzar al menos un {montecarlo.recommended_min_winrate_pct}% de winrate "
            f"para que el ascenso en {deadline_days} días sea realista. Céntrate en un pool corto de 2-3 campeones."
        )

    top_names = ", ".join(format_champion_name(c.champion_name) for c in top_champions[:2]) or role_label
    weekly_focus = [
        f"Limita tus sesiones a bloques de 3 rankeds de {role_label} con revisión breve tras cada derrota.",
        f"Objetivo numérico prioritario: {gap_items[0].target_benchmark}." if gap_items else "Mantener consistencia en tu rol.",
        f"Mantén tu pool centrado en {top_names} evitando picks improvisados en Solo/Duo.",
    ]

    return CoachPlan(
        source="fallback",
        model_used=fallback_reason,
        headline=headline,
        summary=summary,
        priority_gaps=gap_items,
        champion_tips=champion_tips,
        weekly_focus=weekly_focus,
        reality_check=reality_check,
    )


def _clean_llm_text(text: str) -> str:
    """Remove accidental JSON-field leaks such as '(reachable=true)' and collapse extra whitespace."""
    cleaned = re.sub(r"\s*\(\s*reachable\s*=\s*(?:true|false)\s*\)", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip()


def _parse_openrouter_plan(
    *,
    parsed: dict[str, Any],
    model_used: str,
    priority_gaps: list[MetricComparison],
    current_rank: RankInfo,
    target_rank: TargetRankOption,
) -> CoachPlan:
    """Validate and normalize OpenRouter JSON into CoachPlan."""
    raw_gaps = parsed.get("priority_gaps") or []
    normalized_gaps: list[CoachGapItem] = []
    for idx, item in enumerate(raw_gaps[:3]):
        fallback_gap = priority_gaps[idx] if idx < len(priority_gaps) else None
        normalized_gaps.append(
            CoachGapItem(
                metric_key=str(
                    item.get("metric_key")
                    or (fallback_gap.metric_key if fallback_gap else "general")
                ),
                metric_label=str(
                    item.get("metric_label")
                    or (fallback_gap.label if fallback_gap else "Métrica clave")
                ),
                diagnosis=str(item["diagnosis"]),
                actionable_drill=str(item["actionable_drill"]),
                target_benchmark=str(item.get("target_benchmark") or "Alcanzar media objetivo"),
            )
        )

    if not normalized_gaps:
        raise ValueError("OpenRouter response missing priority_gaps")

    raw_tips = parsed.get("champion_tips") or []
    champion_tips = [
        CoachChampionTip(
            champion_name=format_champion_name(str(tip["champion_name"])),
            tip=str(tip["tip"]),
        )
        for tip in raw_tips[:3]
        if isinstance(tip, dict) and tip.get("champion_name") and tip.get("tip")
    ]

    weekly_focus = [
        str(step).strip()
        for step in (parsed.get("weekly_focus") or [])
        if str(step).strip()
    ]

    return CoachPlan(
        source="openrouter",
        model_used=model_used,
        headline=_clean_llm_text(
            str(
                parsed.get("headline")
                or f"Ruta {current_rank.display_name} -> {target_rank.display_name}"
            )
        ),
        summary=_clean_llm_text(str(parsed["summary"])),
        priority_gaps=normalized_gaps,
        champion_tips=champion_tips,
        weekly_focus=weekly_focus,
        reality_check=_clean_llm_text(str(parsed.get("reality_check") or "")),
    )


async def generate_coach_plan(
    *,
    settings: Settings,
    is_demo: bool,
    player_name: str,
    tag_line: str,
    role: Role,
    current_rank: RankInfo,
    target_rank: TargetRankOption,
    deadline_days: int,
    recent_metrics: PlayerMetrics,
    top_champions: list[ChampionStat],
    radar_comparisons: list[MetricComparison],
    priority_gaps: list[MetricComparison],
    montecarlo: MonteCarloComparison,
) -> CoachPlan:
    """Generate a prescriptive coaching plan via OpenRouter or fall back deterministically."""
    should_call_openrouter = settings.has_openrouter_api_key and (
        (not is_demo) or settings.demo_use_live_ai
    )

    if not should_call_openrouter:
        reason = (
            "Modo Demo (motor prescriptivo local)"
            if is_demo and not settings.demo_use_live_ai
            else "Motor local (OPENROUTER_API_KEY no configurada)"
        )
        return build_fallback_coach_plan(
            role=role,
            current_rank=current_rank,
            target_rank=target_rank,
            deadline_days=deadline_days,
            recent_metrics=recent_metrics,
            top_champions=top_champions,
            priority_gaps=priority_gaps,
            montecarlo=montecarlo,
            fallback_reason=reason,
        )

    context_payload = build_coach_payload(
        player_name=player_name,
        tag_line=tag_line,
        role=role,
        current_rank=current_rank,
        target_rank=target_rank,
        deadline_days=deadline_days,
        recent_metrics=recent_metrics,
        top_champions=top_champions,
        radar_comparisons=radar_comparisons,
        priority_gaps=priority_gaps,
        montecarlo=montecarlo,
    )

    headers = {
        "Authorization": f"Bearer {settings.openrouter_api_key.strip()}",
        "Content-Type": "application/json",
        "HTTP-Referer": f"http://localhost:{settings.app_port}",
        "X-Title": "HexClimb",
    }

    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                "Analiza estos datos del jugador y genera el plan prescriptivo en JSON:\n"
                + json.dumps(context_payload, ensure_ascii=False, indent=2)
            ),
        },
    ]

    primary_model = settings.openrouter_model.strip() or "openrouter/free"
    candidate_models = [primary_model]
    if primary_model != "openrouter/free":
        candidate_models.append("openrouter/free")

    last_error_note = f"OpenRouter no disponible ({primary_model})"

    async with httpx.AsyncClient(timeout=35.0) as client:
        for candidate_model in candidate_models:
            try:
                body: dict[str, Any] = {
                    "model": candidate_model,
                    "temperature": 0.35,
                    "messages": messages,
                    "response_format": {"type": "json_object"},
                }
                resp = await client.post(OPENROUTER_CHAT_URL, headers=headers, json=body)
                if resp.status_code == 400:
                    body.pop("response_format", None)
                    resp = await client.post(OPENROUTER_CHAT_URL, headers=headers, json=body)

                if resp.status_code != 200:
                    err_snippet = resp.text[:160].replace("\n", " ")
                    logger.warning(
                        "OpenRouter fallo con modelo '%s' (HTTP %s): %s",
                        candidate_model,
                        resp.status_code,
                        err_snippet,
                    )
                    if resp.status_code in (401, 403):
                        last_error_note = f"OpenRouter HTTP {resp.status_code} — revisa OPENROUTER_API_KEY"
                        break
                    last_error_note = f"OpenRouter HTTP {resp.status_code} en {candidate_model}"
                    if resp.status_code in (402, 404, 429) or resp.status_code >= 500:
                        continue
                    continue

                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                parsed = _extract_json_object(content)
                resolved_model = str(data.get("model") or candidate_model)
                return _parse_openrouter_plan(
                    parsed=parsed,
                    model_used=resolved_model,
                    priority_gaps=priority_gaps,
                    current_rank=current_rank,
                    target_rank=target_rank,
                )
            except Exception as exc:
                logger.warning("OpenRouter excepcion con modelo '%s': %s", candidate_model, exc)
                last_error_note = f"OpenRouter error en {candidate_model}"
                continue

    return build_fallback_coach_plan(
        role=role,
        current_rank=current_rank,
        target_rank=target_rank,
        deadline_days=deadline_days,
        recent_metrics=recent_metrics,
        top_champions=top_champions,
        priority_gaps=priority_gaps,
        montecarlo=montecarlo,
        fallback_reason=f"Fallback local ({last_error_note})",
    )
