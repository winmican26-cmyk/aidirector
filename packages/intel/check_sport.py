import os
os.system('ffmpeg -y -ss 120 -i input/match.mp4 -frames:v 1 -q:v 2 check_sport.jpg -loglevel error')
os.system('run_tess.bat check_sport.jpg stdout --psm 3 > sport.txt 2>&1')
text = open('sport.txt', encoding='utf-8', errors='replace').read()
print(text[:800])
os.remove('check_sport.jpg')
os.remove('sport.txt')
