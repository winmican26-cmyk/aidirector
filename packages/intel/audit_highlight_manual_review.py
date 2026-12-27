from __future__ import annotations

from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.highlight_recovery import HighlightRecoveryScorer
from football_pipeline.highlight_review_ranker import HighlightReviewRanker
from football_pipeline.io import write_json


MATCHES = [
    {
        "name": "SPORTING",
        "path": r"c:\Users\mican\Documents\OmegaClips\input\Sporting.mp4",
        "expected_times": [],
    },
    {
        "name": "BOU_MUN",
        "path": r"C:\Users\mican\Downloads\AFC Bournemouth vs Manchester United.mp4",
        "expected_times": [215.0],
    },
    {
        "name": "EVE_CHE",
        "path": r"C:\Users\mican\Downloads\Everton_v_Chelsea_PRE.mp4",
        "expected_times": [],
    },
    {
        "name": "ARS_LEV",
        "path": r"C:\Users\mican\Downloads\Arsenal_vs_Bayer_Leverkusen__Ext.mp4",
        "expected_times": [],
    },
    {
        "name": "REAL_CITY",
        "path": r"C:\Users\mican\Downloads\real_city.mp4",
        "expected_times": [],
    },
]


def summarize_top_reason(top_candidate: dict) -> str:
    components = top_candidate["component_scores"]
    sorted_components = sorted(
        components.items(),
        key=lambda item: item[1],
        reverse=True,
    )
    strongest = [name for name, _value in sorted_components[:3]]
    return ", ".join(strongest)


def matched_top_candidate(top_candidates: list[dict], expected_times: list[float]) -> bool:
    if not expected_times:
        return False
    for expected in expected_times:
        for candidate in top_candidates:
            event = candidate["event"]
            if event["t_start"] <= expected <= event["t_end"]:
                return True
    return False


def main() -> None:
    cfg = PipelineConfig()
    scorer = HighlightRecoveryScorer(cfg)
    ranker = HighlightReviewRanker(top_n=3)

    output_dir = Path("artifacts/manual_review_ranker")
    output_dir.mkdir(parents=True, exist_ok=True)

    suite_rows = []
    match2_report = {}

    for idx, match in enumerate(MATCHES):
        path = Path(match["path"])
        if not path.exists():
            continue

        events, _points = scorer.analyze_video(str(path))
        ranked = ranker.rank(events)
        top_candidates = ranked["top_candidates"]

        row = {
            "video_path": str(path),
            "raw_candidate_count": ranked["raw_candidate_count"],
            "surfaced_candidate_count": ranked["surfaced_candidate_count"],
            "top_candidates": top_candidates,
        }
        suite_rows.append(row)
        write_json(output_dir / f"ranked_report_{idx:03d}_{path.stem}.json", row)

        if match["name"] == "BOU_MUN":
            match2_report = {
                "video_path": str(path),
                "expected_times": match["expected_times"],
                "raw_candidate_count": ranked["raw_candidate_count"],
                "surfaced_candidate_count": ranked["surfaced_candidate_count"],
                "all_candidate_windows": ranked["ranked_candidates"],
                "top_3_candidates": top_candidates,
                "top_candidate_reason": summarize_top_reason(top_candidates[0]) if top_candidates else None,
            }

    summary = {
        "suite_totals": {
            "total_raw_candidates": sum(row["raw_candidate_count"] for row in suite_rows),
            "total_ranked_candidates_surfaced": sum(row["surfaced_candidate_count"] for row in suite_rows),
        },
        "per_asset_top_n_surfaced": [
            {
                "video_path": row["video_path"],
                "raw_candidate_count": row["raw_candidate_count"],
                "surfaced_candidate_count": row["surfaced_candidate_count"],
                "top_n": [
                    {
                        "rank": candidate["rank"],
                        "rank_score": candidate["rank_score"],
                        "t_start": candidate["event"]["t_start"],
                        "t_peak": candidate["event"]["t_peak"],
                        "t_end": candidate["event"]["t_end"],
                    }
                    for candidate in row["top_candidates"]
                ],
            }
            for row in suite_rows
        ],
    }

    write_json(output_dir / "manual_review_summary.json", summary)
    write_json("match2_ranked_candidate_report.json", match2_report)

    print((output_dir / "manual_review_summary.json").resolve())
    print(Path("match2_ranked_candidate_report.json").resolve())


if __name__ == "__main__":
    main()
