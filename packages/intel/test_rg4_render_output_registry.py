"""
Tests for Batch RG-4: Render Output Registry

Tests for:
  - build_render_output_registry
  - summarize_candidate_render_execution_support
  - _build_registry_entry
  - _clamp
  - _safe_mean
"""
import json
import os
import tempfile
from pathlib import Path

import pytest

from football_pipeline.render_output_registry import (
    build_render_output_registry,
    summarize_candidate_render_execution_support,
    _build_registry_entry,
    _clamp,
    _safe_mean,
)
from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_render_output_registry_summary


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_exec_result(idx=0, status="render_succeeded", qc=0.80, exists=True, duration=8.0, **ov):
    return {
        "execution_id": f"exec_{idx:03d}",
        "candidate_key": f"cand_{idx:03d}",
        "render_plan_id": f"rp_{idx:03d}",
        "render_execution_status": status,
        "output_file_exists": exists,
        "output_file_path": f"/tmp/output_{idx}.mp4" if exists else "",
        "output_duration_sec": duration,
        "output_width": 1080,
        "output_height": 1920,
        "applied_crop_plan": {"keyframe_count": 3},
        "applied_text_overlays": [{"text_id": "txt_001"}],
        "render_validation_status": "valid_render" if status == "render_succeeded" else "not_rendered",
        "render_blockers": [],
        "render_warnings": [],
        "render_qc_score": qc,
        "validation_details": {"validation_flags": []},
        **ov,
    }


def _make_exec_summary(exec_results):
    return {
        "execution_results": exec_results,
        "summary": {
            "total_render_attempts": len(exec_results),
            "render_succeeded_count": sum(1 for e in exec_results if e["render_execution_status"] == "render_succeeded"),
            "render_succeeded_with_warnings_count": sum(1 for e in exec_results if e["render_execution_status"] == "render_succeeded_with_warnings"),
            "render_failed_count": sum(1 for e in exec_results if e["render_execution_status"] == "render_failed"),
            "render_skipped_blocked_count": sum(1 for e in exec_results if e["render_execution_status"] == "render_skipped_blocked"),
            "render_skipped_suppressed_count": sum(1 for e in exec_results if e["render_execution_status"] == "render_skipped_suppressed"),
            "avg_render_qc_score": sum(e.get("render_qc_score", 0.0) for e in exec_results) / max(len(exec_results), 1),
            "max_render_qc_score": max((e.get("render_qc_score", 0.0) for e in exec_results), default=0.0),
            "top_valid_outputs": [],
        },
        "top_valid_outputs": [],
        "failed_outputs": [],
        "blockers": [],
        "honest_limits": "honest limits text here",
    }


