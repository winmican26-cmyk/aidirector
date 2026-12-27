from __future__ import annotations

from typing import Any


def build_per_asset_candidate_profile_index(
    per_asset_profiles: list[dict[str, Any]],
) -> dict[str, dict[str, dict[str, Any]]]:
    """Index candidate profiles by asset path and candidate key."""
    index: dict[str, dict[str, dict[str, Any]]] = {}

    for asset_summary in per_asset_profiles:
        asset_path = str(asset_summary.get("asset_path") or "")
        if not asset_path:
            continue

        asset_index = index.setdefault(asset_path, {})
        for profile in asset_summary.get("candidate_profiles", []):
            candidate_key = str(profile.get("candidate_key") or "")
            if not candidate_key:
                continue
            asset_index[candidate_key] = profile

    return index


def get_profile_for_asset_candidate(
    profile_index: dict[str, dict[str, dict[str, Any]]],
    asset: str,
    candidate_key: str,
) -> dict[str, Any] | None:
    """Return the per-asset candidate profile for an asset/candidate pair."""
    return profile_index.get(str(asset or ""), {}).get(str(candidate_key or ""))
