from __future__ import annotations

from typing import List


class HighlightReviewRanker:
    """
    Second-stage manual-review ranker for highlight recovery candidates.

    This never changes or deletes first-stage telemetry. It only scores and
    sorts highlight_recovery_candidate windows for reviewer efficiency.
    """

    def __init__(self, top_n: int = 3) -> None:
        self.top_n = top_n

    def rank(self, events: List) -> dict:
        ranked = []
        peak_times = [float(event.t_peak) for event in events]

        for idx, event in enumerate(events):
            duration = max(0.0, float(event.t_end) - float(event.t_start))
            scene = event.evidence.get("scene_cut_activity", {})
            replay = event.evidence.get("replay_burst_evidence", {})
            audio = event.evidence.get("audio_support", {})

            scene_density = float(scene.get("cluster_density", 0.0))
            peak_scene_cut = float(scene.get("peak_scene_cut_score", 0.0))
            cluster_hits = float(scene.get("cluster_hits", 0.0))
            audio_peak = float(audio.get("peak_zscore", 0.0))

            nearest_gap = min(
                (abs(float(event.t_peak) - other_peak) for j, other_peak in enumerate(peak_times) if j != idx),
                default=999.0,
            )

            component_scores = {
                "generator_score": round(float(event.score), 3),
                "scene_cut_density_score": round(min(1.0, scene_density / 1.0), 3),
                "replay_burst_strength_score": round(min(1.0, cluster_hits / 6.0), 3),
                "audio_spike_score": round(min(1.0, max(0.0, audio_peak) / 2.0), 3),
                "duration_score": round(self._duration_score(duration), 3),
                "clustering_quality_score": round(min(1.0, peak_scene_cut / 6.0), 3),
                "separation_score": round(min(1.0, nearest_gap / 30.0), 3),
            }

            rank_score = round(
                0.25 * component_scores["generator_score"]
                + 0.18 * component_scores["scene_cut_density_score"]
                + 0.16 * component_scores["replay_burst_strength_score"]
                + 0.14 * component_scores["audio_spike_score"]
                + 0.10 * component_scores["duration_score"]
                + 0.10 * component_scores["clustering_quality_score"]
                + 0.07 * component_scores["separation_score"],
                3,
            )

            ranked.append(
                {
                    "rank_score": rank_score,
                    "component_scores": component_scores,
                    "nearest_candidate_gap_seconds": round(nearest_gap if nearest_gap < 999.0 else 999.0, 3),
                    "event": {
                        "event_type": event.event_type,
                        "t_start": event.t_start,
                        "t_peak": event.t_peak,
                        "t_end": event.t_end,
                        "score": event.score,
                        "reasons": event.reasons,
                        "evidence": event.evidence,
                        "warnings": event.warnings,
                    },
                }
            )

        ranked.sort(
            key=lambda item: (
                -item["rank_score"],
                -item["component_scores"]["audio_spike_score"],
                -item["component_scores"]["replay_burst_strength_score"],
                item["event"]["t_peak"],
            )
        )

        for rank_index, item in enumerate(ranked, start=1):
            item["rank"] = rank_index

        return {
            "raw_candidate_count": len(events),
            "surfaced_candidate_count": min(self.top_n, len(ranked)),
            "ranked_candidates": ranked,
            "top_candidates": ranked[: self.top_n],
        }

    def _duration_score(self, duration: float) -> float:
        if 10.0 <= duration <= 14.5:
            return 1.0
        if 8.0 <= duration < 10.0:
            return 0.8
        if 14.5 < duration <= 17.0:
            return 0.75
        if 6.0 <= duration < 8.0:
            return 0.55
        return 0.35
