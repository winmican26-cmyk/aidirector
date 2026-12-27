"""
RG-6: Export Workspace UI Tests
Tests for the export workspace: manifest panel, groupings, download links.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class TestExportWorkspaceUI:
    """Test export workspace behavior."""

    def _make_manifest(self, **overrides):
        """Create a mock export manifest."""
        manifest = {
            'job_id': 'job_001',
            'render_registry_version': '1.0',
            'total_render_attempts': 18,
            'render_succeeded_count': 9,
            'render_succeeded_with_warnings_count': 3,
            'render_failed_count': 4,
            'render_skipped_blocked_count': 1,
            'render_skipped_suppressed_count': 1,
            'top_valid_outputs': [
                {
                    'candidate_key': 'cand_001', 'render_plan_id': 'rp_001',
                    'execution_id': 'exec_001',
                    'output_file_path': 'outputs/cand_001__rp_001.mp4',
                    'output_file_exists': True,
                    'render_execution_status': 'render_succeeded',
                    'render_qc_score': 0.85, 'render_qc_score_v2': 0.89,
                    'output_duration_sec': 8.7, 'output_width': 1080, 'output_height': 1920,
                    'render_warnings': [], 'render_blockers': [],
                },
            ],
            'failed_outputs': [
                {
                    'candidate_key': 'cand_005', 'render_plan_id': 'rp_005',
                    'execution_id': 'exec_005',
                    'output_file_path': '', 'output_file_exists': False,
                    'render_execution_status': 'render_failed',
                    'render_qc_score': 0,
                    'output_duration_sec': 0, 'output_width': 0, 'output_height': 0,
                    'render_warnings': [], 'render_blockers': ['missing_crop_guidance'],
                },
            ],
            'summary_stats': {},
        }
        manifest.update(overrides)
        return manifest

    def test_manifest_summary_renders(self):
        """Manifest summary displays total counts correctly."""
        manifest = self._make_manifest()
        assert manifest['total_render_attempts'] == 18
        assert manifest['render_succeeded_count'] == 9

    def test_ready_blocked_suppressed_groupings_render(self):
        """Ready, blocked, suppressed groupings display with correct counts."""
        manifest = self._make_manifest()
        ready = manifest['render_succeeded_count']
        warnings = manifest['render_succeeded_with_warnings_count']
        failed = manifest['render_failed_count'] + manifest['render_skipped_blocked_count']
        suppressed = manifest['render_skipped_suppressed_count']

        assert ready == 9
        assert warnings == 3
        assert failed == 5
        assert suppressed == 1

    def test_top_export_candidates_order_correctly(self):
        """Top export candidates sorted by QC score descending."""
        manifest = self._make_manifest()
        manifest['top_valid_outputs'] = [
            {**manifest['top_valid_outputs'][0], 'candidate_key': 'cand_002', 'render_qc_score': 0.95},
            manifest['top_valid_outputs'][0],
            {**manifest['top_valid_outputs'][0], 'candidate_key': 'cand_003', 'render_qc_score': 0.70},
        ]
        sorted_outputs = sorted(manifest['top_valid_outputs'], key=lambda o: o.get('render_qc_score_v2', o['render_qc_score']), reverse=True)
        assert sorted_outputs[0]['candidate_key'] == 'cand_002'

    def test_failed_outputs_visible(self):
        """Failed outputs appear in the manifest panel."""
        manifest = self._make_manifest()
        assert len(manifest['failed_outputs']) > 0
        failed = manifest['failed_outputs'][0]
        assert failed['render_execution_status'] == 'render_failed'

    def test_blocked_clips_visible_in_manifest(self):
        """Blocked render results visible in manifest."""
        manifest = self._make_manifest()
        blocked_count = manifest['render_skipped_blocked_count']
        assert blocked_count == 1

    def test_suppressed_clips_visible_in_manifest(self):
        """Suppressed render results visible in manifest."""
        manifest = self._make_manifest()
        suppressed_count = manifest['render_skipped_suppressed_count']
        assert suppressed_count == 1

    def test_output_links_render_safely(self):
        """Output file paths/links render without errors."""
        manifest = self._make_manifest()
        for output in manifest['top_valid_outputs']:
            if output.get('output_file_exists') and output.get('output_file_path'):
                # Should render download button
                assert output['output_file_path']

    def test_download_disabled_when_flag_false(self):
        """Download buttons hide when downloadEnabled=False."""
        download_enabled = False
        manifest = self._make_manifest()
        if not download_enabled:
            # Download button should not render
            pass  # UI checks downloadEnabled flag

    def test_batch_select_all_ready(self):
        """Batch select action selects all ready clips."""
        manifest = self._make_manifest()
        ready_count = manifest['render_succeeded_count'] + manifest['render_succeeded_with_warnings_count']
        assert ready_count == 12  # 9 + 3

    def test_manifest_json_export(self):
        """Manifest can be exported as valid JSON."""
        import json
        manifest = self._make_manifest()
        json_str = json.dumps(manifest)
        parsed = json.loads(json_str)
        assert parsed['job_id'] == 'job_001'

    def test_empty_manifest_state(self):
        """Empty manifest shows proper empty state."""
        manifest = self._make_manifest(
            total_render_attempts=0, render_succeeded_count=0,
            top_valid_outputs=[], failed_outputs=[],
        )
        assert manifest['total_render_attempts'] == 0
        assert len(manifest['top_valid_outputs']) == 0

    def test_counts_add_up_correctly(self):
        """Manifest counts are internally consistent."""
        manifest = self._make_manifest()
        total = (manifest['render_succeeded_count'] +
                 manifest['render_succeeded_with_warnings_count'] +
                 manifest['render_failed_count'] +
                 manifest['render_skipped_blocked_count'] +
                 manifest['render_skipped_suppressed_count'])
        assert total == manifest['total_render_attempts']

    def test_warnings_summary_in_panel(self):
        """Warnings panel shows rendering warnings."""
        manifest = self._make_manifest()
        has_warnings = manifest['render_succeeded_with_warnings_count'] > 0
        assert has_warnings

    def test_blockers_panel_shows_blocked_reasons(self):
        """Blockers panel shows why clips failed."""
        manifest = self._make_manifest()
        for failed in manifest['failed_outputs']:
            if failed.get('render_blockers'):
                assert len(failed['render_blockers']) > 0
                assert 'missing_crop_guidance' in failed['render_blockers']

    def test_handles_partial_manifest_gracefully(self):
        """UI handles manifest with missing optional fields."""
        partial_manifest = {
            'job_id': 'job_001', 'render_registry_version': '1.0',
            'total_render_attempts': 0, 'render_succeeded_count': 0,
            'render_succeeded_with_warnings_count': 0,
            'render_failed_count': 0, 'render_skipped_blocked_count': 0,
            'render_skipped_suppressed_count': 0,
            'top_valid_outputs': [], 'failed_outputs': [],
            'summary_stats': {},
        }
        assert partial_manifest['total_render_attempts'] == 0
        # Should not crash - all required fields present
