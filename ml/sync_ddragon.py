"""Sync official champion names and archetypes from Riot Data Dragon (public CDN, no API key)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx

from backend.config import DATA_DIR

VERSIONS_URL = "https://ddragon.leagueoflegends.com/api/versions.json"
CHAMPION_URL_TEMPLATE = "https://ddragon.leagueoflegends.com/cdn/{version}/data/es_ES/champion.json"


def sync_champion_archetypes(output_path: Path | None = None) -> dict[str, Any]:
    """Download latest Data Dragon champion metadata and write champion_archetypes.json."""
    target_path = output_path or (DATA_DIR / "champion_archetypes.json")

    with httpx.Client(timeout=20.0) as client:
        versions_resp = client.get(VERSIONS_URL)
        versions_resp.raise_for_status()
        versions = versions_resp.json()
        latest_patch = str(versions[0])

        champ_url = CHAMPION_URL_TEMPLATE.format(version=latest_patch)
        champ_resp = client.get(champ_url)
        champ_resp.raise_for_status()
        champ_data = champ_resp.json().get("data", {})

    champions: dict[str, dict[str, Any]] = {}
    for raw_id, payload in champ_data.items():
        tags = list(payload.get("tags") or ["Fighter"])
        display_name = str(payload.get("name") or raw_id)
        entry = {
            "id": str(payload.get("id") or raw_id),
            "display_name": display_name,
            "title": str(payload.get("title") or ""),
            "tags": tags,
            "primary_archetype": str(tags[0]),
            "info": dict(payload.get("info") or {}),
        }
        champions[raw_id.lower()] = entry
        clean_name_key = display_name.lower().replace(" ", "").replace("'", "").replace(".", "")
        if clean_name_key and clean_name_key not in champions:
            champions[clean_name_key] = entry
        display_lower = display_name.lower()
        if display_lower not in champions:
            champions[display_lower] = entry

    result = {
        "patch": latest_patch,
        "count": len(champ_data),
        "champions": champions,
    }
    target_path.parent.mkdir(parents=True, exist_ok=True)
    with target_path.open("w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    return result


if __name__ == "__main__":
    summary = sync_champion_archetypes()
    print(f"Data Dragon sincronizado: parche {summary['patch']} ({summary['count']} campeones).")
