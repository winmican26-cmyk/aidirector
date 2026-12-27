from __future__ import annotations

import argparse
import json
import subprocess
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import tkinter as tk
    from tkinter import messagebox, ttk
except Exception:  # pragma: no cover
    tk = None
    ttk = None
    messagebox = None


def format_time_label(value: float) -> str:
    rounded = int(round(value))
    return str(rounded)


def candidate_label(candidate: dict) -> str:
    event = candidate["event"]
    return (
        f"[{candidate['rank']}] "
        f"{format_time_label(event['t_start'])}\u2013{format_time_label(event['t_end'])} "
        f"(peak {format_time_label(event['t_peak'])})"
    )


def sanitize_name(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in value)


def load_ranked_reports(report_dir: str | Path) -> List[dict]:
    report_dir = Path(report_dir)
    rows = []
    for path in sorted(report_dir.glob("ranked_report_*.json")):
        rows.append(json.loads(path.read_text(encoding="utf-8")))
    return rows


def resolve_ffmpeg() -> str:
    candidates = [
        Path(r"C:\Users\mican\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.0.1-full_build\bin\ffmpeg.exe"),
        Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
        Path(r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return "ffmpeg"


def create_preview_page(video_path: str, start: float, output_dir: str | Path = "output") -> Path:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    video_uri = Path(video_path).resolve().as_uri()
    html = f"""<!doctype html>
<html>
<head><meta charset="utf-8"><title>Candidate Preview</title></head>
<body style="margin:0;background:#111;color:#eee;font-family:Segoe UI,sans-serif;">
<div style="padding:12px;">Preview start: {start:.3f}s</div>
<video id="player" controls autoplay style="width:100%;height:auto;" src="{video_uri}"></video>
<script>
const player = document.getElementById("player");
player.addEventListener("loadedmetadata", () => {{
  player.currentTime = {start:.3f};
  player.play().catch(() => {{}});
}});
</script>
</body>
</html>
"""
    preview_path = output_dir / "candidate_preview.html"
    preview_path.write_text(html, encoding="utf-8")
    return preview_path


def preview_candidate(video_path: str, start: float, output_dir: str | Path = "output", open_browser: bool = True) -> Path:
    preview_path = create_preview_page(video_path, start, output_dir=output_dir)
    if open_browser:
        webbrowser.open(preview_path.resolve().as_uri())
    return preview_path


def extract_clip(video_path: str, start: float, end: float, output_dir: str | Path = "output") -> Path:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    video_name = sanitize_name(Path(video_path).stem)
    out_path = output_dir / f"{video_name}_{int(round(start))}_{int(round(end))}.mp4"
    ffmpeg = resolve_ffmpeg()
    cmd = [
        ffmpeg,
        "-y",
        "-ss",
        str(start),
        "-to",
        str(end),
        "-i",
        video_path,
        "-c",
        "copy",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    append_extraction_log(output_dir / "extracted_clips_log.jsonl", video_path, start, end, out_path)
    return out_path


def append_extraction_log(log_path: Path, video_path: str, start: float, end: float, clip_path: Path) -> None:
    record = {
        "video_path": video_path,
        "t_start": start,
        "t_end": end,
        "clip_path": str(clip_path),
        "created_at": datetime.utcnow().isoformat() + "Z",
    }
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


class ReviewPanelApp:
    def __init__(self, report_dir: str | Path, output_dir: str | Path = "output") -> None:
        if tk is None or ttk is None:
            raise RuntimeError("tkinter is not available in this Python environment")

        self.report_dir = Path(report_dir)
        self.output_dir = Path(output_dir)
        self.rows = load_ranked_reports(self.report_dir)
        self.current_asset: Optional[dict] = None
        self.current_candidate: Optional[dict] = None

        self.root = tk.Tk()
        self.root.title("Highlight Candidate Review")
        self.root.geometry("980x520")

        self.asset_list = tk.Listbox(self.root, exportselection=False, width=44)
        self.asset_list.grid(row=0, column=0, rowspan=4, sticky="nsew", padx=10, pady=10)
        self.asset_list.bind("<<ListboxSelect>>", self.on_asset_select)

        self.candidate_list = tk.Listbox(self.root, exportselection=False, width=36)
        self.candidate_list.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=10, pady=10)
        self.candidate_list.bind("<<ListboxSelect>>", self.on_candidate_select)

        self.details = tk.Text(self.root, width=54, height=18)
        self.details.grid(row=0, column=2, rowspan=2, sticky="nsew", padx=10, pady=10)

        self.preview_button = ttk.Button(self.root, text="Preview", command=self.handle_preview)
        self.preview_button.grid(row=2, column=1, sticky="ew", padx=10, pady=6)

        self.extract_button = ttk.Button(self.root, text="Extract Clip", command=self.handle_extract)
        self.extract_button.grid(row=3, column=1, sticky="ew", padx=10, pady=6)

        self.status = tk.StringVar(value="Ready")
        self.status_label = ttk.Label(self.root, textvariable=self.status)
        self.status_label.grid(row=3, column=2, sticky="w", padx=10, pady=6)

        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_columnconfigure(1, weight=1)
        self.root.grid_columnconfigure(2, weight=2)
        self.root.grid_rowconfigure(0, weight=1)

        for row in self.rows:
            self.asset_list.insert(tk.END, Path(row["video_path"]).name)

    def run(self) -> None:
        self.root.mainloop()

    def on_asset_select(self, _event=None) -> None:
        selection = self.asset_list.curselection()
        if not selection:
            return
        self.current_asset = self.rows[selection[0]]
        self.current_candidate = None
        self.candidate_list.delete(0, tk.END)
        self.details.delete("1.0", tk.END)

        for candidate in self.current_asset["top_candidates"]:
            self.candidate_list.insert(tk.END, candidate_label(candidate))

        self.status.set(f"Loaded {Path(self.current_asset['video_path']).name}")

    def on_candidate_select(self, _event=None) -> None:
        if not self.current_asset:
            return
        selection = self.candidate_list.curselection()
        if not selection:
            return
        self.current_candidate = self.current_asset["top_candidates"][selection[0]]
        self.render_candidate_details()

    def render_candidate_details(self) -> None:
        if not self.current_candidate:
            return
        event = self.current_candidate["event"]
        components = self.current_candidate["component_scores"]
        lines = [
            candidate_label(self.current_candidate),
            f"Rank score: {self.current_candidate['rank_score']}",
            f"Video: {self.current_asset['video_path']}",
            f"Start: {event['t_start']}",
            f"End: {event['t_end']}",
            f"Peak: {event['t_peak']}",
            "",
            "Component scores:",
        ]
        for key, value in components.items():
            lines.append(f"- {key}: {value}")

        self.details.delete("1.0", tk.END)
        self.details.insert("1.0", "\n".join(lines))

    def handle_preview(self) -> None:
        if not self.current_asset or not self.current_candidate:
            return
        event = self.current_candidate["event"]
        preview_path = preview_candidate(
            self.current_asset["video_path"],
            event["t_start"],
            output_dir=self.output_dir,
            open_browser=True,
        )
        self.status.set(f"Preview opened: {preview_path}")

    def handle_extract(self) -> None:
        if not self.current_asset or not self.current_candidate:
            return
        event = self.current_candidate["event"]
        try:
            clip_path = extract_clip(
                self.current_asset["video_path"],
                event["t_start"],
                event["t_end"],
                output_dir=self.output_dir,
            )
        except Exception as exc:
            self.status.set(f"Extract failed: {type(exc).__name__}")
            if messagebox is not None:
                messagebox.showerror("Extract failed", str(exc))
            return

        self.status.set(f"Extracted: {clip_path}")
        if messagebox is not None:
            messagebox.showinfo("Clip extracted", str(clip_path))


def run_demo(report_dir: str | Path, output_dir: str | Path, asset_index: int = 1, candidate_rank: int = 3) -> None:
    rows = load_ranked_reports(report_dir)
    asset = rows[asset_index]
    candidate = next(item for item in asset["top_candidates"] if item["rank"] == candidate_rank)
    event = candidate["event"]

    print("ASSET", Path(asset["video_path"]).name)
    print("CANDIDATE", candidate_label(candidate))
    preview_path = preview_candidate(asset["video_path"], event["t_start"], output_dir=output_dir, open_browser=False)
    print("PREVIEW_PAGE", preview_path)
    clip_path = extract_clip(asset["video_path"], event["t_start"], event["t_end"], output_dir=output_dir)
    print("EXTRACTED_CLIP", clip_path)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report-dir", default="artifacts/manual_review_ranker")
    parser.add_argument("--output-dir", default="output")
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args()

    if args.demo:
        run_demo(args.report_dir, args.output_dir)
        return

    app = ReviewPanelApp(args.report_dir, output_dir=args.output_dir)
    app.run()


if __name__ == "__main__":
    main()
