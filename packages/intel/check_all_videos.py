"""Check all video files for actual football broadcast content with scoreboard."""
import os
import subprocess

videos = [
    'input/match.mp4',
    'output_shorts/short_001_35s.mp4',
    'output_shorts/short_002_259s.mp4',
    'output_shorts/short_003_613s.mp4',
]

for v in videos:
    if not os.path.exists(v):
        print(f"\n{v}: NOT FOUND")
        continue
    
    # Get video info
    result = subprocess.run(
        ['ffmpeg', '-i', v, '-hide_banner'],
        capture_output=True, text=True, timeout=10
    )
    info = result.stderr
    lines = info.split('\n')
    dur = ''
    res = ''
    for l in lines:
        if 'Duration:' in l: dur = l.strip()
        if 'Video:' in l: res = l.strip()
    
    print(f"\n{v}:")
    print(f"  {dur}")
    print(f"  {res[:100]}")
    
    # Extract frame at 5s and OCR the full frame
    ts = 5
    os.system(f'ffmpeg -y -ss {ts} -i "{v}" -frames:v 1 -q:v 2 check_v.jpg -loglevel error')
    if os.path.exists('check_v.jpg'):
        os.system('run_tess.bat check_v.jpg stdout --psm 3 > check_v.txt 2>&1')
        text = open('check_v.txt', encoding='utf-8', errors='replace').read()
        meaningful = [l.strip() for l in text.split('\n') 
                      if l.strip() and not l.startswith('Estimating') 
                      and not l.startswith('Detected')]
        print(f"  OCR text (5s): {' | '.join(meaningful[:5])}")
        os.remove('check_v.jpg')
        os.remove('check_v.txt')
    else:
        print(f"  Frame extraction failed")

print("\nDone!")
