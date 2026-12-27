import cv2
from football_pipeline.scoreboard import ScoreboardReader
from football_pipeline.ocr_backends import TesseractOCREngine

engine = TesseractOCREngine()
reader = ScoreboardReader(engine, [38, 40, 418, 85])

cap = cv2.VideoCapture(r'c:\Users\mican\Documents\OmegaClips\input\Sporting.mp4')
cap.set(cv2.CAP_PROP_POS_MSEC, 120000)
ret, frame = cap.read()
if ret:
    state, debug = reader.read(frame, 120.0, segmentation_template="left_mid_right")
    print(f"Valid: {state.parse_valid}")
    print(f"Home: {state.home_score}, Away: {state.away_score}")
    print(f"Raw Text: {debug.raw_text}")
    print(f"Clean Text: {debug.cleaned_text}")
cap.release()
