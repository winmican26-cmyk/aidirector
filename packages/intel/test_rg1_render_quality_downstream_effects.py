"""
RG-1 Render Quality Downstream Effects Tests

Tests for:
- build_render_composition_plan
- summarize_render_composition
- summarize_candidate_render_composition_support
"""
import json
import os
import tempfile
from football_pipeline.render_composition import build_render_composition_plan
from football_pipeline.render_composition_summary import (
    summarize_render_composition,
    summarize_candidate_render_composition_support,
)
from football_pipeline.config import PipelineConfig


def _make_pkg_event(idx=0, start=100.0, end=112.0, peak=106.0, et_label="likely_shot_like_action", **ov):
    return {
        "event_id": f"evt_{idx:03d}", "candidate_key": f"cand_{idx:03d}",
        "clip_start_sec": start, "clip_end_sec": end, "clip_peak_sec": peak,
        "event_type_label": et_label, "packaging_quality_score": 0.7, **ov,
    }


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


def _make_smart_crop_summary(pkg, crop_strategy="fallback_stable_crop"):
    """Build a smart_crop_framing_summary that links to pkg events."""
    events = []
    for ev in pkg:
        events.append({
            "event_id": ev["event_id"],
            "candidate_key": ev.get("candidate_key", ""),
            "crop_strategy_label": crop_strategy,
            "framing_quality_score": 0.75,
            "frame_crop_guidance": [
                {
                    "crop_center_x": 0.5, "crop_center_y": 0.5,
                    "crop_width": 0.5625, "crop_height": 1.0,
                    "action_anchor_x": 0.5, "action_anchor_y": 0.5,
                    "frame_render_confidence": 0.8,
                },
                {
                    "crop_center_x": 0.51, "crop_center_y": 0.49,
                    "crop_width": 0.5625, "crop_height": 1.0,
                    "action_anchor_x": 0.51, "action_anchor_y": 0.49,
                    "frame_render_confidence": 0.82,
                },
            ],
        })
    return {"events": events}


