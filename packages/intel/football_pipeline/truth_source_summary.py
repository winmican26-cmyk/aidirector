from __future__ import annotations

from typing import Any

from .truth_source_contract import (
    PRODUCT_SAFE_TRUTH_STATES,
    TRUTH_RISK_CATEGORIES,
    TRUTH_SOURCE_LABELS,
    compute_product_safe_truth_state,
    ensure_execution_mode_truth,
    validate_execution_mode,
)


def build_truth_stage_summary(
    stage_annotations: dict[str, dict[str, Any]],
    *,
    execution_mode: str,
) -> dict[str, Any]:
    mode = validate_execution_mode(execution_mode)
    adjusted = {
        stage_name: ensure_execution_mode_truth(annotation, execution_mode=mode)
        for stage_name, annotation in stage_annotations.items()
    }

    truth_counts = {label: 0 for label in TRUTH_SOURCE_LABELS}
    user_visible_synthetic_present = False
    downstream_warnings: list[str] = []
    blockers: list[str] = []
    warnings: list[str] = []

    for stage_name, annotation in adjusted.items():
        truth_source = str(annotation.get("truth_source") or "unknown")
        truth_counts[truth_source] = truth_counts.get(truth_source, 0) + 1
        if truth_source == "synthetic" and stage_name in {"render_plan", "render_execution", "publishing", "distribution"}:
            user_visible_synthetic_present = True
        if annotation.get("strict_real_mode_blocked"):
            blockers.append(f"{stage_name}_strict_real_mode_blocked")
        reason = annotation.get("truth_fallback_reason")
        if reason and truth_source in {"fallback", "synthetic", "reconstructed", "unknown"}:
            warnings.append(f"{stage_name}:{reason}")
        risks = annotation.get("truth_risk_categories", []) or []
        if "downstream_truth_mismatch_risk" in risks:
            downstream_warnings.append(f"{stage_name}_downstream_truth_mismatch")

    product_safe_truth_state = compute_product_safe_truth_state(
        adjusted,
        user_visible_synthetic_present=user_visible_synthetic_present,
    )
    if product_safe_truth_state not in PRODUCT_SAFE_TRUTH_STATES:
        product_safe_truth_state = "not_safe_for_claims"

    truth_stage_summary = {
        stage_name: annotation.get("truth_source", "unknown")
        for stage_name, annotation in adjusted.items()
    }

    return {
        "execution_mode": mode,
        "truth_stage_summary": truth_stage_summary,
        "truth_stage_details": adjusted,
        "truth_counts": truth_counts,
        "user_visible_synthetic_present": user_visible_synthetic_present,
        "product_safe_truth_state": product_safe_truth_state,
        "downstream_truth_mismatch_warnings": downstream_warnings,
        "warnings": warnings,
        "blockers": blockers,
        "honest_limits": (
            "This does not make heuristics semantic. "
            "Fallback paths can still exist. "
            "Reconstructed state can still be useful. "
            "The purpose is to expose and constrain truth provenance, not magically eliminate all degraded modes. "
            "It improves credibility by making real vs fallback vs synthetic explicit."
        ),
    }


def build_truth_source_summary(
    *,
    job_id: str,
    execution_mode: str,
    stage_annotations: dict[str, dict[str, Any]],
    extra_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    base = build_truth_stage_summary(stage_annotations, execution_mode=execution_mode)
    payload = {
        "job_id": job_id,
        **base,
    }
    if extra_summary:
        payload.update(extra_summary)
    return payload


def summarize_truth_risk_categories(stage_annotations: dict[str, dict[str, Any]]) -> dict[str, int]:
    counts = {risk: 0 for risk in TRUTH_RISK_CATEGORIES}
    for annotation in stage_annotations.values():
        for risk in annotation.get("truth_risk_categories", []) or []:
            if risk in counts:
                counts[risk] += 1
    return counts
