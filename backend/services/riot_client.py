"""Async Riot Games API client with regional routing, SQLite cache, and rate limiting."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Any
from urllib.parse import quote

import httpx

from backend.services.cache_db import CacheDB

REGION_CONFIG: dict[str, dict[str, str]] = {
    "EUW1": {"label": "EU West (EUW)", "account_routing": "europe", "match_routing": "europe"},
    "EUN1": {"label": "EU Nordic & East (EUNE)", "account_routing": "europe", "match_routing": "europe"},
    "TR1": {"label": "Turkey (TR)", "account_routing": "europe", "match_routing": "europe"},
    "RU": {"label": "Russia (RU)", "account_routing": "europe", "match_routing": "europe"},
    "NA1": {"label": "North America (NA)", "account_routing": "americas", "match_routing": "americas"},
    "LA1": {"label": "LAN (LA1)", "account_routing": "americas", "match_routing": "americas"},
    "LA2": {"label": "LAS (LA2)", "account_routing": "americas", "match_routing": "americas"},
    "BR1": {"label": "Brazil (BR)", "account_routing": "americas", "match_routing": "americas"},
    "KR": {"label": "Korea (KR)", "account_routing": "asia", "match_routing": "asia"},
    "JP1": {"label": "Japan (JP)", "account_routing": "asia", "match_routing": "asia"},
    "OC1": {"label": "Oceania (OCE)", "account_routing": "asia", "match_routing": "sea"},
}

ROLE_NORMALIZATION: dict[str, str] = {
    "TOP": "TOP",
    "JUNGLE": "JUNGLE",
    "MIDDLE": "MIDDLE",
    "MID": "MIDDLE",
    "BOTTOM": "BOTTOM",
    "ADC": "BOTTOM",
    "CARRY": "BOTTOM",
    "UTILITY": "UTILITY",
    "SUPPORT": "UTILITY",
}


class RiotAPIError(Exception):
    """Base error raised by the Riot Games API client."""

    def __init__(self, message: str, code: str = "RIOT_API_ERROR", status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class RiotAuthError(RiotAPIError):
    """Raised when the Riot API key is missing, invalid, or expired (401/403)."""

    def __init__(self, message: str) -> None:
        super().__init__(message=message, code="RIOT_KEY_INVALID", status_code=401)


class RiotNotFoundError(RiotAPIError):
    """Raised when the Riot account or summoner cannot be found (404)."""

    def __init__(self, message: str) -> None:
        super().__init__(message=message, code="PLAYER_NOT_FOUND", status_code=404)


class RiotRateLimitError(RiotAPIError):
    """Raised when Riot rate limits persist after retries (429)."""

    def __init__(self, message: str) -> None:
        super().__init__(message=message, code="RATE_LIMITED", status_code=429)


def get_supported_regions() -> list[dict[str, str]]:
    """Return supported platform regions for UI dropdowns."""
    return [{"code": code, "label": info["label"]} for code, info in REGION_CONFIG.items()]


def validate_region(region: str) -> str:
    """Normalize and validate a platform routing code."""
    normalized = region.strip().upper()
    if normalized not in REGION_CONFIG:
        raise RiotAPIError(
            f"Región '{region}' no soportada. Usa una de: {', '.join(REGION_CONFIG.keys())}.",
            code="INVALID_REGION",
            status_code=400,
        )
    return normalized


class AsyncRateLimiter:
    """Sliding-window rate limiter respecting Riot Development Key limits (20/s, 100/2m)."""

    def __init__(self, per_second: int = 18, per_two_minutes: int = 95) -> None:
        self.per_second = per_second
        self.per_two_minutes = per_two_minutes
        self._short_window: deque[float] = deque()
        self._long_window: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Wait until a request slot is available under both sliding windows."""
        while True:
            wait_time = 0.0
            async with self._lock:
                now = time.monotonic()
                while self._short_window and now - self._short_window[0] >= 1.05:
                    self._short_window.popleft()
                while self._long_window and now - self._long_window[0] >= 120.5:
                    self._long_window.popleft()

                if len(self._short_window) >= self.per_second:
                    wait_time = max(wait_time, 1.05 - (now - self._short_window[0]))
                if len(self._long_window) >= self.per_two_minutes:
                    wait_time = max(wait_time, 120.5 - (now - self._long_window[0]))

                if wait_time <= 0.0:
                    self._short_window.append(now)
                    self._long_window.append(now)
                    return

            await asyncio.sleep(min(wait_time, 5.0))


