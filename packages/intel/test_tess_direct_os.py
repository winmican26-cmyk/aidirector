import os, tempfile, numpy as np, ctypes

work_dir = os.path.join(tempfile.gettempdir(), "ocr_work2")
os.makedirs(work_dir, exist_ok=True)

# Create test image
img = np.ones((100, 300, 3), dtype=np.uint8) * 255
raw_path = os.path.join(work_dir, "t2.raw")
png_path = os.path.join(work_dir, "t2.png")
out_path = os.path.join(work_dir, "t2_out")

with open(raw_path, "wb") as f:
    f.write(img.tobytes())

rc = os.system(f'ffmpeg -y -f rawvideo -pix_fmt bgr24 -s 300x100 -i "{raw_path}" -frames:v 1 "{png_path}" -loglevel error >nul 2>&1')
print(f"ffmpeg rc={rc}, png_exists={os.path.exists(png_path)}")

# Get short paths
def short(p):
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.kernel32.GetShortPathNameW(p, buf, 260)
    return buf.value or p

tess = short(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
tessdata = short(r"C:\Program Files\Tesseract-OCR\tessdata")
png_s = short(png_path)
out_s = short(out_path)

print(f"tess: {tess}")
print(f"png: {png_s}")
print(f"out: {out_s}")

# Direct os.system with TESSDATA_PREFIX set inline
cmd = f'set "TESSDATA_PREFIX={tessdata}" && "{tess}" "{png_s}" "{out_s}" --psm 6 --oem 3 tsv >nul 2>&1'
print(f"cmd: {cmd[:200]}")
rc = os.system(cmd)
print(f"tesseract rc={rc}")

for ext in [".tsv", ".txt"]:
    p = out_path + ext
    if os.path.exists(p):
        content = open(p, encoding='utf-8', errors='replace').read()
        print(f"  {ext}: {content[:200]}")
    else:
        print(f"  {ext}: NOT FOUND")

# Cleanup
for p in [raw_path, png_path, out_path + ".tsv", out_path + ".txt"]:
    if os.path.exists(p):
        try:
            os.remove(p)
        except:
            pass

print("\nDone!")
