"""
Demo script to show real Batch 88 review persistence across simulated reruns.
"""
import json
import tempfile
from pathlib import Path
from football_pipeline.review_actions import (
    apply_review_action,
    build_review_actions_summary,
    initialize_review_records,
    load_review_actions_summary,
    merge_review_state,
)
from football_pipeline.io import write_review_actions_summary

# Simulate a job directory
job_dir = Path(tempfile.mkdtemp())

# --- RUN 1: Initial pipeline with 3 candidates ---
print("=" * 100)
print("RUN 1: Initial pipeline — 3 candidates")
print("=" * 100)

surface1 = {
    "all_review_entries": [
        {"representative_candidate_key": "haaland", "representative_candidate_label": "E. Haaland", "selected_for_export": True, "final_export_path": "/exports/haaland.mp4"},
        {"representative_candidate_key": "de_bruyne", "representative_candidate_label": "K. De Bruyne", "selected_for_export": False, "final_export_path": None},
        {"representative_candidate_key": "winger_3", "representative_candidate_label": "Unknown Winger #3", "selected_for_export": False, "final_export_path": None},
    ]
}

records1 = initialize_review_records(surface1)
records1_by_key = {r["representative_candidate_key"]: r for r in records1}

# Reviewer approves Haaland, overrides De Bruyne for export
records1_by_key["haaland"] = apply_review_action(records1_by_key["haaland"], action="approve", reviewer_note="Great goal.")
records1_by_key["de_bruyne"] = apply_review_action(records1_by_key["de_bruyne"], action="override_for_export", override_reason="Good replay evidence.", reviewer_note="Override.")

summary1 = build_review_actions_summary(surface1, review_actions=list(records1_by_key.values()))
write_review_actions_summary(job_dir / "review_actions_summary.json", summary1)

print(f"Candidates: {summary1['total_reels']}")
print(f"Approved: {len(summary1['approved'])}, Overridden: {len(summary1['overridden_for_export'])}, Unreviewed: {len(summary1['unreviewed'])}")
for r in summary1["all_review_actions"]:
    print(f"  {r['representative_candidate_key']}: status={r['review_status']}, effective={r['effective_selected_for_export']}")

# --- RUN 2: Rerun pipeline — same candidates ---
print("\n" + "=" * 100)
print("RUN 2: Rerun pipeline — same candidates")
print("=" * 100)

surface2 = surface1  # Same candidates

loaded = load_review_actions_summary(job_dir / "review_actions_summary.json")
merged = merge_review_state(loaded, surface2)
merged_by_key = {r["representative_candidate_key"]: r for r in merged}

print(f"Loaded existing state: {loaded is not None}")
print(f"Candidates after merge: {len(merged)}")
for r in merged:
    print(f"  {r['representative_candidate_key']}: status={r['review_status']}, note={r['reviewer_note']}")

# --- RUN 3: Rerun pipeline — 4 candidates (new one added) ---
print("\n" + "=" * 100)
print("RUN 3: Rerun pipeline — 4 candidates (new: 'foden')")
print("=" * 100)

surface3 = {
    "all_review_entries": [
        {"representative_candidate_key": "haaland", "representative_candidate_label": "E. Haaland", "selected_for_export": True, "final_export_path": "/exports/haaland.mp4"},
        {"representative_candidate_key": "de_bruyne", "representative_candidate_label": "K. De Bruyne", "selected_for_export": False, "final_export_path": None},
        {"representative_candidate_key": "foden", "representative_candidate_label": "P. Foden", "selected_for_export": False, "final_export_path": None},  # NEW
        {"representative_candidate_key": "winger_3", "representative_candidate_label": "Unknown Winger #3", "selected_for_export": False, "final_export_path": None},
    ]
}

# Reload from disk (simulating fresh pipeline run)
loaded = load_review_actions_summary(job_dir / "review_actions_summary.json")
merged = merge_review_state(loaded, surface3)
merged_by_key = {r["representative_candidate_key"]: r for r in merged}

print(f"Loaded existing state: {loaded is not None}")
print(f"Candidates after merge: {len(merged)}")
for r in merged:
    print(f"  {r['representative_candidate_key']}: status={r['review_status']}, effective={r['effective_selected_for_export']}")

print(f"\nHaaland (approved in Run 1): still approved = {merged_by_key['haaland']['review_status'] == 'approved'}")
print(f"De Bruyne (overridden in Run 1): still overridden = {merged_by_key['de_bruyne']['review_status'] == 'overridden_for_export'}")
print(f"Winger 3 (unreviewed in Run 1): still unreviewed = {merged_by_key['winger_3']['review_status'] == 'unreviewed'}")
print(f"Foden (new in Run 3): initialized unreviewed = {merged_by_key['foden']['review_status'] == 'unreviewed'}")

# Save updated state
final_summary = build_review_actions_summary(surface3, review_actions=merged)
write_review_actions_summary(job_dir / "review_actions_summary.json", final_summary)

print("\n✅ Review decisions persisted across 3 runs. New candidate merged without overwriting old decisions.")
