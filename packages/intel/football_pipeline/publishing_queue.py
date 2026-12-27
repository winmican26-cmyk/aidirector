"""
Publishing Queue / Retry Logic / Candidate Publishing Execution Support — Batch RG-8

Creates a structured upload queue with deterministic ordering, retry classification,
and candidate-level aggregation for publishing execution results.
"""
from __future__ import annotations

from typing import Any
from .config import PipelineConfig
from .youtube_publishing import (
    check_publish_eligibility,
    map_youtube_metadata,
    validate_youtube_account_config,
    execute_upload,
)


# ─── D. Publishing Queue Component ──────────────────────────────────

def build_publishing_queue(
    delivery_manifest: dict[str, Any],
    youtube_account_config: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Create a structured, deterministic upload queue.

    Orders by: highest publish readiness, highest QC, top publish candidates.
    Blocked and skipped entries remain visible but are not queued for upload.
    """
    if config is None:
        config = PipelineConfig()

    bundles = delivery_manifest.get("delivery_bundles", [])
    manual_bundles = delivery_manifest.get("manual_review_bundles", [])
    not_pub_bundles = delivery_manifest.get("not_publishable_bundles", [])
    all_bundles = bundles + manual_bundles + not_pub_bundles

    # Account validation
    account_validation = validate_youtube_account_config(config)

    queue_entries: list[dict[str, Any]] = []
    blocked_entries: list[dict[str, Any]] = []
    skipped_entries: list[dict[str, Any]] = []

    for bundle in all_bundles:
        candidate_key = bundle.get("candidate_key", "unknown")
        delivery_bundle_id = bundle.get("delivery_bundle_id", "unknown")
        publish_readiness = bundle.get("publish_readiness_score", 0.0)

        # Eligibility check
        eligibility = check_publish_eligibility(bundle, config)

        if not eligibility["eligible_for_direct_publish"]:
            entry = {
                "publishing_job_id": f"pub_queue_{candidate_key}",
                "candidate_key": candidate_key,
                "delivery_bundle_id": delivery_bundle_id,
                "priority_score": round(min(publish_readiness, config.publish_priority_cap), 4),
                "upload_status": "upload_blocked" if eligibility["publish_blockers"] else "upload_skipped_not_publishable",
                "retry_count": 0,
                "eligible_for_direct_publish": False,
                "blockers": eligibility.get("publish_blockers", []),
                "warnings": eligibility.get("publish_warnings", []),
            }
            if entry["upload_status"] == "upload_blocked":
                blocked_entries.append(entry)
            else:
                skipped_entries.append(entry)
            continue

        # Eligible entry
        entry = {
            "publishing_job_id": f"pub_queue_{candidate_key}",
            "candidate_key": candidate_key,
            "delivery_bundle_id": delivery_bundle_id,
            "priority_score": round(min(publish_readiness, config.publish_priority_cap), 4),
            "upload_status": "queued_for_upload",
            "retry_count": 0,
            "eligible_for_direct_publish": True,
            "blockers": [],
            "warnings": eligibility.get("publish_warnings", []),
        }
        queue_entries.append(entry)

    # Hard Rule 5: Sort by publish readiness (priority_score) descending, then candidate_key for determinism
    queue_entries.sort(key=lambda e: (-e["priority_score"], e["candidate_key"]))

    return {
        "queue_version": config.publishing_queue_version,
        "platform_target": config.publish_target_platform,
        "upload_mode": account_validation.get("upload_mode", "preview_only"),
        "account_valid": account_validation.get("account_valid", False),
        "queue_entries": queue_entries,
        "blocked_entries": blocked_entries,
        "skipped_entries": skipped_entries,
        "summary_stats": {
            "total_entries": len(all_bundles),
            "eligible_entries": len(queue_entries),
            "blocked_entries": len(blocked_entries),
            "skipped_entries": len(skipped_entries),
        },
        "account_blockers": account_validation.get("account_blockers", []),
        "account_warnings": account_validation.get("account_warnings", []),
    }


# ─── G. Retry and Failure Surface Component ─────────────────────────

def classify_retry_eligibility(
    publish_result: dict[str, Any],
    max_retries: int = 2,
) -> dict[str, Any]:
    """Classify whether a failed upload can be retried.

    Rules:
    - Failed upload may retry if failure is retryable
    - Blocked upload must not retry until blocker removed
    - Skipped not-publishable must not retry
    - Capped retry count
    """
    status = publish_result.get("upload_status", "upload_failed")
    retry_count = publish_result.get("retry_count", 0)
    blockers = publish_result.get("publish_blockers", [])

    # Hard Rule: blocked/skipped cannot retry
    if status in ("upload_blocked", "upload_skipped_not_publishable"):
        return {
            "retry_eligible": False,
            "reason": f"Status '{status}' is not retryable.",
            "next_recommended_step": "resolve_blockers" if blockers else "none",
        }

    # Cap retries
    if retry_count >= max_retries:
        return {
            "retry_eligible": False,
            "reason": f"Max retries ({max_retries}) reached.",
            "next_recommended_step": "manual_review",
        }

    # Classify failure type
    credential_blockers = [b for b in blockers if "credential" in b.lower() or "oauth" in b.lower() or "api" in b.lower()]
    if credential_blockers:
        return {
            "retry_eligible": False,
            "reason": f"Credential blockers: {'; '.join(credential_blockers)}",
            "next_recommended_step": "configure_credentials",
        }

    # Retryable failures (network, transient API errors)
    return {
        "retry_eligible": True,
        "reason": "Failure appears retryable.",
        "next_recommended_step": "retry_upload",
        "current_retry_count": retry_count,
        "max_retries": max_retries,
    }


# ─── Candidate-Level Publishing Execution Support ───────────────────

def summarize_candidate_publishing_execution(
    candidates: list[dict[str, Any]],
    publish_results: list[dict[str, Any]],
    delivery_manifest: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build candidate-level publishing execution support.

    Applies candidate hard rules:
    Rule 1: Most outputs fail/blocked → penalty
    Rule 2: At least one clean publish with high safety → boost
    Rule 3: One clip clearly best publishing asset → top-bundle protection
    Rule 4: Blocked/suppressed/non-rendered don't count as publish success
    Rule 5: Warnings-only bundles may support candidate modestly
    """
    if config is None:
        config = PipelineConfig()

    if not config.direct_publishing_affects_candidate_confidence:
        return _disabled_result(candidates, config)

    if not publish_results:
        return _no_evidence_result(candidates, config)

    has_linking = any(str(r.get("candidate_key", "")) for r in publish_results)

    results = []
    for candidate in candidates:
        ck = str(candidate.get("representative_candidate_key", ""))
        if has_linking:
            ce = [r for r in publish_results if str(r.get("candidate_key", "")) == ck]
        else:
            ce = list(publish_results)

        result = _compute_candidate_publishing_exec(candidate, ce, delivery_manifest or {}, config)
        results.append(result)

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    penalized = sum(1 for r in results if r["status_impact"] in ("ranked_lower", "suppressed"))

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_successful_publishes": sum(
                1 for r in results if r["publish_success_ratio"] > 0),
            "boosted": boosted,
            "unchanged": unchanged,
            "penalized": penalized,
        },
        "config_used": {
            "direct_publishing_affects_candidate_confidence": config.direct_publishing_affects_candidate_confidence,
            "publishing_execution_boost_cap": config.publishing_execution_boost_cap,
            "publishing_execution_penalty_cap": config.publishing_execution_penalty_cap,
        },
        "blockers": [],
    }


