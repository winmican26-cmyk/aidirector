import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def read(rel_path: str) -> str:
    return Path(__file__).resolve().parent.parent.joinpath(rel_path).read_text(encoding="utf-8")


class TestRGQ1QueryLayerUI:
    def test_review_page_wires_real_query_endpoint(self):
        content = read("src/app/jobs/[jobId]/review/page.tsx")
        assert "/api/jobs/${jobId}/clip-query" in content
        assert "ClipQueryPanel" in content
        assert "Query-ranked results" in content

    def test_query_panel_surfaces_honest_interpretation_and_examples(self):
        content = read("src/components/ClipQueryPanel.tsx")
        assert "Query Clips" in content
        assert "all best saves" in content
        assert "show me the buildup to the third goal" in content
        assert "all touches by the goalkeeper after 70 minutes" in content
        assert "Interpretation" in content
        assert "confidence" in content
        assert "No strong indexed clips matched this request yet." in content

    def test_types_include_query_contract(self):
        content = read("src/lib/types.ts")
        assert "export interface ClipQueryIntent" in content
        assert "export interface ClipQueryMatch" in content
        assert "export interface ClipQueryResponse" in content
