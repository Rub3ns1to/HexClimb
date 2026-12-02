"""Ethical Riot API ETL script collecting anonymized 10-player rows per Match-V5 game."""

from __future__ import annotations

import argparse
import asyncio
import csv
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from backend.config import BASE_DIR, get_settings
from backend.services.metrics_engine import LADDER_STEPS, rank_to_absolute_lp
from backend.services.riot_client import (
    REGION_CONFIG,
    AsyncRateLimiter,
    parse_all_participants_for_ml,
    validate_region,
)

CSV_COLUMNS = [
    "match_id",
    "patch",
    "tier",
    "absolute_lp",
    "role",
    "win",
    "cs_per_min",
    "deaths_per_game",
    "vision_score",
    "kill_participation",
    "damage_per_min",
    "gold_per_min",
    "control_wards",
    "objective_damage",
    "turret_damage",
    "cs_at_10",
    "time_dead_pct",
    "epic_takedowns",
    "game_duration_min",
]

STANDARD_TIERS = ["IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND"]
APEX_TIERS = ["MASTER", "GRANDMASTER", "CHALLENGER"]


async def _riot_get(
    client: httpx.AsyncClient,
    limiter: AsyncRateLimiter,
    api_key: str,
    url: str,
    params: dict[str, Any] | None = None,
) -> Any:
    headers = {"X-Riot-Token": api_key}
    for attempt in range(3):
        await limiter.acquire()
        resp = await client.get(url, headers=headers, params=params)
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code == 429:
            retry_after = float(resp.headers.get("Retry-After", "3"))
            await asyncio.sleep(min(max(retry_after, 1.0), 10.0))
            continue
        if resp.status_code in (401, 403):
            raise RuntimeError(
                f"RIOT_API_KEY rechazada (HTTP {resp.status_code}). Verifica tu clave en .env."
            )
        return None
    return None


def _load_existing_match_ids(csv_path: Path) -> set[str]:
    if not csv_path.exists():
        return set()
    seen: set[str] = set()
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            mid = row.get("match_id")
            if mid:
                seen.add(mid)
    return seen


async def collect_dataset(
    *,
    region: str,
    matches_per_tier: int,
    output_path: Path,
) -> dict[str, int]:
    """Sample players across Iron->Challenger and append 10 rows per Match-V5 game."""
    settings = get_settings()
    if not settings.has_riot_api_key:
        raise RuntimeError("Configura una RIOT_API_KEY válida en .env antes de ejecutar el ETL.")

    platform = validate_region(region)
    routing = REGION_CONFIG[platform]
    match_routing = routing["match_routing"]
    limiter = AsyncRateLimiter(per_second=18, per_two_minutes=95)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    file_exists = output_path.exists() and output_path.stat().st_size > 0
    seen_matches = _load_existing_match_ids(output_path)

    total_rows_written = 0
    total_matches_added = 0

    with output_path.open("a", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        if not file_exists:
            writer.writeheader()

        async with httpx.AsyncClient(timeout=20.0) as client:
            tier_targets: list[tuple[str, str | None, int]] = [
                (tier, "II", rank_to_absolute_lp(tier, "II", 50)) for tier in STANDARD_TIERS
            ] + [
                (tier, None, dict((t, lp) for t, _, lp in LADDER_STEPS)[tier])
                for tier in APEX_TIERS
            ]

            for tier, division, default_lp in tier_targets:
                if division:
                    entries_url = (
                        f"https://{platform.lower()}.api.riotgames.com/lol/league/v4/"
                        f"entries/RANKED_SOLO_5x5/{tier}/{division}"
                    )
                    entries = await _riot_get(
                        client, limiter, settings.riot_api_key.strip(), entries_url, {"page": 1}
                    ) or []
                else:
                    endpoint = {
                        "MASTER": "masterleagues",
                        "GRANDMASTER": "grandmasterleagues",
                        "CHALLENGER": "challengerleagues",
                    }[tier]
                    league_url = (
                        f"https://{platform.lower()}.api.riotgames.com/lol/league/v4/"
                        f"{endpoint}/by-queue/RANKED_SOLO_5x5"
                    )
                    league_obj = await _riot_get(
                        client, limiter, settings.riot_api_key.strip(), league_url
                    ) or {}
                    entries = league_obj.get("entries", [])

                tier_matches = 0
                for entry in entries[:45]:
                    if tier_matches >= matches_per_tier:
                        break

                    puuid = entry.get("puuid")
                    if not puuid and entry.get("summonerId"):
                        summ_url = (
                            f"https://{platform.lower()}.api.riotgames.com/lol/summoner/v4/"
                            f"summoners/{quote(str(entry['summonerId']))}"
                        )
                        summ = await _riot_get(
                            client, limiter, settings.riot_api_key.strip(), summ_url
                        )
                        if summ:
                            puuid = summ.get("puuid")
                    if not puuid:
                        continue

                    ids_url = (
                        f"https://{match_routing}.api.riotgames.com/lol/match/v5/"
                        f"matches/by-puuid/{quote(str(puuid))}/ids"
                    )
                    match_ids = await _riot_get(
                        client,
                        limiter,
                        settings.riot_api_key.strip(),
                        ids_url,
                        {"queue": 420, "start": 0, "count": 5},
                    ) or []

                    entry_lp = rank_to_absolute_lp(
                        tier, division, int(entry.get("leaguePoints", 50))
                    ) if division else default_lp

                    for match_id in match_ids:
                        if tier_matches >= matches_per_tier:
                            break
                        if match_id in seen_matches:
                            continue

                        match_url = (
                            f"https://{match_routing}.api.riotgames.com/lol/match/v5/"
                            f"matches/{quote(str(match_id))}"
                        )
                        raw_match = await _riot_get(
                            client, limiter, settings.riot_api_key.strip(), match_url
                        )
                        if not raw_match:
                            continue

                        rows = parse_all_participants_for_ml(
                            raw_match, tier=tier, absolute_lp=entry_lp
                        )
                        seen_matches.add(match_id)
                        if not rows:
                            continue

                        writer.writerows(rows)
                        fh.flush()
                        tier_matches += 1
                        total_matches_added += 1
                        total_rows_written += len(rows)

                print(f"[{tier}] +{tier_matches} partidas nuevas (total acumulado: {total_rows_written} filas)")

    return {
        "matches_added": total_matches_added,
        "rows_written": total_rows_written,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect real LoL Match-V5 dataset across all tiers.")
    parser.add_argument("--region", default="EUW1", help="Platform region (default: EUW1)")
    parser.add_argument(
        "--matches-per-tier",
        type=int,
        default=40,
        help="Unique matches to sample per tier (each match yields 10 rows)",
    )
    parser.add_argument(
        "--output",
        default=str(BASE_DIR / "data" / "ml_dataset.csv"),
        help="Output CSV path",
    )
    args = parser.parse_args()

    result = asyncio.run(
        collect_dataset(
            region=args.region,
            matches_per_tier=args.matches_per_tier,
            output_path=Path(args.output),
        )
    )
    print(
        f"ETL finalizado: {result['matches_added']} partidas nuevas, "
        f"{result['rows_written']} filas guardadas en {args.output}"
    )


if __name__ == "__main__":
    main()
