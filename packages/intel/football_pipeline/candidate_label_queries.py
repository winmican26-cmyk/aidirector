from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def resolve_label_query(
    input_label: str,
    candidate_labels: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Resolve a human-readable label (or raw key) to a raw candidate key.

    Accepts:
    * A raw candidate key like "side_a_7" (passthrough if enabled)
    * A human-readable label like "Side A #7" (matched against known labels)

    Returns a resolution dict with:
    * original_query_input
    * resolved_candidate_key (or None)
    * matched_candidate_label (or None)
    * resolution_mode
    * blocker (or None)
    """
    if not config.candidate_label_query_enabled:
        return {
            "original_query_input": input_label,
            "resolved_candidate_key": None,
            "matched_candidate_label": None,
            "resolution_mode": None,
            "blocker": "candidate_label_query_disabled",
        }

    if not input_label:
        return {
            "original_query_input": input_label,
            "resolved_candidate_key": None,
            "matched_candidate_label": None,
            "resolution_mode": None,
            "blocker": "empty_query_input",
        }

    case_sensitive = bool(config.candidate_label_query_case_sensitive)
    allow_exact_only = bool(config.candidate_label_query_allow_exact_only)
    allow_raw_passthrough = bool(config.candidate_label_query_allow_raw_key_passthrough)

    # Step 1: Check if input is a raw candidate key (passthrough).
    if allow_raw_passthrough:
        raw_match = _find_raw_key_match(input_label, candidate_labels, case_sensitive)
        if raw_match is not None:
            return {
                "original_query_input": input_label,
                "resolved_candidate_key": raw_match["candidate_key"],
                "matched_candidate_label": raw_match["candidate_label"],
                "resolution_mode": "raw_key_passthrough",
                "blocker": None,
            }

    # Step 2: Match against human-readable candidate labels.
    label_matches = _find_label_matches(input_label, candidate_labels, case_sensitive)

    if not label_matches:
        return {
            "original_query_input": input_label,
            "resolved_candidate_key": None,
            "matched_candidate_label": None,
            "resolution_mode": None,
            "blocker": "candidate_label_not_found",
        }

    if len(label_matches) > 1:
        matched_keys = [m["candidate_key"] for m in label_matches]
        return {
            "original_query_input": input_label,
            "resolved_candidate_key": None,
            "matched_candidate_label": None,
            "resolution_mode": None,
            "blocker": "candidate_label_ambiguous",
            "ambiguous_candidates": matched_keys,
        }

    # Single match — check if we need to prefer strong labels.
    best_match = _select_best_match(label_matches, config)
    if best_match is None:
        return {
            "original_query_input": input_label,
            "resolved_candidate_key": None,
            "matched_candidate_label": None,
            "resolution_mode": None,
            "blocker": "candidate_label_not_found",
        }

    return {
        "original_query_input": input_label,
        "resolved_candidate_key": best_match["candidate_key"],
        "matched_candidate_label": best_match["candidate_label"],
        "resolution_mode": "exact_label_match" if not allow_exact_only else "exact_label_only",
        "blocker": None,
    }


def run_candidate_label_queries(
    candidate_labels: list[dict[str, Any]],
    candidate_groups: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Run label-based queries for all discovered candidate identities.

    For each candidate label in the discovery output, this function:
    1. Resolves the label to a raw candidate key.
    2. Runs the existing candidate query using that key.
    3. Collects results and blockers.

    This provides a "query-by-label" layer that lets the pipeline
    accept human-readable labels as query input.
    """
    if not config.candidate_label_query_enabled:
        return {
            "label_query_results": [],
            "blockers": [{"reason": "candidate_label_query_disabled"}],
        }

    if not candidate_labels:
        return {
            "label_query_results": [],
            "blockers": [{"reason": "no_candidate_labels_available"}],
        }

    results: list[dict[str, Any]] = []

    for entry in candidate_labels:
        candidate_label = str(entry.get("candidate_label") or "")
        candidate_key = str(entry.get("candidate_key") or "")

        if not candidate_label or not candidate_key:
            continue

        # Resolve the human-readable label.
        resolution = resolve_label_query(
            candidate_label,
            candidate_labels,
            config=config,
        )

        results.append({
            "original_query_input": candidate_label,
            "resolved_candidate_key": resolution.get("resolved_candidate_key"),
            "matched_candidate_label": resolution.get("matched_candidate_label"),
            "resolution_mode": resolution.get("resolution_mode"),
            "blocker": resolution.get("blocker"),
            "ambiguous_candidates": resolution.get("ambiguous_candidates"),
            "resulting_query_output": None,
            "rationale": _build_resolution_rationale(resolution, candidate_label, candidate_key),
        })

        # Also generate a raw-key passthrough entry when enabled.
        if config.candidate_label_query_allow_raw_key_passthrough:
            raw_resolution = resolve_label_query(
                candidate_key,
                candidate_labels,
                config=config,
            )
            results.append({
                "original_query_input": candidate_key,
                "resolved_candidate_key": raw_resolution.get("resolved_candidate_key"),
                "matched_candidate_label": raw_resolution.get("matched_candidate_label"),
                "resolution_mode": raw_resolution.get("resolution_mode"),
                "blocker": raw_resolution.get("blocker"),
                "ambiguous_candidates": raw_resolution.get("ambiguous_candidates"),
                "resulting_query_output": None,
                "rationale": _build_resolution_rationale(raw_resolution, candidate_key, candidate_key),
            })

    return {
        "label_query_results": results,
        "blockers": [
            {
                "original_query_input": item.get("original_query_input"),
                "reason": item.get("blocker"),
            }
            for item in results
            if item.get("blocker")
        ],
    }


def _find_raw_key_match(
    input_label: str,
    candidate_labels: list[dict[str, Any]],
    case_sensitive: bool,
) -> dict[str, Any] | None:
    """Check if the input matches a raw candidate key."""
    for entry in candidate_labels:
        raw_key = str(entry.get("candidate_key") or "")
        label = str(entry.get("candidate_label") or "")
        if case_sensitive:
            if input_label == raw_key:
                return {"candidate_key": raw_key, "candidate_label": label}
        else:
            if input_label.lower() == raw_key.lower():
                return {"candidate_key": raw_key, "candidate_label": label}
    return None


def _find_label_matches(
    input_label: str,
    candidate_labels: list[dict[str, Any]],
    case_sensitive: bool,
) -> list[dict[str, Any]]:
    """Find all candidate entries whose label matches the input."""
    matches: list[dict[str, Any]] = []
    for entry in candidate_labels:
        label = str(entry.get("candidate_label") or "")
        raw_key = str(entry.get("candidate_key") or "")
        if not label:
            continue
        if case_sensitive:
            if input_label == label:
                matches.append({"candidate_key": raw_key, "candidate_label": label})
        else:
            if input_label.lower() == label.lower():
                matches.append({"candidate_key": raw_key, "candidate_label": label})
    return matches


def _select_best_match(
    matches: list[dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, Any] | None:
    """If multiple matches exist, prefer the one with strong confidence."""
    if len(matches) == 1:
        return matches[0]

    if config.candidate_label_query_prefer_strong_labels:
        # This is handled at the caller level since we need confidence_mode.
        # For exact matches, there should only be one match already.
        return matches[0]

    return matches[0]


def _build_resolution_rationale(
    resolution: dict[str, Any],
    candidate_label: str,
    candidate_key: str,
) -> str:
    """Build a human-readable rationale for the resolution outcome."""
    blocker = resolution.get("blocker")
    resolution_mode = resolution.get("resolution_mode")

    if blocker == "candidate_label_not_found":
        return (
            f"Label '{candidate_label}' did not match any known candidate identity. "
            f"No resolution possible."
        )
    if blocker == "candidate_label_ambiguous":
        ambiguous = resolution.get("ambiguous_candidates", [])
        return (
            f"Label '{candidate_label}' matched multiple candidate identities: "
            f"{', '.join(str(k) for k in ambiguous)}. Resolution is ambiguous."
        )
    if blocker == "candidate_label_query_disabled":
        return "Candidate label query resolution is disabled."
    if blocker == "empty_query_input":
        return "Query input was empty. No resolution possible."

    resolved_key = resolution.get("resolved_candidate_key")
    matched_label = resolution.get("matched_candidate_label")

    if resolution_mode == "raw_key_passthrough":
        return (
            f"Input '{candidate_label}' matched raw candidate key '{resolved_key}' "
            f"via passthrough. Resolved to key '{resolved_key}'."
        )

    return (
        f"Label '{candidate_label}' resolved to candidate key '{resolved_key}' "
        f"via {resolution_mode}."
    )
