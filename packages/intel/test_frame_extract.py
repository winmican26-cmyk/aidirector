import os
rc = os.system('ffmpeg -y -ss 0 -i output/clip_1.mp4 -frames:v 1 -q:v 2 test_frame.jpg -loglevel error')
print(f'ffmpeg rc={rc}')
print(f'exists={os.path.exists("test_frame.jpg")}')
if os.path.exists("test_frame.jpg"):
    print(f'size={os.path.getsize("test_frame.jpg")}')
    os.remove("test_frame.jpg")
