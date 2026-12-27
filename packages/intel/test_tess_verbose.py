import os, ctypes, tempfile
work_dir = os.path.join(tempfile.gettempdir(), "ocr_work")

tess_exe = r"C:\PROGRA~1\TESSER~1\TESSER~1.EXE"
tessdata = r"C:\PROGRA~1\TESSER~1\tessdata"
png_file = os.path.join(work_dir, "test2.png")

# Create a white image PNG via ffmpeg
os.system(f'ffmpeg -y -f rawvideo -pix_fmt rgb24 -s 300x100 -i NUL -frames:v 1 "{png_file}" -loglevel error')
# Actually just use a pre-existing file
os.system(f'ffmpeg -y -ss 5 -i input/match.mp4 -frames:v 1 -q:v 2 "{png_file}" -loglevel error')

print(f"PNG exists: {os.path.exists(png_file)}, size: {os.path.getsize(png_file) if os.path.exists(png_file) else 0}")

# Run Tesseract directly with verbose output
buf = ctypes.create_unicode_buffer(260)
ctypes.windll.kernel32.GetShortPathNameW(png_file, buf, 260)
short_png = buf.value or png_file
print(f"Short PNG: {short_png}")

# Direct command without redirection
os.system(f'set "TESSDATA_PREFIX={tessdata}" && "{tess_exe}" "{short_png}" stdout --psm 6')

# Cleanup
if os.path.exists(png_file): os.remove(png_file)
