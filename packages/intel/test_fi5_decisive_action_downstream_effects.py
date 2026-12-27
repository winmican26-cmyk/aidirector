"""
FI-5 Decisive Action Downstream Effects — Test Suite (12 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.decisive_action_inference import infer_decisive_action, infer_decisive_action_batch
from football_pipeline.decisive_action_summary import (
    summarize_decisive_action_inference,
    summarize_candidate_decisive_support,
    _extract_candidate_confidence,
    _clamp,
)
from football_pipeline.config import PipelineConfig


def _make_event(idx=0, **overrides):
    base = {"event_id": f"evt_{idx:03d}", "event_type": "dribble_sequence_candidate",
            "final_score": 0.65, "start_sec": 10.0 + idx * 30, "end_sec": 15.0 + idx * 30,
            "audio_spike": 0.0, "candidate_key": ""}
    base.update(overrides)
    return base

def _make_ball_context(label="ball_missing_or_unclear", support=0.0, positions=None):
    bc = {"ball_context": {"ball_context_label": label, "ball_track_confidence": support,
        "coverage_ratio": support, "ball_motion_intensity": support, "ball_motion_direction_consistency": 0.0}}
    if positions: bc["ball_positions"] = positions
    return bc

def _make_key_moment(score=0.0, label="not_key_moment", breakdown=None):
    return {"key_moment_score": score, "key_moment_label": label, "score_breakdown": breakdown or {}}

def _make_attacking_phase(score=0.0, label="non_attacking_or_unclear"):
    return {"attacking_phase_score": score, "attacking_phase_label": label}

def _make_candidate(key="cand_001", confidence=0.6, **overrides):
    return {"representative_candidate_key": key, "representative_candidate_label": f"Player {key}",
            "refined_candidate_confidence": confidence, "final_score": confidence, **overrides}

def _make_da_event(score=0.5, label="possible_decisive_action", candidate_key=None):
    evt = {"event_id": f"evt_{score:.2f}", "event_type": "dribble_sequence_candidate",
           "decisive_action_score": score, "decisive_action_label": label, "status_impact": "unchanged"}
    if candidate_key is not None: evt["candidate_key"] = candidate_key
    return evt

def _make_config(**overrides):
    cfg = PipelineConfig()
    for k, v in overrides.items():
        if hasattr(cfg, k): object.__setattr__(cfg, k, v)
    return cfg

def _make_da_summary(events):
    return {"events": events, "summary": {
        "total_events": len(events),
        "clear_decisive_action_count": sum(1 for e in events if e["decisive_action_label"] == "clear_decisive_action"),
        "likely_decisive_action_count": sum(1 for e in events if e["decisive_action_label"] == "likely_decisive_action"),
        "possible_decisive_action_count": sum(1 for e in events if e["decisive_action_label"] == "possible_decisive_action"),
        "attack_without_clear_resolution_count": sum(1 for e in events if e["decisive_action_label"] == "attack_without_clear_resolution"),
        "non_decisive_or_unclear_count": sum(1 for e in events if e["decisive_action_label"] == "non_decisive_or_unclear"),
    }}

def _simulate_export_shortlist(candidates, min_threshold=0.40):
    return [c for c in candidates if c.get("decisive_aware_candidate_confidence", c.get("original_refined_candidate_confidence", 0)) >= min_threshold]

def _simulate_ranking(candidates):
    return sorted(candidates, key=lambda c: c.get("decisive_aware_candidate_confidence", c.get("original_refined_candidate_confidence", 0)), reverse=True)


class TestDecisiveActionDownstreamEffects:

    def test_01_export_shortlist_changes_when_fi5_enabled(self):
        cfg = _make_config(candidate_decisive_support_enabled=True, decisive_confidence_adjustment_max_boost=0.14)
        candidates = [_make_candidate("cand_a", confidence=0.35)]
        events = [_make_da_event(score=0.85, label="clear_decisive_action", candidate_key="cand_a")]
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        shortlist = _simulate_export_shortlist(result["candidates"], min_threshold=0.40)
        assert "cand_a" in [c["representative_candidate_key"] for c in shortlist]

    def test_02_ranking_changes_when_fi5_enabled(self):
        cfg = _make_config(candidate_decisive_support_enabled=True)
        candidates = [_make_candidate("cand_a", confidence=0.50), _make_candidate("cand_b", confidence=0.50)]
        events = [_make_da_event(score=0.85, label="clear_decisive_action", candidate_key="cand_b")]
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_03_clear_decisive_candidate_promoted(self):
        cfg = _make_config(candidate_decisive_support_enabled=True, decisive_confidence_adjustment_max_boost=0.14)
        candidates = [_make_candidate("cand_ca", confidence=0.32)]
        events = [_make_da_event(score=0.90, label="clear_decisive_action", candidate_key="cand_ca")] * 2
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["decisive_confidence_adjustment"] > 0.0

    def test_04_attack_without_resolution_demoted(self):
        cfg = _make_config(candidate_decisive_support_enabled=True, decisive_confidence_adjustment_max_penalty=0.20)
        candidates = [_make_candidate("cand_awr", confidence=0.50)]
        events = [_make_da_event(score=0.30, label="attack_without_clear_resolution", candidate_key="cand_awr")] * 3
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["decisive_confidence_adjustment"] <= 0.0

    def test_05_non_decisive_candidate_excluded(self):
        cfg = _make_config(candidate_decisive_support_enabled=True, decisive_confidence_adjustment_max_penalty=0.20)
        candidates = [_make_candidate("cand_nd", confidence=0.42)]
        events = [_make_da_event(score=0.10, label="non_decisive_or_unclear", candidate_key="cand_nd")] * 5
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["decisive_aware_candidate_confidence"] < cand["original_refined_candidate_confidence"]

    def test_06_disabled_baseline_unchanged(self):
        cfg = _make_config(candidate_decisive_support_enabled=False)
        candidates = [_make_candidate("cand_a", confidence=0.50), _make_candidate("cand_b", confidence=0.60)]
        events = [_make_da_event(score=0.85, label="clear_decisive_action", candidate_key="cand_a")]
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        for c in result["candidates"]:
            assert c["decisive_aware_candidate_confidence"] == c["original_refined_candidate_confidence"]
            assert c["decisive_confidence_adjustment"] == 0.0
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_07_confidence_shift_reflected_in_downstream(self):
        cfg = _make_config(candidate_decisive_support_enabled=True,
                            decisive_confidence_adjustment_max_boost=0.14,
                            decisive_confidence_adjustment_max_penalty=0.20)
        # Boost case
        cb = [_make_candidate("cand_up", confidence=0.50)]
        eb = [_make_da_event(score=0.80, label="clear_decisive_action", candidate_key="cand_up")]
        rb = summarize_candidate_decisive_support(cb, _make_da_summary(eb), config=cfg)
        assert rb["candidates"][0]["decisive_confidence_adjustment"] > 0.0

        # Penalty case
        cp = [_make_candidate("cand_down", confidence=0.50)]
        ep = [_make_da_event(score=0.10, label="non_decisive_or_unclear", candidate_key="cand_down")] * 4
        rp = summarize_candidate_decisive_support(cp, _make_da_summary(ep), config=cfg)
        assert rp["candidates"][0]["decisive_confidence_adjustment"] < 0.0

    def test_08_factual_rationale_in_downstream(self):
        cfg = _make_config(candidate_decisive_support_enabled=True)
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [_make_da_event(score=0.50, label="possible_decisive_action")]
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        rationale = result["candidates"][0]["confidence_rationale"]
        assert "xG" not in rationale
        assert "goal detected" not in rationale.lower()

    def test_09_empty_input_safe(self):
        cfg = _make_config()
        result = infer_decisive_action_batch([], config=cfg)
        assert result["summary"]["total_events"] == 0
        result2 = summarize_candidate_decisive_support([], _make_da_summary([]), config=cfg)
        assert result2["summary"]["total_candidates"] == 0

    def test_10_summary_fields_present(self):
        cfg = _make_config()
        events = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        ball_ctxs = [_make_ball_context("moderate_ball_presence", 0.5)]
        km_list = [_make_key_moment(0.5)]
        ap_list = [_make_attacking_phase(0.5, "developing_attack")]
        result = infer_decisive_action_batch(
            events, ball_context_summary={"event_contexts": ball_ctxs},
            key_moment_summary={"events": km_list}, attacking_phase_summary={"events": ap_list}, config=cfg)
        summary = summarize_decisive_action_inference(result)
        for field in ["clear_decisive_action_count", "likely_decisive_action_count",
                       "possible_decisive_action_count", "attack_without_clear_resolution_count",
                       "non_decisive_or_unclear_count", "avg_decisive_action_score"]:
            assert field in summary

    def test_11_end_to_end_artifact_creation(self):
        cfg = _make_config(candidate_decisive_support_enabled=True)
        events = [_make_event(0, start_sec=100.0, end_sec=105.0)]
        ball_positions = [{"frame_idx": 200, "x": 800.0, "y": 540.0, "time_sec": 100.0},
                          {"frame_idx": 210, "x": 1000.0, "y": 570.0, "time_sec": 105.0}]
        ball_ctxs = [_make_ball_context("strong_ball_presence", 0.8, positions=ball_positions)]
        km_list = [_make_key_moment(0.7, "strong_key_moment", breakdown={"payoff_proximity_signal": 0.7})]
        ap_list = [_make_attacking_phase(0.7, "clear_attacking_phase")]
        payoff = [{"start_sec": 106.0, "end_sec": 112.0, "event_type": "goal_event"}]
        replay = [{"start_sec": 107.0, "end_sec": 115.0}]

        da_result = infer_decisive_action_batch(
            events, ball_context_summary={"event_contexts": ball_ctxs},
            key_moment_summary={"events": km_list}, attacking_phase_summary={"events": ap_list},
            config=cfg, payoff_events=payoff, replay_markers=replay)
        da_summary = summarize_decisive_action_inference(da_result)

        candidates = [_make_candidate("cand_001", confidence=0.55)]
        cand_result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)

        artifact = {"decisive_action": da_summary, "candidate_decisive_support": cand_result}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(artifact, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "decisive_action" in loaded
            assert "candidate_decisive_support" in loaded
            assert loaded["decisive_action"]["total_events"] == 1
            assert loaded["candidate_decisive_support"]["summary"]["total_candidates"] == 1
        finally:
            os.unlink(path)

    def test_12_no_fake_success_wording(self):
        cfg = _make_config()
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        km = _make_key_moment(0.5)
        ap = _make_attacking_phase(0.5, "developing_attack")
        result = infer_decisive_action(_make_event(0), ball_context=ball_ctx, key_moment=km, attacking_phase=ap, config=cfg)
        rationale = result["decisive_action_rationale"]
        assert "broadcast-grade" not in rationale.lower()
        assert "solved" not in rationale.lower()
        assert "goal detected" not in rationale.lower()
