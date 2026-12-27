"""Deep scan of short_001_35s which showed player names (TARKOWSKI, PICKFOOTD)."""
import os

v = 'output_shorts/short_001_35s.mp4'
# Extract multiple frames
for ts in [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]:
    os.system(f'ffmpeg -y -ss {ts} -i "{v}" -frames:v 1 -q:v 2 s1_frame{ts}.jpg -loglevel error')
    # Full frame OCR
    os.system(f'run_tess.bat s1_frame{ts}.jpg stdout --psm 3 > s1_frame{ts}.txt 2>&1')
    text = open(f's1_frame{ts}.txt', encoding='utf-8', errors='replace').read()
    meaningful = [l.strip() for l in text.split('\n')
                  if l.strip() and not l.startswith('Estimating')
                  and not l.startswith('Detected')]
    # Check for score-like patterns
    has_score = any(('-' in l or ':' in l) and any(c.isdigit() for c in l)
                    for l in meaningful)
    has_team = any(t in ' '.join(meaningful).upper()
                   for t in ['ENGLAND', 'SPAIN', 'FRANCE', 'ITALY', 'GERMANY',
                             'REAL', 'BARCELONA', 'MANCHESTER', 'LIVERPOOL',
                             'ARSENAL', 'CHELSEA', 'BAYERN', 'PSG', 'JUVENTUS'])
    print(f"  {ts}s: score={has_score} team={has_team}")
    print(f"    {' | '.join(meaningful[:5])}")
    os.remove(f's1_frame{ts}.jpg')
    os.remove(f's1_frame{ts}.txt')

print("\nDone!")
