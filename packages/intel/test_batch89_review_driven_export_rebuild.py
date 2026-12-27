"""
Batch 89: Review-Driven Export Rebuild Tests

Tests that the final export package is rebuilt from effective_selected_for_export
so reviewer approvals, rejections, and overrides actually control the final
delivered shortlist.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.final_candidate_reel_export import (
    rebuild_reviewed_candidate_reel_export,
    write_reviewed_candidate_reel_export,
)


def _build_minimal_review_actions() -> dict[str, Any]:
    return {
        "all_review_actions": [
            {
                "representative_candidate_key": "haaland",
                "representative_candidate_label": "E. Haaland",
                "review_status": "approved",
                "pinned": False,
                "reviewer_note": "Great goal.",
                "override_selected_for_export": False,
                "override_reason": None,
                "final_review_state": "approved",
                "original_selected_for_export": True,
                "effective_selected_for_export": True,
            },
            {
                "representative_candidate_key": "de_bruyne",
                "representative_candidate_label": "K. De Bruyne",
                "review_status": "overridden_for_export",
                "pinned": False,
                "reviewer_note": "Override — strong replay.",
                "override_selected_for_export": True,
                "override_reason": "Good replay evidence.",
                "final_review_state": "overridden_for_export",
                "original_selected_for_export": False,
                "effective_selected_for_export": True,
            },
            {
                "representative_candidate_key": "winger_3",
                "representative_candidate_label": "Unknown Winger #3",
                "review_status": "rejected",
                "pinned": False,
                "reviewer_note": "Low quality.",
                "override_selected_for_export": False,
                "override_reason": None,
                "final_review_state": "rejected",
                "original_selected_for_export": False,
                "effective_selected_for_export": False,
            },
        ]
    }


def _build_minimal_original_export(tmp_path: Path) -> dict[str, Any]:
    # Create dummy reel files so the rebuild can copy them.
    reel_dir = tmp_path / "reels"
    reel_dir.mkdir()

    selected_reels = []
    excluded_reels = []

    for key, label, orig_selected in [
        ("haaland", "E. Haaland", True),
        ("de_bruyne", "K. De Bruyne", False),
        ("winger_3", "Unknown Winger #3", False),
    ]:
        presented_path = str(reel_dir / f"{key}_presented.mp4")
        raw_path = str(reel_dir / f"{key}_raw.mp4")
        # Create dummy files
        Path(presented_path).write_text("dummy_reel", encoding="utf-8")
        Path(raw_path).write_text("dummy_reel", encoding="utf-8")

        entry = {
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "final_reel_rank": 1 if key == "haaland" else (2 if key == "de_bruyne" else None),
            "final_reel_score": 0.85 if key == "haaland" else (0.68 if key == "de_bruyne" else 0.25),
            "raw_reel_path": raw_path,
            "presented_reel_path": presented_path,
            "exclusion_reason": None if orig_selected else "Machine excluded.",
        }

        if orig_selected:
            selected_reels.append(entry)
        else:
            excluded_reels.append(entry)

    return {
        "selected_reels": selected_reels,
        "excluded_reels": excluded_reels,
    }


class TestBatch89ReviewDrivenExportRebuild:
    """Test reviewed export rebuild from review state."""

    def test_approved_selected_reels_remain_selected(self, tmp_path: Path):
        """Confirm review-approved reels stay exported."""
        review_actions = _build_minimal_review_actions()
        original_export = _build_minimal_original_export(tmp_path)

        cfg = PipelineConfig(
            workspace_dir=str(tmp_path),
            final_candidate_reel_export_enabled=True,
            final_candidate_reel_include_bundle=False,
            final_candidate_reel_include_manifest=False,
            final_candidate_reel_include_index=False,
        )

        result = rebuild_reviewed_candidate_reel_export(
            review_actions,
            original_export,
            job_dir=tmp_path,
            config=cfg,
        )

        # Haaland: approved, originally selected → should remain selected
        haaland = next(r for r in result["selected_reels"] if r["representative_candidate_key"] == "haaland")
        assert haaland["selected"] is True
        assert haaland["effective_selected_for_export"] is True
        assert haaland["original_selected_for_export"] is True
        assert haaland["decision_changed_by_review"] is False

    def test_rejected_machine_selected_reels_removed(self, tmp_path: Path):
        """Confirm review-rejected reels are removed from final export."""
        # Simulate a machine-selected reel that reviewer rejects
        review_actions = {
            "all_review_actions": [
                {
                    "representative_candidate_key": "player_x",
                    "representative_candidate_label": "Player X",
                    "review_status": "rejected",
                    "pinned": False,
                    "reviewer_note": "Not suitable.",
                    "override_selected_for_export": False,
                    "override_reason": None,
                    "final_review_state": "rejected",
                    "original_selected_for_export": True,
                    "effective_selected_for_export": False,
                },
            ]
        }

        reel_path = tmp_path / "reels" / "player_x.mp4"
        reel_path.parent.mkdir(parents=True, exist_ok=True)
        reel_path.write_text("dummy", encoding="utf-8")

        original_export = {
            "selected_reels": [
                {
                    "representative_candidate_key": "player_x",
                    "representative_candidate_label": "Player X",
                    "final_reel_rank": 1,
                    "final_reel_score": 0.90,
                    "raw_reel_path": str(reel_path),
                    "presented_reel_path": str(reel_path),
                },
            ],
            "excluded_reels": [],
        }

        cfg = PipelineConfig(
            workspace_dir=str(tmp_path),
            final_candidate_reel_export_enabled=True,
        )

        result = rebuild_reviewed_candidate_reel_export(
            review_actions,
            original_export,
            job_dir=tmp_path,
            config=cfg,
        )

        # Should be in excluded, not selected
        excluded_keys = [r["representative_candidate_key"] for r in result["excluded_reels"]]
        selected_keys = [r["representative_candidate_key"] for r in result["selected_reels"]]
        assert "player_x" in excluded_keys
        assert "player_x" not in selected_keys

        # Check decision fields
        rejected = next(r for r in result["excluded_reels"] if r["representative_candidate_key"] == "player_x")
        assert rejected["effective_selected_for_export"] is False
        assert rejected["original_selected_for_export"] is True
        assert rejected["decision_changed_by_review"] is True
        assert rejected["change_description"] == "rejected_by_reviewer"

    def test_override_for_export_added(self, tmp_path: Path):
        """Confirm override_for_export machine-excluded reels are added to final export."""
        review_actions = {
            "all_review_actions": [
                {
                    "representative_candidate_key": "player_y",
                    "representative_candidate_label": "Player Y",
                    "review_status": "overridden_for_export",
                    "pinned": False,
                    "reviewer_note": "Override.",
                    "override_selected_for_export": True,
                    "override_reason": "Strong replay.",
                    "final_review_state": "overridden_for_export",
                    "original_selected_for_export": False,
                    "effective_selected_for_export": True,
                },
            ]
        }

        reel_path = tmp_path / "reels" / "player_y.mp4"
        reel_path.parent.mkdir(parents=True, exist_ok=True)
        reel_path.write_text("dummy", encoding="utf-8")

        original_export = {
            "selected_reels": [],
            "excluded_reels": [
                {
                    "representative_candidate_key": "player_y",
                    "representative_candidate_label": "Player Y",
                    "final_reel_rank": None,
                    "final_reel_score": 0.40,
                    "raw_reel_path": str(reel_path),
                    "presented_reel_path": str(reel_path),
                    "exclusion_reason": "Machine excluded.",
                },
            ],
        }

        cfg = PipelineConfig(
            workspace_dir=str(tmp_path),
            final_candidate_reel_export_enabled=True,
        )

        result = rebuild_reviewed_candidate_reel_export(
            review_actions,
            original_export,
            job_dir=tmp_path,
            config=cfg,
        )

        # Should be in selected, not excluded
        selected_keys = [r["representative_candidate_key"] for r in result["selected_reels"]]
        excluded_keys = [r["representative_candidate_key"] for r in result["excluded_reels"]]
        assert "player_y" in selected_keys
        assert "player_y" not in excluded_keys

        # Check decision fields
        overridden = next(r for r in result["selected_reels"] if r["representative_candidate_key"] == "player_y")
        assert overridden["effective_selected_for_export"] is True
        assert overridden["original_selected_for_export"] is False
        assert overridden["decision_changed_by_review"] is True
        assert overridden["change_description"] == "overridden_for_export_by_reviewer"
        assert "Strong replay" in overridden["override_reason"]

    def test_deterministic_rebuild(self, tmp_path: Path):
        """Confirm deterministic export rebuild."""
        review_actions = _build_minimal_review_actions()
        original_export = _build_minimal_original_export(tmp_path)

        cfg = PipelineConfig(workspace_dir=str(tmp_path), final_candidate_reel_export_enabled=True)

        result1 = rebuild_reviewed_candidate_reel_export(
            review_actions, original_export, job_dir=tmp_path, config=cfg
        )
        result2 = rebuild_reviewed_candidate_reel_export(
            review_actions, original_export, job_dir=tmp_path, config=cfg
        )

        keys1 = [r["representative_candidate_key"] for r in result1["selected_reels"] + result1["excluded_reels"]]
        keys2 = [r["representative_candidate_key"] for r in result2["selected_reels"] + result2["excluded_reels"]]
        assert keys1 == keys2

    def test_original_vs_effective_fields_intact(self, tmp_path: Path):
        """Confirm audit trail preserves both original and effective decisions."""
        review_actions = _build_minimal_review_actions()
        original_export = _build_minimal_original_export(tmp_path)

        cfg = PipelineConfig(workspace_dir=str(tmp_path), final_candidate_reel_export_enabled=True)

        result = rebuild_reviewed_candidate_reel_export(
            review_actions, original_export, job_dir=tmp_path, config=cfg
        )

        all_entries = result["selected_reels"] + result["excluded_reels"]
        entries_by_key = {e["representative_candidate_key"]: e for e in all_entries}

        # Haaland: approved, originally selected → effective matches original
        haaland = entries_by_key["haaland"]
        assert haaland["original_selected_for_export"] is True
        assert haaland["effective_selected_for_export"] is True
        assert haaland["decision_changed_by_review"] is False

        # De Bruyne: overridden, originally excluded → effective differs from original
        de_bruyne = entries_by_key["de_bruyne"]
        assert de_bruyne["original_selected_for_export"] is False
        assert de_bruyne["effective_selected_for_export"] is True
        assert de_bruyne["decision_changed_by_review"] is True
        assert de_bruyne["change_description"] == "overridden_for_export_by_reviewer"

        # Winger 3: rejected, originally excluded → effective matches original
        winger = entries_by_key["winger_3"]
        assert winger["original_selected_for_export"] is False
        assert winger["effective_selected_for_export"] is False
        assert winger["decision_changed_by_review"] is False

    def test_decisions_changed_count(self, tmp_path: Path):
        """Confirm decisions_changed_by_review count is accurate."""
        review_actions = _build_minimal_review_actions()
        original_export = _build_minimal_original_export(tmp_path)

        cfg = PipelineConfig(workspace_dir=str(tmp_path), final_candidate_reel_export_enabled=True)

        result = rebuild_reviewed_candidate_reel_export(
            review_actions, original_export, job_dir=tmp_path, config=cfg
        )

        # Only De Bruyne's decision changed (overridden from excluded to selected)
        assert result["decisions_changed_by_review"] == 1

    def test_reviewed_export_artifacts_written(self, tmp_path: Path):
        """Confirm reviewed export manifest/index/bundle are written correctly."""
        review_actions = _build_minimal_review_actions()
        original_export = _build_minimal_original_export(tmp_path)

        cfg = PipelineConfig(
            workspace_dir=str(tmp_path),
            final_candidate_reel_export_enabled=True,
            final_candidate_reel_include_bundle=True,
            final_candidate_reel_include_manifest=True,
            final_candidate_reel_include_index=True,
        )

        result = rebuild_reviewed_candidate_reel_export(
            review_actions, original_export, job_dir=tmp_path, config=cfg
        )

        write_result = write_reviewed_candidate_reel_export(
            result,
            job_dir=tmp_path,
            config=cfg,
        )

        # Check files were created
        assert result["bundle_path"] is not None
        assert result["manifest_path"] is not None
        assert result["index_json_path"] is not None
        assert result["index_md_path"] is not None

        assert Path(result["bundle_path"]).exists()
        assert Path(result["manifest_path"]).exists()
        assert Path(result["index_json_path"]).exists()
        assert Path(result["index_md_path"]).exists()

        # Verify manifest contains reviewed fields
        manifest_data = json.loads(Path(result["manifest_path"]).read_text(encoding="utf-8"))
        for reel in manifest_data["selected_reels"]:
            assert "effective_selected_for_export" in reel
            assert "original_selected_for_export" in reel
            assert "decision_changed_by_review" in reel

    def test_rationale_includes_review_context(self, tmp_path: Path):
        """Confirm reviewed export rationale includes review decision context."""
        review_actions = _build_minimal_review_actions()
        original_export = _build_minimal_original_export(tmp_path)

        cfg = PipelineConfig(workspace_dir=str(tmp_path), final_candidate_reel_export_enabled=True)

        result = rebuild_reviewed_candidate_reel_export(
            review_actions, original_export, job_dir=tmp_path, config=cfg
        )

        all_entries = result["selected_reels"] + result["excluded_reels"]
        entries_by_key = {e["representative_candidate_key"]: e for e in all_entries}

        # De Bruyne override should be mentioned in rationale
        de_bruyne = entries_by_key["de_bruyne"]
        assert "OVERRIDE" in de_bruyne["rationale"]

        # Haaland approval should be confirmed in rationale
        haaland = entries_by_key["haaland"]
        assert "confirmed" in haaland["rationale"].lower()

        # Winger 3 rejection should be confirmed in rationale
        winger = entries_by_key["winger_3"]
        assert "confirmed" in winger["rationale"].lower()
