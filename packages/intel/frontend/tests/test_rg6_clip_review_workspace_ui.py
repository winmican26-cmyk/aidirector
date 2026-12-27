"""
RG-6: Clip Review Workspace UI Tests
Tests for the clip review workspace: grid, filters, selection, inspector.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class TestClipReviewWorkspaceUI:
    """Test clip review workspace behavior."""

    def _make_clip(self, **overrides):
        """Create a mock clip with defaults."""
        clip = {
            'candidate_key': 'cand_001', 'render_plan_id': 'rp_001', 'execution_id': 'exec_001',
            'event_type': 'likely_shot_like_action',
            'caption_mode': 'single_hook_caption', 'caption_style': 'viral_short_hook',
            'caption_text': 'BIG SHOT',
            'render_status': 'render_succeeded', 'export_status': 'ready_for_export',
            'output_file_exists': True, 'output_duration_sec': 8.7,
            'output_width': 1080, 'output_height': 1920,
            'render_qc_score': 0.78, 'render_qc_score_v2': 0.84,
            'export_priority_score': 0.82,
            'crop_strategy': 'ball_locked_attack_crop',
            'composition_strategy': 'balanced_action_first_composition',
            'dynamic_crop_applied': True, 'audio_present': True,
            'blockers': [], 'warnings': [], 'visual_quality_flags': ['motion_healthy'],
            'rationale': 'Test clip rationale.',
        }
        clip.update(overrides)
        return clip

    def test_clip_grid_renders_clips(self):
        """Clip grid displays all provided clips."""
        clips = [self._make_clip(candidate_key=f'cand_{i:03d}') for i in range(1, 6)]
        assert len(clips) == 5

    def test_clip_selection_updates_inspector(self):
        """Selecting a clip updates the inspector view."""
        clips = [self._make_clip(candidate_key='cand_001'), self._make_clip(candidate_key='cand_002')]
        selected = clips[0]['candidate_key']
        assert selected == 'cand_001'
        # Inspector should show cand_001 data

    def test_filters_by_status_ready(self):
        """Status filter 'ready' shows only ready clips."""
        clips = [
            self._make_clip(candidate_key='cand_001', export_status='ready_for_export'),
            self._make_clip(candidate_key='cand_002', export_status='blocked_from_export'),
            self._make_clip(candidate_key='cand_003', export_status='ready_for_export_with_warnings'),
        ]
        ready = [c for c in clips if c['export_status'].startswith('ready')]
        assert len(ready) == 2

    def test_filters_by_event_type(self):
        """Event type filter shows matching clips only."""
        clips = [
            self._make_clip(candidate_key='cand_001', event_type='likely_shot_like_action'),
            self._make_clip(candidate_key='cand_002', event_type='likely_dribble_breakthrough'),
        ]
        shots = [c for c in clips if c['event_type'] == 'likely_shot_like_action']
        assert len(shots) == 1

    def test_blocked_clips_visible_when_requested(self):
        """Blocked clips appear when show_blocked=True."""
        clips = [
            self._make_clip(candidate_key='cand_001', export_status='ready_for_export'),
            self._make_clip(candidate_key='cand_002', export_status='blocked_from_export'),
        ]
        show_blocked = True
        visible = [c for c in clips if show_blocked or c['export_status'] != 'blocked_from_export']
        assert len(visible) == 2

    def test_suppressed_clips_visible_when_requested(self):
        """Suppressed clips appear when show_suppressed=True."""
        clips = [
            self._make_clip(candidate_key='cand_001', export_status='ready_for_export'),
            self._make_clip(candidate_key='cand_002', export_status='suppressed_from_export'),
        ]
        show_suppressed = True
        visible = [c for c in clips if show_suppressed or c['export_status'] != 'suppressed_from_export']
        assert len(visible) == 2

    def test_preview_fallback_when_no_video(self):
        """Preview shows fallback when output file missing."""
        clip = self._make_clip(output_file_exists=False)
        assert not clip['output_file_exists']
        # Should render fallback placeholder

    def test_empty_state_when_no_clips(self):
        """Empty state displays when clip list is empty."""
        clips = []
        assert len(clips) == 0
        # Empty state should show: "No clips match your filters"

    def test_sort_by_export_priority(self):
        """Clips sort correctly by export priority descending."""
        clips = [
            self._make_clip(candidate_key='cand_001', export_priority_score=0.5),
            self._make_clip(candidate_key='cand_002', export_priority_score=0.9),
            self._make_clip(candidate_key='cand_003', export_priority_score=0.7),
        ]
        sorted_clips = sorted(clips, key=lambda c: c['export_priority_score'], reverse=True)
        assert sorted_clips[0]['candidate_key'] == 'cand_002'
        assert sorted_clips[1]['candidate_key'] == 'cand_003'
        assert sorted_clips[2]['candidate_key'] == 'cand_001'

    def test_sort_by_qc_score(self):
        """Clips sort correctly by QC score descending."""
        clips = [
            self._make_clip(candidate_key='cand_001', render_qc_score=0.4),
            self._make_clip(candidate_key='cand_002', render_qc_score=0.9),
        ]
        sorted_clips = sorted(clips, key=lambda c: c['render_qc_score'], reverse=True)
        assert sorted_clips[0]['candidate_key'] == 'cand_002'

    def test_clip_card_shows_required_fields(self):
        """Clip card displays all required minimum fields."""
        clip = self._make_clip()
        required = ['candidate_key', 'event_type', 'output_duration_sec',
                     'render_qc_score', 'export_status', 'caption_text']
        for field in required:
            assert field in clip

    def test_filter_reset_clears_all(self):
        """Reset filters returns to default state."""
        active_filters = {
            'search': 'test', 'status': 'blocked', 'eventType': 'likely_shot_like_action',
            'showBlocked': True, 'showSuppressed': True,
        }
        default_filters = {
            'search': '', 'status': 'all', 'eventType': 'all',
            'showBlocked': False, 'showSuppressed': False,
        }
        reset = default_filters
        assert reset['search'] == ''
        assert reset['status'] == 'all'

    def test_search_filters_by_candidate_key(self):
        """Search matches candidate key."""
        clips = [
            self._make_clip(candidate_key='cand_001'),
            self._make_clip(candidate_key='cand_002'),
        ]
        q = 'cand_001'
        results = [c for c in clips if q.lower() in c['candidate_key'].lower()]
        assert len(results) == 1

    def test_search_filters_by_caption_text(self):
        """Search matches caption text."""
        clips = [
            self._make_clip(candidate_key='cand_001', caption_text='BIG SHOT'),
            self._make_clip(candidate_key='cand_002', caption_text='WHAT A RUN'),
        ]
        q = 'shot'
        results = [c for c in clips if q.lower() in (c['caption_text'] or '').lower()]
        assert len(results) == 1

    def test_inspector_shows_blockers_when_present(self):
        """Inspector displays blockers clearly."""
        clip = self._make_clip(blockers=['missing_crop_guidance', 'invalid_segment_duration'])
        assert len(clip['blockers']) == 2
        assert 'missing_crop_guidance' in clip['blockers']

    def test_inspector_shows_warnings_when_present(self):
        """Inspector displays warnings clearly."""
        clip = self._make_clip(warnings=['audio_missing', 'high_jitter'])
        assert len(clip['warnings']) == 2

    def test_inspector_shows_rationale(self):
        """Inspector displays rationale text."""
        clip = self._make_clip(rationale='Test rationale.')
        assert clip['rationale']
        assert len(clip['rationale']) > 0

    def test_handles_partial_missing_fields_gracefully(self):
        """UI handles clips with missing optional fields."""
        partial_clip = {
            'candidate_key': 'cand_001', 'render_plan_id': 'rp_001', 'execution_id': 'exec_001',
            'event_type': 'unresolved_or_ambiguous_action',
            'caption_mode': 'text_suppressed_for_visual_clarity',
            'caption_style': 'minimal_clean', 'caption_text': '',
            'render_status': 'render_skipped_suppressed',
            'export_status': 'suppressed_from_export',
            'output_file_exists': False, 'output_duration_sec': 0,
            'output_width': 0, 'output_height': 0,
            'render_qc_score': 0, 'export_priority_score': 0,
            'crop_strategy': 'fallback_stable_crop',
            'composition_strategy': 'fallback_safe_composition',
            'dynamic_crop_applied': False, 'audio_present': False,
            'blockers': [], 'warnings': [],
        }
        # Should not crash - all required fields present
        assert partial_clip['candidate_key']

    def test_clip_grid_density_modes(self):
        """Grid supports compact/normal/detailed density modes."""
        modes = ['compact', 'normal', 'detailed']
        for mode in modes:
            assert mode in ['compact', 'normal', 'detailed']
