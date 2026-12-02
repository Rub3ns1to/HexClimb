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
    MLInsights,
    MonteCarloComparison,
    PlayerMetrics,
    RankInfo,
    Role,
    TargetRankOption,
)
from backend.services.expert_system import build_expert_coach_plan
from backend.services.metrics_engine import (
    ROLE_LABELS,
    format_champion_name,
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
    ml_insights: MLInsights | None = None,
) -> dict[str, Any]:
    """Assemble the structured analytics context sent to OpenRouter."""
    payload: dict[str, Any] = {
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
    if ml_insights is not None:
        payload["ml_insights"] = {
            "equivalent_rank": ml_insights.equivalent_rank_display,
            "lp_delta_vs_current": ml_insights.lp_delta_vs_current,
            "predicted_winrate_pct": ml_insights.predicted_winrate_pct,
            "combined_wr_gain_pct": ml_insights.combined_wr_gain_pct,
            "metric_impacts": [m.model_dump() for m in ml_insights.metric_impacts[:3]],
            "tilt_analysis": ml_insights.tilt_analysis.model_dump(),
        }
    return payload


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
    ml_insights: MLInsights | None = None,
    fallback_reason: str = "Modo Demo / Motor prescriptivo local",
) -> CoachPlan:
    """Delegate deterministic fallback plan to the ML + Expert System engine."""
    return build_expert_coach_plan(
        role=role,
        current_rank=current_rank,
        target_rank=target_rank,
        deadline_days=deadline_days,
        recent_metrics=recent_metrics,
        top_champions=top_champions,
        priority_gaps=priority_gaps,
        montecarlo=montecarlo,
        ml_insights=ml_insights,
        plan_source="fallback",
        model_label=fallback_reason,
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
    ml_insights: MLInsights | None = None,
) -> CoachPlan:
    """Generate a prescriptive plan using ML+Expert System (default) or optional OpenRouter."""
    if settings.coach_mode == "expert":
        return build_expert_coach_plan(
            role=role,
            current_rank=current_rank,
            target_rank=target_rank,
            deadline_days=deadline_days,
            recent_metrics=recent_metrics,
            top_champions=top_champions,
            priority_gaps=priority_gaps,
            montecarlo=montecarlo,
            ml_insights=ml_insights,
            plan_source="expert_ml",
        )

    should_call_openrouter = settings.has_openrouter_api_key and (
        (not is_demo) or settings.demo_use_live_ai
    )

    if not should_call_openrouter:
        reason = (
            "Modo Demo (Sistema Experto + ML)"
            if is_demo and not settings.demo_use_live_ai
            else "Sistema Experto + ML (OPENROUTER_API_KEY no configurada)"
        )
        return build_expert_coach_plan(
            role=role,
            current_rank=current_rank,
            target_rank=target_rank,
            deadline_days=deadline_days,
            recent_metrics=recent_metrics,
            top_champions=top_champions,
            priority_gaps=priority_gaps,
            montecarlo=montecarlo,
            ml_insights=ml_insights,
            plan_source="fallback",
            model_label=reason,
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
        ml_insights=ml_insights,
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

    return build_expert_coach_plan(
        role=role,
        current_rank=current_rank,
        target_rank=target_rank,
        deadline_days=deadline_days,
        recent_metrics=recent_metrics,
        top_champions=top_champions,
        priority_gaps=priority_gaps,
        montecarlo=montecarlo,
        ml_insights=ml_insights,
        plan_source="fallback",
        model_label=f"Fallback experto ({last_error_note})",
    )
