"""Scan multiple timestamps and regions to find the CBS scoreboard."""
import os
import json

TIMESTAMPS = [10, 30, 60, 120, 180, 240, 300, 420, 480, 540]
ROIS = [
    # (label, crop_cmd)
    ("full_top_120", 'crop=1280:120:0:0'),
    ("full_top_80", 'crop=1280:80:0:0'),
    ("full_top_60", 'crop=1280:60:0:0'),
    ("full_top_40", 'crop=1280:40:0:0'),
    ("left_300x80_y5", 'crop=300:80:5:5'),
    ("left_400x80_y5", 'crop=400:80:5:5'),
    ("left_300x60_y10", 'crop=300:60:5:10'),
    ("left_200x60_y10", 'crop=200:60:5:10'),
    ("center_400x80_y5", 'crop=400:80:440:5'),
    ("center_300x60_y10", 'crop=300:60:490:10'),
    ("right_300x80_y5", 'crop=300:80:970:5'),
    ("right_400x80_y5", 'crop=400:80:870:5'),
    ("right_300x60_y10", 'crop=300:60:970:10'),
]

from football_pipeline.scoreboard import normalize_ocr_text, parse_score

all_results = {}
frame_saved = {}

for ts in TIMESTAMPS:
    print(f"\n=== Timestamp: {ts}s ===")
    ts_results = {}
    
    # Extract frame once
    frame_path = f'frame_ts{ts}.jpg'
    rc = os.system(f'ffmpeg -y -ss {ts} -i input/match.mp4 -frames:v 1 -q:v 2 {frame_path} -loglevel error')
    if rc != 0:
        print(f"  Frame extraction failed (rc={rc})")
        continue
    frame_saved[ts] = frame_path
    
    for label, crop_cmd in ROIS:
        crop_path = f'roi_crop.jpg'
        rc = os.system(f'ffmpeg -y -i {frame_path} -vf "{crop_cmd}" -q:v 2 {crop_path} -loglevel error')
        if rc != 0:
            continue
        
        # Run Tesseract with multiple PSM modes
        for psm in [6, 7, 11, 13]:
            txt_path = f'ocr_out.txt'
            os.system(f'run_tess.bat {crop_path} stdout --psm {psm} > {txt_path} 2>&1')
            text = open(txt_path).read() if os.path.exists(txt_path) else ""
            text = text.strip()
            if not text:
                continue
            norm = normalize_ocr_text(text)
            h, a, c = parse_score(norm)
            
            key = f"{ts}s_{label}_psm{psm}"
            entry = {
                'timestamp': ts,
                'roi': label,
                'psm': psm,
                'text': text[:150],
                'normalized': norm[:150],
                'home': h,
                'away': a,
                'conf': c,
            }
            ts_results[key] = entry
            all_results[key] = entry
            
            if h is not None and a is not None and c >= 0.4:
                print(f"  *** SCORE FOUND: {key} -> {h}-{a} (conf={c:.2f}) text={repr(text[:80])}")
    
    # Show best non-score results
    non_score = [(k, v) for k, v in ts_results.items() if v.get('home') is None]
    non_score.sort(key=lambda x: len(x[1].get('text', '')), reverse=True)
    print(f"  Best text reads ({len(non_score)} attempts):")
    for k, v in non_score[:5]:
        print(f"    {k}: {repr(v['text'][:80])}")

# Find all score parses
scores_found = [(k, v) for k, v in all_results.items() 
                if v.get('home') is not None and v.get('away') is not None]
if scores_found:
    print(f"\n\n*** ALL SCORE PAIRS FOUND ***")
    for k, v in scores_found:
        print(f"  {k}: {v['home']}-{v['away']} (conf={v['conf']:.2f}) text={repr(v['text'][:80])}")
else:
    print(f"\n\n*** NO SCORE PAIRS FOUND in {len(all_results)} attempts ***")
    # Show all text that contains digits
    digit_reads = [(k, v) for k, v in all_results.items() if any(c.isdigit() for c in v.get('text', ''))]
    print(f"  Reads containing digits ({len(digit_reads)}):")
    for k, v in sorted(digit_reads, key=lambda x: x[1].get('conf', 0), reverse=True)[:20]:
        print(f"    {k}: conf={v['conf']:.2f} text={repr(v['text'][:100])}")

# Save all results
open('scan_results.json', 'w').write(json.dumps(all_results, indent=2))
print(f"\nFull results saved to scan_results.json")

# Cleanup
for p in list(frame_saved.values()) + ['roi_crop.jpg', 'ocr_out.txt']:
    if os.path.exists(p): os.remove(p)

print("\nDone!")
