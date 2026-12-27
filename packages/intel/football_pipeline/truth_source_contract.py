from __future__ import annotations

from copy import deepcopy
from typing import Any

TRUTH_SOURCE_LABELS = ("real", "fallback", "synthetic", "reconstructed", "unknown")
TRUTH_CONFIDENCE_CLASSES = ("high_truth", "medium_truth", "low_truth", "non_truth_demo_only")
EXECUTION_MODES = ("strict_real_only", "allow_fallback", "debug_synthetic")
PRODUCT_SAFE_TRUTH_STATES = (
    "fully_real",
    "degraded_but_honest",
    "synthetic_demo_only",
    "reconstructed_partial_state",
    "not_safe_for_claims",
)
TRUTH_RISK_CATEGORIES = (
    "hidden_synthetic_risk",
    "silent_fallback_risk",
    "reconstructed_state_risk",
    "strict_real_block_risk",
    "downstream_truth_mismatch_risk",
    "demo_mode_leak_risk",
)

_TRUTH_PRECEDENCE = {
    "synthetic": 5,
    "reconstructed": 4,
    "fallback": 3,
    "unknown": 2,
    "real": 1,
}


def validate_truth_source_label(label: str) -> str:
    if label not in TRUTH_SOURCE_LABELS:
        raise ValueError(f"Unsupported truth_source: {label}")
    return label


def validate_truth_confidence_class(label: str) -> str:
    if label not in TRUTH_CONFIDENCE_CLASSES:
        raise ValueError(f"Unsupported truth_confidence_class: {label}")
    return label


def validate_execution_mode(mode: str) -> str:
    if mode not in EXECUTION_MODES:
        raise ValueError(f"Unsupported pipeline_execution_mode: {mode}")
    return mode


def default_confidence_for_truth_source(source: str) -> str:
    source = validate_truth_source_label(source)
    mapping = {
        "real": "high_truth",
        "fallback": "medium_truth",
        "synthetic": "non_truth_demo_only",
        "reconstructed": "low_truth",
        "unknown": "low_truth",
    }
    return mapping[source]


def build_truth_annotation(
    *,
    truth_source: str,
    truth_confidence_class: str | None = None,
    truth_fallback_reason: str | None = None,
    strict_real_mode_blocked: bool = False,
    truth_risk_categories: list[str] | None = None,
) -> dict[str, Any]:
    source = validate_truth_source_label(truth_source)
    confidence = truth_confidence_class or default_confidence_for_truth_source(source)
    validate_truth_confidence_class(confidence)
    risks = [risk for risk in (truth_risk_categories or []) if risk in TRUTH_RISK_CATEGORIES]
    return {
        "truth_source": source,
        "truth_confidence_class": confidence,
        "truth_fallback_reason": truth_fallback_reason,
        "strict_real_mode_blocked": bool(strict_real_mode_blocked),
        "truth_risk_categories": risks,
    }


def annotate_payload(
    payload: dict[str, Any],
    *,
    truth_source: str,
    truth_confidence_class: str | None = None,
    truth_fallback_reason: str | None = None,
    strict_real_mode_blocked: bool = False,
    truth_risk_categories: list[str] | None = None,
) -> dict[str, Any]:
    annotated = deepcopy(payload)
    annotated.update(
        build_truth_annotation(
            truth_source=truth_source,
            truth_confidence_class=truth_confidence_class,
            truth_fallback_reason=truth_fallback_reason,
            strict_real_mode_blocked=strict_real_mode_blocked,
            truth_risk_categories=truth_risk_categories,
        )
    )
    return annotated


def classify_synthetic(reason: str) -> dict[str, Any]:
    return build_truth_annotation(
        truth_source="synthetic",
        truth_fallback_reason=reason,
        truth_risk_categories=["hidden_synthetic_risk"],
    )


def classify_fallback(reason: str) -> dict[str, Any]:
    return build_truth_annotation(
        truth_source="fallback",
        truth_fallback_reason=reason,
        truth_risk_categories=["silent_fallback_risk"],
    )


def classify_reconstructed(reason: str) -> dict[str, Any]:
    return build_truth_annotation(
        truth_source="reconstructed",
        truth_fallback_reason=reason,
        truth_risk_categories=["reconstructed_state_risk"],
    )


def classify_unknown(reason: str) -> dict[str, Any]:
    return build_truth_annotation(truth_source="unknown", truth_fallback_reason=reason)


