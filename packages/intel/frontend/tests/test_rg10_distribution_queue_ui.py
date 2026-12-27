"""
RG-10.1: Distribution Queue UI Tests
"""
from pathlib import Path


QUEUE_PANEL = Path("frontend/src/components/DistributionQueuePanel.tsx").read_text(encoding="utf-8")
ENTRY_CARD = Path("frontend/src/components/DistributionEntryCard.tsx").read_text(encoding="utf-8")
EXPORT_PAGE = Path("frontend/src/app/jobs/[jobId]/exports/page.tsx").read_text(encoding="utf-8")
TYPES_FILE = Path("frontend/src/lib/types.ts").read_text(encoding="utf-8")
MAPPERS_FILE = Path("frontend/src/lib/mappers.ts").read_text(encoding="utf-8")


class TestDistributionQueueUI:
    def test_exports_workspace_uses_distribution_queue_panel(self):
        assert "DistributionQueuePanel" in EXPORT_PAGE

    def test_queue_panel_surfaces_top_candidates(self):
        assert "Top Distribution Candidates" in QUEUE_PANEL
        assert "What should go out next?" in QUEUE_PANEL
        assert "Next up" in ENTRY_CARD

    def test_queue_panel_surfaces_held_sections_explicitly(self):
        assert "Held for Rotation" in QUEUE_PANEL
        assert "Held for Quality" in QUEUE_PANEL
        assert "Hold reason" in ENTRY_CARD

    def test_queue_panel_surfaces_already_distributed_and_blocked_sections(self):
        assert "Already Distributed" in QUEUE_PANEL
        assert "Blocked from Distribution" in QUEUE_PANEL
        assert "Already distributed context" in ENTRY_CARD

    def test_queue_panel_exposes_filter_and_sort_controls(self):
        assert "Ready for distribution" in QUEUE_PANEL
        assert "Ready with warnings" in QUEUE_PANEL
        assert "Held for rotation" in QUEUE_PANEL
        assert "Priority descending" in QUEUE_PANEL
        assert "Publish slot" in QUEUE_PANEL
        assert "Distribution status" in QUEUE_PANEL

    def test_distribution_inspector_is_present(self):
        assert "Distribution Inspector" in QUEUE_PANEL
        assert "Recommended platform targets" in QUEUE_PANEL
        assert "Penalty context" in QUEUE_PANEL
        assert "Candidate support summary" in QUEUE_PANEL

    def test_distribution_queue_empty_state_is_operator_friendly(self):
        assert "No distribution plan yet" in QUEUE_PANEL
        assert "distribution-ready entries" in QUEUE_PANEL

    def test_distribution_types_include_richer_entry_fields(self):
        assert "selected_platform_target" in TYPES_FILE
        assert "hold_reason" in TYPES_FILE
        assert "prior_distribution_count" in TYPES_FILE
        assert "CandidateDistributionSupport" in TYPES_FILE

    def test_distribution_mappers_normalize_history_and_platform_targets(self):
        assert "mapPlatformTargetRecommendations" in MAPPERS_FILE
        assert "augmentEntryWithHistory" in QUEUE_PANEL
        assert "deriveHoldReason" in MAPPERS_FILE

    def test_honest_limits_copy_is_present(self):
        assert "not a full calendar scheduler" in EXPORT_PAGE
        assert "not campaign analytics" in EXPORT_PAGE
        assert "not multi-user approval workflow" in EXPORT_PAGE
