from typing import List, Optional

from .models import CandidateEvent, FrameContext


class EventScorer:
    def __init__(self, cfg):
        self.cfg = cfg

    def _window(self, contexts: List[FrameContext], center_t: float, radius_sec: float) -> List[FrameContext]:
        return [ctx for ctx in contexts if abs(ctx.t - center_t) <= radius_sec]

    def _count_replay_hits(self, window: List[FrameContext]) -> tuple[int, Optional[str]]:
        hits = [ctx.replay for ctx in window if ctx.replay and ctx.replay.score >= self.cfg.min_replay_score]
        if not hits:
            return 0, None
        best = max(hits, key=lambda item: item.score)
        return len(hits), best.matched_template

    def _max_audio_z(self, window: List[FrameContext]) -> float:
        values = [ctx.audio.zscore for ctx in window if ctx.audio is not None]
        return max(values) if values else 0.0

    def _max_visible_players(self, window: List[FrameContext]) -> int:
        return max(
            (
                len([track for track in ctx.tracks if track.cls_name in ("player", "goalkeeper")])
                for ctx in window
            ),
            default=0,
        )

    def _ball_visible(self, window: List[FrameContext]) -> bool:
        return any(any(track.cls_name == "ball" for track in ctx.tracks) for ctx in window)

    def score_goal(self, contexts: List[FrameContext], idx: int) -> Optional[CandidateEvent]:
        ctx = contexts[idx]
        change = ctx.metadata.get("scoreboard_change")
        if not change:
            return None

        window = self._window(contexts, ctx.t, radius_sec=max(4.0, self.cfg.scoreboard_change_hold_sec))
        reasons = ["scoreboard_changed"]
        warnings = []
        evidence = {
            "scoreboard_before": list(change.before),
            "scoreboard_after": list(change.after),
            "scoreboard_change_confidence": change.confidence,
            "scoreboard_detected_at": change.t_detected,
            "scoreboard_confirmed_at": change.t_confirmed,
            "scoreboard_hold_duration": round(change.hold_duration, 3),
        }

        score = 0.72
        support_signals = 0

        if change.hold_duration >= self.cfg.scoreboard_change_hold_sec:
            support_signals += 1
            reasons.append("sustained_scoreboard_state")

        replay_hits, replay_template = self._count_replay_hits(window)
        if replay_hits:
            score += min(0.14, 0.05 + 0.03 * replay_hits)
            support_signals += 1
            reasons.append("replay_detected")
            evidence["replay_hits"] = replay_hits
            evidence["replay_template"] = replay_template

        max_audio_z = self._max_audio_z(window)
        if max_audio_z >= self.cfg.audio_peak_z:
            score += 0.12
            support_signals += 1
            reasons.append("crowd_audio_spike")
            evidence["audio_zscore_peak"] = round(max_audio_z, 3)
        else:
            warnings.append("audio_support_not_confirmed")

        if replay_hits == 0:
            warnings.append("replay_support_not_confirmed")

        if support_signals < 1:
            warnings.append("support_signal_missing")
            return None

        if score < self.cfg.min_goal_score or score < self.cfg.min_overall_event_score:
            warnings.append("score_below_threshold")
            return None

        t_start = max(0.0, ctx.t - self.cfg.pre_event_pad)
        t_end = ctx.t + self.cfg.post_event_pad
        duration = t_end - t_start
        if duration < self.cfg.min_clip_len:
            shortfall = self.cfg.min_clip_len - duration
            t_start = max(0.0, t_start - shortfall / 2.0)
            t_end += shortfall / 2.0
        if (t_end - t_start) > self.cfg.max_clip_len:
            t_end = t_start + self.cfg.max_clip_len

        return CandidateEvent(
            event_type="probable_goal",
            t_start=t_start,
            t_peak=ctx.t,
            t_end=t_end,
            score=round(score, 4),
            reasons=reasons,
            evidence=evidence,
            warnings=warnings,
        )

    def run(self, contexts: List[FrameContext]) -> List[CandidateEvent]:
        events = []
        for idx in range(len(contexts)):
            goal = self.score_goal(contexts, idx)
            if goal:
                events.append(goal)
        return self._dedupe(events)

    def _dedupe(self, events: List[CandidateEvent]) -> List[CandidateEvent]:
        events = sorted(events, key=lambda event: (-event.score, event.t_peak))
        accepted = []

        for event in events:
            too_close = any(abs(event.t_peak - kept.t_peak) < self.cfg.min_gap_between_clips for kept in accepted)
            if not too_close:
                accepted.append(event)

        accepted.sort(key=lambda event: event.t_peak)
        return accepted[:self.cfg.max_shorts]
