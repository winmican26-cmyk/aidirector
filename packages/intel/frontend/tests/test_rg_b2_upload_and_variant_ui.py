from pathlib import Path


UPLOAD_PAGE = Path("frontend/src/app/upload/page.tsx").read_text(encoding="utf-8")
REVIEW_PAGE = Path("frontend/src/app/jobs/[jobId]/review/page.tsx").read_text(encoding="utf-8")


def test_upload_page_surfaces_large_file_warning_copy():
    assert "Large file detected. Processing may be slower." in UPLOAD_PAGE
    assert "success.warnings" in UPLOAD_PAGE


def test_review_page_uses_supported_long_form_variant_names():
    assert "high_impact" in REVIEW_PAGE
    assert "narrative_aggressive" not in REVIEW_PAGE
