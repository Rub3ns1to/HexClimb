"""FastAPI REST endpoints for HexClimb."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from backend.config import DATA_DIR, get_settings
from backend.schemas import (
    AnalysisResponse,
    AnalyzeRequest,
    DuoAnalysisResponse,
    DuoAnalyzeRequest,
    DuoLookupRequest,
    DuoPlayerSnapshot,
    DuoSummaryResponse,
    HealthResponse,
    PlayerLookupRequest,
    PlayerSummaryResponse,
    TargetRankOption,
)
from backend.services.ai_coach import generate_coach_plan
from backend.services.cache_db import CacheDB
from backend.services.duo_engine import (
    analyze_shared_matches,
    build_duo_expert_plan,
    build_head_to_head_comparison,
    check_duo_eligibility,
    compute_duo_montecarlo,
    find_shared_match_pairs,
    get_common_higher_targets,
)
from backend.services.metrics_engine import (
    LADDER_STEPS,
    ROLE_LABELS,
    build_rank_info,
    compare_against_benchmark,
    compute_champion_stats,
    compute_player_metrics,
    detect_primary_role,
    estimate_lp_gains,
    filter_valid_matches,
    format_rank_display,
    get_higher_target_options,
    target_rank_to_absolute_lp,
)
from backend.services.ml_predictor import is_ml_model_ready, predict_player_insights
from backend.services.montecarlo import run_comparative_montecarlo
from backend.services.riot_client import (
    REGION_CONFIG,
    RiotAPIError,
    RiotClient,
    get_supported_regions,
    validate_region,
)

router = APIRouter()


def _get_cache_db(request: Request) -> CacheDB:
    return request.app.state.cache_db


def _load_demo_bundle() -> dict[str, Any]:
    demo_path = DATA_DIR / "demo_player.json"
    with demo_path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _load_demo_duo_partner_bundle() -> dict[str, Any]:
    demo_path = DATA_DIR / "demo_duo_partner.json"
    with demo_path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _load_cached_player_bundle(
    cache_db: CacheDB,
    platform: str,
    puuid: str,
) -> dict[str, Any] | None:
    bundle = cache_db.get_kv(f"player_bundle_v2:{platform}:{puuid}", ttl_seconds=86400)
    if bundle is None:
        bundle = cache_db.get_kv(f"player_bundle:{platform}:{puuid}", ttl_seconds=86400)
    return bundle


def _build_player_summary(
    bundle: dict[str, Any],
    *,
    is_demo: bool,
    cache_hit: bool = False,
    notice: str | None = None,
) -> PlayerSummaryResponse:
    rank_info = build_rank_info(bundle.get("rank", {}))
    valid_matches = filter_valid_matches(bundle.get("matches", []), limit=20)
    detected_role, role_counts = detect_primary_role(valid_matches)
    recent_metrics = compute_player_metrics(valid_matches)
    top_champions = compute_champion_stats(valid_matches, limit=5)
    targets = get_higher_target_options(rank_info.tier, rank_info.division, rank_info.lp)

    season_games = rank_info.wins + rank_info.losses
    effective_wr = rank_info.winrate_pct if season_games >= 20 else recent_metrics.recent_winrate_pct
    est_gain, est_loss = estimate_lp_gains(effective_wr, season_games)

    platform = str(bundle.get("region", "EUW1")).upper()
    region_label = REGION_CONFIG.get(platform, {}).get("label", platform)

    return PlayerSummaryResponse(
        puuid=str(bundle["puuid"]),
        game_name=str(bundle["game_name"]),
        tag_line=str(bundle["tag_line"]),
        region=platform,
        region_label=region_label,
        summoner_level=int(bundle.get("summoner_level", 1)),
        profile_icon_id=int(bundle.get("profile_icon_id", 29)),
        is_demo=is_demo,
        current_rank=rank_info,
        detected_role=detected_role,
        role_counts=role_counts,
        recent_metrics=recent_metrics,
        top_champions=top_champions,
        available_targets=targets,
        estimated_lp_gain=est_gain,
        estimated_lp_loss=est_loss,
        cache_hit=cache_hit,
        notice=notice,
    )


@router.get("/health", response_model=HealthResponse)
async def health_check(request: Request) -> HealthResponse:
    """Return service status, API key availability (without exposing secrets), and SQLite stats."""
    settings = get_settings()
    cache_db = _get_cache_db(request)
    return HealthResponse(
        status="ok",
        app_port=settings.app_port,
        coach_mode=settings.coach_mode,
        ml_model_ready=is_ml_model_ready(),
        riot_api_configured=settings.has_riot_api_key,
        openrouter_configured=settings.has_openrouter_api_key,
        openrouter_model=settings.openrouter_model,
        demo_use_live_ai=settings.demo_use_live_ai,
        cache_stats=cache_db.get_stats(),
    )


@router.get("/metadata")
async def get_metadata() -> dict[str, Any]:
    """Return UI configuration options (regions, roles, and ladder tiers)."""
    return {
        "regions": get_supported_regions(),
        "roles": [{"code": code, "label": label} for code, label in ROLE_LABELS.items()],
        "ladder": [
            {
                "tier": tier,
                "division": div,
                "display_name": format_rank_display(tier, div),
                "absolute_lp": lp,
            }
            for tier, div, lp in LADDER_STEPS
        ],
    }


@router.get("/demo", response_model=PlayerSummaryResponse)
async def get_demo_player() -> PlayerSummaryResponse:
    """Load the pre-saved local demo player profile for Screen 2."""
    bundle = _load_demo_bundle()
    return _build_player_summary(
        bundle,
        is_demo=True,
        cache_hit=True,
        notice="Modo Demo activo con datos reales de ejemplo (Oro II, 20 partidas Solo/Duo).",
    )


@router.post("/player/lookup", response_model=PlayerSummaryResponse)
async def lookup_player(payload: PlayerLookupRequest, request: Request) -> Any:
    """Query Riot Games API (with SQLite cache) and summarize player's Solo/Duo profile."""
    settings = get_settings()
    cache_db = _get_cache_db(request)

    if not settings.has_riot_api_key:
        return JSONResponse(
            status_code=401,
            content={
                "code": "RIOT_KEY_INVALID",
                "detail": (
                    "No hay RIOT_API_KEY configurada en el servidor. "
                    "Añádela en tu archivo .env o usa el Modo Demo para probar la aplicación."
                ),
            },
        )

    client = RiotClient(
        api_key=settings.riot_api_key,
        cache_db=cache_db,
        ttl_minutes=settings.cache_ttl_minutes,
    )
    try:
        bundle, cache_hit = await client.fetch_player_bundle(
            game_name=payload.game_name,
            tag_line=payload.tag_line,
            region=payload.region,
        )
    except RiotAPIError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "detail": exc.message},
        )

    notice = (
        "Perfil recuperado desde caché SQLite local para proteger el rate limit."
        if cache_hit
        else None
    )
    return _build_player_summary(bundle, is_demo=False, cache_hit=cache_hit, notice=notice)


