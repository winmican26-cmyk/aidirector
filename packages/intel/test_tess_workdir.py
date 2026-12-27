import os, tempfile, numpy as np, ctypes

work_dir = os.path.join(tempfile.gettempdir(), "ocr_work")
os.makedirs(work_dir, exist_ok=True)
print(f"work_dir: {work_dir}")

# Create a test image
img = np.ones((100, 300, 3), dtype=np.uint8) * 255
raw_path = os.path.join(work_dir, "test.raw")
png_path = os.path.join(work_dir, "test.png")
out_path = os.path.join(work_dir, "test_out")

# Write raw
with open(raw_path, "wb") as f:
    f.write(img.tobytes())

# Convert via ffmpeg
rc = os.system(f'ffmpeg -y -f rawvideo -pix_fmt bgr24 -s 300x100 -i "{raw_path}" -frames:v 1 "{png_path}" -loglevel error >nul 2>&1')
print(f"ffmpeg rc={rc}, png_exists={os.path.exists(png_path)}")

# Get short paths
buf = ctypes.create_unicode_buffer(260)
ctypes.windll.kernel32.GetShortPathNameW(png_path, buf, 260)
short_png = buf.value or png_path
print(f"short_png: {short_png}")

# Tesseract paths
tess_exe = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
tessdata = r"C:\Program Files\Tesseract-OCR\tessdata"
buf2 = ctypes.create_unicode_buffer(260)
ctypes.windll.kernel32.GetShortPathNameW(tess_exe, buf2, 260)
short_tess = buf2.value or tess_exe
buf3 = ctypes.create_unicode_buffer(260)
ctypes.windll.kernel32.GetShortPathNameW(tessdata, buf3, 260)
short_tessdata = buf3.value or tessdata
print(f"short_tess: {short_tess}")
print(f"short_tessdata: {short_tessdata}")

# Create batch
bat_path = os.path.join(work_dir, "run_test.bat")
with open(bat_path, "w") as f:
    f.write(f'@echo off\n')
    f.write(f'set "TESSDATA_PREFIX={short_tessdata}"\n')
    f.write(f'"{short_tess}" %*\n')

# Run Tesseract
config = "--psm 6 --oem 3 tsv"
cmd = f'"{bat_path}" "{short_png}" "{out_path}" {config} >nul 2>&1'
print(f"cmd: {cmd}")
rc = os.system(cmd)
print(f"tesseract rc={rc}")

# Check outputs
for ext in [".tsv", ".txt"]:
    p = out_path + ext
    if os.path.exists(p):
        content = open(p, encoding='utf-8', errors='replace').read()
        print(f"  {ext}: {content[:200]}")
    else:
        print(f"  {ext}: NOT FOUND")

# Cleanup
for p in [raw_path, png_path, out_path + ".tsv", out_path + ".txt", bat_path]:
    if os.path.exists(p):
        try:
            os.remove(p)
        except:
            pass

print("\nDone!")
