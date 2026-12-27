"""
Demo script to show real Batch 86 final review surface entries.
"""
import json
from football_pipeline.final_review_surface import build_final_review_surface

ranking_summary = {
    "ranked_reels": [
        {
            "representative_candidate_key": "haaland",
            "representative_candidate_label": "E. Haaland",
            "final_reel_score": 0.85,
            "final_reel_rank": 1,
            "presented_reel_path": "candidate_reels/haaland_presented.mp4",
            "raw_reel_path": "candidate_reels/haaland_raw.mp4",
        },
        {
            "representative_candidate_key": "de_bruyne",
            "representative_candidate_label": "K. De Bruyne",
            "final_reel_score": 0.68,
            "final_reel_rank": 2,
            "presented_reel_path": "candidate_reels/de_bruyne_presented.mp4",
            "raw_reel_path": "candidate_reels/de_bruyne_raw.mp4",
        },
    ],
    "excluded_reels": [
        {
            "representative_candidate_key": "unknown_winger_3",
            "representative_candidate_label": "Unknown Winger #3",
            "final_reel_score": 0.25,
            "final_reel_rank": None,
            "presented_reel_path": "candidate_reels/winger3_presented.mp4",
            "raw_reel_path": "candidate_reels/winger3_raw.mp4",
        },
    ],
}

export_summary = {
    "selected_reels": [
        {
            "representative_candidate_key": "haaland",
            "representative_candidate_label": "E. Haaland",
            "final_export_path": "final_candidate_reel_exports/haaland_reel.mp4",
        },
    ],
    "excluded_reels": [
        {
            "representative_candidate_key": "de_bruyne",
            "representative_candidate_label": "K. De Bruyne",
            "exclusion_reason": "Ranked 2 but limited to top 1.",
        },
        {
            "representative_candidate_key": "unknown_winger_3",
            "representative_candidate_label": "Unknown Winger #3",
            "exclusion_reason": "Refined confidence 0.280 is below minimum threshold 0.500.",
        },
    ],
}

decision_audit = {
    "all_decisions": [
        {
            "representative_candidate_key": "haaland",
            "representative_candidate_label": "E. Haaland",
            "refined_candidate_confidence": 0.92,
            "status_impact": "selected_for_export",
            "downstream_effect": "high_confidence_supported_export",
            "final_reel_score": 0.85,
            "final_reel_rank": 1,
            "selected_for_export": True,
            "final_export_path": "final_candidate_reel_exports/haaland_reel.mp4",
            "exclusion_reason": None,
            "concise_decision_rationale": "E. Haaland (rank #1, score 0.850, confidence 0.920): Selected for export.",
        },
        {
            "representative_candidate_key": "de_bruyne",
            "representative_candidate_label": "K. De Bruyne",
            "refined_candidate_confidence": 0.78,
            "status_impact": "excluded_by_ranking_limit",
            "downstream_effect": "high_confidence_but_excluded_by_other_factors",
            "final_reel_score": 0.68,
            "final_reel_rank": 2,
            "selected_for_export": False,
            "final_export_path": None,
            "exclusion_reason": "Ranked 2 but limited to top 1.",
            "concise_decision_rationale": "K. De Bruyne (rank #2, score 0.680, confidence 0.780): Excluded by ranking limit.",
        },
        {
            "representative_candidate_key": "unknown_winger_3",
            "representative_candidate_label": "Unknown Winger #3",
            "refined_candidate_confidence": 0.28,
            "status_impact": "excluded_by_confidence",
            "downstream_effect": "low_confidence_contributed_to_exclusion",
            "final_reel_score": 0.25,
            "final_reel_rank": None,
            "selected_for_export": False,
            "final_export_path": None,
            "exclusion_reason": "Refined confidence 0.280 is below minimum threshold 0.500.",
            "concise_decision_rationale": "Unknown Winger #3 (unranked, score 0.250, confidence 0.280): Excluded by confidence.",
        },
    ]
}

result = build_final_review_surface(
    reel_ranking=ranking_summary,
    final_export=export_summary,
    final_decision_audit=decision_audit,
)

print("=" * 100)
print("BATCH 86: FINAL REVIEW SURFACE DEMONSTRATION")
print("=" * 100)
print(f"\nTotal reels: {result['total_reels']}")
print(f"Selected for export: {len(result['selected_for_export'])}")
print(f"Excluded from export: {len(result['excluded_from_export'])}")

print("\n" + "=" * 100)
print("SELECTED REVIEW ENTRY")
print("=" * 100)
for selected in result["selected_for_export"]:
    print(json.dumps(selected, indent=2))

print("\n" + "=" * 100)
print("EXCLUDED REVIEW ENTRIES")
print("=" * 100)
for excluded in result["excluded_from_export"]:
    print(json.dumps(excluded, indent=2))
