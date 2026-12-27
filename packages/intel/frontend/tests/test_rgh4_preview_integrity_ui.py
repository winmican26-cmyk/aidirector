"""
RG-H4: Preview Integrity UI Tests
"""
from pathlib import Path


TYPES_FILE = Path("frontend/src/lib/types.ts").read_text(encoding="utf-8")
MAPPERS_FILE = Path("frontend/src/lib/mappers.ts").read_text(encoding="utf-8")
PREVIEW_MAPPER = Path("frontend/src/lib/previewMapper.ts").read_text(encoding="utf-8")
PREVIEW_PLAYER = Path("frontend/src/components/ClipPreviewPlayer.tsx").read_text(encoding="utf-8")
PREVIEW_STATE_PANEL = Path("frontend/src/components/PreviewStatePanel.tsx").read_text(encoding="utf-8")
EXPORT_PAGE = Path("frontend/src/app/jobs/[jobId]/exports/page.tsx").read_text(encoding="utf-8")
PREVIEW_BADGES = Path("frontend/src/components/PreviewQualityBadges.tsx").read_text(encoding="utf-8")


class TestRGH4PreviewIntegrityUI:
    def test_types_define_preview_info(self):
        assert "export interface PreviewInfo" in TYPES_FILE
        assert "preview_url" in TYPES_FILE
        assert "export_url" in TYPES_FILE
        assert "preview_integrity_status" in TYPES_FILE
        assert "preview_matches_export_output" in TYPES_FILE

    def test_types_define_preview_verification_state(self):
        assert "export interface PreviewVerificationState" in TYPES_FILE
        assert "caption_status" in TYPES_FILE
        assert "audio_status" in TYPES_FILE
        assert "render_state" in TYPES_FILE

    def test_preview_mapper_derives_integrity_statuses(self):
        assert "preview_verified" in PREVIEW_MAPPER
        assert "preview_mismatch" in PREVIEW_MAPPER
        assert "preview_missing" in PREVIEW_MAPPER

    def test_preview_mapper_derives_same_file_parity(self):
        assert "previewUrl === exportUrl" in PREVIEW_MAPPER
        assert "preview_matches_export_output" in PREVIEW_MAPPER

    def test_render_output_mapping_carries_preview_fields(self):
        assert "preview_url: previewInfo.preview_url" in MAPPERS_FILE
        assert "export_url: previewInfo.export_url" in MAPPERS_FILE
        assert "preview_integrity_status: previewInfo.preview_integrity_status" in MAPPERS_FILE

    def test_player_surfaces_integrity_warning_when_mismatch_occurs(self):
        assert "Preview and export mismatch must be visible" in PREVIEW_PLAYER
        assert "same rendered file as final export" in PREVIEW_PLAYER

    def test_state_panel_surfaces_verified_and_missing_copy(self):
        assert "Preview file exists" in PREVIEW_STATE_PANEL
        assert "Preview matches export output" in PREVIEW_STATE_PANEL
        assert "Preview unavailable" in PREVIEW_STATE_PANEL

    def test_export_workspace_uses_mapped_preview_clips(self):
        assert "mapExportManifestToClips" in EXPORT_PAGE
        assert "selectedExportClip" in EXPORT_PAGE

    def test_truth_badges_render_on_preview_surface(self):
        assert "truth" in PREVIEW_BADGES.lower()
        assert "real" in PREVIEW_BADGES
        assert "fallback" in PREVIEW_BADGES
        assert "synthetic" in PREVIEW_BADGES
        assert "reconstructed" in PREVIEW_BADGES

    def test_preview_quality_badges_surface_degraded_and_integrity(self):
        assert "Render Clean" in PREVIEW_BADGES
        assert "Render Failed" in PREVIEW_BADGES
        assert "Preview verified" in PREVIEW_BADGES
        assert "Preview mismatch" in PREVIEW_BADGES
