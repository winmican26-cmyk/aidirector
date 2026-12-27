import cv2
import os
from football_pipeline.scoreboard import ScoreboardReader
from football_pipeline.ocr_backends import TesseractOCREngine

engine = TesseractOCREngine()
roi = [38, 40, 418, 85]
reader = ScoreboardReader(engine, roi)

cap = cv2.VideoCapture(r'c:\Users\mican\Documents\OmegaClips\input\Sporting.mp4')
cap.set(cv2.CAP_PROP_POS_MSEC, 120000)
ret, frame = cap.read()
if ret:
    crop = frame[roi[1]:roi[3], roi[0]:roi[2]]
    cv2.imwrite("debug_crop_sport.jpg", crop)
    state, debug = reader.read(frame, 120.0, segmentation_template="left_mid_right")
    print(f"Valid: {state.parse_valid}")
    print(f"Stats: {state.home_score}-{state.away_score}")
    print(f"Raw Text: {debug.raw_text}")
cap.release()