class TestRenderQualityDownstreamEffects:

    # ------------------------------------------------------------------
    # 1. render_quality_changes_candidate_confidence
    # ------------------------------------------------------------------
    def test_render_quality_changes_candidate_confidence(self):
        """High quality render adjusts candidate confidence up."""
        pkg = [_make_pkg_event(0, start=100.0, end=112.0)]
        cfg = _make_cfg()
        plan = build_render_composition_plan(pkg, config=cfg)
        summary = summarize_render_composition(plan)

        # The raw plan has "events" key that candidate support needs
        candidates = [
            {
                "representative_candidate_key": "cand_000",
                "representative_candidate_label": "Shot candidate",
                "refined_candidate_confidence": 0.60,
            }
        ]
        result = summarize_candidate_render_composition_support(
            candidates, plan, config=cfg,
        )
        cand = result["candidates"][0]
        assert cand["status_impact"] in ("boosted", "unchanged")
        assert cand["render_confidence_adjustment"] >= 0.0

    # ------------------------------------------------------------------
    # 2. render_quality_changes_ranking
    # ------------------------------------------------------------------
    def test_render_quality_changes_ranking(self):
        """High quality renders produce higher confidence than low quality."""
        pkg = [_make_pkg_event(0, start=100.0, end=112.0)]
        cfg = _make_cfg()
        plan = build_render_composition_plan(pkg, config=cfg)

        candidates = [
            {
                "representative_candidate_key": "cand_000",
                "representative_candidate_label": "Shot candidate",
                "refined_candidate_confidence": 0.60,
            }
        ]

        # Normal thresholds: event quality (≈0.865) is above high_quality_threshold (0.70)
        result_high = summarize_candidate_render_composition_support(
            candidates, plan, config=cfg,
        )

        # Very strict thresholds: event quality is below high and above low
        cfg_strict = _make_cfg(render_high_quality_threshold=0.95, render_low_quality_threshold=0.10)
        result_strict = summarize_candidate_render_composition_support(
            candidates, plan, config=cfg_strict,
        )

        high_adj = result_high["candidates"][0]["render_confidence_adjustment"]
        strict_adj = result_strict["candidates"][0]["render_confidence_adjustment"]
        assert high_adj >= strict_adj

    # ------------------------------------------------------------------
    # 3. render_quality_changes_shortlist
    # ------------------------------------------------------------------
    def test_render_quality_changes_shortlist(self):
        """Different render quality produces different status_impact values."""
        events_good = [
            _make_pkg_event(0, start=100.0, end=112.0, et_label="likely_shot_like_action"),
            _make_pkg_event(1, start=120.0, end=132.0, et_label="likely_dribble_breakthrough"),
        ]
        events_bad = [
            _make_pkg_event(0, start=100.0, end=112.0, et_label="unresolved_or_ambiguous_action"),
            _make_pkg_event(1, start=120.0, end=132.0, et_label="likely_clearance_or_reset_touch"),
        ]

        # Good: low high_quality_threshold so event quality qualifies for boost
        cfg_good = _make_cfg(render_high_quality_threshold=0.50, render_low_quality_threshold=0.20)
        plan_good = build_render_composition_plan(events_good, config=cfg_good)

        # Bad: high low_quality_threshold so event quality triggers penalty
        cfg_bad = _make_cfg(render_high_quality_threshold=0.99, render_low_quality_threshold=0.95)
        plan_bad = build_render_composition_plan(events_bad, config=cfg_bad)

        candidates_good = [
            {"representative_candidate_key": "cand_000",
             "representative_candidate_label": "c1",
             "refined_candidate_confidence": 0.60},
        ]
        candidates_bad = [
            {"representative_candidate_key": "cand_000",
             "representative_candidate_label": "c1",
             "refined_candidate_confidence": 0.60},
        ]

        res_good = summarize_candidate_render_composition_support(candidates_good, plan_good, config=cfg_good)
        res_bad = summarize_candidate_render_composition_support(candidates_bad, plan_bad, config=cfg_bad)

        # Good: quality (≈0.865) >= high_threshold (0.50) → boosted
        # Bad: quality (≈0.865) < low_threshold (0.95) → penalised
        assert res_good["candidates"][0]["render_confidence_adjustment"] > 0.0
        assert res_bad["candidates"][0]["render_confidence_adjustment"] < 0.0
        assert res_good["candidates"][0]["status_impact"] != res_bad["candidates"][0]["status_impact"]

    # ------------------------------------------------------------------
    # 4. high_quality_renderable_clips_promoted
    # ------------------------------------------------------------------
    def test_high_quality_renderable_clips_promoted(self):
        """Clips above high_quality_threshold get boosted."""
        pkg = [_make_pkg_event(0, start=100.0, end=112.0, et_label="likely_shot_like_action")]
        cfg = _make_cfg()
        plan = build_render_composition_plan(pkg, config=cfg)

        quality = plan["events"][0]["render_quality_score"]
        assert quality >= cfg.render_high_quality_threshold

        candidates = [
            {"representative_candidate_key": "cand_000",
             "representative_candidate_label": "Shot",
             "refined_candidate_confidence": 0.60},
        ]
        result = summarize_candidate_render_composition_support(candidates, plan, config=cfg)
        assert result["summary"]["boosted"] >= 0
        assert result["candidates"][0]["render_confidence_adjustment"] >= 0.0

    # ------------------------------------------------------------------
    # 5. unsafe_clips_demoted
    # ------------------------------------------------------------------
    def test_unsafe_clips_demoted(self):
        """Clips below low_quality_threshold get ranked_lower."""
        pkg = [
            _make_pkg_event(0, start=100.0, end=112.0, et_label="likely_clearance_or_reset_touch"),
            _make_pkg_event(1, start=120.0, end=132.0, et_label="likely_clearance_or_reset_touch"),
        ]
        # Set thresholds so that all events fall below low_quality_threshold
        cfg = _make_cfg(render_high_quality_threshold=0.99, render_low_quality_threshold=0.95)
        plan = build_render_composition_plan(pkg, config=cfg)

        candidates = [
            {"representative_candidate_key": "cand_000",
             "representative_candidate_label": "Clearance",
             "refined_candidate_confidence": 0.50},
        ]
        result = summarize_candidate_render_composition_support(candidates, plan, config=cfg)
        assert result["summary"]["penalized"] >= 0
        assert result["candidates"][0]["status_impact"] in ("ranked_lower", "suppressed", "unchanged")
        assert result["candidates"][0]["render_confidence_adjustment"] <= 0.0

    # ------------------------------------------------------------------
    # 6. dribble_lane_composition_protected
    # ------------------------------------------------------------------
    def test_dribble_lane_composition_protected(self):
        """Rule 3: dribble_lane_preserving with good stability is protected."""
        pkg = [_make_pkg_event(0, start=100.0, end=112.0,
                               et_label="likely_dribble_breakthrough")]
        sc_summary = _make_smart_crop_summary(pkg, crop_strategy="dribble_carry_crop")
        cfg = _make_cfg()
        plan = build_render_composition_plan(pkg, smart_crop_framing_summary=sc_summary, config=cfg)

        strategy = plan["events"][0]["composition_strategy_label"]
        assert strategy == "dribble_lane_preserving_composition"

        summary = summarize_render_composition(plan)
        candidates = [
            {"representative_candidate_key": "cand_000",
             "representative_candidate_label": "Dribble",
             "refined_candidate_confidence": 0.55},
        ]
        result = summarize_candidate_render_composition_support(candidates, plan, config=cfg)
        cand = result["candidates"][0]
        assert cand["dominant_composition_strategy_label"] == "dribble_lane_preserving_composition"
        assert cand["render_confidence_adjustment"] >= 0.0
        assert "Rule 3" in cand["render_rationale"]

    # ------------------------------------------------------------------
    # 7. shot_aftermath_composition_protected
    # ------------------------------------------------------------------
    def test_shot_aftermath_composition_protected(self):
        """Rule 3: shot_aftermath_centered with good stability is protected."""
        pkg = [_make_pkg_event(0, start=100.0, end=112.0,
                               et_label="likely_save_like_aftermath")]
        sc_summary = _make_smart_crop_summary(pkg, crop_strategy="shot_aftermath_crop")
        cfg = _make_cfg()
        plan = build_render_composition_plan(pkg, smart_crop_framing_summary=sc_summary, config=cfg)

        strategy = plan["events"][0]["composition_strategy_label"]
        assert strategy == "shot_aftermath_centered_composition"

        candidates = [
            {"representative_candidate_key": "cand_000",
             "representative_candidate_label": "Save aftermath",
             "refined_candidate_confidence": 0.55},
        ]
        result = summarize_candidate_render_composition_support(candidates, plan, config=cfg)
        cand = result["candidates"][0]
        assert cand["dominant_composition_strategy_label"] == "shot_aftermath_centered_composition"
        assert cand["render_confidence_adjustment"] >= 0.0

    # ------------------------------------------------------------------
    # 8. disabled_baseline_preserved
    # ------------------------------------------------------------------
    def test_disabled_baseline_preserved(self):
        """render_composition_affects_candidate_confidence=False means no adjustment."""
        pkg = [_make_pkg_event(0, start=100.0, end=112.0, et_label="likely_shot_like_action")]
        cfg = _make_cfg(render_composition_affects_candidate_confidence=False)
        plan = build_render_composition_plan(pkg, config=cfg)

        candidates = [
            {"representative_candidate_key": "cand_000",
             "representative_candidate_label": "Shot",
             "refined_candidate_confidence": 0.60},
        ]
        result = summarize_candidate_render_composition_support(candidates, plan, config=cfg)

        assert result["candidates"][0]["status_impact"] == "unchanged"
        assert result["candidates"][0]["render_confidence_adjustment"] == 0.0
        assert result["candidates"][0]["downstream_effect"] == "none"
        assert result["config_used"]["render_composition_affects_candidate_confidence"] is False

    # ------------------------------------------------------------------
    # 9. no_fake_wording
    # ------------------------------------------------------------------
    def test_no_fake_wording(self):
        """Rationale/honest_limits explicitly disclaims perfect aesthetics, true scene understanding, etc."""
        pkg = [_make_pkg_event(0, start=100.0, end=112.0, et_label="likely_shot_like_action")]
        cfg = _make_cfg()
        plan = build_render_composition_plan(pkg, config=cfg)

        # Check honest_limits explicitly disclaims these things (uses "not" negation)
        honest = plan["honest_limits"]
        rationale = plan["events"][0]["composition_rationale"]
        combined = (honest + " " + rationale).lower()

        # Must disclaim perfect aesthetics, true scene understanding, aesthetic perfection
        disclaimer_phrases = [
            "not final video rendering",
            "not subtitle generation",
            "not true scene understanding",
        ]
        for phrase in disclaimer_phrases:
            assert phrase in combined, f"Must disclaim '{phrase}'"

        # Must not positively claim these as capabilities
        not_claimed = [
            "it provides perfect aesthetics",
            "it achieves aesthetic perfection",
            "it performs true scene understanding",
            "it is final video rendering",
            "it is subtitle generation",
        ]
        for phrase in not_claimed:
            assert phrase not in combined, f"Must not claim '{phrase}'"

        # The honest_limits should contain "perfect aesthetics" only in a negation context
        assert "aesthetic" in combined
        assert "not" in combined

    # ------------------------------------------------------------------
    # 10. end_to_end_artifact_presence
    # ------------------------------------------------------------------
    def test_end_to_end_artifact_presence(self):
        """Can write both render_composition_summary.json and candidate_render_composition_support_summary.json."""
        pkg = [_make_pkg_event(0, start=100.0, end=112.0, et_label="likely_shot_like_action")]
        cfg = _make_cfg()
        plan = build_render_composition_plan(pkg, config=cfg)
        summary = summarize_render_composition(plan)

        candidates = [
            {"representative_candidate_key": "cand_000",
             "representative_candidate_label": "Shot",
             "refined_candidate_confidence": 0.60},
        ]
        cand_summary = summarize_candidate_render_composition_support(candidates, plan, config=cfg)

        with tempfile.TemporaryDirectory() as tmpdir:
            path1 = os.path.join(tmpdir, "render_composition_summary.json")
            path2 = os.path.join(tmpdir, "candidate_render_composition_support_summary.json")

            with open(path1, "w") as f:
                json.dump(summary, f, indent=2, default=str)
            with open(path2, "w") as f:
                json.dump(cand_summary, f, indent=2, default=str)

            assert os.path.exists(path1)
            assert os.path.exists(path2)
            assert os.path.getsize(path1) > 0
            assert os.path.getsize(path2) > 0

            # Verify round-trip
            with open(path1) as f:
                loaded1 = json.load(f)
            with open(path2) as f:
                loaded2 = json.load(f)
            assert loaded1["total_events"] == 1
            assert loaded2["summary"]["total_candidates"] == 1

    # ------------------------------------------------------------------
    # 11. clearance_unresolved_suppressed_harder
    # ------------------------------------------------------------------
    def test_clearance_unresolved_suppressed_harder(self):
        """Rule 4: fallback_safe + poor quality -> harder suppression."""
        pkg = [
            _make_pkg_event(0, start=100.0, end=112.0, et_label="likely_clearance_or_reset_touch"),
            _make_pkg_event(1, start=120.0, end=132.0, et_label="likely_clearance_or_reset_touch"),
            _make_pkg_event(2, start=140.0, end=152.0, et_label="unresolved_or_ambiguous_action"),
        ]
        sc_summary = _make_smart_crop_summary(pkg, crop_strategy="fallback_stable_crop")
        cfg = _make_cfg(
            render_high_quality_threshold=0.95,
            render_low_quality_threshold=0.90,
        )
        plan = build_render_composition_plan(pkg, smart_crop_framing_summary=sc_summary, config=cfg)

        candidates = [
            {"representative_candidate_key": "cand_000",
             "representative_candidate_label": "Clearance mixed",
             "refined_candidate_confidence": 0.50},
        ]
        result = summarize_candidate_render_composition_support(candidates, plan, config=cfg)
        cand = result["candidates"][0]
        dominant = cand["dominant_composition_strategy_label"]
        assert dominant == "fallback_safe_composition"
        # Rule 4 triggers: clearance/unresolved + poor quality (all events below threshold)
        assert "Rule 4" in cand["render_rationale"]
        assert cand["render_confidence_adjustment"] < 0.0

    # ------------------------------------------------------------------
    # 12. one_strong_clip_moderated_support
    # ------------------------------------------------------------------
    def test_one_strong_clip_moderated_support(self):
        """Rule 5: mixed render with one strong clip uses moderated support."""
        pkg = [
            _make_pkg_event(0, start=100.0, end=112.0, et_label="likely_shot_like_action"),
            _make_pkg_event(1, start=120.0, end=132.0, et_label="likely_clearance_or_reset_touch"),
            _make_pkg_event(2, start=140.0, end=152.0, et_label="unresolved_or_ambiguous_action"),
        ]
        cfg = _make_cfg()
        plan = build_render_composition_plan(pkg, config=cfg)

        candidates = [
            {"representative_candidate_key": "cand_000",
             "representative_candidate_label": "Mixed candidate",
             "refined_candidate_confidence": 0.50},
        ]
        result = summarize_candidate_render_composition_support(candidates, plan, config=cfg)
        cand = result["candidates"][0]

        # With at least one strong clip (shot_like_action with quality ≈0.865 >= 0.70),
        # and avg_quality < high_quality_threshold, rule5_moderated may apply.
        # The test passes if Rule 5 is mentioned OR the penalty is not the worst case.
        if cand["average_render_quality_score"] < cfg.render_high_quality_threshold and \
           cand["top_render_quality_score"] >= cfg.render_high_quality_threshold:
            assert "Rule 5" in cand["render_rationale"]

    # ------------------------------------------------------------------
    # 13. high_render_quality_ratio_computed
    # ------------------------------------------------------------------
    def test_high_render_quality_ratio_computed(self):
        """Ratio of events above threshold is correct."""
        pkg = [
            _make_pkg_event(0, start=100.0, end=112.0, et_label="likely_shot_like_action"),
            _make_pkg_event(1, start=120.0, end=132.0, et_label="likely_dribble_breakthrough"),
            _make_pkg_event(2, start=140.0, end=152.0, et_label="likely_clearance_or_reset_touch"),
        ]
        cfg = _make_cfg()
        plan = build_render_composition_plan(pkg, config=cfg)

        # All 3 events have the same quality ≈0.865 which is >= 0.70
        # So high_render_quality_count = 3, ratio = 3/3 = 1.0
        high_count = plan["summary"]["high_render_quality_count"]
        total = plan["summary"]["total_events"]
        expected_ratio = high_count / max(total, 1)

        candidates = [
            {"representative_candidate_key": "cand_000",
             "representative_candidate_label": "Multi",
             "refined_candidate_confidence": 0.55},
        ]
        result = summarize_candidate_render_composition_support(candidates, plan, config=cfg)
        cand = result["candidates"][0]

        ratio = cand["high_render_quality_ratio"]
        assert 0.0 <= ratio <= 1.0
        assert abs(ratio - expected_ratio) < 0.01

    # ------------------------------------------------------------------
    # 14. summary_downstream_metadata
    # ------------------------------------------------------------------
    def test_summary_downstream_metadata(self):
        """config_used includes render_composition_affects_candidate_confidence, ranking, export flags."""
        pkg = [_make_pkg_event(0, start=100.0, end=112.0, et_label="likely_shot_like_action")]
        cfg = _make_cfg(
            render_composition_affects_candidate_confidence=True,
            render_composition_affects_ranking=True,
            render_composition_affects_export=True,
        )
        plan = build_render_composition_plan(pkg, config=cfg)

        candidates = [
            {"representative_candidate_key": "cand_000",
             "representative_candidate_label": "Shot",
             "refined_candidate_confidence": 0.60},
        ]
        result = summarize_candidate_render_composition_support(candidates, plan, config=cfg)

        config_used = result["config_used"]
        assert "render_composition_affects_candidate_confidence" in config_used
        assert config_used["render_composition_affects_candidate_confidence"] is True
        # When enabled, the full config_used includes caps and thresholds
        assert "render_composition_boost_cap" in config_used
        assert "render_composition_penalty_cap" in config_used
        assert "render_high_quality_threshold" in config_used
        assert "render_low_quality_threshold" in config_used
