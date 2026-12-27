import os
# Create a temp test image
os.system('ffmpeg -y -ss 5 -i input/match.mp4 -frames:v 1 -q:v 2 "%TEMP%\tess_test_frame.jpg" -loglevel error')
os.system('set "TESSDATA_PREFIX=C:\\PROGRA~1\\TESSER~1\\tessdata" && "C:\\PROGRA~1\\TESSER~1\\TESSER~1.EXE" "%TEMP%\\tess_test_frame.jpg" stdout --psm 6')
os.system('del "%TEMP%\\tess_test_frame.jpg"')