def _make_candidate(key="cand_000", conf=0.60, **ov):
    return {
        "representative_candidate_key": key,
        "representative_candidate_label": key,
        "final_score": conf,
        "refined_candidate_confidence": conf,
        **ov,
    }


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestRenderOutputRegistry:

    # 1. registry_generated_correctly
    def test_registry_generated_correctly(self):
        exec_results = [_make_exec_result(0), _make_exec_result(1)]
        payload = _make_exec_summary(exec_results)
        registry = build_render_output_registry(payload, job_id="job_001")

        assert "job_id" in registry
        assert "render_registry_version" in registry
        assert "total_render_attempts" in registry
        assert "render_succeeded_count" in registry
        assert "render_failed_count" in registry
        assert "output_registry_entries" in registry
        assert "top_valid_outputs" in registry
        assert "failed_outputs" in registry
        assert "summary_stats" in registry
        assert registry["job_id"] == "job_001"

    # 2. counts_correct
    def test_counts_correct(self):
        exec_results = [
            _make_exec_result(0, status="render_succeeded"),
            _make_exec_result(1, status="render_succeeded"),
            _make_exec_result(2, status="render_failed"),
            _make_exec_result(3, status="render_succeeded_with_warnings"),
            _make_exec_result(4, status="render_skipped_blocked"),
            _make_exec_result(5, status="render_skipped_suppressed"),
        ]
        payload = _make_exec_summary(exec_results)
        registry = build_render_output_registry(payload)

        assert registry["render_succeeded_count"] == 2
        assert registry["render_succeeded_with_warnings_count"] == 1
        assert registry["render_failed_count"] == 1
        assert registry["render_skipped_blocked_count"] == 1
        assert registry["render_skipped_suppressed_count"] == 1
        assert registry["total_render_attempts"] == 6

    # 3. top_valid_outputs_ordered_correctly
    def test_top_valid_outputs_ordered_correctly(self):
        exec_results = [
            _make_exec_result(0, qc=0.50),
            _make_exec_result(1, qc=0.90),
            _make_exec_result(2, qc=0.70),
        ]
        payload = _make_exec_summary(exec_results)
        registry = build_render_output_registry(payload)

        top = registry["top_valid_outputs"]
        scores = [e["render_qc_score"] for e in top]
        assert scores == sorted(scores, reverse=True)
        assert top[0]["candidate_key"] == "cand_001"
        assert top[1]["candidate_key"] == "cand_002"
        assert top[2]["candidate_key"] == "cand_000"

    # 4. failed_outputs_visible
    def test_failed_outputs_visible(self):
        exec_results = [
            _make_exec_result(0),
            _make_exec_result(1, status="render_failed", qc=0.0),
            _make_exec_result(2, status="render_failed", qc=0.10),
        ]
        payload = _make_exec_summary(exec_results)
        registry = build_render_output_registry(payload)

        failed = registry["failed_outputs"]
        assert len(failed) == 2
        failed_keys = {e["candidate_key"] for e in failed}
        assert failed_keys == {"cand_001", "cand_002"}

    # 5. blocked_suppressed_visible
    def test_blocked_suppressed_visible(self):
        exec_results = [
            _make_exec_result(0, status="render_skipped_blocked", qc=0.0),
            _make_exec_result(1, status="render_skipped_suppressed", qc=0.0),
            _make_exec_result(2),
        ]
        payload = _make_exec_summary(exec_results)
        registry = build_render_output_registry(payload)

        entries = registry["output_registry_entries"]
        statuses = {e["candidate_key"]: e["render_execution_status"] for e in entries}
        assert statuses["cand_000"] == "render_skipped_blocked"
        assert statuses["cand_001"] == "render_skipped_suppressed"
        assert statuses["cand_002"] == "render_succeeded"

    # 6. candidate_support_changes_from_execution
    def test_candidate_support_changes_from_execution(self):
        cfg = _make_cfg()
        exec_results = [
            _make_exec_result(0, status="render_succeeded", qc=0.85),
            _make_exec_result(1, status="render_failed", qc=0.0),
        ]
        payload = _make_exec_summary(exec_results)

        candidates = [
            _make_candidate("cand_000", conf=0.60),
            _make_candidate("cand_001", conf=0.60),
        ]
        summary = summarize_candidate_render_execution_support(candidates, payload, config=cfg)

        c0 = summary["candidates"][0]
        c1 = summary["candidates"][1]
        # successful execution should get non-negative (likely positive) adjustment
        assert c0["render_execution_confidence_adjustment"] >= 0
        # failed execution should get negative or zero adjustment
        assert c1["render_execution_confidence_adjustment"] <= 0

    # 7. disabled_baseline_preserved
    def test_disabled_baseline_preserved(self):
        cfg = _make_cfg(render_execution_affects_candidate_confidence=False)
        exec_results = [_make_exec_result(0, status="render_succeeded", qc=0.90)]
        payload = _make_exec_summary(exec_results)
        candidates = [_make_candidate("cand_000", conf=0.70)]

        summary = summarize_candidate_render_execution_support(candidates, payload, config=cfg)
        c = summary["candidates"][0]
        assert c["render_execution_confidence_adjustment"] == 0.0
        assert c["render_execution_aware_candidate_confidence"] == 0.70
        assert summary["config_used"]["render_execution_affects_candidate_confidence"] is False

    # 8. no_fake_wording
    def test_no_fake_wording(self):
        exec_results = [
            _make_exec_result(0, status="render_failed", qc=0.0),
            _make_exec_result(1, status="render_failed", qc=0.0),
            _make_exec_result(2, status="render_failed", qc=0.0),
        ]
        payload = _make_exec_summary(exec_results)
        registry = build_render_output_registry(payload)

        honest = registry["honest_limits"]
        # Must contain the original disclaimer text (not empty / placeholder-only)
        assert len(honest) > 0
        # The registry should pass through honest_limits from the input
        assert honest == "honest limits text here"

    # 9. end_to_end_artifact_presence
    def test_end_to_end_artifact_presence(self):
        exec_results = [_make_exec_result(0)]
        payload = _make_exec_summary(exec_results)
        registry = build_render_output_registry(payload, job_id="e2e_job")

        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, "registry.json")
            write_render_output_registry_summary(out_path, registry)

            assert os.path.exists(out_path)
            with open(out_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            assert loaded["job_id"] == "e2e_job"
            assert "output_registry_entries" in loaded

    # 10. registry_entry_has_required_fields
    def test_registry_entry_has_required_fields(self):
        cfg = _make_cfg()
        result = _make_exec_result(0)
        entry = _build_registry_entry(result, cfg)

        required_keys = [
            "candidate_key",
            "render_plan_id",
            "execution_id",
            "output_file_path",
            "output_file_exists",
            "render_execution_status",
            "render_validation_status",
            "render_qc_score",
            "export_priority_score",
            "output_duration_sec",
            "output_width",
            "output_height",
            "render_warnings",
            "render_blockers",
            "validation_flags",
        ]
        for key in required_keys:
            assert key in entry, f"Missing key: {key}"

    # 11. rule_1_penalty
    def test_rule_1_penalty(self):
        cfg = _make_cfg()
        # >50% failure rate
        exec_results = [
            _make_exec_result(0, status="render_failed", qc=0.0),
            _make_exec_result(1, status="render_failed", qc=0.0),
            _make_exec_result(2, status="render_failed", qc=0.0),
            _make_exec_result(3, status="render_succeeded", qc=0.40),
        ]
        payload = _make_exec_summary(exec_results)
        candidates = [_make_candidate("cand_000", conf=0.60)]
        summary = summarize_candidate_render_execution_support(candidates, payload, config=cfg)

        c = summary["candidates"][0]
        assert c["render_execution_confidence_adjustment"] < 0, (
            f"Expected negative adjustment, got {c['render_execution_confidence_adjustment']}"
        )
        assert "Rule 1" in c["render_execution_rationale"]

    # 12. rule_2_boost
    def test_rule_2_boost(self):
        cfg = _make_cfg()
        exec_results = [
            _make_exec_result(0, status="render_succeeded", qc=0.90),
        ]
        payload = _make_exec_summary(exec_results)
        candidates = [_make_candidate("cand_000", conf=0.60)]
        summary = summarize_candidate_render_execution_support(candidates, payload, config=cfg)

        c = summary["candidates"][0]
        assert c["render_execution_confidence_adjustment"] > 0, (
            f"Expected positive adjustment, got {c['render_execution_confidence_adjustment']}"
        )
        assert "Rule 2" in c["render_execution_rationale"]

    # 13. rule_5_protection
    def test_rule_5_protection(self):
        cfg = _make_cfg()
        # One strong successful output among weaker ones
        exec_results = [
            _make_exec_result(0, status="render_succeeded", qc=0.92),
            _make_exec_result(1, status="render_succeeded_with_warnings", qc=0.45),
            _make_exec_result(2, status="render_failed", qc=0.0),
        ]
        payload = _make_exec_summary(exec_results)
        candidates = [_make_candidate("cand_000", conf=0.60)]
        summary = summarize_candidate_render_execution_support(candidates, payload, config=cfg)

        c = summary["candidates"][0]
        # Should not be penalized because of Rule 5 protection (one strong winner)
        assert c["render_execution_confidence_adjustment"] >= 0, (
            f"Expected non-negative adjustment with Rule 5, got {c['render_execution_confidence_adjustment']}"
        )
        assert "Rule 5" in c["render_execution_rationale"]

    # 14. summary_downstream_metadata
    def test_summary_downstream_metadata(self):
        cfg = _make_cfg()
        exec_results = [_make_exec_result(0)]
        payload = _make_exec_summary(exec_results)
        candidates = [_make_candidate("cand_000", conf=0.60)]
        summary = summarize_candidate_render_execution_support(candidates, payload, config=cfg)

        config_used = summary["config_used"]
        assert "render_execution_affects_candidate_confidence" in config_used
        assert "render_execution_boost_cap" in config_used
        assert "render_execution_penalty_cap" in config_used
        assert "render_min_valid_qc_threshold" in config_used
        assert config_used["render_execution_affects_candidate_confidence"] is True

    # 15. render_success_ratio_computed
    def test_render_success_ratio_computed(self):
        cfg = _make_cfg()
        exec_results = [
            _make_exec_result(0, status="render_succeeded", qc=0.80),
            _make_exec_result(1, status="render_succeeded", qc=0.75),
            _make_exec_result(2, status="render_failed", qc=0.0),
            _make_exec_result(3, status="render_failed", qc=0.0),
        ]
        # All exec_results link to the same candidate
        for e in exec_results:
            e["candidate_key"] = "cand_000"
        payload = _make_exec_summary(exec_results)
        candidates = [_make_candidate("cand_000", conf=0.60)]
        summary = summarize_candidate_render_execution_support(candidates, payload, config=cfg)

        c = summary["candidates"][0]
        # 2 valid (succeeded) / 4 total = 0.5
        assert c["render_success_ratio"] == pytest.approx(0.5, abs=0.01)
        assert c["valid_output_count"] == 2
        assert c["failed_output_count"] == 2

    # 16. candidate_support_score_formula
    def test_candidate_support_score_formula(self):
        """
        Verify formula: 0.30*success_ratio + 0.25*avg_qc + 0.15*top_qc
                         + 0.10*valid_ratio + 0.10*(1-failure) + 0.10*(1-warning)
        """
        cfg = _make_cfg()
        exec_results = [
            _make_exec_result(0, status="render_succeeded", qc=0.80),
            _make_exec_result(1, status="render_succeeded", qc=0.60),
            _make_exec_result(2, status="render_failed", qc=0.0),
        ]
        # All exec_results link to the same candidate
        for e in exec_results:
            e["candidate_key"] = "cand_000"
        payload = _make_exec_summary(exec_results)
        candidates = [_make_candidate("cand_000", conf=0.60)]
        summary = summarize_candidate_render_execution_support(candidates, payload, config=cfg)

        c = summary["candidates"][0]

        total = 3
        succeeded = 2
        warnings = 0
        failed = 1
        valid_count = succeeded + warnings

        success_ratio = valid_count / total
        avg_qc = (0.80 + 0.60 + 0.0) / 3
        top_qc = 0.80
        valid_ratio = valid_count / total
        failure_ratio = failed / total
        warning_ratio = warnings / total

        expected = _clamp(
            0.30 * success_ratio
            + 0.25 * avg_qc
            + 0.15 * top_qc
            + 0.10 * valid_ratio
            + 0.10 * (1.0 - failure_ratio)
            + 0.10 * (1.0 - warning_ratio)
        )

        # Extract support_score from rationale (format: "support_score=X.XXX, ..." or "support_score=X.XXX; ...")
        rationale = c["render_execution_rationale"]
        assert "support_score=" in rationale
        support_part = rationale.split("support_score=")[1]
        # Value ends at next comma or semicolon
        import re
        m = re.match(r"([\d.]+)", support_part)
        assert m is not None
        reported_support = float(m.group(1))
        assert reported_support == pytest.approx(expected, abs=0.01)

    # 17. clamp_bounds
    def test_clamp_bounds(self):
        assert _clamp(0.5) == 0.5
        assert _clamp(-0.1) == 0.0
        assert _clamp(1.5) == 1.0
        assert _clamp(0.0) == 0.0
        assert _clamp(1.0) == 1.0
        assert _clamp(2.0, lo=0.0, hi=1.0) == 1.0

    # 18. safe_mean_empty
    def test_safe_mean_empty(self):
        assert _safe_mean([]) == 0.0

    # 19. safe_mean_values
    def test_safe_mean_values(self):
        assert _safe_mean([1.0, 2.0, 3.0]) == pytest.approx(2.0)
        assert _safe_mean([0.5]) == pytest.approx(0.5)

    # 20. registry_entry_maps_result_fields
    def test_registry_entry_maps_result_fields(self):
        cfg = _make_cfg()
        result = _make_exec_result(
            idx=5,
            status="render_succeeded_with_warnings",
            qc=0.65,
            duration=10.5,
        )
        entry = _build_registry_entry(result, cfg)

        assert entry["candidate_key"] == "cand_005"
        assert entry["render_execution_status"] == "render_succeeded_with_warnings"
        assert entry["render_qc_score"] == pytest.approx(0.65)
        assert entry["output_duration_sec"] == pytest.approx(10.5)
        assert entry["output_file_exists"] is True
        assert entry["output_file_path"] == "/tmp/output_5.mp4"
        assert entry["export_priority_score"] == 0.0
