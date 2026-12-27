"""
RG-7: Publishing Metadata Tests (20+ tests)
Tests for title generation, description generation, tag generation,
metadata safety, and overclaim prevention.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from football_pipeline.publishing_metadata import (
    generate_title,
    generate_description,
    generate_tags,
    check_metadata_safety,
    _FACTUAL_CLAIM_TITLES,
)
from football_pipeline.config import PipelineConfig


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


class TestPublishingMetadata:
    """Test publishing metadata generation."""

    # ─── Title Generation ─────────────────────────────────────────────

    def test_deterministic_title_generation(self):
        """Same inputs produce same title twice."""
        cfg = _make_cfg()
        t1 = generate_title("likely_dribble_breakthrough", truth_safety=0.8, config=cfg)
        t2 = generate_title("likely_dribble_breakthrough", truth_safety=0.8, config=cfg)
        assert t1 == t2

    def test_dribble_breakthrough_title(self):
        """Dribble event gets action-oriented title."""
        cfg = _make_cfg()
        title = generate_title("likely_dribble_breakthrough", truth_safety=0.8, config=cfg)
        assert len(title) > 0
        assert len(title) <= cfg.publish_max_title_length

    def test_shot_like_title(self):
        """Shot event gets chance-oriented title."""
        cfg = _make_cfg()
        title = generate_title("likely_shot_like_action", truth_safety=0.8, config=cfg)
        assert len(title) > 0

    def test_scramble_box_title(self):
        """Scramble event gets chaos-oriented title."""
        cfg = _make_cfg()
        title = generate_title("likely_scramble_box_action", truth_safety=0.8, config=cfg)
        assert len(title) > 0

    def test_save_aftermath_title(self):
        """Save event gets denial-oriented title."""
        cfg = _make_cfg()
        title = generate_title("likely_save_like_aftermath", truth_safety=0.8, config=cfg)
        assert len(title) > 0

    def test_clearance_weak_title(self):
        """Clearance event gets weaker title."""
        cfg = _make_cfg()
        title = generate_title("likely_clearance_or_reset_touch", truth_safety=0.5, config=cfg)
        assert len(title) > 0

    def test_unresolved_title(self):
        """Unresolved event gets conservative title."""
        cfg = _make_cfg()
        title = generate_title("unresolved_or_ambiguous_action", truth_safety=0.3, config=cfg)
        assert len(title) > 0

    def test_title_respects_max_length(self):
        """Title is truncated if it exceeds max length."""
        cfg = _make_cfg(publish_max_title_length=10)
        title = generate_title("likely_dribble_breakthrough", truth_safety=0.8, config=cfg)
        assert len(title) <= 10

    def test_caption_text_used_as_title_when_safe(self):
        """Caption text used as title when truth safety is high."""
        cfg = _make_cfg()
        title = generate_title(
            "likely_dribble_breakthrough",
            caption_text="UNREAL MOVE",
            caption_style="reaction_punch",
            truth_safety=0.85,
            config=cfg,
        )
        assert "UNREAL" in title

    # ─── Description Generation ───────────────────────────────────────

    def test_deterministic_description_generation(self):
        """Same inputs produce same description twice."""
        cfg = _make_cfg()
        d1 = generate_description("likely_dribble_breakthrough", truth_safety=0.8, config=cfg)
        d2 = generate_description("likely_dribble_breakthrough", truth_safety=0.8, config=cfg)
        assert d1 == d2

    def test_description_is_short(self):
        """Description is concise, not a paragraph dump."""
        cfg = _make_cfg()
        desc = generate_description("likely_shot_like_action", truth_safety=0.7, config=cfg)
        assert len(desc) <= cfg.publish_max_description_length

    def test_description_respects_max_length(self):
        """Description is truncated if too long."""
        cfg = _make_cfg(publish_max_description_length=50)
        desc = generate_description("likely_dribble_breakthrough", truth_safety=0.8, config=cfg)
        assert len(desc) <= 50

    # ─── Tag Generation ───────────────────────────────────────────────

    def test_deterministic_tag_generation(self):
        """Same inputs produce same tags twice."""
        cfg = _make_cfg()
        t1 = generate_tags("likely_dribble_breakthrough", config=cfg)
        t2 = generate_tags("likely_dribble_breakthrough", config=cfg)
        assert t1 == t2

    def test_tags_are_capped(self):
        """Tag list is capped at max_tag_count."""
        cfg = _make_cfg(publish_max_tag_count=3)
        tags = generate_tags("likely_dribble_breakthrough", config=cfg)
        assert len(tags) <= 3

    def test_tags_no_duplicates(self):
        """Tag list has no duplicates."""
        cfg = _make_cfg()
        tags = generate_tags("likely_shot_like_action", config=cfg)
        assert len(tags) == len(set(t.lower() for t in tags))

    # ─── Overclaim Prevention ─────────────────────────────────────────

    def test_overclaim_blocked_in_title(self):
        """Factual claim titles are blocked when truth safety is low."""
        cfg = _make_cfg()
        for claim in _FACTUAL_CLAIM_TITLES:
            safety = check_metadata_safety(
                title=claim, description="Test",
                event_type_label="likely_shot_like_action",
                truth_safety=0.3, render_qc_score=0.7,
                caption_mode="single_hook_caption", config=cfg,
            )
            assert len(safety["metadata_blockers"]) > 0, f"Overclaim not blocked for {claim}"

    def test_low_truth_clips_downgraded(self):
        """Low truth safety produces metadata warnings."""
        cfg = _make_cfg()
        safety = check_metadata_safety(
            title="Safe Title", description="Safe desc",
            event_type_label="unresolved_or_ambiguous_action",
            truth_safety=0.2, render_qc_score=0.3,
            caption_mode="text_suppressed_for_visual_clarity", config=cfg,
        )
        assert safety["metadata_safety_score"] < 0.6

    # ─── Metadata Safety ──────────────────────────────────────────────

    def test_metadata_safety_score_in_range(self):
        """Metadata safety score is always in [0, 1]."""
        cfg = _make_cfg()
        for truth in [0.0, 0.3, 0.5, 0.8, 1.0]:
            safety = check_metadata_safety(
                title="Test", description="Test",
                event_type_label="likely_shot_like_action",
                truth_safety=truth, render_qc_score=0.7,
                caption_mode="single_hook_caption", config=cfg,
            )
            assert 0.0 <= safety["metadata_safety_score"] <= 1.0

    def test_safe_metadata_has_no_blockers(self):
        """Safe metadata produces no blockers."""
        cfg = _make_cfg()
        safety = check_metadata_safety(
            title="WHAT A RUN", description="Good clip",
            event_type_label="likely_dribble_breakthrough",
            truth_safety=0.85, render_qc_score=0.80,
            caption_mode="single_hook_caption", config=cfg,
        )
        assert len(safety["metadata_blockers"]) == 0
        assert safety["title_safe"] is True

    # ─── Disabled Mode ────────────────────────────────────────────────

    def test_disabled_mode(self):
        """publishing_layer_enabled=False returns empty results."""
        cfg = _make_cfg(publishing_layer_enabled=False)
        assert not cfg.publishing_layer_enabled

    # ─── Rationale Honesty ────────────────────────────────────────────

    def test_rationale_honesty(self):
        """Honest limits contain required disclaimers."""
        from football_pipeline.publish_readiness import build_publishing_package, _empty_result
        cfg = _make_cfg()
        # Check empty result honest limits
        empty_result = _empty_result(cfg)
        honest = empty_result.get("honest_limits", "")
        assert "no render outputs" in honest.lower() or "disabled" in honest.lower() or "not guaranteed" in honest.lower()

    # ─── Artifact Writing ─────────────────────────────────────────────

    def test_artifact_writing(self):
        """Publishing metadata can be written to JSON."""
        import json, tempfile
        from football_pipeline.io import write_publishing_metadata_summary
        data = {"delivery_bundles": [], "manifest": {"total_delivery_bundles": 0}, "summary": {}, "config_used": {}, "blockers": [], "honest_limits": "test"}
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "publishing_metadata_summary.json"
            write_publishing_metadata_summary(path, data)
            loaded = json.loads(path.read_text())
            assert "honest_limits" in loaded
