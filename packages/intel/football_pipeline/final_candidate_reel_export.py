from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .config import PipelineConfig


def select_final_candidate_reel_exports(
    ranked_reels: list[dict[str, Any]],
    *,
    job_dir: Path,
    config: PipelineConfig,
    confidence_refinement: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Select top-N ranked candidate reels for final export.

    Takes ranked candidate reels and produces a final export shortlist with:
    * selected reels (top-N by final reel score)
    * excluded reels (with explicit exclusion reasons)
    * final export folder with copied/linked presented reels
    * manifest, index, and optional bundle artifacts
    """
    if not config.final_candidate_reel_export_enabled:
        return {
            "selected_reels": [],
            "excluded_reels": [],
            "blockers": [{"reason": "final_candidate_reel_export_disabled"}],
        }

    if not ranked_reels:
        return {
            "selected_reels": [],
            "excluded_reels": [],
            "blockers": [{"reason": "no_ranked_reels_available"}],
        }

    max_exports = int(config.max_final_candidate_reel_exports or 0)
    export_dir_name = str(config.final_candidate_reel_export_dir_name or "final_candidate_reel_exports")
    include_bundle = bool(config.final_candidate_reel_include_bundle)
    include_manifest = bool(config.final_candidate_reel_include_manifest)
    include_index = bool(config.final_candidate_reel_include_index)
    affects_export = bool(config.candidate_confidence_affects_final_export)

    # Build confidence lookup.
    confidence_lookup: dict[str, float] = {}
    min_confidence = float(config.minimum_refined_candidate_confidence or 0.0)
    for rc in (confidence_refinement or {}).get("refined_candidates", []):
        key = str(rc.get("representative_candidate_key") or "")
        confidence_lookup[key] = float(rc.get("refined_candidate_confidence", 0.0) or 0.0)
        rc["downstream_effect"] = rc.get("downstream_effect", "none")

    # Sort by final_reel_rank (ascending) to get top-N.
    sorted_reels = sorted(
        ranked_reels,
        key=lambda r: (
            int(r.get("final_reel_rank", 999) or 999),
            str(r.get("representative_candidate_key") or ""),
        ),
    )

    export_folder = job_dir / export_dir_name
    export_folder.mkdir(parents=True, exist_ok=True)

    selected: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []

    for idx, reel in enumerate(sorted_reels):
        rep_key = str(reel.get("representative_candidate_key") or "")
        rep_label = str(reel.get("representative_candidate_label") or rep_key)
        final_rank = reel.get("final_reel_rank")
        final_score = reel.get("final_reel_score", 0.0)
        raw_path = str(reel.get("raw_reel_path") or "")
        presented_path = str(reel.get("presented_reel_path") or "")
        upstream_exclusion = reel.get("exclusion_reason")

        if not rep_key:
            continue

        # Determine if this reel is selected.
        is_selected = False
        final_export_path = None
        exclusion_reason = upstream_exclusion

        # Confidence-based exclusion (when enabled).
        if affects_export and rep_key in confidence_lookup:
            reel_confidence = confidence_lookup[rep_key]
            if reel_confidence < min_confidence:
                exclusion_reason = f"Refined confidence {reel_confidence:.3f} is below minimum threshold {min_confidence:.3f}."
            elif upstream_exclusion is None and max_exports > 0 and len(selected) < max_exports:
                # Confidence affects priority but doesn't block if above threshold.
                pass

        if not exclusion_reason and max_exports > 0 and len(selected) < max_exports:
            is_selected = True
            # Determine final export path.
            reel_name = Path(presented_path).name if presented_path else f"reel_{rep_key}.mp4"
            final_export_path = str(export_folder / reel_name)

            # Copy presented reel to export folder.
            if presented_path and Path(presented_path).exists():
                shutil.copy2(presented_path, final_export_path)
            elif raw_path and Path(raw_path).exists():
                shutil.copy2(raw_path, final_export_path)
        elif upstream_exclusion:
            exclusion_reason = upstream_exclusion
        elif max_exports > 0 and len(selected) >= max_exports:
            exclusion_reason = f"Limited to top {max_exports} final exports."

        # Track whether confidence changed the decision.
        applied_confidence_effect = "none"
        reel_confidence = confidence_lookup.get(rep_key)
        if affects_export and reel_confidence is not None:
            if exclusion_reason and "Refined confidence" in str(exclusion_reason):
                applied_confidence_effect = "excluded_by_confidence"
            elif reel_confidence > 0:
                applied_confidence_effect = "confidence_considered"

        entry: dict[str, Any] = {
            "representative_candidate_key": rep_key,
            "representative_candidate_label": rep_label,
            "final_reel_rank": final_rank,
            "final_reel_score": final_score,
            "refined_candidate_confidence": reel_confidence,
            "confidence_applied_effect": applied_confidence_effect,
            "raw_reel_path": raw_path,
            "presented_reel_path": presented_path,
            "selected": is_selected,
            "final_export_path": final_export_path,
            "exclusion_reason": exclusion_reason,
            "rationale": _build_export_rationale(
                rep_key=rep_key,
                rep_label=rep_label,
                rank=final_rank,
                score=final_score,
                selected=is_selected,
                exclusion_reason=exclusion_reason,
            ),
        }

        if is_selected:
            selected.append(entry)
        else:
            excluded.append(entry)

    # Build bundle path.
    bundle_path = None
    if include_bundle and selected:
        bundle_path = str(export_folder / "bundle.json")

    # Build manifest path.
    manifest_path = None
    if include_manifest:
        manifest_path = str(export_folder / "manifest.json")

    # Build index paths.
    index_json_path = None
    index_md_path = None
    if include_index:
        index_json_path = str(export_folder / "index.json")
        index_md_path = str(export_folder / "index.md")

    return {
        "selected_reels": selected,
        "excluded_reels": excluded,
        "export_folder": str(export_folder),
        "bundle_path": bundle_path,
        "manifest_path": manifest_path,
        "index_json_path": index_json_path,
        "index_md_path": index_md_path,
        "blockers": [],
    }


def write_final_candidate_reel_export(
    export_result: dict[str, Any],
    *,
    job_dir: Path,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Write final candidate reel export artifacts to disk.

    Writes:
    * final_candidate_reel_export_summary.json
    * final_candidate_reel_export_manifest.json (if enabled)
    * final_candidate_reel_export_index.json (if enabled)
    * final_candidate_reel_export_index.md (if enabled)
    * bundle.json in export folder (if enabled)
    """
    include_bundle = bool(config.final_candidate_reel_include_bundle)
    include_manifest = bool(config.final_candidate_reel_include_manifest)
    include_index = bool(config.final_candidate_reel_include_index)

    selected = export_result.get("selected_reels", [])
    excluded = export_result.get("excluded_reels", [])

    # Build summary.
    summary = {
        "selected_reels": selected,
        "excluded_reels": excluded,
        "total_selected": len(selected),
        "total_excluded": len(excluded),
        "export_folder": export_result.get("export_folder"),
        "bundle_path": export_result.get("bundle_path"),
        "manifest_path": export_result.get("manifest_path"),
        "index_json_path": export_result.get("index_json_path"),
        "index_md_path": export_result.get("index_md_path"),
        "config_used": {
            "final_candidate_reel_export_enabled": config.final_candidate_reel_export_enabled,
            "max_final_candidate_reel_exports": config.max_final_candidate_reel_exports,
            "final_candidate_reel_export_dir_name": config.final_candidate_reel_export_dir_name,
            "final_candidate_reel_include_bundle": include_bundle,
            "final_candidate_reel_include_manifest": include_manifest,
            "final_candidate_reel_include_index": include_index,
        },
    }

    # Write summary.
    summary_path = job_dir / "final_candidate_reel_export_summary.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    # Write bundle.
    if include_bundle and export_result.get("bundle_path"):
        bundle_data = {
            "selected_reels": [
                {
                    "representative_candidate_key": s["representative_candidate_key"],
                    "representative_candidate_label": s["representative_candidate_label"],
                    "final_reel_rank": s["final_reel_rank"],
                    "final_reel_score": s["final_reel_score"],
                    "final_export_path": s["final_export_path"],
                    "raw_reel_path": s["raw_reel_path"],
                    "presented_reel_path": s["presented_reel_path"],
                }
                for s in selected
            ],
            "total_selected": len(selected),
        }
        with open(export_result["bundle_path"], "w", encoding="utf-8") as f:
            json.dump(bundle_data, f, indent=2, ensure_ascii=False)

    # Write manifest.
    if include_manifest and export_result.get("manifest_path"):
        manifest_data = {
            "selected_reels": [
                {
                    "representative_candidate_key": s["representative_candidate_key"],
                    "representative_candidate_label": s["representative_candidate_label"],
                    "final_reel_rank": s["final_reel_rank"],
                    "final_reel_score": s["final_reel_score"],
                    "final_export_path": s["final_export_path"],
                    "raw_reel_path": s["raw_reel_path"],
                    "presented_reel_path": s["presented_reel_path"],
                    "rationale": s["rationale"],
                }
                for s in selected
            ],
            "excluded_reels": [
                {
                    "representative_candidate_key": e["representative_candidate_key"],
                    "representative_candidate_label": e["representative_candidate_label"],
                    "final_reel_rank": e["final_reel_rank"],
                    "final_reel_score": e["final_reel_score"],
                    "exclusion_reason": e.get("exclusion_reason"),
                }
                for e in excluded
            ],
        }
        with open(export_result["manifest_path"], "w", encoding="utf-8") as f:
            json.dump(manifest_data, f, indent=2, ensure_ascii=False)

    # Write index JSON.
    if include_index and export_result.get("index_json_path"):
        index_data = {
            "selected_reels": [
                {
                    "representative_candidate_key": s["representative_candidate_key"],
                    "representative_candidate_label": s["representative_candidate_label"],
                    "final_reel_rank": s["final_reel_rank"],
                    "final_reel_score": s["final_reel_score"],
                    "final_export_path": s["final_export_path"],
                }
                for s in selected
            ],
            "total_selected": len(selected),
        }
        with open(export_result["index_json_path"], "w", encoding="utf-8") as f:
            json.dump(index_data, f, indent=2, ensure_ascii=False)

    # Write index Markdown.
    if include_index and export_result.get("index_md_path"):
        lines = [
            "# Final Candidate Reel Export Index",
            "",
            f"**Total selected:** {len(selected)}",
            "",
        ]
        for s in selected:
            rank = s.get("final_reel_rank", "?")
            label = s.get("representative_candidate_label", s.get("representative_candidate_key", "?"))
            score = s.get("final_reel_score", 0.0)
            export_path = s.get("final_export_path", "N/A")
            lines.append(f"### {rank}. {label}")
            lines.append(f"- **Score:** {score:.3f}")
            lines.append(f"- **Export path:** `{export_path}`")
            lines.append("")

        with open(export_result["index_md_path"], "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

    return {
        "summary_path": str(summary_path),
        "total_selected": len(selected),
        "total_excluded": len(excluded),
    }


def _build_export_rationale(
    *,
    rep_key: str,
    rep_label: str,
    rank: int | None,
    score: float,
    selected: bool,
    exclusion_reason: str | None,
) -> str:
    """Build a human-readable rationale for the final export decision."""
    rank_str = f"Rank {rank}" if rank is not None else "Unranked"

    if selected:
        return (
            f"Selected '{rep_label}' ({rep_key}) at {rank_str} "
            f"with score {score:.3f} for final export."
        )
    else:
        reason = exclusion_reason or "not selected"
        return (
            f"Excluded '{rep_label}' ({rep_key}) at {rank_str} "
            f"with score {score:.3f}. Reason: {reason}."
        )


def rebuild_reviewed_candidate_reel_export(
    review_actions_summary: dict[str, Any],
    original_export_summary: dict[str, Any],
    *,
    job_dir: Path,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Rebuild final export from review state's effective_selected_for_export.

    This function takes the human review decisions and rebuilds the export
    package so that reviewer approvals, rejections, and overrides actually
    control the final delivered shortlist.

    Machine decision fields are preserved for auditability.
    The effective_selected_for_export from review_actions controls inclusion.

    Returns a dict compatible with write_final_candidate_reel_export().
    """
    if not config.final_candidate_reel_export_enabled:
        return {
            "selected_reels": [],
            "excluded_reels": [],
            "blockers": [{"reason": "final_candidate_reel_export_disabled"}],
        }

    review_records = review_actions_summary.get("all_review_actions", [])
    if not review_records:
        return {
            "selected_reels": [],
            "excluded_reels": [],
            "blockers": [{"reason": "no_review_actions_available"}],
        }

    # Build lookup from original export for reel metadata (paths, scores, ranks).
    original_lookup: dict[str, dict[str, Any]] = {}
    for reel in original_export_summary.get("selected_reels", []) + original_export_summary.get("excluded_reels", []):
        key = str(reel.get("representative_candidate_key") or "")
        if key:
            original_lookup[key] = reel

    export_dir_name = str(config.final_candidate_reel_export_dir_name or "final_candidate_reel_exports_reviewed")
    include_bundle = bool(config.final_candidate_reel_include_bundle)
    include_manifest = bool(config.final_candidate_reel_include_manifest)
    include_index = bool(config.final_candidate_reel_include_index)

    export_folder = job_dir / export_dir_name
    export_folder.mkdir(parents=True, exist_ok=True)

    selected: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []

    # Sort review records by original rank for consistent ordering.
    sorted_records = sorted(
        review_records,
        key=lambda r: (
            int(r.get("original_reel_rank", r.get("final_reel_rank", 999)) or 999),
            str(r.get("representative_candidate_key") or ""),
        ),
    )

    for record in sorted_records:
        rep_key = str(record.get("representative_candidate_key") or "")
        rep_label = str(record.get("representative_candidate_label") or rep_key)
        effective_selected = bool(record.get("effective_selected_for_export", False))
        original_selected = bool(record.get("original_selected_for_export", False))
        review_status = str(record.get("review_status", "unreviewed"))
        reviewer_note = record.get("reviewer_note")
        override_reason = record.get("override_reason")
        last_reviewer_id = record.get("last_reviewer_id")
        last_review_action_at = record.get("last_review_action_at")

        # Get original reel metadata.
        original = original_lookup.get(rep_key, {})
        final_rank = original.get("final_reel_rank")
        final_score = original.get("final_reel_score", 0.0)
        raw_path = str(original.get("raw_reel_path") or "")
        presented_path = str(original.get("presented_reel_path") or "")

        # Determine human-induced change.
        decision_changed = effective_selected != original_selected
        change_description = None
        if decision_changed:
            if effective_selected and not original_selected:
                change_description = "overridden_for_export_by_reviewer"
            elif not effective_selected and original_selected:
                change_description = "rejected_by_reviewer"

        # Determine export path and copy file if selected.
        final_export_path = None
        exclusion_reason = None

        if effective_selected:
            reel_name = Path(presented_path).name if presented_path else f"reel_{rep_key}.mp4"
            final_export_path = str(export_folder / reel_name)

            # Copy presented reel to export folder.
            if presented_path and Path(presented_path).exists():
                shutil.copy2(presented_path, final_export_path)
            elif raw_path and Path(raw_path).exists():
                shutil.copy2(raw_path, final_export_path)
        else:
            # Build exclusion reason based on review decision.
            if review_status == "rejected":
                exclusion_reason = f"Rejected by reviewer.{f' Note: {reviewer_note}' if reviewer_note else ''}"
            elif review_status == "overridden_for_export" and not effective_selected:
                # This shouldn't happen, but handle gracefully.
                exclusion_reason = f"Override was undone.{f' Note: {reviewer_note}' if reviewer_note else ''}"
            else:
                exclusion_reason = original.get("exclusion_reason") or "Excluded after review."

        # Build entry with both machine and human decision fields.
        entry: dict[str, Any] = {
            "representative_candidate_key": rep_key,
            "representative_candidate_label": rep_label,
            "final_reel_rank": final_rank,
            "final_reel_score": final_score,
            "original_selected_for_export": original_selected,
            "review_status": review_status,
            "effective_selected_for_export": effective_selected,
            "decision_changed_by_review": decision_changed,
            "change_description": change_description,
            "override_reason": override_reason,
            "reviewer_note": reviewer_note,
            "last_reviewer_id": last_reviewer_id,
            "last_review_action_at": last_review_action_at,
            "raw_reel_path": raw_path,
            "presented_reel_path": presented_path,
            "selected": effective_selected,
            "final_export_path": final_export_path,
            "exclusion_reason": exclusion_reason,
            "rationale": _build_reviewed_export_rationale(
                rep_key=rep_key,
                rep_label=rep_label,
                rank=final_rank,
                score=final_score,
                selected=effective_selected,
                original_selected=original_selected,
                review_status=review_status,
                decision_changed=decision_changed,
                reviewer_note=reviewer_note,
                override_reason=override_reason,
            ),
        }

        if effective_selected:
            selected.append(entry)
        else:
            excluded.append(entry)

    # Build paths for bundle/manifest/index.
    bundle_path = None
    if include_bundle and selected:
        bundle_path = str(export_folder / "bundle.json")

    manifest_path = None
    if include_manifest:
        manifest_path = str(export_folder / "manifest.json")

    index_json_path = None
    index_md_path = None
    if include_index:
        index_json_path = str(export_folder / "index.json")
        index_md_path = str(export_folder / "index.md")

    return {
        "selected_reels": selected,
        "excluded_reels": excluded,
        "export_folder": str(export_folder),
        "bundle_path": bundle_path,
        "manifest_path": manifest_path,
        "index_json_path": index_json_path,
        "index_md_path": index_md_path,
        "total_selected": len(selected),
        "total_excluded": len(excluded),
        "decisions_changed_by_review": sum(1 for e in selected + excluded if e.get("decision_changed_by_review")),
        "blockers": [],
    }


def write_reviewed_candidate_reel_export(
    export_result: dict[str, Any],
    *,
    job_dir: Path,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Write reviewed final candidate reel export artifacts to disk."""
    include_bundle = bool(config.final_candidate_reel_include_bundle)
    include_manifest = bool(config.final_candidate_reel_include_manifest)
    include_index = bool(config.final_candidate_reel_include_index)

    selected = export_result.get("selected_reels", [])
    excluded = export_result.get("excluded_reels", [])

    # Write bundle.
    if include_bundle and export_result.get("bundle_path"):
        bundle_data = {
            "selected_reels": [
                {
                    "representative_candidate_key": s["representative_candidate_key"],
                    "representative_candidate_label": s["representative_candidate_label"],
                    "final_reel_rank": s["final_reel_rank"],
                    "final_reel_score": s["final_reel_score"],
                    "effective_selected_for_export": s["effective_selected_for_export"],
                    "original_selected_for_export": s["original_selected_for_export"],
                    "decision_changed_by_review": s.get("decision_changed_by_review", False),
                    "change_description": s.get("change_description"),
                    "final_export_path": s["final_export_path"],
                    "raw_reel_path": s["raw_reel_path"],
                    "presented_reel_path": s["presented_reel_path"],
                }
                for s in selected
            ],
            "total_selected": len(selected),
        }
        with open(export_result["bundle_path"], "w", encoding="utf-8") as f:
            json.dump(bundle_data, f, indent=2, ensure_ascii=False)

    # Write manifest.
    if include_manifest and export_result.get("manifest_path"):
        manifest_data = {
            "selected_reels": [
                {
                    "representative_candidate_key": s["representative_candidate_key"],
                    "representative_candidate_label": s["representative_candidate_label"],
                    "final_reel_rank": s["final_reel_rank"],
                    "final_reel_score": s["final_reel_score"],
                    "effective_selected_for_export": s["effective_selected_for_export"],
                    "original_selected_for_export": s["original_selected_for_export"],
                    "decision_changed_by_review": s.get("decision_changed_by_review", False),
                    "change_description": s.get("change_description"),
                    "final_export_path": s["final_export_path"],
                    "raw_reel_path": s["raw_reel_path"],
                    "presented_reel_path": s["presented_reel_path"],
                    "rationale": s["rationale"],
                }
                for s in selected
            ],
            "excluded_reels": [
                {
                    "representative_candidate_key": e["representative_candidate_key"],
                    "representative_candidate_label": e["representative_candidate_label"],
                    "final_reel_rank": e["final_reel_rank"],
                    "final_reel_score": e["final_reel_score"],
                    "effective_selected_for_export": e["effective_selected_for_export"],
                    "original_selected_for_export": e["original_selected_for_export"],
                    "decision_changed_by_review": e.get("decision_changed_by_review", False),
                    "exclusion_reason": e.get("exclusion_reason"),
                }
                for e in excluded
            ],
        }
        with open(export_result["manifest_path"], "w", encoding="utf-8") as f:
            json.dump(manifest_data, f, indent=2, ensure_ascii=False)

    # Write index JSON.
    if include_index and export_result.get("index_json_path"):
        index_data = {
            "selected_reels": [
                {
                    "representative_candidate_key": s["representative_candidate_key"],
                    "representative_candidate_label": s["representative_candidate_label"],
                    "final_reel_rank": s["final_reel_rank"],
                    "final_reel_score": s["final_reel_score"],
                    "effective_selected_for_export": s["effective_selected_for_export"],
                    "final_export_path": s["final_export_path"],
                }
                for s in selected
            ],
            "total_selected": len(selected),
        }
        with open(export_result["index_json_path"], "w", encoding="utf-8") as f:
            json.dump(index_data, f, indent=2, ensure_ascii=False)

    # Write index Markdown.
    if include_index and export_result.get("index_md_path"):
        lines = [
            "# Reviewed Final Candidate Reel Export Index",
            "",
            f"**Total selected:** {len(selected)}",
            f"**Decisions changed by review:** {export_result.get('decisions_changed_by_review', 0)}",
            "",
        ]
        for s in selected:
            rank = s.get("final_reel_rank", "?")
            label = s.get("representative_candidate_label", s.get("representative_candidate_key", "?"))
            score = s.get("final_reel_score", 0.0)
            export_path = s.get("final_export_path", "N/A")
            changed = s.get("decision_changed_by_review", False)
            change_desc = s.get("change_description", "")
            lines.append(f"### {rank}. {label}")
            lines.append(f"- **Score:** {score:.3f}")
            lines.append(f"- **Export path:** `{export_path}`")
            if changed:
                lines.append(f"- **Review change:** {change_desc}")
            lines.append("")

        with open(export_result["index_md_path"], "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

    return {
        "total_selected": len(selected),
        "total_excluded": len(excluded),
        "decisions_changed_by_review": export_result.get("decisions_changed_by_review", 0),
    }


def _build_reviewed_export_rationale(
    *,
    rep_key: str,
    rep_label: str,
    rank: int | None,
    score: float,
    selected: bool,
    original_selected: bool,
    review_status: str,
    decision_changed: bool,
    reviewer_note: str | None,
    override_reason: str | None,
) -> str:
    """Build a human-readable rationale for reviewed export decision."""
    rank_str = f"Rank {rank}" if rank is not None else "Unranked"
    decision_note = ""
    if decision_changed:
        if selected and not original_selected:
            decision_note = f" (OVERRIDE: reviewer approved for export.{f' Reason: {override_reason}' if override_reason else ''})"
        elif not selected and original_selected:
            decision_note = f" (REJECTED: reviewer removed from export.{f' Note: {reviewer_note}' if reviewer_note else ''})"
    elif review_status == "approved":
        decision_note = " (Reviewer confirmed selection.)"
    elif review_status == "rejected":
        decision_note = " (Reviewer confirmed exclusion.)"

    if selected:
        return (
            f"Selected '{rep_label}' ({rep_key}) at {rank_str} "
            f"with score {score:.3f} for reviewed final export.{decision_note}"
        )
    else:
        return (
            f"Excluded '{rep_label}' ({rep_key}) at {rank_str} "
            f"with score {score:.3f} from reviewed final export.{decision_note}"
        )
