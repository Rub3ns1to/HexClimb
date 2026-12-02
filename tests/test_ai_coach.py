"""Unit tests for AI Coach role-aware fallback and OpenRouter free-router retry."""

from __future__ import annotations

import json

import httpx
import pytest

from backend.config import Settings
from backend.schemas import (
    ChampionStat,
    MetricComparison,
    PlayerMetrics,
    RankInfo,
    TargetRankOption,
)
from backend.services.ai_coach import (
    _clean_llm_text,
    build_fallback_coach_plan,
    generate_coach_plan,
)
from backend.services.montecarlo import run_comparative_montecarlo


def _sample_context():
    current_rank = RankInfo(
        tier="GOLD",
        division="II",
        lp=52,
        wins=59,
        losses=52,
        winrate_pct=53.2,
        display_name="Oro II",
        absolute_lp=1452,
    )
    target_rank = TargetRankOption(
        tier="EMERALD",
        division="IV",
        display_name="Esmeralda IV",
        absolute_lp=2000,
    )
    recent_metrics = PlayerMetrics(
        games_analyzed=20,
        recent_winrate_pct=55.0,
        cs_per_min=6.2,
        deaths_per_game=5.5,
        vision_score=21.0,
        kill_participation=58.0,
        damage_per_min=520.0,
        avg_kda=2.7,
    )
    top_champions = [
        ChampionStat(
            champion_name="Wukong",
            games=7,
            wins=5,
            losses=2,
            winrate_pct=71.4,
            avg_kda=3.09,
            avg_cs_per_min=6.8,
            avg_damage_per_min=620.0,
        ),
        ChampionStat(
            champion_name="Xin Zhao",
            games=3,
            wins=1,
            losses=2,
            winrate_pct=33.3,
            avg_kda=1.0,
            avg_cs_per_min=6.22,
            avg_damage_per_min=407.3,
        ),
        ChampionStat(
            champion_name="Malphite",
            games=2,
            wins=0,
            losses=2,
            winrate_pct=0.0,
            avg_kda=1.16,
            avg_cs_per_min=5.48,
            avg_damage_per_min=496.7,
        ),
    ]
    radar_comparisons = [
        MetricComparison(
            metric_key="cs_per_min",
            label="CS / min",
            unit="/min",
            player_value=6.2,
            benchmark_value=6.4,
            gap_value=-0.2,
            gap_pct=-3.1,
            radar_player_score=96.9,
            status="below",
        ),
        MetricComparison(
            metric_key="deaths_per_game",
            label="Muertes / partida",
            unit="/part.",
            player_value=5.5,
            benchmark_value=4.7,
            gap_value=-0.8,
            gap_pct=-17.0,
            radar_player_score=85.5,
            status="below",
        ),
        MetricComparison(
            metric_key="vision_score",
            label="Puntuación de visión",
            unit="pts",
            player_value=21.0,
            benchmark_value=27.0,
            gap_value=-6.0,
            gap_pct=-22.2,
            radar_player_score=77.8,
            status="below",
        ),
        MetricComparison(
            metric_key="kill_participation",
            label="Participación en kills",
            unit="%",
            player_value=58.0,
            benchmark_value=63.5,
            gap_value=-5.5,
            gap_pct=-8.7,
            radar_player_score=91.3,
            status="below",
        ),
        MetricComparison(
            metric_key="damage_per_min",
            label="Daño / min",
            unit="/min",
            player_value=520.0,
            benchmark_value=610.0,
            gap_value=-90.0,
            gap_pct=-14.8,
            radar_player_score=85.2,
            status="below",
        ),
    ]
    priority_gaps = [radar_comparisons[2], radar_comparisons[1], radar_comparisons[4]]
    montecarlo = run_comparative_montecarlo(
        start_lp=1452,
        goal_lp=2000,
        winrate=0.532,
        lp_gain=24,
        lp_loss=21,
        deadline_days=77,
        n_simulations=1000,
        seed=42,
    )
    return {
        "current_rank": current_rank,
        "target_rank": target_rank,
        "recent_metrics": recent_metrics,
        "top_champions": top_champions,
        "radar_comparisons": radar_comparisons,
        "priority_gaps": priority_gaps,
        "montecarlo": montecarlo,
    }


