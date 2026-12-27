import json
from pathlib import Path

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_metadata_variants_summary
from football_pipeline.metadata_variants import (
    build_metadata_variants_summary,
    generate_metadata_variants_for_bundle,
)


def _cfg(**overrides) -> PipelineConfig:
    cfg = PipelineConfig()
    for key, value in overrides.items():
        object.__setattr__(cfg, key, value)
    return cfg


def _bundle(
    *,
    candidate_key: str = "cand_001",
    bundle_id: str = "bundle_001",
    event_type_label: str = "likely_dribble_breakthrough",
    publishing_status: str = "publish_ready",
    metadata_safety_score: float = 0.82,
    title_text: str = "WHAT A RUN",
) -> dict:
    return {
        "candidate_key": candidate_key,
        "delivery_bundle_id": bundle_id,
        "event_type_label": event_type_label,
        "publishing_status": publishing_status,
        "metadata_safety_score": metadata_safety_score,
        "title_text": title_text,
        "description_text": "Safe football clip.",
        "tag_list": ["football", "shorts"],
    }


def _manifest(*bundles: dict) -> dict:
    return {"delivery_bundles": list(bundles), "manual_review_bundles": [], "not_publishable_bundles": []}


def test_title_variants_generated() -> None:
    result = generate_metadata_variants_for_bundle(_bundle(), config=_cfg())
    assert len(result["title_variants"]) >= 2


def test_description_variants_generated() -> None:
    result = generate_metadata_variants_for_bundle(_bundle(), config=_cfg())
    assert len(result["description_variants"]) >= 1


def test_tag_variants_generated() -> None:
    result = generate_metadata_variants_for_bundle(_bundle(), config=_cfg())
    assert len(result["tag_variants"]) >= 1


@pytest.mark.parametrize("unsafe_title", ["GOAL", "HE SCORES", "WORLD CLASS"])
def test_variants_remain_truth_safe(unsafe_title: str) -> None:
    result = generate_metadata_variants_for_bundle(_bundle(title_text=unsafe_title), config=_cfg())
    assert all("GOAL" not in title.upper() for title in result["title_variants"])
    assert all("HE SCORES" not in title.upper() for title in result["title_variants"])


def test_no_duplicate_title_variants() -> None:
    result = generate_metadata_variants_for_bundle(_bundle(title_text="WHAT A RUN"), config=_cfg())
    assert len(result["title_variants"]) == len(set(result["title_variants"]))


def test_no_duplicate_tag_variants() -> None:
    result = generate_metadata_variants_for_bundle(_bundle(), config=_cfg())
    normalized = [tuple(tags) for tags in result["tag_variants"]]
    assert len(normalized) == len(set(normalized))


def test_event_type_specific_variation_works_for_shot() -> None:
    result = generate_metadata_variants_for_bundle(
        _bundle(event_type_label="likely_shot_like_action", title_text="WHAT A HIT"),
        config=_cfg(),
    )
    assert any("HIT" in title or "SHOT" in title or "CHANCE" in title for title in result["title_variants"])


def test_event_type_specific_variation_works_for_save() -> None:
    result = generate_metadata_variants_for_bundle(
        _bundle(event_type_label="likely_save_like_aftermath", title_text="BIG SAVE"),
        config=_cfg(),
    )
    assert any("SAVE" in title or "STOP" in title or "OUT" in title for title in result["title_variants"])


def test_deterministic_output() -> None:
    cfg = _cfg()
    bundle = _bundle()
    assert generate_metadata_variants_for_bundle(bundle, config=cfg) == generate_metadata_variants_for_bundle(bundle, config=cfg)


def test_respects_max_title_variant_count() -> None:
    result = generate_metadata_variants_for_bundle(_bundle(), config=_cfg(max_distribution_title_variants=2))
    assert len(result["title_variants"]) == 2


def test_respects_max_description_variant_count() -> None:
    result = generate_metadata_variants_for_bundle(_bundle(), config=_cfg(max_distribution_description_variants=1))
    assert len(result["description_variants"]) == 1


def test_respects_max_tag_variant_count() -> None:
    result = generate_metadata_variants_for_bundle(_bundle(), config=_cfg(max_distribution_tag_variants=2))
    assert len(result["tag_variants"]) == 2


def test_non_eligible_bundle_surfaces_blocker() -> None:
    result = generate_metadata_variants_for_bundle(_bundle(publishing_status="not_publishable"), config=_cfg())
    assert "bundle_not_distribution_eligible" in result["blockers"]


def test_summary_includes_all_bundles() -> None:
    summary = build_metadata_variants_summary(_manifest(_bundle(), _bundle(candidate_key="cand_002", bundle_id="bundle_002")), config=_cfg())
    assert summary["summary_stats"]["total_bundles"] == 2


def test_artifact_writing() -> None:
    summary = build_metadata_variants_summary(_manifest(_bundle()), config=_cfg())
    path = Path("test_rg10_metadata_variants_artifact.json")
    try:
        write_metadata_variants_summary(path, summary)
        loaded = json.loads(path.read_text(encoding="utf-8"))
        assert "metadata_variant_sets" in loaded
        assert loaded["summary_stats"]["total_bundles"] == 1
    finally:
        if path.exists():
            path.unlink()
