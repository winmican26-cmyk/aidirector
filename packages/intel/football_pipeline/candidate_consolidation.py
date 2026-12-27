from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def consolidate_candidate_profiles(
    per_asset_profiles: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Consolidate candidate profiles across multiple assets.

    Takes per-asset candidate profile summaries and compares them using
    weak identity signals:
    * side consistency
    * jersey cue consistency
    * roster candidate ID consistency
    * label compatibility
    * confidence context

    Profiles that score high enough are merged into one cross-asset
    candidate bucket. Profiles that score too low remain explicitly
    separate with a stated reason.

    This does NOT claim named-player identity. It only groups similar
    weak-identity profiles across assets.
    """
    if not config.candidate_consolidation_enabled:
        return {
            "consolidated_candidates": [],
            "unmerged_profiles": [],
            "blockers": [{"reason": "candidate_consolidation_disabled"}],
        }

    # Collect all profiles with their asset context.
    all_profiles: list[dict[str, Any]] = []
    assets_considered: list[str] = []

    for asset_summary in per_asset_profiles:
        asset_path = str(asset_summary.get("asset_path") or "")
        if asset_path and asset_path not in assets_considered:
            assets_considered.append(asset_path)

        for profile in asset_summary.get("candidate_profiles", []):
            all_profiles.append({
                "asset": asset_path,
                "profile": profile,
            })

    if not all_profiles:
        return {
            "consolidated_candidates": [],
            "unmerged_profiles": [],
            "blockers": [{"reason": "no_profiles_available"}],
        }

    # Build consolidation buckets.
    buckets: list[list[dict[str, Any]]] = []
    assigned: list[bool] = [False] * len(all_profiles)

    for i, prof_a in enumerate(all_profiles):
        if assigned[i]:
            continue

        bucket = [prof_a]
        assigned[i] = True

        for j in range(i + 1, len(all_profiles)):
            if assigned[j]:
                continue

            prof_b = all_profiles[j]
            if str(prof_a.get("asset") or "") == str(prof_b.get("asset") or ""):
                continue

            merge_score, merge_rationale = _compute_merge_score(
                prof_a, prof_b, config=config,
            )

            if merge_score >= float(config.candidate_consolidation_min_confidence):
                bucket.append(prof_b)
                assigned[j] = True

        buckets.append(bucket)

    # Build consolidated candidate entries and unmerged entries.
    consolidated: list[dict[str, Any]] = []
    unmerged: list[dict[str, Any]] = []

    for bucket in buckets:
        if len(bucket) == 1:
            # Single profile — check if it should be marked as unmerged.
            prof = bucket[0]
            profile = prof["profile"]
            side = (profile.get("confidence_context") or {}).get("side_confidence")
            jersey = (profile.get("confidence_context") or {}).get("jersey_cue_confidence")
            unmerged.append({
                "candidate_key": profile.get("candidate_key"),
                "candidate_label": profile.get("candidate_label"),
                "asset": prof["asset"],
                "reason": "no_cross_asset_match_found",
                "confidence_context": profile.get("confidence_context", {}),
                "rationale": (
                    f"Profile for {profile.get('candidate_label') or profile.get('candidate_key')} "
                    f"in asset {prof['asset']} had no matching profile in other assets. "
                    f"(side_confidence={side}, jersey_cue_confidence={jersey})"
                ),
            })
        else:
            # Multi-profile bucket — consolidate.
            merged_profiles = [b["profile"] for b in bucket]
            source_assets = [b["asset"] for b in bucket]
            avg_merge_score = _compute_bucket_merge_score(bucket, config=config)

            # Build a representative label from the strongest profile.
            strongest = max(
                merged_profiles,
                key=lambda p: float((p.get("confidence_context") or {}).get("side_confidence", 0.0) or 0.0),
            )
            representative_label = strongest.get("candidate_label") or strongest.get("candidate_key")
            representative_key = strongest.get("candidate_key")

            # Trim examples per source asset if configured.
            max_profiles = int(config.max_profiles_per_consolidated_candidate or 0)
            if max_profiles > 0 and len(merged_profiles) > max_profiles:
                merged_profiles = merged_profiles[:max_profiles]

            consolidated.append({
                "representative_candidate_key": representative_key,
                "representative_candidate_label": representative_label,
                "source_assets": sorted(source_assets),
                "source_profiles": [
                    {
                        "asset": bucket[idx]["asset"],
                        "candidate_key": p.get("candidate_key"),
                        "candidate_label": p.get("candidate_label"),
                        "confidence_context": p.get("confidence_context", {}),
                    }
                    for idx, p in enumerate(merged_profiles)
                ],
                "merge_confidence": avg_merge_score,
                "event_type_mix": sorted({
                    evt for p in merged_profiles for evt in (p.get("event_type_mix") or [])
                }),
                "total_clip_count": sum(p.get("clip_count", 0) for p in merged_profiles),
                "rationale": (
                    f"Consolidated {len(bucket)} per-asset profiles under "
                    f"'{representative_label}' ({representative_key}) "
                    f"across assets {sorted(source_assets)}. "
                    f"Average merge confidence: {avg_merge_score:.3f}."
                ),
            })

    # Sort deterministically.
    consolidated.sort(
        key=lambda item: (
            -float(item.get("merge_confidence", 0.0) or 0.0),
            str(item.get("representative_candidate_key") or ""),
        ),
    )
    unmerged.sort(
        key=lambda item: (
            str(item.get("asset") or ""),
            str(item.get("candidate_key") or ""),
        ),
    )

    return {
        "assets_considered": sorted(assets_considered),
        "consolidated_candidates": consolidated,
        "unmerged_profiles": unmerged,
        "blockers": [],
    }


def _compute_merge_score(
    prof_a: dict[str, Any],
    prof_b: dict[str, Any],
    *,
    config: PipelineConfig,
) -> tuple[float, str]:
    """Compute a merge score between two per-asset candidate profiles.

    Returns (score, rationale).
    Score ranges from 0.0 to 1.0.
    """
    profile_a = prof_a["profile"]
    profile_b = prof_b["profile"]

    side_a = (profile_a.get("confidence_context") or {}).get("side_confidence", 0.0) or 0.0
    side_b = (profile_b.get("confidence_context") or {}).get("side_confidence", 0.0) or 0.0
    jersey_a = (profile_a.get("confidence_context") or {}).get("jersey_cue_confidence", 0.0) or 0.0
    jersey_b = (profile_b.get("confidence_context") or {}).get("jersey_cue_confidence", 0.0) or 0.0

    identity_a = _extract_candidate_identity(profile_a)
    identity_b = _extract_candidate_identity(profile_b)
    key_a = identity_a["candidate_key"]
    key_b = identity_b["candidate_key"]

    side_match = (
        bool(identity_a["side_token"])
        and bool(identity_b["side_token"])
        and identity_a["side_token"] == identity_b["side_token"]
    )
    jersey_match = (
        bool(identity_a["jersey_token"])
        and bool(identity_b["jersey_token"])
        and identity_a["jersey_token"] == identity_b["jersey_token"]
    )

    # Check roster candidate consistency.
    roster_a = bool(identity_a["is_roster_candidate"])
    roster_b = bool(identity_b["is_roster_candidate"])
    roster_match = roster_a and roster_b and key_a == key_b

    # Label compatibility.
    label_a = profile_a.get("candidate_label") or key_a
    label_b = profile_b.get("candidate_label") or key_b
    label_match = label_a == label_b

    if config.candidate_consolidation_require_same_side and not side_match:
        return 0.0, "Different team sides — cannot merge"

    if config.candidate_consolidation_require_same_jersey_cue and not jersey_match:
        return 0.0, "Different jersey cues — cannot merge"

    if config.candidate_consolidation_prefer_roster_candidate_match and roster_match and roster_a:
        # Both are roster candidates with same key mode — high score.
        avg_confidence = (float(side_a) + float(side_b)) / 2.0
        return min(1.0, 0.7 + avg_confidence * 0.3), (
            f"Both are roster candidates with consistent identity signals. "
            f"Average side confidence: {avg_confidence:.3f}."
        )

    # Compute a weighted score.
    score = 0.0
    if side_match:
        score += 0.25
    if jersey_match:
        score += 0.25
    if label_match:
        score += 0.20
    if roster_match:
        score += 0.10

    # Add average confidence contribution.
    avg_confidence = (float(side_a) + float(side_b) + float(jersey_a) + float(jersey_b)) / 4.0
    score += avg_confidence * 0.20

    return min(1.0, score), (
        f"Side match: {side_match}, Jersey match: {jersey_match}, "
        f"Label match: {label_match}, Roster match: {roster_match}, "
        f"Average confidence: {avg_confidence:.3f}."
    )


def _extract_candidate_identity(profile: dict[str, Any]) -> dict[str, Any]:
    """Extract comparison-friendly identity fields from a candidate profile."""
    candidate_key = str(profile.get("candidate_key") or "")
    key_mode = str(profile.get("key_mode") or "")

    side_token = ""
    jersey_token = ""

    if "__cue_" in candidate_key:
        side_token, _, cue_token = candidate_key.partition("__cue_")
        jersey_token = cue_token.strip("_")
    else:
        parts = [part for part in candidate_key.split("_") if part]
        if len(parts) >= 3 and parts[0] == "side":
            side_token = "_".join(parts[:2])
            jersey_token = parts[-1]

    return {
        "candidate_key": candidate_key,
        "key_mode": key_mode,
        "side_token": side_token,
        "jersey_token": jersey_token,
        "is_roster_candidate": key_mode == "roster_candidate",
    }


def _compute_bucket_merge_score(
    bucket: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> float:
    """Compute the average merge score across all pairs in a bucket."""
    if len(bucket) < 2:
        return 0.0

    total = 0.0
    count = 0
    for i in range(len(bucket)):
        for j in range(i + 1, len(bucket)):
            score, _ = _compute_merge_score(bucket[i], bucket[j], config=config)
            total += score
            count += 1

    return total / count if count > 0 else 0.0