def derive_downstream_truth(
    upstream_annotations: list[dict[str, Any] | None],
    *,
    local_truth_source: str | None = None,
    local_reason: str | None = None,
    strict_real_mode_blocked: bool = False,
) -> dict[str, Any]:
    sources: list[str] = []
    reasons: list[str] = []
    blocked = bool(strict_real_mode_blocked)
    risks: list[str] = []

    for annotation in upstream_annotations:
        if not annotation:
            continue
        source = str(annotation.get("truth_source") or "unknown")
        if source in TRUTH_SOURCE_LABELS:
            sources.append(source)
        reason = annotation.get("truth_fallback_reason")
        if reason:
            reasons.append(str(reason))
        if annotation.get("strict_real_mode_blocked"):
            blocked = True
        for risk in annotation.get("truth_risk_categories", []) or []:
            if risk in TRUTH_RISK_CATEGORIES and risk not in risks:
                risks.append(risk)

    if local_truth_source:
        validate_truth_source_label(local_truth_source)
        sources.append(local_truth_source)
    else:
        sources.append("unknown")

    dominant = max(sources, key=lambda item: _TRUTH_PRECEDENCE[item])
    fallback_reason = local_reason or (reasons[0] if reasons else None)

    if dominant in {"fallback", "synthetic", "reconstructed"} and not fallback_reason:
        fallback_reason = f"downstream_inherited_{dominant}_truth_state"

    if blocked and "strict_real_block_risk" not in risks:
        risks.append("strict_real_block_risk")

    if len({source for source in sources if source in TRUTH_SOURCE_LABELS}) > 1 and dominant != "real":
        if "downstream_truth_mismatch_risk" not in risks:
            risks.append("downstream_truth_mismatch_risk")

    return build_truth_annotation(
        truth_source=dominant,
        truth_fallback_reason=fallback_reason,
        strict_real_mode_blocked=blocked,
        truth_risk_categories=risks,
    )


def merge_truth_into_entry(
    entry: dict[str, Any],
    *annotations: dict[str, Any] | None,
    local_truth_source: str | None = None,
    local_reason: str | None = None,
) -> dict[str, Any]:
    merged = deepcopy(entry)
    merged.update(
        derive_downstream_truth(
            [annotation for annotation in annotations if annotation],
            local_truth_source=local_truth_source,
            local_reason=local_reason,
        )
    )
    return merged


def strict_real_mode_blocks_annotation(annotation: dict[str, Any], *, allow_reconstructed: bool = False) -> bool:
    source = str(annotation.get("truth_source") or "unknown")
    if source == "real":
        return False
    if source == "reconstructed":
        return not allow_reconstructed
    return True


def ensure_execution_mode_truth(
    annotation: dict[str, Any],
    *,
    execution_mode: str,
    allow_reconstructed_outputs: bool = False,
) -> dict[str, Any]:
    mode = validate_execution_mode(execution_mode)
    adjusted = deepcopy(annotation)
    if mode == "strict_real_only" and strict_real_mode_blocks_annotation(
        adjusted,
        allow_reconstructed=allow_reconstructed_outputs,
    ):
        adjusted["strict_real_mode_blocked"] = True
        risks = list(adjusted.get("truth_risk_categories", []) or [])
        if "strict_real_block_risk" not in risks:
            risks.append("strict_real_block_risk")
        adjusted["truth_risk_categories"] = risks
    if mode != "debug_synthetic" and adjusted.get("truth_source") == "synthetic":
        risks = list(adjusted.get("truth_risk_categories", []) or [])
        if "demo_mode_leak_risk" not in risks:
            risks.append("demo_mode_leak_risk")
        adjusted["truth_risk_categories"] = risks
    return adjusted


def compute_product_safe_truth_state(
    stage_annotations: dict[str, dict[str, Any]],
    *,
    user_visible_synthetic_present: bool,
) -> str:
    sources = {str(item.get("truth_source") or "unknown") for item in stage_annotations.values()}
    blocked = any(bool(item.get("strict_real_mode_blocked")) for item in stage_annotations.values())
    if user_visible_synthetic_present or "synthetic" in sources:
        return "synthetic_demo_only"
    if "reconstructed" in sources:
        return "reconstructed_partial_state"
    if blocked:
        return "not_safe_for_claims"
    if sources == {"real"}:
        return "fully_real"
    if "fallback" in sources or "unknown" in sources:
        return "degraded_but_honest"
    return "not_safe_for_claims"
