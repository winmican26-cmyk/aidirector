"""
RG-10.1: Distribution History UI Tests
"""
from pathlib import Path


HISTORY_PANEL = Path("frontend/src/components/DistributionHistoryPanel.tsx").read_text(encoding="utf-8")
TYPES_FILE = Path("frontend/src/lib/types.ts").read_text(encoding="utf-8")
API_FILE = Path("frontend/src/lib/api.ts").read_text(encoding="utf-8")


class TestDistributionHistoryUI:
    def test_history_panel_exists_and_is_operator_facing(self):
        assert "Recent distribution activity" in HISTORY_PANEL
        assert "scheduled and executed distribution states" in HISTORY_PANEL

    def test_history_panel_has_empty_state(self):
        assert "No distribution history yet." in HISTORY_PANEL

    def test_history_panel_surfaces_platform_target_and_status(self):
        assert "PLATFORM_TARGET_LABELS" in HISTORY_PANEL
        assert "distribution_status" in HISTORY_PANEL
        assert "Executed:" in HISTORY_PANEL
        assert "Scheduled:" in HISTORY_PANEL

    def test_history_panel_surfaces_failures_and_warnings(self):
        assert "Warnings:" in HISTORY_PANEL
        assert "Failures / blockers:" in HISTORY_PANEL

    def test_distribution_history_types_include_execution_context(self):
        assert "DistributionHistoryEntry" in TYPES_FILE
        assert "publish_upload_status" in TYPES_FILE
        assert "warnings?" in TYPES_FILE
        assert "blockers?" in TYPES_FILE

    def test_distribution_history_api_support_exists(self):
        assert "getDistributionPlan" in API_FILE
        assert "getMetadataVariants" in API_FILE
        assert "getDistributionHistory" in API_FILE
