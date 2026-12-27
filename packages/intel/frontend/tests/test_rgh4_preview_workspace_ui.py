"""
RG-H4: Preview Workspace UI Tests
"""
from pathlib import Path


REVIEW_PAGE = Path("frontend/src/app/jobs/[jobId]/review/page.tsx").read_text(encoding="utf-8")
EXPORT_PAGE = Path("frontend/src/app/jobs/[jobId]/exports/page.tsx").read_text(encoding="utf-8")
CLIP_PREVIEW_PLAYER = Path("frontend/src/components/ClipPreviewPlayer.tsx").read_text(encoding="utf-8")
CLIP_INSPECTOR = Path("frontend/src/components/ClipInspector.tsx").read_text(encoding="utf-8")
PREVIEW_STRIP = Path("frontend/src/components/PreviewStrip.tsx").read_text(encoding="utf-8")
PREVIEW_STATE_PANEL = Path("frontend/src/components/PreviewStatePanel.tsx").read_text(encoding="utf-8")
PREVIEW_BADGES = Path("frontend/src/components/PreviewQualityBadges.tsx").read_text(encoding="utf-8")


class TestRGH4PreviewWorkspaceUI:
    def test_review_page_uses_dominant_preview_player(self):
        assert "ClipPreviewPlayer" in REVIEW_PAGE
        assert "PreviewStrip" in REVIEW_PAGE
        assert "Quick compare filtered results" in REVIEW_PAGE

    def test_review_page_sets_selected_clip_preview(self):
        assert "selectedClip" in REVIEW_PAGE
        assert "setSelectedKey" in REVIEW_PAGE
        assert "if (!selectedKey && clips.length > 0)" in REVIEW_PAGE

    def test_clip_preview_player_surfaces_export_parity_copy(self):
        assert "Previewing final rendered output" in CLIP_PREVIEW_PLAYER
        assert "Preview/export mismatch visible" in CLIP_PREVIEW_PLAYER
        assert "Preview unavailable" in CLIP_PREVIEW_PLAYER

    def test_clip_preview_player_supports_play_pause_restart_mute(self):
        assert "play / pause" in CLIP_PREVIEW_PLAYER
        assert "replay 5s" in CLIP_PREVIEW_PLAYER
        assert "restart" in CLIP_PREVIEW_PLAYER
        assert "mute / unmute" in CLIP_PREVIEW_PLAYER
        assert "progress bar" in CLIP_PREVIEW_PLAYER

    def test_clip_preview_player_surfaces_timeline_markers_for_trust(self):
        assert "timeline-marker-${marker.label.toLowerCase()}" in CLIP_PREVIEW_PLAYER
        assert "GOAL" in CLIP_PREVIEW_PLAYER
        assert "PEAK" in CLIP_PREVIEW_PLAYER

    def test_clip_preview_player_handles_loading_missing_and_error_states(self):
        assert "Loading state" in CLIP_PREVIEW_PLAYER
        assert "MissingPreviewState" in CLIP_PREVIEW_PLAYER
        assert "ErrorPreviewState" in CLIP_PREVIEW_PLAYER
        assert "Preview failed to load" in CLIP_PREVIEW_PLAYER

    def test_clip_inspector_surfaces_preview_state_panel(self):
        assert "PreviewStatePanel" in CLIP_INSPECTOR
        assert "PreviewQualityBadges" in CLIP_INSPECTOR

    def test_preview_state_panel_shows_operator_verification_fields(self):
        assert "Preview source path" in PREVIEW_STATE_PANEL
        assert "Export parity status" in PREVIEW_STATE_PANEL
        assert "Caption expected count" in PREVIEW_STATE_PANEL
        assert "Caption rendered count" in PREVIEW_STATE_PANEL
        assert "Fallback mode" in PREVIEW_STATE_PANEL
        assert "Render status" in PREVIEW_STATE_PANEL

    def test_preview_state_panel_handles_missing_preview_cleanly(self):
        assert "Preview unavailable. Missing preview state degrades cleanly" in PREVIEW_STATE_PANEL

    def test_preview_quality_badges_cover_preview_relevant_states(self):
        assert "CC" in PREVIEW_BADGES
        assert "Audio" in PREVIEW_BADGES
        assert "Degraded" in PREVIEW_BADGES
        assert "No fallback" in PREVIEW_BADGES
        assert "Preview verified" in PREVIEW_BADGES

    def test_preview_strip_supports_fast_quick_compare(self):
        assert "Preview Strip" in PREVIEW_STRIP
        assert "Quick Compare" in PREVIEW_STRIP
        assert "Compare nearby clips quickly" in PREVIEW_STRIP

    def test_export_workspace_integrates_preview_before_download(self):
        assert "ClipPreviewPlayer" in EXPORT_PAGE
        assert "PreviewStatePanel" in EXPORT_PAGE
        assert "Top export candidates" in EXPORT_PAGE

    def test_honest_limits_present_for_preview_upgrade(self):
        assert "not a full editing interface" in REVIEW_PAGE
        assert "verification layer, not a full media editor" in REVIEW_PAGE
        assert "restrict autoplay/hover behavior" in REVIEW_PAGE

    def test_review_page_exposes_long_form_variant_toggle_controls(self):
        assert "variant-toggle-balanced" in REVIEW_PAGE
        assert "variant-toggle-high-impact" in REVIEW_PAGE
        assert "Variant 1 (Balanced)" in REVIEW_PAGE
        assert "Variant 2 (High Impact)" in REVIEW_PAGE
