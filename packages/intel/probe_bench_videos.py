import cv2
import os
from pathlib import Path

videos = [
    r"c:\Users\mican\Documents\OmegaClips\input\Sporting.mp4",
    r"C:\Users\mican\Downloads\AFC Bournemouth vs Manchester United.mp4",
    r"C:\Users\mican\Downloads\Arsenal_vs_Bayer_Leverkusen__Ext.mp4",
    r"C:\Users\mican\Downloads\Chelsea_vs_PSG__Exten.mp4",
    r"C:\Users\mican\Downloads\Everton_v_Chelsea_PRE.mp4",
    r"C:\Users\mican\Downloads\real_city.mp4"
]

output_dir = Path("c:/Users/mican/Documents/OmegaClips/bench_probe")
output_dir.mkdir(exist_ok=True)

for i, v_path in enumerate(videos):
    if not os.path.exists(v_path):
        print(f"MISSING: {v_path}")
        continue
    
    cap = cv2.VideoCapture(v_path)
    if not cap.isOpened():
        print(f"FAILED TO OPEN: {v_path}")
        continue
    
    # Extract frames at 10s, 60s, 120s
    for t in [10, 60, 120]:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ret, frame = cap.read()
        if ret:
            f_name = f"probe_{i}_{t}s.jpg"
            cv2.imwrite(str(output_dir / f_name), frame)
            # print(f"Saved {f_name}")
    cap.release()
print("PROBE_DONE")
