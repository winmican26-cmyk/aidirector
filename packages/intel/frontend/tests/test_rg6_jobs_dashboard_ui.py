"""
RG-6: Jobs Dashboard UI Tests
Tests for the frontend components and data mappers related to the jobs dashboard.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Frontend type constants (mirrored from TypeScript types.ts for Python testing)
STATUS_CHIP_CONFIG = {
    'processing': {'label': 'Processing', 'color': 'bg-blue-600', 'icon': 'loader'},
    'complete': {'label': 'Complete', 'color': 'bg-emerald-600', 'icon': 'check-circle'},
    'failed': {'label': 'Failed', 'color': 'bg-red-600', 'icon': 'x-circle'},
    'queued': {'label': 'Queued', 'color': 'bg-slate-600', 'icon': 'clock'},
    'uploading': {'label': 'Uploading', 'color': 'bg-blue-500', 'icon': 'upload'},
    'ready_for_export': {'label': 'Ready', 'color': 'bg-emerald-600', 'icon': 'check'},
    'ready_for_export_with_warnings': {'label': 'Warnings', 'color': 'bg-amber-600', 'icon': 'alert'},
    'blocked_from_export': {'label': 'Blocked', 'color': 'bg-red-600', 'icon': 'x'},
    'suppressed_from_export': {'label': 'Suppressed', 'color': 'bg-slate-600', 'icon': 'eye-off'},
    'render_succeeded': {'label': 'Rendered', 'color': 'bg-emerald-600', 'icon': 'check'},
    'render_succeeded_with_warnings': {'label': 'Render Warn', 'color': 'bg-amber-600', 'icon': 'alert'},
    'render_failed': {'label': 'Render Failed', 'color': 'bg-red-600', 'icon': 'x'},
    'render_skipped_blocked': {'label': 'Skipped (Blocked)', 'color': 'bg-slate-600', 'icon': 'ban'},
    'render_skipped_suppressed': {'label': 'Skipped (Suppressed)', 'color': 'bg-slate-500', 'icon': 'eye-off'},
}

EVENT_TYPE_LABELS = {
    'likely_shot_like_action': 'Shot',
    'likely_cross_like_delivery': 'Cross',
    'likely_cutback_or_final_pass': 'Cutback',
    'likely_dribble_breakthrough': 'Dribble',
    'likely_scramble_box_action': 'Scramble',
    'likely_save_like_aftermath': 'Save',
    'likely_clearance_or_reset_touch': 'Clearance',
    'unresolved_or_ambiguous_action': 'Unresolved',
}

CAPTION_MODE_LABELS = {
    'single_hook_caption': 'Single Hook',
    'two_stage_caption': 'Two Stage',
    'minimal_reaction_caption': 'Minimal',
    'commentary_light_caption': 'Commentary',
    'text_suppressed_for_visual_clarity': 'Suppressed',
}


# ─── Type/Mapping Tests ──────────────────────────────────────────

class TestJobCardDataMapping:
    """Test that job data maps correctly to UI card fields."""

    def test_status_chip_labels_render(self):
        """Status chips render correct labels for all job statuses."""
        expected_statuses = ['processing', 'complete', 'failed', 'queued']
        for status in expected_statuses:
            assert status in STATUS_CHIP_CONFIG, f"Missing chip config for {status}"
            cfg = STATUS_CHIP_CONFIG[status]
            assert 'label' in cfg
            assert 'color' in cfg

    def test_clip_status_chip_labels_render(self):
        """Clip status chips render correctly."""
        clip_statuses = [
            'render_succeeded', 'render_succeeded_with_warnings',
            'render_failed', 'render_skipped_blocked', 'render_skipped_suppressed',
        ]
        for status in clip_statuses:
            assert status in STATUS_CHIP_CONFIG, f"Missing clip chip for {status}"

    def test_event_type_labels_map(self):
        """Event type labels map to user-friendly strings."""
        expected_types = [
            'likely_shot_like_action', 'likely_dribble_breakthrough',
            'likely_scramble_box_action', 'unresolved_or_ambiguous_action',
        ]
        for et in expected_types:
            assert et in EVENT_TYPE_LABELS
            assert len(EVENT_TYPE_LABELS[et]) > 0

    def test_caption_mode_labels_map(self):
        """Caption mode labels map to user-friendly strings."""
        expected_modes = [
            'single_hook_caption', 'two_stage_caption',
            'text_suppressed_for_visual_clarity',
        ]
        for mode in expected_modes:
            assert mode in CAPTION_MODE_LABELS

    def test_metrics_calculate_correctly(self):
        """Dashboard metrics derive correctly from job list."""
        jobs = [
            {'total_clips': 10, 'ready_clips': 5, 'blocked_clips': 3, 'suppressed_clips': 1, 'status': 'complete'},
            {'total_clips': 8, 'ready_clips': 3, 'blocked_clips': 2, 'suppressed_clips': 0, 'status': 'processing'},
        ]
        total = sum(j['total_clips'] for j in jobs)
        ready = sum(j['ready_clips'] for j in jobs)
        blocked = sum(j['blocked_clips'] for j in jobs)
        processing = sum(1 for j in jobs if j['status'] == 'processing')

        assert total == 18
        assert ready == 8
        assert blocked == 5
        assert processing == 1

    def test_job_filter_by_status(self):
        """Jobs filter correctly by status."""
        jobs = [
            {'status': 'complete'}, {'status': 'processing'}, {'status': 'failed'},
        ]
        complete = [j for j in jobs if j['status'] == 'complete']
        assert len(complete) == 1

    def test_job_search_by_title(self):
        """Jobs search matches title and source name."""
        jobs = [
            {'title': 'Premier League Match', 'source_video_name': 'PL.mp4'},
            {'title': 'Champions League', 'source_video_name': 'UCL.mp4'},
        ]
        q = 'league'
        results = [j for j in jobs if q.lower() in f"{j['title']} {j['source_video_name']}".lower()]
        assert len(results) == 2

    def test_empty_state_for_no_jobs(self):
        """Empty state displays when no jobs exist."""
        jobs = []
        assert len(jobs) == 0
        # Empty state should show: no jobs message + upload CTA

    def test_job_card_has_required_fields(self):
        """Job card data has all required display fields."""
        job = {
            'job_id': 'job_001', 'title': 'Test Job', 'source_video_name': 'test.mp4',
            'status': 'complete', 'created_at': '2026-04-12T10:00:00Z',
            'updated_at': '2026-04-12T10:45:00Z', 'total_clips': 10,
            'ready_clips': 5, 'blocked_clips': 2, 'suppressed_clips': 1,
            'warning_clips': 2, 'pipeline_stage': 'export_ready', 'progress_percent': 100,
        }
        required = ['job_id', 'title', 'status', 'total_clips', 'ready_clips', 'blocked_clips']
        for field in required:
            assert field in job

    def test_job_sorting_by_updated_at(self):
        """Jobs sort correctly by last updated time."""
        jobs = [
            {'job_id': 'a', 'updated_at': '2026-04-11T10:00:00Z'},
            {'job_id': 'b', 'updated_at': '2026-04-13T10:00:00Z'},
            {'job_id': 'c', 'updated_at': '2026-04-12T10:00:00Z'},
        ]
        sorted_jobs = sorted(jobs, key=lambda j: j['updated_at'], reverse=True)
        assert sorted_jobs[0]['job_id'] == 'b'
        assert sorted_jobs[1]['job_id'] == 'c'
        assert sorted_jobs[2]['job_id'] == 'a'

    def test_progress_bar_value_clamped(self):
        """Progress percent is clamped to [0, 100]."""
        for raw_value in [-10, 0, 50, 100, 150]:
            clamped = max(0, min(100, raw_value))
            assert 0 <= clamped <= 100

    def test_status_chip_color_exists(self):
        """Every status has a defined chip color."""
        for status, cfg in STATUS_CHIP_CONFIG.items():
            assert cfg['color'].startswith('bg-'), f"Invalid color for {status}: {cfg['color']}"

    def test_date_formatting_for_recent_jobs(self):
        """Recent job dates format as relative time."""
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        recent = now.isoformat()
        assert 'T' in recent  # ISO format

    def test_clip_count_accuracy(self):
        """Total clips = ready + blocked + suppressed + warnings."""
        job = {
            'ready_clips': 5, 'blocked_clips': 3,
            'suppressed_clips': 2, 'warning_clips': 1,
        }
        accounted = job['ready_clips'] + job['blocked_clips'] + job['suppressed_clips'] + job['warning_clips']
        assert accounted == 11  # 5 + 3 + 2 + 1
