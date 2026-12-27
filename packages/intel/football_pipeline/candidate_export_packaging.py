from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import PipelineConfig


def package_candidate_exports(
    candidate_clip_selections: list[dict[str, Any]],
    *,
    job_dir: Path,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Create candidate-specific export packages from clip selections.

    Takes candidate clip selections and produces a clean export package
    for each ranked candidate:
    * candidate-specific output folder
    * exported clip references grouped by category
    * candidate export manifest
    * optional bundle (JSON manifest file)

    This does NOT perform actual video rendering or copying. It only
    produces the export metadata and folder structure for delivery readiness.
    """
    if not config.candidate_export_packaging_enabled:
        return {
            "candidate_export_packages": [],
            "blockers": [{"reason": "candidate_export_packaging_disabled"}],
        }

    if not candidate_clip_selections:
        return {
            "candidate_export_packages": [],
            "blockers": [{"reason": "no_clip_selections_available"}],
        }

    export_dir_name = str(config.candidate_export_dir_name or "candidate_exports")
    include_bundle = bool(config.candidate_export_include_bundle)
    include_manifest = bool(config.candidate_export_include_manifest)
    max_clips = int(config.max_exported_clips_per_candidate or 0)
    naming_mode = str(config.candidate_export_naming_mode or "key_label")

    packages: list[dict[str, Any]] = []

    for selection in candidate_clip_selections:
        rep_key = str(selection.get("representative_candidate_key") or "")
        rep_label = str(selection.get("representative_candidate_label") or rep_key)
        rank = selection.get("rank")

        if not rep_key:
            continue

        # Build export folder name.
        folder_name = _build_export_folder_name(rep_key, rep_label, naming_mode, rank)
        export_folder = job_dir / export_dir_name / folder_name

        # Group clips by category.
        overall_clips = list(selection.get("top_overall_clips", []))
        dribble_clips = list(selection.get("top_dribble_clips", []))
        build_up_clips = list(selection.get("top_build_up_clips", []))

        # Trim to max if configured.
        if max_clips > 0:
            overall_clips = overall_clips[:max_clips]
            dribble_clips = dribble_clips[:max_clips]
            build_up_clips = build_up_clips[:max_clips]

        # Build exported clip references.
        exported_overall = _format_export_clips(overall_clips, export_folder, "overall")
        exported_dribble = _format_export_clips(dribble_clips, export_folder, "dribble")
        exported_build_up = _format_export_clips(build_up_clips, export_folder, "build_up")

        # Bundle path.
        bundle_path = None
        if include_bundle:
            bundle_path = str(export_folder / "bundle.json")

        # Manifest path.
        manifest_path = None
        if include_manifest:
            manifest_path = str(export_folder / "manifest.json")

        package: dict[str, Any] = {
            "representative_candidate_key": rep_key,
            "representative_candidate_label": rep_label,
            "rank": rank,
            "export_folder": str(export_folder),
            "exported_overall_clips": exported_overall,
            "exported_dribble_clips": exported_dribble,
            "exported_build_up_clips": exported_build_up,
            "category_counts": {
                "overall": len(exported_overall),
                "dribble": len(exported_dribble),
                "build_up": len(exported_build_up),
            },
            "bundle_path": bundle_path,
            "manifest_path": manifest_path,
            "rationale": _build_export_rationale(
                rep_key=rep_key,
                rep_label=rep_label,
                rank=rank,
                overall_count=len(exported_overall),
                dribble_count=len(exported_dribble),
                build_up_count=len(exported_build_up),
            ),
        }
        packages.append(package)

    return {
        "candidate_export_packages": packages,
        "blockers": [],
    }


def write_candidate_export_packages(
    packages: list[dict[str, Any]],
    *,
    job_dir: Path,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Write candidate export package artifacts to disk.

    Writes:
    * candidate_export_summary.json — summary of all packages
    * candidate_export_manifest.json — detailed manifest (if enabled)
    * Per-candidate bundle.json files (if enabled)
    """
    export_dir_name = str(config.candidate_export_dir_name or "candidate_exports")
    include_bundle = bool(config.candidate_export_include_bundle)
    include_manifest = bool(config.candidate_export_include_manifest)

    # Write the overall export summary.
    summary = {
        "candidate_export_packages": packages,
        "total_candidates": len(packages),
        "total_clips_exported": sum(
            p.get("category_counts", {}).get("overall", 0)
            + p.get("category_counts", {}).get("dribble", 0)
            + p.get("category_counts", {}).get("build_up", 0)
            for p in packages
        ),
        "config_used": {
            "candidate_export_packaging_enabled": config.candidate_export_packaging_enabled,
            "candidate_export_dir_name": export_dir_name,
            "candidate_export_include_bundle": include_bundle,
            "candidate_export_include_manifest": include_manifest,
            "max_exported_clips_per_candidate": config.max_exported_clips_per_candidate,
            "candidate_export_naming_mode": config.candidate_export_naming_mode,
        },
    }

    # Write candidate_export_summary.json to job_dir.
    summary_path = job_dir / "candidate_export_summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    # Write per-candidate manifests and bundles.
    for pkg in packages:
        export_folder = Path(pkg["export_folder"])
        export_folder.mkdir(parents=True, exist_ok=True)

        if include_manifest and pkg.get("manifest_path"):
            manifest = {
                "representative_candidate_key": pkg["representative_candidate_key"],
                "representative_candidate_label": pkg["representative_candidate_label"],
                "rank": pkg["rank"],
                "export_folder": pkg["export_folder"],
                "exported_overall_clips": pkg["exported_overall_clips"],
                "exported_dribble_clips": pkg["exported_dribble_clips"],
                "exported_build_up_clips": pkg["exported_build_up_clips"],
                "category_counts": pkg["category_counts"],
                "rationale": pkg["rationale"],
            }
            manifest_path = Path(pkg["manifest_path"])
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            with open(manifest_path, "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2, ensure_ascii=False)

        if include_bundle and pkg.get("bundle_path"):
            bundle = {
                "representative_candidate_key": pkg["representative_candidate_key"],
                "representative_candidate_label": pkg["representative_candidate_label"],
                "rank": pkg["rank"],
                "export_folder": pkg["export_folder"],
                "clips": (
                    pkg["exported_overall_clips"]
                    + pkg["exported_dribble_clips"]
                    + pkg["exported_build_up_clips"]
                ),
                "category_counts": pkg["category_counts"],
            }
            bundle_path = Path(pkg["bundle_path"])
            bundle_path.parent.mkdir(parents=True, exist_ok=True)
            with open(bundle_path, "w", encoding="utf-8") as f:
                json.dump(bundle, f, indent=2, ensure_ascii=False)

    return {
        "summary_path": str(summary_path),
        "total_candidates": len(packages),
        "total_clips_exported": summary["total_clips_exported"],
    }


def _build_export_folder_name(
    rep_key: str,
    rep_label: str,
    naming_mode: str,
    rank: int | None,
) -> str:
    """Build a deterministic export folder name for a candidate."""
    rank_prefix = f"rank_{rank:03d}" if rank is not None else "unranked"

    if naming_mode == "key_only":
        return f"{rank_prefix}_{rep_key}"
    if naming_mode == "label_only":
        # Sanitize label for folder name.
        safe_label = rep_label.replace(" ", "_").replace("/", "_").replace("\\", "_")
        return f"{rank_prefix}_{safe_label}"
    if naming_mode == "label_key":
        safe_label = rep_label.replace(" ", "_").replace("/", "_").replace("\\", "_")
        return f"{rank_prefix}_{safe_label}_{rep_key}"
    # Default: key_label
    safe_label = rep_label.replace(" ", "_").replace("/", "_").replace("\\", "_")
    return f"{rank_prefix}_{rep_key}_{safe_label}"


def _format_export_clips(
    clips: list[dict[str, Any]],
    export_folder: Path,
    category: str,
) -> list[dict[str, Any]]:
    """Format clips for the export package."""
    formatted: list[dict[str, Any]] = []
    for idx, clip in enumerate(clips, start=1):
        formatted.append({
            "clip_index": idx,
            "asset": clip.get("asset"),
            "event_type": clip.get("event_type"),
            "event_index": clip.get("event_index"),
            "source_output_path": clip.get("output_path"),
            "linked_actor_group_id": clip.get("linked_actor_group_id"),
            "clip_confidence_context": clip.get("clip_confidence_context", {}),
            "export_category": category,
        })
    return formatted


def _build_export_rationale(
    *,
    rep_key: str,
    rep_label: str,
    rank: int | None,
    overall_count: int,
    dribble_count: int,
    build_up_count: int,
) -> str:
    """Build a human-readable rationale for the export package."""
    rank_str = f"Rank {rank}" if rank is not None else "Unranked"
    total = overall_count + dribble_count + build_up_count
    return (
        f"Export package for '{rep_label}' ({rep_key}) at {rank_str} "
        f"with {total} total clip(s) "
        f"({overall_count} overall, {dribble_count} dribble, {build_up_count} build-up)."
    )