@router.post("/analyze", response_model=AnalysisResponse)
async def analyze_climb_plan(payload: AnalyzeRequest, request: Request) -> AnalysisResponse:
    """Run benchmark comparison, 1,000-trajectory Monte Carlo, and AI Coach generation."""
    settings = get_settings()
    cache_db = _get_cache_db(request)

    if payload.is_demo:
        bundle = _load_demo_bundle()
    else:
        try:
            platform = validate_region(payload.region)
        except RiotAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        bundle_key = f"player_bundle_v2:{platform}:{payload.puuid}"
        # Allow up to 24h on an already-fetched session bundle so Screen 2 -> Screen 3 never drops
        bundle = cache_db.get_kv(bundle_key, ttl_seconds=86400)
        if bundle is None:
            bundle = cache_db.get_kv(f"player_bundle:{platform}:{payload.puuid}", ttl_seconds=86400)
        if bundle is None:
            raise HTTPException(
                status_code=404,
                detail="La sesión de este perfil ha caducado en caché. Vuelve a buscar al jugador.",
            )

    current_rank = build_rank_info(bundle.get("rank", {}))
    valid_matches = filter_valid_matches(bundle.get("matches", []), limit=20)
    if not valid_matches:
        raise HTTPException(
            status_code=422,
            detail="No hay partidas válidas de Ranked Solo/Duo (sin remakes) para analizar este perfil.",
        )

    try:
        target_abs_lp = target_rank_to_absolute_lp(payload.target_tier, payload.target_division)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if target_abs_lp <= current_rank.absolute_lp:
        raise HTTPException(
            status_code=400,
            detail="El rango objetivo debe ser estrictamente superior a tu rango actual.",
        )

    target_div = (
        None
        if payload.target_tier in ("MASTER", "GRANDMASTER", "CHALLENGER")
        else (payload.target_division or "IV").upper()
    )
    target_rank = TargetRankOption(
        tier=payload.target_tier,
        division=target_div,
        display_name=format_rank_display(payload.target_tier, target_div),
        absolute_lp=target_abs_lp,
    )

    recent_metrics = compute_player_metrics(valid_matches)
    top_champions = compute_champion_stats(valid_matches, limit=5)

    season_games = current_rank.wins + current_rank.losses
    effective_wr_pct = (
        current_rank.winrate_pct if season_games >= 20 else recent_metrics.recent_winrate_pct
    )
    est_gain, est_loss = estimate_lp_gains(effective_wr_pct, season_games)
    lp_gain = payload.lp_gain if payload.lp_gain is not None else est_gain
    lp_loss = payload.lp_loss if payload.lp_loss is not None else est_loss

    deadline_days = payload.timeframe_value * (7 if payload.timeframe_unit == "weeks" else 30)

    radar_comparisons, priority_gaps = compare_against_benchmark(
        metrics=recent_metrics,
        target_tier=target_rank.tier,
        role=payload.role,
    )

    ml_insights = predict_player_insights(
        metrics=recent_metrics,
        role=payload.role,
        current_rank=current_rank,
        radar_comparisons=radar_comparisons,
        matches=valid_matches,
    )

    if ml_insights and ml_insights.combined_wr_gain_pct >= 1.0:
        wr_boost = round(min(ml_insights.combined_wr_gain_pct, 8.0), 1)
        improved_label = f"Escenario ML (+{wr_boost:g}% WR)"
    else:
        wr_boost = 3.0
        improved_label = "Escenario +3% Winrate"

    montecarlo = run_comparative_montecarlo(
        start_lp=current_rank.absolute_lp,
        goal_lp=target_rank.absolute_lp,
        winrate=effective_wr_pct / 100.0,
        lp_gain=lp_gain,
        lp_loss=lp_loss,
        deadline_days=deadline_days,
        n_simulations=1000,
        seed=42,
        wr_boost_pct=wr_boost,
        improved_label=improved_label,
    )

    coach_plan = await generate_coach_plan(
        settings=settings,
        is_demo=payload.is_demo,
        player_name=str(bundle["game_name"]),
        tag_line=str(bundle["tag_line"]),
        role=payload.role,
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

    return AnalysisResponse(
        player_name=str(bundle["game_name"]),
        tag_line=str(bundle["tag_line"]),
        region=str(bundle.get("region", payload.region)).upper(),
        is_demo=payload.is_demo,
        role=payload.role,
        role_label=ROLE_LABELS[payload.role],
        current_rank=current_rank,
        target_rank=target_rank,
        timeframe_value=payload.timeframe_value,
        timeframe_unit=payload.timeframe_unit,
        deadline_days=deadline_days,
        recent_metrics=recent_metrics,
        top_champions=top_champions,
        radar_comparisons=radar_comparisons,
        priority_gaps=priority_gaps,
        montecarlo=montecarlo,
        ml_insights=ml_insights,
        coach_plan=coach_plan,
    )


def _build_duo_summary_from_bundles(
    bundle_a: dict[str, Any],
    bundle_b: dict[str, Any],
    *,
    is_demo: bool,
    cache_hit_a: bool = False,
    cache_hit_b: bool = False,
    notice: str | None = None,
) -> DuoSummaryResponse:
    summary_a = _build_player_summary(bundle_a, is_demo=is_demo, cache_hit=cache_hit_a)
    summary_b = _build_player_summary(bundle_b, is_demo=is_demo, cache_hit=cache_hit_b)

    eligible, eligibility_note = check_duo_eligibility(
        summary_a.current_rank,
        summary_b.current_rank,
        summary_a.region,
        summary_b.region,
    )
    matches_a = filter_valid_matches(bundle_a.get("matches", []), limit=20)
    matches_b = filter_valid_matches(bundle_b.get("matches", []), limit=20)
    shared_count = len(find_shared_match_pairs(matches_a, matches_b))
    common_targets = get_common_higher_targets(summary_a.current_rank, summary_b.current_rank)

    return DuoSummaryResponse(
        player_a=summary_a,
        player_b=summary_b,
        is_demo=is_demo,
        duo_eligible=eligible,
        duo_eligibility_note=eligibility_note,
        shared_games_preview=shared_count,
        common_available_targets=common_targets,
        notice=notice,
    )


@router.get("/duo/demo", response_model=DuoSummaryResponse)
async def get_demo_duo() -> DuoSummaryResponse:
    """Load pre-saved demo DuoQ pair (KairoEUW Mid + VexenEUW Jungle with 12 shared games)."""
    bundle_a = _load_demo_bundle()
    bundle_b = _load_demo_duo_partner_bundle()
    return _build_duo_summary_from_bundles(
        bundle_a,
        bundle_b,
        is_demo=True,
        cache_hit_a=True,
        cache_hit_b=True,
        notice="Modo DuoQ Demo activo: KairoEUW (Mid) + VexenEUW (Jungla) con 12 partidas juntos.",
    )


@router.post("/duo/lookup", response_model=DuoSummaryResponse)
async def lookup_duo_players(payload: DuoLookupRequest, request: Request) -> Any:
    """Lookup two Riot accounts, reuse cached shared matches, and check DuoQ compatibility."""
    settings = get_settings()
    cache_db = _get_cache_db(request)

    if not settings.has_riot_api_key:
        return JSONResponse(
            status_code=401,
            content={
                "code": "RIOT_KEY_INVALID",
                "detail": (
                    "No hay RIOT_API_KEY configurada en el servidor. "
                    "Añádela en tu archivo .env o prueba el Modo DuoQ Demo."
                ),
            },
        )

    client = RiotClient(
        api_key=settings.riot_api_key,
        cache_db=cache_db,
        ttl_minutes=settings.cache_ttl_minutes,
    )
    try:
        bundle_a, hit_a = await client.fetch_player_bundle(
            game_name=payload.player_a.game_name,
            tag_line=payload.player_a.tag_line,
            region=payload.player_a.region,
        )
        bundle_b, hit_b = await client.fetch_player_bundle(
            game_name=payload.player_b.game_name,
            tag_line=payload.player_b.tag_line,
            region=payload.player_b.region,
        )
    except RiotAPIError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "detail": exc.message},
        )

    if bundle_a.get("puuid") == bundle_b.get("puuid"):
        return JSONResponse(
            status_code=400,
            content={
                "code": "SAME_PLAYER_ERROR",
                "detail": "Debes introducir dos cuentas distintas para comparar o simular DuoQ.",
            },
        )

    notice = (
        "Perfiles recuperados con aprovechamiento de caché SQLite para proteger el rate limit."
        if (hit_a or hit_b)
        else None
    )
    return _build_duo_summary_from_bundles(
        bundle_a,
        bundle_b,
        is_demo=False,
        cache_hit_a=hit_a,
        cache_hit_b=hit_b,
        notice=notice,
    )