def _compute_candidate_publishing_exec(
    candidate: dict[str, Any],
    publish_results: list[dict[str, Any]],
    delivery_manifest: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Compute candidate-level publishing execution support."""
    ck = str(candidate.get("representative_candidate_key", ""))
    cl = str(candidate.get("representative_candidate_label", ck))
    orig_conf = _extract_confidence(candidate)

    if not publish_results:
        return {
            "representative_candidate_key": ck,
            "representative_candidate_label": cl,
            "publish_attempt_count": 0,
            "publish_success_ratio": 0.0,
            "publish_warning_ratio": 0.0,
            "publish_failure_ratio": 0.0,
            "publish_blocked_ratio": 0.0,
            "publishing_execution_confidence_adjustment": 0.0,
            "publishing_aware_candidate_confidence_before_execution": round(orig_conf, 4),
            "publishing_execution_aware_candidate_confidence": round(orig_conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "publishing_execution_rationale": f"Candidate {ck}: no publish results.",
        }

    total = max(len(publish_results), 1)

    # Status counts
    success_count = sum(1 for r in publish_results if r["upload_status"] == "uploaded_successfully")
    warning_count = sum(1 for r in publish_results if r["upload_status"] == "uploaded_with_warnings")
    failure_count = sum(1 for r in publish_results if r["upload_status"] == "upload_failed")
    blocked_count = sum(1 for r in publish_results if r["upload_status"] == "upload_blocked")

    success_ratio = success_count / total
    warning_ratio = warning_count / total
    failure_ratio = failure_count / total
    blocked_ratio = blocked_count / total

    # Get delivery readiness and metadata safety from manifest
    delivery_readiness = 0.0
    metadata_safety = 0.0
    output_validity = 0.0
    for bundle in delivery_manifest.get("delivery_bundles", []):
        if bundle.get("candidate_key") == ck:
            delivery_readiness = bundle.get("publish_readiness_score", 0.0)
            metadata_safety = bundle.get("metadata_safety_score", 0.0)
            output_validity = 1.0 if bundle.get("output_file_exists", False) else 0.0
            break

    # Candidate publishing execution support score
    candidate_pub_exec_support = _clamp(
        0.35 * success_ratio +
        0.15 * (1.0 - failure_ratio) +
        0.15 * (1.0 - blocked_ratio) +
        0.15 * delivery_readiness +
        0.10 * metadata_safety +
        0.10 * output_validity
    )

    # ── Candidate Hard Rules ─────────────────────────────────────────────

    # Rule 1: Most outputs fail or blocked → penalty
    rule1_penalty = (failure_ratio + blocked_ratio) > 0.50

    # Rule 2: At least one clean publish with high safety → boost
    has_clean_publish = success_count >= 1 and delivery_readiness >= 0.70

    # Rule 3: One clip clearly the best → top-bundle protection
    has_top_bundle = success_count == 1 and delivery_readiness >= 0.80

    # Rule 4: Blocked/suppressed don't count as success (already handled)

    # Rule 5: Warnings-only may support modestly
    warnings_only = warning_count == total and success_count == 0 and failure_count == 0

    # ── Confidence adjustment ────────────────────────────────────────────
    adjustment = 0.0

    if rule1_penalty and not has_clean_publish:
        penalty_strength = (failure_ratio + blocked_ratio - 0.50) * 2.0
        adjustment = -config.publishing_execution_penalty_cap * penalty_strength
    elif has_clean_publish and candidate_pub_exec_support >= 0.50:
        adjustment = config.publishing_execution_boost_cap * candidate_pub_exec_support
    elif has_top_bundle:
        adjustment = config.publishing_execution_boost_cap * 0.5
    elif warnings_only:
        adjustment = config.publishing_execution_boost_cap * 0.15
    elif candidate_pub_exec_support >= 0.60:
        adjustment = config.publishing_execution_boost_cap * 0.2
    elif candidate_pub_exec_support < 0.30:
        adjustment = -config.publishing_execution_penalty_cap * 0.5

    adjustment = round(_clamp(adjustment, -config.publishing_execution_penalty_cap,
                              config.publishing_execution_boost_cap), 4)

    new_conf = _clamp(orig_conf + adjustment)

    if adjustment > 0.001:
        status_impact = "boosted"
        downstream = "re_ranked_with_higher_publish_execution"
    elif adjustment < -0.001:
        status_impact = "ranked_lower"
        downstream = "re_ranked_lower_due_to_publish_failures"
    else:
        status_impact = "unchanged"
        downstream = "none"

    rationale_parts = [
        f"Candidate {ck}: {len(publish_results)} attempt(s), "
        f"success={success_ratio:.2f}, failure={failure_ratio:.2f}, "
        f"blocked={blocked_ratio:.2f}, support={candidate_pub_exec_support:.3f}",
    ]
    if rule1_penalty:
        rationale_parts.append(f"Rule 1: high failure/blocked rate → penalty")
    if has_clean_publish:
        rationale_parts.append("Rule 2: clean successful publish → boost eligible")
    if has_top_bundle:
        rationale_parts.append("Rule 3: top publishing asset → bundle protection")
    if warnings_only:
        rationale_parts.append("Rule 5: warnings-only → modest support")
    if adjustment > 0:
        rationale_parts.append(f"Boost +{adjustment:.4f}")
    elif adjustment < 0:
        rationale_parts.append(f"Penalty {adjustment:.4f}")
    else:
        rationale_parts.append("Neutral publishing execution support")
    rationale_parts.append(f"Confidence: {orig_conf:.4f} → {new_conf:.4f}")

    return {
        "representative_candidate_key": ck,
        "representative_candidate_label": cl,
        "publish_attempt_count": len(publish_results),
        "publish_success_ratio": round(success_ratio, 4),
        "publish_warning_ratio": round(warning_ratio, 4),
        "publish_failure_ratio": round(failure_ratio, 4),
        "publish_blocked_ratio": round(blocked_ratio, 4),
        "publishing_execution_confidence_adjustment": adjustment,
        "publishing_aware_candidate_confidence_before_execution": round(orig_conf, 4),
        "publishing_execution_aware_candidate_confidence": round(new_conf, 4),
        "status_impact": status_impact,
        "downstream_effect": downstream,
        "publishing_execution_rationale": "; ".join(rationale_parts),
    }


def _disabled_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "publish_attempt_count": 0, "publish_success_ratio": 0.0,
            "publish_warning_ratio": 0.0, "publish_failure_ratio": 0.0, "publish_blocked_ratio": 0.0,
            "publishing_execution_confidence_adjustment": 0.0,
            "publishing_aware_candidate_confidence_before_execution": round(conf, 4),
            "publishing_execution_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "publishing_execution_rationale": f"Candidate {k}: direct publishing disabled.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_successful_publishes": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"direct_publishing_affects_candidate_confidence": False},
        "blockers": [{"reason": "direct_publishing_disabled"}],
    }


def _no_evidence_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "publish_attempt_count": 0, "publish_success_ratio": 0.0,
            "publish_warning_ratio": 0.0, "publish_failure_ratio": 0.0, "publish_blocked_ratio": 0.0,
            "publishing_execution_confidence_adjustment": 0.0,
            "publishing_aware_candidate_confidence_before_execution": round(conf, 4),
            "publishing_execution_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "publishing_execution_rationale": f"Candidate {k}: no publish results.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_successful_publishes": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"direct_publishing_affects_candidate_confidence": True},
        "blockers": [{"reason": "no_publish_results"}],
    }


def _extract_confidence(c: dict) -> float:
    for k in ("publishing_execution_aware_candidate_confidence",
              "publishing_aware_candidate_confidence",
              "render_execution_aware_candidate_confidence",
              "refined_candidate_confidence", "final_score"):
        v = c.get(k)
        if v is not None:
            return float(v)
    return 0.0


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))