def test_jungle_fallback_has_unique_champion_tips_and_no_lane_terms() -> None:
    """Jungle fallback never talks about lane waves and gives distinct champion tips."""
    ctx = _sample_context()
    plan = build_fallback_coach_plan(
        role="JUNGLE",
        current_rank=ctx["current_rank"],
        target_rank=ctx["target_rank"],
        deadline_days=77,
        recent_metrics=ctx["recent_metrics"],
        top_champions=ctx["top_champions"],
        priority_gaps=ctx["priority_gaps"],
        montecarlo=ctx["montecarlo"],
    )

    assert len(plan.champion_tips) == 3
    tips_text = [t.tip for t in plan.champion_tips]
    assert len(set(tips_text)) == 3
    # Ensure templates are genuinely different beyond champion names
    normalized_tips = [
        tip.replace(item.champion_name, "CHAMP")
        for tip, item in zip(tips_text, plan.champion_tips)
    ]
    assert len(set(normalized_tips)) == 3
    assert all("oleada" not in tip.lower() for tip in tips_text)
    assert all("oleada" not in g.actionable_drill.lower() for g in plan.priority_gaps)


@pytest.mark.asyncio
async def test_openrouter_retries_with_free_router_on_402(monkeypatch) -> None:
    """When primary model returns HTTP 402, AI Coach automatically retries with openrouter/free."""
    ctx = _sample_context()
    called_models: list[str] = []

    async def fake_post(self, url, headers=None, json=None, **kwargs):  # noqa: ARG001
        model_sent = json["model"]
        called_models.append(model_sent)
        req = httpx.Request("POST", url)
        if model_sent == "google/gemini-2.0-flash-001":
            return httpx.Response(
                402,
                request=req,
                json={"error": {"message": "Insufficient credits"}},
            )
        payload = {
            "model": "google/gemini-2.0-flash-exp:free",
            "choices": [
                {
                    "message": {
                        "content": json_module.dumps(
                            {
                                "headline": "Ruta Jungla Oro II -> Esmeralda IV",
                                "summary": "Tu Wukong marca la pauta en la jungla.",
                                "priority_gaps": [
                                    {
                                        "metric_key": "vision_score",
                                        "metric_label": "Puntuación de visión",
                                        "diagnosis": "21 pts frente a 27 pts esperados.",
                                        "actionable_drill": "Compra Control Ward antes de cada Dragón.",
                                        "target_benchmark": "Subir a 27 pts",
                                    }
                                ],
                                "champion_tips": [
                                    {
                                        "champion_name": "MonkeyKing",
                                        "tip": "Aprovecha tu R para forzar escaramuzas en objetivos.",
                                    }
                                ],
                                "weekly_focus": ["Revisar muertes tempranas en río."],
                                "reality_check": "Ritmo asumible en 11 semanas.",
                            },
                            ensure_ascii=False,
                        )
                    }
                }
            ],
        }
        return httpx.Response(200, request=req, json=payload)

    json_module = json
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    settings = Settings(
        coach_mode="openrouter",
        openrouter_api_key="sk-or-v1-test-valid-key-123456",
        openrouter_model="google/gemini-2.0-flash-001",
    )

    plan = await generate_coach_plan(
        settings=settings,
        is_demo=False,
        player_name="Rub3ns1to",
        tag_line="Nano",
        role="JUNGLE",
        current_rank=ctx["current_rank"],
        target_rank=ctx["target_rank"],
        deadline_days=77,
        recent_metrics=ctx["recent_metrics"],
        top_champions=ctx["top_champions"],
        radar_comparisons=ctx["radar_comparisons"],
        priority_gaps=ctx["priority_gaps"],
        montecarlo=ctx["montecarlo"],
    )

    assert called_models == ["google/gemini-2.0-flash-001", "openrouter/free"]
    assert plan.source == "openrouter"
    assert plan.model_used == "google/gemini-2.0-flash-exp:free"
    assert plan.champion_tips[0].champion_name == "Wukong"


def test_clean_llm_text_strips_reachable_flags() -> None:
    """Internal JSON flags like (reachable=true) are stripped from Coach output."""
    raw = "El objetivo es 'Muy realista' (reachable=true). Con +3% baja el ritmo (reachable = false) hoy."
    cleaned = _clean_llm_text(raw)
    assert "reachable" not in cleaned.lower()
    assert cleaned == "El objetivo es 'Muy realista'. Con +3% baja el ritmo hoy."
