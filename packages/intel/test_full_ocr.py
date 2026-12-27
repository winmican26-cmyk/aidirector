"""Test full Tesseract OCR pipeline from Python file."""
import os
import json

# Step 1: Extract frame from match video
print("Step 1: Extracting frame at 180s...")
rc = os.system('ffmpeg -y -ss 180 -i input/match.mp4 -frames:v 1 -q:v 2 frame180.jpg -loglevel error')
print(f"  ffmpeg rc={rc}, exists={os.path.exists('frame180.jpg')}")

# Step 2: Crop top region (full width)
print("Step 2: Cropping top region...")
rc = os.system('ffmpeg -y -i frame180.jpg -vf "crop=1280:100:0:0" -q:v 2 frame180_top.jpg -loglevel error')
print(f"  crop rc={rc}, exists={os.path.exists('frame180_top.jpg')}")

# Step 3: Run Tesseract
print("Step 3: Running Tesseract...")
rc = os.system('run_tess.bat frame180_top.jpg stdout --psm 6 > tess180.txt 2>&1')
print(f"  tesseract rc={rc}")
text = open('tess180.txt').read() if os.path.exists('tess180.txt') else ""
print(f"  OCR text: {repr(text[:200])}")

# Step 4: Parse for scores
print("Step 4: Parsing for scores...")
from football_pipeline.scoreboard import normalize_ocr_text, parse_score
normalized = normalize_ocr_text(text)
home, away, conf = parse_score(normalized)
print(f"  Normalized: {repr(normalized[:100])}")
print(f"  Parsed: home={home}, away={away}, conf={conf}")

# Step 5: Try multiple ROIs to find scoreboard
print("\nStep 5: Testing multiple ROIs...")
results = {}
for label, crop_cmd in [
    ("top100", 'crop=1280:100:0:0'),
    ("top60", 'crop=1280:60:0:0'),
    ("top40", 'crop=1280:40:0:0'),
    ("left250x80", 'crop=250:80:10:5'),
    ("center300x80", 'crop=300:80:490:5'),
    ("right250x80", 'crop=250:80:1020:5'),
]:
    rc = os.system(f'ffmpeg -y -i frame180.jpg -vf "{crop_cmd}" -q:v 2 roi_test.jpg -loglevel error')
    if rc == 0:
        rc2 = os.system('run_tess.bat roi_test.jpg stdout --psm 6 > roi_test.txt 2>&1')
        roi_text = open('roi_test.txt').read() if os.path.exists('roi_test.txt') else ""
        norm = normalize_ocr_text(roi_text)
        h, a, c = parse_score(norm)
        results[label] = {
            'text': roi_text.strip()[:100],
            'normalized': norm[:100],
            'home': h, 'away': a, 'conf': c,
        }
        print(f"  {label}: text={repr(roi_text.strip()[:60])} score={h}-{a} conf={c}")
    else:
        results[label] = {'text': '', 'error': f'ffmpeg rc={rc}'}
        print(f"  {label}: ffmpeg failed (rc={rc})")
    for p in ['roi_test.jpg', 'roi_test.txt']:
        if os.path.exists(p): os.remove(p)

# Find best result (one with valid score parse)
best = None
for label, r in results.items():
    if r.get('home') is not None and r.get('away') is not None and r.get('conf', 0) >= 0.4:
        best = (label, r)
        break

if best:
    print(f"\n*** FOUND VALID SCORE: {best[0]} -> {best[1]['home']}-{best[1]['away']} (conf={best[1]['conf']})")
else:
    print("\n*** No valid score pair found. Best candidates:")
    for label, r in sorted(results.items(), key=lambda x: x[1].get('conf', 0), reverse=True):
        if r.get('home') is not None or r.get('away') is not None:
            print(f"  {label}: {r.get('home')}-{r.get('away')} (conf={r.get('conf', 0)}) text={repr(r.get('text', '')[:60])}")

# Save results
open('roi_test_results.json', 'w').write(json.dumps(results, indent=2))
print(f"\nResults saved to roi_test_results.json")

# Cleanup
for p in ['frame180.jpg', 'frame180_top.jpg', 'tess180.txt']:
    if os.path.exists(p): os.remove(p)

print("\nDone!")
