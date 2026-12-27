"""Check what sport this broadcast actually is."""
import os

for ts in [5, 30, 60, 120, 200, 300, 400, 500, 580]:
    os.system(f'ffmpeg -y -ss {ts} -i input/match.mp4 -frames:v 1 -q:v 2 check_{ts}.jpg -loglevel error')
    os.system(f'run_tess.bat check_{ts}.jpg stdout --psm 3 > check_{ts}.txt 2>&1')
    text = open(f'check_{ts}.txt', encoding='utf-8', errors='replace').read()
    print(f"\n=== {ts}s ===")
    # Show first 300 chars of meaningful text
    lines = [l.strip() for l in text.split('\n') if l.strip() and not l.startswith('Estimating') and not l.startswith('Detected')]
    print(' | '.join(lines[:10]))
    os.remove(f'check_{ts}.jpg')
    os.remove(f'check_{ts}.txt')

print("\nDone!")
