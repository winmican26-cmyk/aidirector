"""
RG-10.1: Metadata Variants UI Tests
"""
from pathlib import Path


METADATA_PANEL = Path("frontend/src/components/MetadataVariantsPanel.tsx").read_text(encoding="utf-8")
QUEUE_PANEL = Path("frontend/src/components/DistributionQueuePanel.tsx").read_text(encoding="utf-8")
PLATFORM_CHIPS = Path("frontend/src/components/PlatformTargetChips.tsx").read_text(encoding="utf-8")
TYPES_FILE = Path("frontend/src/lib/types.ts").read_text(encoding="utf-8")


class TestMetadataVariantsUI:
    def test_metadata_panel_surfaces_safe_posting_copy(self):
        assert "Safe posting copy" in METADATA_PANEL
        assert "Review title, description, and tag variants" in METADATA_PANEL

    def test_metadata_panel_shows_selected_and_alternate_variants(self):
        assert "Title Variants" in METADATA_PANEL
        assert "Description Variants" in METADATA_PANEL
        assert "Tag Variants" in METADATA_PANEL
        assert "Selected" in METADATA_PANEL

    def test_metadata_panel_handles_missing_variants_safely(self):
        assert "No safe variants available yet." in METADATA_PANEL
        assert "No tag variants available yet." in METADATA_PANEL

    def test_metadata_panel_surfaces_truth_safe_and_warning_status(self):
        assert "Safe wording status:" in METADATA_PANEL
        assert "Variant blockers:" in METADATA_PANEL
        assert "truth_safe_label" in TYPES_FILE
        assert "safe_wording_status" in TYPES_FILE

    def test_metadata_panel_is_used_in_distribution_inspector(self):
        assert "MetadataVariantsPanel" in QUEUE_PANEL

    def test_platform_chip_component_surfaces_selected_recommended_and_optional_states(self):
        assert "Selected" in PLATFORM_CHIPS
        assert "Recommended" in PLATFORM_CHIPS
        assert "Optional" in PLATFORM_CHIPS

    def test_platform_target_labels_exist_for_required_platforms(self):
        assert "YouTube Shorts" in TYPES_FILE
        assert "TikTok Vertical" in TYPES_FILE
        assert "Instagram Reels" in TYPES_FILE

    def test_metadata_panel_does_not_dump_raw_json(self):
        assert "JSON.stringify" not in METADATA_PANEL
        assert "JSON.stringify" not in PLATFORM_CHIPS
