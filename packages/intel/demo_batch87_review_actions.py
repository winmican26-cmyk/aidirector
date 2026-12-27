"""
Demo script to show real Batch 87 review action entries.
"""
import json
from football_pipeline.review_actions import (
    apply_batch_review_actions,
    build_review_actions_summary,
)

review_surface = {
    "all_review_entries": [
        {
            "representative_candidate_key": "haaland",
            "representative_candidate_label": "E. Haaland",
            "selected_for_export": True,
            "final_export_path": "final_candidate_reel_exports/haaland_reel.mp4",
            "presented_reel_path": "candidate_reels/haaland_presented.mp4",
            "raw_reel_path": "candidate_reels/haaland_raw.mp4",
            "final_reel_rank": 1,
            "final_reel_score": 0.85,
            "refined_candidate_confidence": 0.92,
            "status_impact": "selected_for_export",
            "downstream_effect": "high_confidence_supported_export",
            "exclusion_reason": None,
            "concise_decision_rationale": "E. Haaland (rank #1, score 0.850, confidence 0.920): Selected for export.",
            "review_priority": "highest",
            "review_badges": ["selected", "high_confidence", "top_ranked"],
        },
        {
            "representative_candidate_key": "de_bruyne",
            "representative_candidate_label": "K. De Bruyne",
            "selected_for_export": False,
            "final_export_path": None,
            "presented_reel_path": "candidate_reels/de_bruyne_presented.mp4",
            "raw_reel_path": "candidate_reels/de_bruyne_raw.mp4",
            "final_reel_rank": 2,
            "final_reel_score": 0.68,
            "refined_candidate_confidence": 0.78,
            "status_impact": "excluded_by_ranking_limit",
            "downstream_effect": "high_confidence_but_excluded_by_other_factors",
            "exclusion_reason": "Ranked 2 but limited to top 1.",
            "concise_decision_rationale": "K. De Bruyne (rank #2, score 0.680, confidence 0.780): Excluded by ranking limit.",
            "review_priority": "medium",
            "review_badges": ["excluded", "high_confidence", "ranking_limited"],
        },
        {
            "representative_candidate_key": "unknown_winger_3",
            "representative_candidate_label": "Unknown Winger #3",
            "selected_for_export": False,
            "final_export_path": None,
            "presented_reel_path": "candidate_reels/winger3_presented.mp4",
            "raw_reel_path": "candidate_reels/winger3_raw.mp4",
            "final_reel_rank": None,
            "final_reel_score": 0.25,
            "refined_candidate_confidence": 0.28,
            "status_impact": "excluded_by_confidence",
            "downstream_effect": "low_confidence_contributed_to_exclusion",
            "exclusion_reason": "Refined confidence 0.280 is below minimum threshold 0.500.",
            "concise_decision_rationale": "Unknown Winger #3 (unranked, score 0.250, confidence 0.280): Excluded by confidence.",
            "review_priority": "low",
            "review_badges": ["excluded", "low_confidence", "confidence_blocked"],
        },
    ]
}

# Apply review actions
actions = [
    {
        "representative_candidate_key": "haaland",
        "action": "approve",
        "reviewer_note": "Excellent highlight — clear goal with strong replay evidence.",
    },
    {
        "representative_candidate_key": "de_bruyne",
        "action": "override_for_export",
        "override_reason": "High-quality assist reel despite ranking limit — worth including.",
        "reviewer_note": "Override exclusion — strong replay evidence.",
    },
    {
        "representative_candidate_key": "unknown_winger_3",
        "action": "reject",
        "reviewer_note": "Low confidence, weak evidence — not suitable for export.",
    },
]

updated = apply_batch_review_actions(review_surface, actions)
result = build_review_actions_summary(review_surface=review_surface, review_actions=updated)

print("=" * 100)
print("BATCH 87: REVIEW ACTIONS DEMONSTRATION")
print("=" * 100)
print(f"\nTotal reels: {result['total_reels']}")
print(f"Approved: {len(result['approved'])}")
print(f"Rejected: {len(result['rejected'])}")
print(f"Overridden for export: {len(result['overridden_for_export'])}")
print(f"Unreviewed: {len(result['unreviewed'])}")
print(f"Effective selected: {len(result['effective_selected_for_export'])}")
print(f"Effective excluded: {len(result['effective_excluded_from_export'])}")

print("\n" + "=" * 100)
print("APPROVED REEL")
print("=" * 100)
for approved in result["approved"]:
    print(json.dumps(approved, indent=2))

print("\n" + "=" * 100)
print("OVERRIDDEN FOR EXPORT REEL")
print("=" * 100)
for overridden in result["overridden_for_export"]:
    print(json.dumps(overridden, indent=2))

print("\n" + "=" * 100)
print("REJECTED REEL")
print("=" * 100)
for rejected in result["rejected"]:
    print(json.dumps(rejected, indent=2))
