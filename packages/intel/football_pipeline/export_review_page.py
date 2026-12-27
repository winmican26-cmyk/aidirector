from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any


def _relpath(target: str | None, base_dir: Path) -> str | None:
    if not target:
        return None
    try:
        return Path(target).resolve().relative_to(base_dir.resolve()).as_posix()
    except Exception:
        try:
            return Path(target).relative_to(base_dir).as_posix()
        except Exception:
            return Path(target).as_posix()


def build_export_review_page(
    *,
    job_dir: Path,
    selected_outputs: list[dict[str, Any]],
    bulk_bundle_path: str | None,
    include_video_preview_paths: bool,
    include_bundle_link: bool,
) -> str:
    cards: list[str] = []
    for item in selected_outputs:
        trust_text = ", ".join(item.get("trust_class_summary") or [])
        tags = ", ".join(item.get("export_priority_tags") or [])
        review_decision = item.get("review_decision_summary") or "none"
        preview_path = _relpath(item.get("individual_output_path"), job_dir)
        bundle_ref = _relpath(bulk_bundle_path, job_dir) if include_bundle_link else None
        preview_html = ""
        if include_video_preview_paths and preview_path:
            preview_html = (
                f'<video controls preload="metadata" src="{escape(preview_path)}" '
                'style="width:100%;max-width:360px;border-radius:12px;background:#111;"></video>'
            )
        cards.append(
            "\n".join(
                [
                    '<section class="card">',
                    f"<h2>Rank {int(item.get('ranking_order', 0) or 0)}: {escape(str(item.get('human_readable_filename') or 'output'))}</h2>",
                    preview_html,
                    f"<p><strong>Event type:</strong> {escape(str((item.get('downstream_event_used') or {}).get('downstream_event_type') or 'unknown'))}</p>",
                    f"<p><strong>Trust class:</strong> {escape(trust_text or 'unlabeled')}</p>",
                    f"<p><strong>Review decision:</strong> {escape(str(review_decision))}</p>",
                    f"<p><strong>Priority tags:</strong> {escape(tags or 'none')}</p>",
                    f"<p><strong>Reason selected:</strong> {escape(str(item.get('selection_reason') or 'n/a'))}</p>",
                    f"<p><strong>Output path:</strong> <code>{escape(preview_path or str(item.get('individual_output_path') or ''))}</code></p>",
                    (
                        f'<p><strong>Bundle:</strong> <a href="{escape(bundle_ref)}">{escape(Path(bundle_ref).name)}</a></p>'
                        if bundle_ref else ""
                    ),
                    "</section>",
                ]
            )
        )

    bundle_block = ""
    if include_bundle_link and bulk_bundle_path:
        bundle_ref = _relpath(bulk_bundle_path, job_dir)
        bundle_block = (
            f'<p class="bundle"><strong>Bulk bundle:</strong> '
            f'<a href="{escape(bundle_ref or bulk_bundle_path)}">{escape(Path(bundle_ref or bulk_bundle_path).name)}</a></p>'
        )

    return "\n".join(
        [
            "<!doctype html>",
            "<html>",
            "<head>",
            '<meta charset="utf-8">',
            "<title>Final Export Review Page</title>",
            "<style>",
            "body { font-family: Arial, sans-serif; margin: 24px; background: #f6f7f9; color: #111; }",
            "h1 { margin-bottom: 8px; }",
            ".bundle { background: #fff; padding: 12px 16px; border-radius: 12px; }",
            ".grid { display: grid; gap: 16px; }",
            ".card { background: #fff; border-radius: 16px; padding: 16px; box-shadow: 0 1px 6px rgba(0,0,0,0.08); }",
            "code { background: #f0f2f5; padding: 2px 6px; border-radius: 6px; }",
            "p { margin: 8px 0; }",
            "</style>",
            "</head>",
            "<body>",
            "<h1>Final Export Review</h1>",
            "<p>Selected shorts listed in ranked order for quick preview and export.</p>",
            bundle_block,
            '<div class="grid">',
            *cards,
            "</div>",
            "</body>",
            "</html>",
        ]
    )
