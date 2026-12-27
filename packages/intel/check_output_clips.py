"""Check output clips for any scoreboard text."""
import os
import subprocess

clips = sorted([f for f in os.listdir('output') if f.endswith('.mp4')])[:5]
for c in clips:
    path = f'output/{c}'
    os.system(f'ffmpeg -y -ss 0 -i "{path}" -frames:v 1 -q:v 2 check_clip.jpg -loglevel error')
    if os.path.exists('check_clip.jpg'):
        os.system('run_tess.bat check_clip.jpg stdout --psm 3 > check_clip.txt 2>&1')
        text = open('check_clip.txt', encoding='utf-8', errors='replace').read()
        meaningful = [l.strip() for l in text.split('\n')
                      if l.strip() and not l.startswith('Estimating')
                      and not l.startswith('Detected')]
        has_score = any('-' in l or ':' in l for l in meaningful if any(c.isdigit() for c in l))
        print(f"{c}: {'SCORE-LIKE' if has_score else 'no scoreboard'} - {' | '.join(meaningful[:3])}")
        os.remove('check_clip.jpg')
        os.remove('check_clip.txt')

print("\nDone!")