def _normalize_role(raw_position: str | None, lane: str | None = None) -> str:
    """Map Riot Match-V5 teamPosition/individualPosition/lane to canonical 5 roles."""
    for candidate in (raw_position, lane):
        if candidate:
            mapped = ROLE_NORMALIZATION.get(candidate.strip().upper())
            if mapped:
                return mapped
    return "MIDDLE"


def _extract_participant_features(
    target_p: dict[str, Any],
    participants: list[dict[str, Any]],
    duration_sec: int,
    match_id: str,
    game_creation: int,
) -> dict[str, Any]:
    """Build normalized match summary + extended map/objective telemetry for one participant."""
    early_surrender = bool(target_p.get("gameEndedInEarlySurrender", False))
    is_remake = duration_sec < 300 or early_surrender
    duration_min = max(duration_sec / 60.0, 1.0)

    kills = int(target_p.get("kills", 0))
    deaths = int(target_p.get("deaths", 0))
    assists = int(target_p.get("assists", 0))
    cs = int(target_p.get("totalMinionsKilled", 0)) + int(target_p.get("neutralMinionsKilled", 0))
    vision_score = float(target_p.get("visionScore", 0.0))
    damage_dealt = int(target_p.get("totalDamageDealtToChampions", 0))
    gold_earned = int(target_p.get("goldEarned", 0))

    challenges = target_p.get("challenges") or {}
    if "killParticipation" in challenges and challenges["killParticipation"] is not None:
        kp_pct = float(challenges["killParticipation"]) * 100.0
    else:
        team_id = target_p.get("teamId")
        team_kills = sum(
            int(p.get("kills", 0)) for p in participants if p.get("teamId") == team_id
        )
        kp_pct = ((kills + assists) / max(team_kills, 1)) * 100.0

    kp_pct = max(0.0, min(100.0, round(kp_pct, 1)))
    role = _normalize_role(
        target_p.get("teamPosition") or target_p.get("individualPosition"),
        target_p.get("lane"),
    )

    if "goldPerMinute" in challenges and challenges["goldPerMinute"] is not None:
        gold_per_min = float(challenges["goldPerMinute"])
    else:
        gold_per_min = gold_earned / duration_min

    lane_cs_10 = float(challenges.get("laneMinionsFirst10Minutes") or 0.0)
    jungle_cs_10 = float(challenges.get("jungleCsBefore10Minutes") or 0.0)
    cs_at_10 = round(lane_cs_10 + jungle_cs_10, 1)

    control_wards = int(target_p.get("visionWardsBoughtInGame", 0))
    wards_placed = int(target_p.get("wardsPlaced", 0))
    wards_killed = int(target_p.get("wardsKilled", 0))
    objective_damage = int(target_p.get("damageDealtToObjectives", 0))
    turret_damage = int(target_p.get("damageDealtToTurrets", 0))
    time_dead_sec = int(target_p.get("totalTimeSpentDead", 0))
    time_dead_pct = max(0.0, min(100.0, round((time_dead_sec / max(duration_sec, 1)) * 100.0, 1)))
    solo_kills = int(challenges.get("soloKills") or 0)
    epic_takedowns = (
        int(target_p.get("dragonKills", 0))
        + int(target_p.get("baronKills", 0))
        + int(challenges.get("riftHeraldTakedowns") or 0)
        + int(challenges.get("voidMonsterKill") or 0)
    )

    return {
        "match_id": match_id,
        "team_id": int(target_p.get("teamId", 0)),
        "champion_name": str(target_p.get("championName", "Unknown")),
        "role": role,
        "win": bool(target_p.get("win", False)),
        "kills": kills,
        "deaths": deaths,
        "assists": assists,
        "cs": cs,
        "cs_per_min": round(cs / duration_min, 2),
        "vision_score": round(vision_score, 1),
        "kill_participation": kp_pct,
        "damage_dealt": damage_dealt,
        "damage_per_min": round(damage_dealt / duration_min, 1),
        "game_duration_sec": duration_sec,
        "game_creation": game_creation,
        "is_remake": is_remake,
        "gold_per_min": round(gold_per_min, 1),
        "control_wards": control_wards,
        "wards_placed": wards_placed,
        "wards_killed": wards_killed,
        "objective_damage": objective_damage,
        "turret_damage": turret_damage,
        "cs_at_10": cs_at_10,
        "time_dead_pct": time_dead_pct,
        "solo_kills": solo_kills,
        "epic_takedowns": epic_takedowns,
    }


