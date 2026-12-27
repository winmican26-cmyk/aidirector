import os  
rc = os.system('ffmpeg -y -ss 0 -i output/clip_1.mp4 -frames:v 1 -q:v 2 test_ffmpeg_frame.jpg -loglevel error')  
print(f'rc={rc}')  
import os as o2  
print(f'exists={o2.path.exists(\"test_ffmpeg_frame.jpg\")}')  
