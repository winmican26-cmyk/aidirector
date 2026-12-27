"""
Demo script to show real Batch 85 final decision audit entries.
"""
import json
from football_pipeline.final_decision_audit import build_final_decision_audit

# Build realistic test data
confidence_summary = {
    "refined_candidates": [
        {
            "representative_candidate_key": "haaland",
            "representative_candidate_label": "E. Haaland",
            "refined_candidate_confidence": 0.92,
            "refined_quality_score": 0.88,
            "merge_confidence": 0.85,
        },
        {
            "representative_candidate_key": "de_bruyne",
            "representative_candidate_label": "K. De Bruyne",
            "refined_candidate_confidence": 0.78,
            "refined_quality_score": 0.75,
            "merge_confidence": 0.72,
        },
        {
            "representative_candidate_key": "unknown_winger_3",
            "representative_candidate_label": "Unknown Winger #3",
            "refined_candidate_confidence": 0.28,
            "refined_quality_score": 0.30,
            "merge_confidence": 0.25,
        },
    ]
}

ranking_summary = {
    "ranked_reels": [
        {
            "representative_candidate_key": "haaland",
            "representative_candidate_label": "E. Haaland",
            "final_reel_score": 0.85,
            "final_reel_rank": 1,
            "score_breakdown": {
                "underlying_candidate_rank": 0.18,
                "reel_clip_count": 0.15,
                "category_diversity": 0.15,
                "confidence_contribution": 0.37,
            },
            "exclusion_reason": None,
        },
        {
            "representative_candidate_key": "de_bruyne",
            "representative_candidate_label": "K. De Bruyne",
            "final_reel_score": 0.68,
            "final_reel_rank": 2,
            "score_breakdown": {
                "underlying_candidate_rank": 0.14,
                "reel_clip_count": 0.12,
                "category_diversity": 0.12,
                "confidence_contribution": 0.30,
            },
            "exclusion_reason": None,
        },
    ],
    "excluded_reels": [
        {
            "representative_candidate_key": "unknown_winger_3",
            "representative_candidate_label": "Unknown Winger #3",
            "final_reel_score": 0.25,
            "final_reel_rank": None,
            "score_breakdown": {
                "underlying_candidate_rank": 0.06,
                "reel_clip_count": 0.05,
                "category_diversity": 0.05,
                "confidence_contribution": 0.09,
            },
            "exclusion_reason": "Score 0.250 is below minimum threshold 0.400.",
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
    "total_selected": 1,
    "total_excluded": 2,
}

# Build the audit
audit = build_final_decision_audit(
    confidence_refinement=confidence_summary,
    reel_ranking=ranking_summary,
    final_export=export_summary,
)

print("=" * 100)
print("BATCH 85: FINAL DECISION AUDIT DEMONSTRATION")
print("=" * 100)
print(f"\nTotal candidates: {audit['total_candidates']}")
print(f"Selected for export: {len(audit['selected_for_export'])}")
print(f"Excluded from export: {len(audit['excluded_from_export'])}")

print("\n" + "=" * 100)
print("SELECTED REEL AUDIT")
print("=" * 100)
for selected in audit["selected_for_export"]:
    print(json.dumps(selected, indent=2))

print("\n" + "=" * 100)
print("EXCLUDED REEL AUDITS")
print("=" * 100)
for excluded in audit["excluded_from_export"]:
    print(json.dumps(excluded, indent=2))