@router.post("/duo/analyze", response_model=DuoAnalysisResponse)
async def analyze_duo_plan(payload: DuoAnalyzeRequest, request: Request) -> DuoAnalysisResponse:
    """Run full DuoQ synergy, 1vs1 comparison, dual ML insights, joint Monte Carlo, and Duo Coach."""
    cache_db = _get_cache_db(request)

    if payload.is_demo:
        bundle_a = _load_demo_bundle()
        bundle_b = _load_demo_duo_partner_bundle()
    else:
        try:
            platform_a = validate_region(payload.region_a)
            platform_b = validate_region(payload.region_b)
        except RiotAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        bundle_a = _load_cached_player_bundle(cache_db, platform_a, payload.puuid_a)
        bundle_b = _load_cached_player_bundle(cache_db, platform_b, payload.puuid_b)
        if bundle_a is None or bundle_b is None:
            raise HTTPException(
                status_code=404,
                detail="La sesión en caché de alguno de los dos jugadores ha caducado. Vuelve a buscarlos.",
            )

    matches_a = filter_valid_matches(bundle_a.get("matches", []), limit=20)
    matches_b = filter_valid_matches(bundle_b.get("matches", []), limit=20)
    if not matches_a or not matches_b:
        raise HTTPException(
            status_code=422,
            detail="Ambos jugadores necesitan al menos una partida válida de Ranked Solo/Duo (sin remakes).",
        )

    rank_a = build_rank_info(bundle_a.get("rank", {}))
    rank_b = build_rank_info(bundle_b.get("rank", {}))

    try:
        target_abs_lp = target_rank_to_absolute_lp(payload.target_tier, payload.target_division)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    floor_lp = max(rank_a.absolute_lp, rank_b.absolute_lp)
    if floor_lp < 3450 and target_abs_lp <= floor_lp:
        raise HTTPException(
            status_code=400,
            detail="El rango objetivo conjunto debe ser estrictamente superior al rango actual más alto del dúo.",
        )

    target_div = (
        None
        if payload.target_tier in ("MASTER", "GRANDMASTER", "CHALLENGER")
        else (payload.target_division or "IV").upper()
    )
    target_rank = TargetRankOption(
        tier=payload.target_tier,
        division=target_div,
        display_name=format_rank_display(payload.target_tier, target_div),
        absolute_lp=target_abs_lp,
    )

    region_a = str(bundle_a.get("region", payload.region_a)).upper()
    region_b = str(bundle_b.get("region", payload.region_b)).upper()
    duo_eligible, eligibility_note = check_duo_eligibility(rank_a, rank_b, region_a, region_b)

    metrics_a = compute_player_metrics(matches_a)
    metrics_b = compute_player_metrics(matches_b)
    champs_a = compute_champion_stats(matches_a, limit=5)
    champs_b = compute_champion_stats(matches_b, limit=5)

    radar_a, gaps_a = compare_against_benchmark(metrics_a, target_rank.tier, payload.role_a)
    radar_b, gaps_b = compare_against_benchmark(metrics_b, target_rank.tier, payload.role_b)

    ml_a = predict_player_insights(
        metrics=metrics_a,
        role=payload.role_a,
        current_rank=rank_a,
        radar_comparisons=radar_a,
        matches=matches_a,
    )
    ml_b = predict_player_insights(
        metrics=metrics_b,
        role=payload.role_b,
        current_rank=rank_b,
        radar_comparisons=radar_b,
        matches=matches_b,
    )

    synergy = analyze_shared_matches(
        matches_a=matches_a,
        matches_b=matches_b,
        role_a=payload.role_a,
        role_b=payload.role_b,
        rank_a=rank_a,
        rank_b=rank_b,
        radar_a=radar_a,
        radar_b=radar_b,
    )
    head_to_head = build_head_to_head_comparison(metrics_a, metrics_b, radar_a, radar_b)

    season_a = rank_a.wins + rank_a.losses
    season_b = rank_b.wins + rank_b.losses
    wr_a_pct = rank_a.winrate_pct if season_a >= 20 else metrics_a.recent_winrate_pct
    wr_b_pct = rank_b.winrate_pct if season_b >= 20 else metrics_b.recent_winrate_pct
    est_gain_a, est_loss_a = estimate_lp_gains(wr_a_pct, season_a)
    est_gain_b, est_loss_b = estimate_lp_gains(wr_b_pct, season_b)

    lp_gain_a = payload.lp_gain_a if payload.lp_gain_a is not None else est_gain_a
    lp_loss_a = payload.lp_loss_a if payload.lp_loss_a is not None else est_loss_a
    lp_gain_b = payload.lp_gain_b if payload.lp_gain_b is not None else est_gain_b
    lp_loss_b = payload.lp_loss_b if payload.lp_loss_b is not None else est_loss_b

    deadline_days = payload.timeframe_value * (7 if payload.timeframe_unit == "weeks" else 30)
    name_a = str(bundle_a["game_name"])
    name_b = str(bundle_b["game_name"])

    duo_mc = compute_duo_montecarlo(
        name_a=name_a,
        name_b=name_b,
        rank_a=rank_a,
        rank_b=rank_b,
        wr_a_pct=wr_a_pct,
        wr_b_pct=wr_b_pct,
        lp_gain_a=lp_gain_a,
        lp_loss_a=lp_loss_a,
        lp_gain_b=lp_gain_b,
        lp_loss_b=lp_loss_b,
        target_lp=target_rank.absolute_lp,
        deadline_days=deadline_days,
        synergy=synergy,
        ml_a=ml_a,
        ml_b=ml_b,
        seed=42,
    )

    coach_plan = build_duo_expert_plan(
        name_a=name_a,
        name_b=name_b,
        role_a=payload.role_a,
        role_b=payload.role_b,
        rank_a=rank_a,
        rank_b=rank_b,
        target_rank=target_rank,
        duo_eligible=duo_eligible,
        synergy=synergy,
        head_to_head=head_to_head,
        champs_a=champs_a,
        champs_b=champs_b,
        gaps_a=gaps_a,
        gaps_b=gaps_b,
        ml_a=ml_a,
        ml_b=ml_b,
        montecarlo=duo_mc,
    )

    return DuoAnalysisResponse(
        is_demo=payload.is_demo,
        duo_eligible=duo_eligible,
        duo_eligibility_note=eligibility_note,
        target_rank=target_rank,
        timeframe_value=payload.timeframe_value,
        timeframe_unit=payload.timeframe_unit,
        deadline_days=deadline_days,
        player_a=DuoPlayerSnapshot(
            puuid=str(bundle_a["puuid"]),
            player_name=name_a,
            tag_line=str(bundle_a["tag_line"]),
            region=region_a,
            role=payload.role_a,
            role_label=ROLE_LABELS[payload.role_a],
            current_rank=rank_a,
            recent_metrics=metrics_a,
            top_champions=champs_a,
            radar_comparisons=radar_a,
            priority_gaps=gaps_a,
            ml_insights=ml_a,
        ),
        player_b=DuoPlayerSnapshot(
            puuid=str(bundle_b["puuid"]),
            player_name=name_b,
            tag_line=str(bundle_b["tag_line"]),
            region=region_b,
            role=payload.role_b,
            role_label=ROLE_LABELS[payload.role_b],
            current_rank=rank_b,
            recent_metrics=metrics_b,
            top_champions=champs_b,
            radar_comparisons=radar_b,
            priority_gaps=gaps_b,
            ml_insights=ml_b,
        ),
        synergy=synergy,
        head_to_head=head_to_head,
        montecarlo=duo_mc,
        coach_plan=coach_plan,
    )
