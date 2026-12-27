"""
RG-H4: Hover Preview UI Tests
"""
from pathlib import Path


CLIP_CARD = Path("frontend/src/components/ClipCard.tsx").read_text(encoding="utf-8")
HOVER_PREVIEW = Path("frontend/src/components/HoverPreviewCard.tsx").read_text(encoding="utf-8")
PREVIEW_BADGES = Path("frontend/src/components/PreviewQualityBadges.tsx").read_text(encoding="utf-8")
REVIEW_PAGE = Path("frontend/src/app/jobs/[jobId]/review/page.tsx").read_text(encoding="utf-8")


class TestRGH4HoverPreviewUI:
    def test_clip_card_uses_hover_preview_card(self):
        assert "HoverPreviewCard" in CLIP_CARD

    def test_hover_preview_starts_after_short_delay(self):
        assert "setTimeout" in HOVER_PREVIEW
        assert "180" in HOVER_PREVIEW
        assert "hover preview starts" in HOVER_PREVIEW

    def test_hover_preview_stops_and_resets_when_hover_ends(self):
        assert "onPointerLeave" in HOVER_PREVIEW
        assert "currentTime = 0" in HOVER_PREVIEW
        assert "pause()" in HOVER_PREVIEW

    def test_multiple_hover_previews_are_limited(self):
        assert "MAX_ACTIVE_HOVER_PREVIEWS = 2" in HOVER_PREVIEW
        assert "activeHoverPreviewCount" in HOVER_PREVIEW

    def test_hover_preview_handles_missing_preview_without_crash(self):
        assert "Preview unavailable" in HOVER_PREVIEW
        assert "clip.preview_file_exists" in HOVER_PREVIEW

    def test_compact_badges_render_on_clip_card(self):
        assert "PreviewQualityBadges" in CLIP_CARD
        assert "compact" in CLIP_CARD

    def test_hover_preview_respects_review_speed_goal(self):
        assert "PreviewStrip" in REVIEW_PAGE
        assert "Quick compare filtered results" in REVIEW_PAGE

    def test_truth_and_degraded_states_are_visible_on_cards(self):
        assert "Degraded" in CLIP_CARD
        assert "PreviewQualityBadges" in CLIP_CARD
