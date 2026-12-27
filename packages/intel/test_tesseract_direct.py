"""Test Tesseract OCR on a numpy array via the full pipeline."""
import os
import tempfile
import numpy as np

# Create a simple test image (white rectangle with black text area)
img = np.ones((100, 300, 3), dtype=np.uint8) * 255
# Add black text area
img[30:70, 50:250, :] = 0

from football_pipeline.ocr_backends import TesseractOCREngine
t = TesseractOCREngine()
print(f"Binary: {t.binary_path}")
print(f"Available: {t.is_available}")

# Test direct read
result = t.read_text(img)
print(f"Text: '{result.raw_text}'")
print(f"Confidence: {result.confidence}")
print(f"Warnings: {result.warnings}")
print(f"Binary: {result.binary_path}")

# Also test with a pre-existing image file
os.system('ffmpeg -y -ss 5 -i input/match.mp4 -frames:v 1 -q:v 2 test_ocr_direct.jpg -loglevel error')
if os.path.exists('test_ocr_direct.jpg'):
    print(f"\nTesting on real frame: test_ocr_direct.jpg ({os.path.getsize('test_ocr_direct.jpg')} bytes)")
    # Crop top region
    os.system('ffmpeg -y -i test_ocr_direct.jpg -vf "crop=1280:100:0:0" -q:v 2 test_ocr_crop.jpg -loglevel error')
    if os.path.exists('test_ocr_crop.jpg'):
        # Read with cv2 and pass to Tesseract
        import cv2
        crop = cv2.imread('test_ocr_crop.jpg')
        if crop is not None:
            result2 = t.read_text(crop)
            print(f"Text from real frame: '{result2.raw_text[:200]}'")
            print(f"Confidence: {result2.confidence}")
            print(f"Warnings: {result2.warnings}")
        else:
            print("cv2.imread failed")
    os.remove('test_ocr_crop.jpg')
    os.remove('test_ocr_direct.jpg')

print("\nDone!")
