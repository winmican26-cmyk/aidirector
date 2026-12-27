import cv2
import os
from pathlib import Path

videos = [
    (r"c:\Users\mican\Documents\OmegaClips\input\Sporting.mp4", [10, 60, 120, 130, 140, 180, 240]),
    (r"C:\Users\mican\Downloads\AFC Bournemouth vs Manchester United.mp4", [10, 60, 120, 300, 600, 900]),
    (r"C:\Users\mican\Downloads\Arsenal_vs_Bayer_Leverkusen__Ext.mp4", [10, 60, 120, 300, 600, 900]),
    (r"C:\Users\mican\Downloads\Chelsea_vs_PSG__Exten.mp4", [10, 60, 120, 300, 600, 900, 1200]),
    (r"C:\Users\mican\Downloads\Everton_v_Chelsea_PRE.mp4", [10, 60, 120, 300, 600, 900]),
    (r"C:\Users\mican\Downloads\real_city.mp4", [10, 60, 120, 300, 600, 900])
]

output_dir = Path("bench_search")
output_dir.mkdir(exist_ok=True)

for i, (v_path, times) in enumerate(videos):
    if not os.path.exists(v_path): continue
    cap = cv2.VideoCapture(v_path)
    if not cap.isOpened(): continue
    for t in times:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ret, frame = cap.read()
        if ret:
            # Crop top-left 400x200
            crop = frame[0:200, 0:600]
            cv2.imwrite(str(output_dir / f"match_{i}_t{t}.jpg"), crop)
    cap.release()
print("SEARCH_DONE")
