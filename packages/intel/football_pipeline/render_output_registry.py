"""
Render Output Registry — Batch RG-4

Creates a registry of all output files and their statuses.
Essential for future UI, publishing, debugging, and resumable workflows.
"""
from __future__ import annotations

from typing import Any
from .config import PipelineConfig


def build_render_output_registry(
    render_execution_result: dict[str, Any],
    *,
    job_id: str = "default_job",
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Create a master registry of all render outputs.

    Includes:
    - All output entries with status, validation, QC
    - Top valid outputs
    - Failed outputs
    - Summary stats
    """
    if config is None:
        config = PipelineConfig()

    execution_results = render_execution_result.get("execution_results", [])
    summary = render_execution_result.get("summary", {})

    # Build registry entries
    registry_entries = []
    for result in execution_results:
        # Hard Rule: if integrity check failed, force status to render_failed
        if result.get("render_integrity_passed") is False:
            result["render_execution_status"] = "render_failed"
            
        entry = _build_registry_entry(result, config)
        registry_entries.append(entry)

    # Categorize
    valid_entries = [e for e in registry_entries
                     if e["render_execution_status"] in ("render_succeeded", "render_succeeded_with_warnings")]
    failed_entries = [e for e in registry_entries if e["render_execution_status"] == "render_failed"]
    skipped_blocked = [e for e in registry_entries if e["render_execution_status"] == "render_skipped_blocked"]
    skipped_suppressed = [e for e in registry_entries if e["render_execution_status"] == "render_skipped_suppressed"]

    # Sort valid by QC score
    valid_entries.sort(key=lambda e: -e["render_qc_score"])

    # Top valid outputs (for export shortlist)
    top_valid = valid_entries[:config.render_max_attempts_per_job]

    return {
        "job_id": job_id,
        "render_registry_version": config.render_registry_version,
        "total_render_attempts": summary.get("total_render_attempts", len(registry_entries)),
        "render_succeeded_count": summary.get("render_succeeded_count", 0),
        "render_succeeded_with_warnings_count": summary.get("render_succeeded_with_warnings_count", 0),
        "render_failed_count": summary.get("render_failed_count", 0),
        "render_skipped_blocked_count": summary.get("render_skipped_blocked_count", 0),
        "render_skipped_suppressed_count": summary.get("render_skipped_suppressed_count", 0),
        "output_registry_entries": registry_entries,
        "top_valid_outputs": top_valid,
        "failed_outputs": failed_entries,
        "summary_stats": summary,
        "blockers": render_execution_result.get("blockers", []),
        "honest_limits": render_execution_result.get("honest_limits", ""),
    }


def _build_registry_entry(
    result: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Build a single registry entry."""
    validation_details = result.get("validation_details", {})
    return {
        "candidate_key": result.get("candidate_key", "unknown"),
        "render_plan_id": result.get("render_plan_id", "unknown"),
        "execution_id": result.get("execution_id", "unknown"),
        "output_file_path": result.get("output_file_path", ""),
        "output_file_exists": result.get("output_file_exists", False),
        "render_execution_status": result.get("render_execution_status", "render_failed"),
        "render_validation_status": result.get("render_validation_status", "not_rendered"),
        "render_qc_score": result.get("render_qc_score", 0.0),
        "export_priority_score": 0.0,  # Would come from RG-3
        "output_duration_sec": result.get("output_duration_sec", 0.0),
        "output_width": result.get("output_width", 0),
        "output_height": result.get("output_height", 0),
        "render_warnings": result.get("render_warnings", []),
        "render_blockers": result.get("render_blockers", []),
        "validation_flags": validation_details.get("validation_flags", []),
    }


def summarize_candidate_render_execution_support(
    candidates: list[dict[str, Any]],
    render_execution_result: dict[str, Any],
    *,
    caption_generation_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build candidate-level render execution support.

    Applies candidate hard rules:
    Rule 1: Most outputs fail/invalid → meaningful penalty
    Rule 2: At least one clean valid output with high QC → allow boost
    Rule 3: Warnings-only outputs may still support candidate modestly
    Rule 4: Blocked/suppressed clips must not contribute as successes
    Rule 5: One strong successful output may protect candidate
    """
    if config is None:
        config = PipelineConfig()

    if not config.render_execution_affects_candidate_confidence:
        return _disabled_result(candidates, config)

    exec_results = render_execution_result.get("execution_results", [])
    if not exec_results:
        return _no_evidence_result(candidates, config)

    has_linking = any(str(e.get("candidate_key", "")) for e in exec_results)

    # Build caption quality lookup
    cg_map: dict[str, float] = {}
    if caption_generation_summary:
        for ev in caption_generation_summary.get("events", []):
            ck = str(ev.get("candidate_key", ""))
            cg_map[ck] = float(ev.get("caption_quality_score", 0.0) or 0.0)

    results = []
    for candidate in candidates:
        ck = str(candidate.get("representative_candidate_key", ""))
        if has_linking:
            ce = [e for e in exec_results if str(e.get("candidate_key", "")) == ck]
        else:
            ce = list(exec_results)

        result = _compute_candidate_render_execution(candidate, ce, config)
        results.append(result)

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    penalized = sum(1 for r in results if r["status_impact"] in ("ranked_lower", "suppressed"))

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_valid_outputs": sum(
                1 for r in results if r["valid_output_count"] > 0),
            "boosted": boosted,
            "unchanged": unchanged,
            "penalized": penalized,
        },
        "config_used": {
            "render_execution_affects_candidate_confidence": config.render_execution_affects_candidate_confidence,
            "render_execution_boost_cap": config.render_execution_boost_cap,
            "render_execution_penalty_cap": config.render_execution_penalty_cap,
            "render_min_valid_qc_threshold": config.render_min_valid_qc_threshold,
        },
        "blockers": [],
    }


def _compute_candidate_render_execution(
    candidate: dict[str, Any],
    exec_results: list[dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Compute candidate-level render execution support."""
    ck = str(candidate.get("representative_candidate_key", ""))
    cl = str(candidate.get("representative_candidate_label", ck))
    orig_conf = _extract_confidence(candidate)

    if not exec_results:
        return {
            "representative_candidate_key": ck,
            "representative_candidate_label": cl,
            "render_success_ratio": 0.0,
            "average_render_qc_score": 0.0,
            "top_render_qc_score": 0.0,
            "valid_output_count": 0,
            "failed_output_count": 0,
            "warning_output_count": 0,
            "render_execution_confidence_adjustment": 0.0,
            "export_aware_candidate_confidence_before_execution": round(orig_conf, 4),
            "render_execution_aware_candidate_confidence": round(orig_conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "render_execution_rationale": f"Candidate {ck}: no execution results linked.",
        }

    total = max(len(exec_results), 1)
    qc_scores = [float(e.get("render_qc_score", 0.0) or 0.0) for e in exec_results]
    avg_qc = _safe_mean(qc_scores)
    top_qc = max(qc_scores) if qc_scores else 0.0

    # Status counts
    succeeded = sum(1 for e in exec_results if e["render_execution_status"] == "render_succeeded")
    warnings = sum(1 for e in exec_results if e["render_execution_status"] == "render_succeeded_with_warnings")
    failed = sum(1 for e in exec_results if e["render_execution_status"] == "render_failed")
    skipped_blocked = sum(1 for e in exec_results if e["render_execution_status"] == "render_skipped_blocked")
    skipped_suppressed = sum(1 for e in exec_results if e["render_execution_status"] == "render_skipped_suppressed")

    valid_count = succeeded + warnings
    render_success_ratio = valid_count / total
    valid_ratio = valid_count / total
    failure_ratio = failed / total
    warning_ratio = warnings / total

    # Quality consistency
    if len(qc_scores) > 1:
        mean_qc = avg_qc
        variance = sum((s - mean_qc) ** 2 for s in qc_scores) / len(qc_scores)
        quality_consistency = max(0.0, 1.0 - variance * 5.0)
    else:
        quality_consistency = 0.7 if qc_scores else 0.0

    # Candidate render execution support score
    candidate_render_exec_support = _clamp(
        0.30 * render_success_ratio +
        0.25 * avg_qc +
        0.15 * top_qc +
        0.10 * valid_ratio +
        0.10 * (1.0 - failure_ratio) +
        0.10 * (1.0 - warning_ratio)
    )

    # ── Candidate Hard Rules ─────────────────────────────────────────────

    # Rule 1: Most outputs fail/invalid → penalty
    rule1_penalty = (failure_ratio + (skipped_blocked + skipped_suppressed) / total) > 0.50

    # Rule 2: At least one clean valid output with high QC → boost
    has_clean_valid = any(
        e["render_execution_status"] == "render_succeeded"
        and e.get("render_qc_score", 0.0) >= config.render_min_valid_qc_threshold
        for e in exec_results
    )

    # Rule 3: Warnings-only may still support modestly
    warnings_only = valid_count == warnings and succeeded == 0 and failed == 0

    # Rule 4: Blocked/suppressed must not contribute as successes
    # (Already handled by not counting them in valid_count)

    # Rule 5: One strong successful output → protect
    has_strong_winner = any(
        e["render_execution_status"] == "render_succeeded"
        and e.get("render_qc_score", 0.0) >= config.render_min_valid_qc_threshold
        for e in exec_results
    ) and succeeded == 1

    # ── Confidence adjustment ────────────────────────────────────────────
    adjustment = 0.0

    if rule1_penalty and not has_clean_valid:
        penalty_strength = (failure_ratio + (skipped_blocked + skipped_suppressed) / total - 0.50) * 2.0
        adjustment = -config.render_execution_penalty_cap * penalty_strength
    elif has_clean_valid and candidate_render_exec_support >= 0.50:
        adjustment = config.render_execution_boost_cap * candidate_render_exec_support
    elif has_strong_winner:
        adjustment = config.render_execution_boost_cap * 0.5
    elif warnings_only:
        adjustment = config.render_execution_boost_cap * 0.2
    elif candidate_render_exec_support >= config.render_min_valid_qc_threshold:
        adjustment = config.render_execution_boost_cap * 0.3
    elif candidate_render_exec_support < config.render_warning_qc_threshold:
        adjustment = -config.render_execution_penalty_cap * 0.5

    adjustment = round(_clamp(adjustment, -config.render_execution_penalty_cap,
                              config.render_execution_boost_cap), 4)

    new_conf = _clamp(orig_conf + adjustment)

    if adjustment > 0.001:
        status_impact = "boosted"
        downstream = "re_ranked_with_higher_execution_success"
    elif adjustment < -0.001:
        status_impact = "ranked_lower"
        downstream = "re_ranked_lower_due_to_execution_failures"
    else:
        status_impact = "unchanged"
        downstream = "none"

    rationale_parts = [
        f"Candidate {ck}: {len(exec_results)} attempt(s), "
        f"success_ratio={render_success_ratio:.2f}, avg_qc={avg_qc:.3f}, "
        f"top_qc={top_qc:.3f}, support_score={candidate_render_exec_support:.3f}",
    ]
    if rule1_penalty:
        rationale_parts.append(f"Rule 1: high failure rate → penalty")
    if has_clean_valid:
        rationale_parts.append("Rule 2: clean valid output with high QC → boost eligible")
    if warnings_only:
        rationale_parts.append("Rule 3: warnings-only outputs → modest support")
    if has_strong_winner:
        rationale_parts.append("Rule 5: one strong successful output → top-clip protection")
    if adjustment > 0:
        rationale_parts.append(f"Boost +{adjustment:.4f}")
    elif adjustment < 0:
        rationale_parts.append(f"Penalty {adjustment:.4f}")
    else:
        rationale_parts.append("Neutral execution support")
    rationale_parts.append(f"Confidence: {orig_conf:.4f} → {new_conf:.4f}")

    return {
        "representative_candidate_key": ck,
        "representative_candidate_label": cl,
        "render_success_ratio": round(render_success_ratio, 4),
        "average_render_qc_score": round(avg_qc, 4),
        "top_render_qc_score": round(top_qc, 4),
        "valid_output_count": valid_count,
        "failed_output_count": failed,
        "warning_output_count": warnings,
        "render_execution_confidence_adjustment": adjustment,
        "export_aware_candidate_confidence_before_execution": round(orig_conf, 4),
        "render_execution_aware_candidate_confidence": round(new_conf, 4),
        "status_impact": status_impact,
        "downstream_effect": downstream,
        "render_execution_rationale": "; ".join(rationale_parts),
    }


def _disabled_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "render_success_ratio": 0.0, "average_render_qc_score": 0.0, "top_render_qc_score": 0.0,
            "valid_output_count": 0, "failed_output_count": 0, "warning_output_count": 0,
            "render_execution_confidence_adjustment": 0.0,
            "export_aware_candidate_confidence_before_execution": round(conf, 4),
            "render_execution_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "render_execution_rationale": f"Candidate {k}: render execution is disabled.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_valid_outputs": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"render_execution_affects_candidate_confidence": False},
        "blockers": [{"reason": "render_execution_disabled"}],
    }


def _no_evidence_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "render_success_ratio": 0.0, "average_render_qc_score": 0.0, "top_render_qc_score": 0.0,
            "valid_output_count": 0, "failed_output_count": 0, "warning_output_count": 0,
            "render_execution_confidence_adjustment": 0.0,
            "export_aware_candidate_confidence_before_execution": round(conf, 4),
            "render_execution_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "render_execution_rationale": f"Candidate {k}: no execution results.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_valid_outputs": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"render_execution_affects_candidate_confidence": True},
        "blockers": [{"reason": "no_execution_results"}],
    }


def _extract_confidence(c: dict) -> float:
    for k in ("render_execution_aware_candidate_confidence", "caption_aware_candidate_confidence",
              "render_aware_candidate_confidence", "refined_candidate_confidence", "final_score"):
        v = c.get(k)
        if v is not None:
            return float(v)
    return 0.0


def _safe_mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))