def parse_match_for_puuid(match_payload: dict[str, Any], puuid: str) -> dict[str, Any] | None:
    """Extract a normalized MatchSummary dictionary for a specific puuid from Match-V5 JSON."""
    metadata = match_payload.get("metadata", {})
    info = match_payload.get("info", {})
    match_id = str(metadata.get("matchId", ""))
    participants = info.get("participants", [])

    target_p: dict[str, Any] | None = None
    for participant in participants:
        if participant.get("puuid") == puuid:
            target_p = participant
            break

    if target_p is None:
        return None

    duration_sec = int(info.get("gameDuration", 0))
    if duration_sec > 100000:
        duration_sec = duration_sec // 1000
    game_creation = int(info.get("gameCreation", 0))

    return _extract_participant_features(
        target_p=target_p,
        participants=participants,
        duration_sec=duration_sec,
        match_id=match_id,
        game_creation=game_creation,
    )


def parse_all_match_summaries(match_payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Extract normalized MatchSummary dicts for every participant puuid in a Match-V5 JSON."""
    metadata = match_payload.get("metadata", {})
    info = match_payload.get("info", {})
    match_id = str(metadata.get("matchId", ""))
    participants = info.get("participants", [])
    duration_sec = int(info.get("gameDuration", 0))
    if duration_sec > 100000:
        duration_sec = duration_sec // 1000
    game_creation = int(info.get("gameCreation", 0))

    summaries: dict[str, dict[str, Any]] = {}
    for participant in participants:
        p_puuid = participant.get("puuid")
        if not p_puuid:
            continue
        summaries[str(p_puuid)] = _extract_participant_features(
            target_p=participant,
            participants=participants,
            duration_sec=duration_sec,
            match_id=match_id,
            game_creation=game_creation,
        )
    return summaries


def parse_all_participants_for_ml(
    match_payload: dict[str, Any],
    *,
    tier: str,
    absolute_lp: int,
    patch: str = "",
) -> list[dict[str, Any]]:
    """Extract anonymized ML training rows for all 10 participants in a valid Match-V5 game."""
    metadata = match_payload.get("metadata", {})
    info = match_payload.get("info", {})
    match_id = str(metadata.get("matchId", ""))
    participants = info.get("participants", [])
    duration_sec = int(info.get("gameDuration", 0))
    if duration_sec > 100000:
        duration_sec = duration_sec // 1000

    if duration_sec < 300:
        return []

    game_version = str(info.get("gameVersion", patch))
    short_patch = ".".join(game_version.split(".")[:2]) if game_version else patch
    game_creation = int(info.get("gameCreation", 0))

    rows: list[dict[str, Any]] = []
    for participant in participants:
        feat = _extract_participant_features(
            target_p=participant,
            participants=participants,
            duration_sec=duration_sec,
            match_id=match_id,
            game_creation=game_creation,
        )
        if feat["is_remake"]:
            continue
        rows.append(
            {
                "match_id": match_id,
                "patch": short_patch,
                "tier": tier.upper(),
                "absolute_lp": int(absolute_lp),
                "role": feat["role"],
                "win": int(feat["win"]),
                "cs_per_min": feat["cs_per_min"],
                "deaths_per_game": float(feat["deaths"]),
                "vision_score": feat["vision_score"],
                "kill_participation": feat["kill_participation"],
                "damage_per_min": feat["damage_per_min"],
                "gold_per_min": feat["gold_per_min"],
                "control_wards": float(feat["control_wards"]),
                "objective_damage": float(feat["objective_damage"]),
                "turret_damage": float(feat["turret_damage"]),
                "cs_at_10": feat["cs_at_10"],
                "time_dead_pct": feat["time_dead_pct"],
                "epic_takedowns": float(feat["epic_takedowns"]),
                "game_duration_min": round(duration_sec / 60.0, 1),
            }
        )
    return rows


class RiotClient:
    """Async client orchestrating ACCOUNT-V1, SUMMONER-V4, LEAGUE-V4, and MATCH-V5."""

    def __init__(
        self,
        api_key: str,
        cache_db: CacheDB,
        ttl_minutes: int = 20,
        rate_limiter: AsyncRateLimiter | None = None,
    ) -> None:
        self.api_key = api_key.strip()
        self.cache_db = cache_db
        self.ttl_seconds = max(ttl_minutes, 1) * 60
        self.rate_limiter = rate_limiter or AsyncRateLimiter()

    async def _request_json(
        self,
        client: httpx.AsyncClient,
        url: str,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """Perform an authenticated GET request with rate limiting and 429 retry handling."""
        headers = {"X-Riot-Token": self.api_key}
        max_attempts = 3

        for attempt in range(max_attempts):
            await self.rate_limiter.acquire()
            try:
                response = await client.get(url, headers=headers, params=params)
            except httpx.HTTPError as exc:
                raise RiotAPIError(
                    f"Error de red al conectar con Riot Games API: {exc}",
                    code="RIOT_NETWORK_ERROR",
                    status_code=502,
                ) from exc

            if response.status_code == 200:
                return response.json()

            if response.status_code in (401, 403):
                raise RiotAuthError(
                    "Tu RIOT_API_KEY no es válida o ha caducado (las claves de desarrollo duran 24h). "
                    "Puedes renovarla en developer.riotgames.com o probar el Modo Demo."
                )

            if response.status_code == 404:
                raise RiotNotFoundError(
                    "No se encontró esa cuenta o perfil en la región seleccionada. "
                    "Verifica Riot ID, #TAG y región."
                )

            if response.status_code == 429:
                if attempt < max_attempts - 1:
                    retry_after = response.headers.get("Retry-After", "2")
                    try:
                        sleep_sec = min(float(retry_after), 8.0)
                    except ValueError:
                        sleep_sec = 2.0
                    await asyncio.sleep(max(sleep_sec, 1.0))
                    continue
                raise RiotRateLimitError(
                    "Riot Games API está limitando temporalmente las peticiones (429). "
                    "Espera unos segundos e inténtalo de nuevo."
                )

            raise RiotAPIError(
                f"Respuesta inesperada de Riot Games API (HTTP {response.status_code}).",
                code="RIOT_UPSTREAM_ERROR",
                status_code=502,
            )

        raise RiotRateLimitError("No se pudo completar la consulta tras reintentos.")

    async def fetch_player_bundle(
        self,
        game_name: str,
        tag_line: str,
        region: str,
    ) -> tuple[dict[str, Any], bool]:
        """Fetch and cache full player summary + last 20 valid Solo/Duo matches."""
        if not self.api_key:
            raise RiotAuthError(
                "No hay RIOT_API_KEY configurada en el archivo .env. "
                "Añade tu clave de Riot o usa el Modo Demo para explorar la aplicación."
            )

        platform = validate_region(region)
        routing = REGION_CONFIG[platform]
        account_routing = routing["account_routing"]
        match_routing = routing["match_routing"]

        clean_name = game_name.strip()
        clean_tag = tag_line.strip().lstrip("#")
        lookup_key = f"account_lookup:{account_routing}:{clean_name.lower()}#{clean_tag.lower()}"

        cached_account = self.cache_db.get_kv(lookup_key, self.ttl_seconds)
        if cached_account and "puuid" in cached_account:
            bundle_key = f"player_bundle_v2:{platform}:{cached_account['puuid']}"
            cached_bundle = self.cache_db.get_kv(bundle_key, self.ttl_seconds)
            if cached_bundle:
                return cached_bundle, True

        async with httpx.AsyncClient(timeout=15.0) as client:
            # 1. ACCOUNT-V1 -> puuid
            account_url = (
                f"https://{account_routing}.api.riotgames.com/riot/account/v1/"
                f"accounts/by-riot-id/{quote(clean_name)}/{quote(clean_tag)}"
            )
            account_data = await self._request_json(client, account_url)
            puuid = str(account_data["puuid"])
            resolved_name = str(account_data.get("gameName", clean_name))
            resolved_tag = str(account_data.get("tagLine", clean_tag))

            self.cache_db.set_kv(
                lookup_key,
                {"puuid": puuid, "game_name": resolved_name, "tag_line": resolved_tag},
            )

            bundle_key = f"player_bundle_v2:{platform}:{puuid}"
            cached_bundle = self.cache_db.get_kv(bundle_key, self.ttl_seconds)
            if cached_bundle:
                return cached_bundle, True

            # 2. SUMMONER-V4 -> icon & level (and fallback summoner id if ever needed)
            summoner_url = (
                f"https://{platform.lower()}.api.riotgames.com/lol/summoner/v4/"
                f"summoners/by-puuid/{quote(puuid)}"
            )
            summoner_data = await self._request_json(client, summoner_url)
            summoner_level = int(summoner_data.get("summonerLevel", 1))
            profile_icon_id = int(summoner_data.get("profileIconId", 29))
            summoner_id = summoner_data.get("id")

            # 3. LEAGUE-V4 -> Solo/Duo entry
            league_entries: list[dict[str, Any]] = []
            league_by_puuid_url = (
                f"https://{platform.lower()}.api.riotgames.com/lol/league/v4/"
                f"entries/by-puuid/{quote(puuid)}"
            )
            try:
                league_entries = await self._request_json(client, league_by_puuid_url)
            except RiotNotFoundError:
                if summoner_id:
                    league_by_summoner_url = (
                        f"https://{platform.lower()}.api.riotgames.com/lol/league/v4/"
                        f"entries/by-summoner/{quote(str(summoner_id))}"
                    )
                    league_entries = await self._request_json(client, league_by_summoner_url)

            solo_entry = next(
                (entry for entry in league_entries if entry.get("queueType") == "RANKED_SOLO_5x5"),
                None,
            )
            if solo_entry:
                rank_dict = {
                    "tier": str(solo_entry.get("tier", "UNRANKED")).upper(),
                    "division": solo_entry.get("rank"),
                    "lp": int(solo_entry.get("leaguePoints", 0)),
                    "wins": int(solo_entry.get("wins", 0)),
                    "losses": int(solo_entry.get("losses", 0)),
                }
            else:
                rank_dict = {
                    "tier": "UNRANKED",
                    "division": None,
                    "lp": 0,
                    "wins": 0,
                    "losses": 0,
                }

            # 4. MATCH-V5 -> Last 25 Solo/Duo IDs (queue=420) so remakes can be filtered out
            match_ids_key = f"match_ids:{platform}:{puuid}"
            match_ids = self.cache_db.get_kv(match_ids_key, self.ttl_seconds)
            if match_ids is None:
                ids_url = (
                    f"https://{match_routing}.api.riotgames.com/lol/match/v5/"
                    f"matches/by-puuid/{quote(puuid)}/ids"
                )
                match_ids = await self._request_json(
                    client,
                    ids_url,
                    params={"queue": 420, "start": 0, "count": 25},
                )
                self.cache_db.set_kv(match_ids_key, match_ids)

            valid_matches: list[dict[str, Any]] = []
            for match_id in match_ids:
                if len(valid_matches) >= 20:
                    break

                cache_match_key = f"match_v2:{match_id}:{puuid}"
                cached_match = self.cache_db.get_match(cache_match_key)
                if cached_match is None:
                    match_url = (
                        f"https://{match_routing}.api.riotgames.com/lol/match/v5/"
                        f"matches/{quote(str(match_id))}"
                    )
                    raw_match = await self._request_json(client, match_url)
                    all_summaries = parse_all_match_summaries(raw_match)
                    for p_puuid, summary in all_summaries.items():
                        self.cache_db.set_match(f"match_v2:{match_id}:{p_puuid}", summary)
                    parsed = all_summaries.get(puuid)
                    if parsed is None:
                        continue
                    cached_match = parsed

                if not cached_match.get("is_remake", False) and int(cached_match.get("game_duration_sec", 0)) >= 300:
                    valid_matches.append(cached_match)

            bundle = {
                "puuid": puuid,
                "game_name": resolved_name,
                "tag_line": resolved_tag,
                "region": platform,
                "summoner_level": summoner_level,
                "profile_icon_id": profile_icon_id,
                "rank": rank_dict,
                "matches": valid_matches,
            }
            self.cache_db.set_kv(bundle_key, bundle)
            return bundle, False
