"""Debug Tesseract temp file pipeline."""
import os
import tempfile
import numpy as np

tmp_dir = tempfile.gettempdir()
uid = f"{os.getpid()}_debug"

# Create a test image
img = np.ones((100, 300, 3), dtype=np.uint8) * 255
# Make it BGR
img_bgr = img[:, :, ::-1].copy() if len(img.shape) == 3 else img

raw_path = os.path.join(tmp_dir, f"_tess_raw_{uid}.raw")
png_path = os.path.join(tmp_dir, f"_tess_img_{uid}.png")
out_path = os.path.join(tmp_dir, f"_tess_out_{uid}")
bat_path = os.path.join(tmp_dir, f"_tess_bat_{uid}.bat")

# Write raw bytes
print(f"Writing raw: {raw_path} ({len(img_bgr.tobytes())} bytes)")
with open(raw_path, "wb") as f:
    f.write(img_bgr.tobytes())

# Convert to PNG via ffmpeg
print(f"Converting to PNG: {png_path}")
rc = os.system(
    f'ffmpeg -y -f rawvideo -pix_fmt bgr24 -s 300x100 '
    f'-i "{raw_path}" -frames:v 1 "{png_path}" -loglevel error >nul 2>&1'
)
print(f"ffmpeg rc={rc}, exists={os.path.exists(png_path)}")
if os.path.exists(png_path):
    print(f"  PNG size: {os.path.getsize(png_path)}")

# Create batch wrapper
tess_exe = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
# Try GetShortPathName
import ctypes
buf = ctypes.create_unicode_buffer(260)
ctypes.windll.kernel32.GetShortPathNameW(tess_exe, buf, 260)
short_tess = buf.value or tess_exe
print(f"Tesseract short path: {short_tess}")

with open(bat_path, "w") as f:
    f.write(f'@echo off\n"{short_tess}" %*\n')

print(f"Batch: {bat_path}")

# Run Tesseract
config = "--psm 6 --oem 3 tsv"
short_png = png_path  # temp dir path should be short enough
cmd = f'"{bat_path}" "{short_png}" "{out_path}" {config} >nul 2>&1'
print(f"Command: {cmd}")
rc = os.system(cmd)
print(f"Tesseract rc={rc}")

# Check outputs
for ext in [".tsv", ".txt"]:
    p = out_path + ext
    if os.path.exists(p):
        content = open(p, encoding='utf-8', errors='replace').read()
        print(f"  {ext}: {content[:200]}")
    else:
        print(f"  {ext}: NOT FOUND")

# Also try direct Tesseract on the PNG
direct_cmd = f'"{short_tess}" "{short_png}" stdout --psm 6'
direct_rc = os.system(f'{direct_cmd} > direct_out.txt 2>&1')
print(f"\nDirect Tesseract rc={direct_rc}")
if os.path.exists('direct_out.txt'):
    content = open('direct_out.txt', encoding='utf-8', errors='replace').read()
    print(f"Direct output: {content[:200]}")
    os.remove('direct_out.txt')

# Cleanup
for p in [raw_path, png_path, out_path + ".tsv", out_path + ".txt", bat_path]:
    if os.path.exists(p):
        try:
            os.remove(p)
        except OSError:
            pass

print("\nDone!")
