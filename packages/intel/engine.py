import os
import math
import random
from pathlib import Path
import subprocess

import cv2
import librosa
import numpy as np

from moviepy import (
    VideoFileClip,
    CompositeVideoClip,
    TextClip,
    ColorClip,
    vfx
)

# ============================================================
# STRICT CONFIG
# ============================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INPUT_DIR = os.path.join(BASE_DIR, "input")
OUTPUT_DIR = os.path.join(BASE_DIR, "output")

# Aliases to prevent server.py from breaking
INPUT_FOLDER = INPUT_DIR
OUTPUT_FOLDER = OUTPUT_DIR

MIN_CLIP_DURATION = 7.0
MAX_CLIP_DURATION = 12.0
TARGET_CLIPS_PER_VIDEO = 12
MAX_CLIPS_PER_VIDEO = 20

# Stronger Event Grouping + Duplicate Suppression
EVENT_MERGE_GAP = 22.0          
MAX_CLIPS_PER_EVENT = 1         
VISUAL_SIMILARITY_THRESHOLD = 0.90
MIN_GAP_BETWEEN_MOMENTS = 14.0

# Export format
EXPORT_W = 1080
EXPORT_H = 1920
EXPORT_FPS = 30

# Analysis settings
MOTION_SAMPLE_EVERY_N_FRAMES = 6
AUDIO_SR = 22050

# Burned text settings
HEADLINE_FONT = "Arial-Bold"
HEADLINE_FONT_SIZE = 74
HEADLINE_COLOR = "white"
HEADLINE_STROKE_COLOR = "black"
HEADLINE_STROKE_WIDTH = 3
HEADLINE_Y = 180

# Safer visual variation settings
ZOOM_MIN = 1.06
ZOOM_MAX = 1.14
PAN_RATIO = 0.06
SPEED_OPTIONS = [0.96, 1.0, 1.04]

# Reduce over-triggering on weak videos
MIN_FINAL_SCORE_TO_KEEP = 0.18

os.makedirs(INPUT_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)


# ============================================================
# CAPTION / TITLE BANK
# ============================================================
def get_caption_bank():
    return [
        "THIS CHANGED EVERYTHING",
        "NOBODY SAW THIS COMING",
        "THE STADIUM LOST IT",
        "THIS MOMENT BROKE THE MATCH",
        "YOU WON'T SEE THIS TWICE",
        "THE TURNING POINT",
        "PURE CHAOS",
        "FANS WENT WILD",
        "THIS WAS COLD",
        "ONE MOMENT. TOTAL MADNESS"
    ]


def get_caption_choices(k=5):
    bank = get_caption_bank()
    random.shuffle(bank)
    return bank[:k]


# ============================================================
# HELPERS
# ============================================================
def clamp(value, low, high):
    return max(low, min(high, value))


def safe_name(text):
    return "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in text)


def normalize_array(arr):
    arr = np.asarray(arr, dtype=np.float32)
    if len(arr) == 0:
        return arr
    mn = float(np.min(arr))
    mx = float(np.max(arr))
    if abs(mx - mn) < 1e-9:
        return np.zeros_like(arr)
    return (arr - mn) / (mx - mn)


# ============================================================
# VISUAL FINGERPRINTING
# ============================================================
def extract_visual_fingerprint(video_path, sample_frames=8):
    """
    Creates a lightweight fingerprint from evenly spaced grayscale thumbnails.
    """
    try:
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            return None

        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if frame_count <= 0:
            cap.release()
            return None

        indices = np.linspace(0, max(0, frame_count - 1), sample_frames).astype(int)
        thumbs = []

        for idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
            ret, frame = cap.read()
            if not ret or frame is None:
                continue

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            small = cv2.resize(gray, (32, 32))
            thumbs.append(small.flatten().astype(np.float32) / 255.0)

        cap.release()

        if not thumbs:
            return None

        fp = np.concatenate(thumbs)
        norm = np.linalg.norm(fp)
        if norm == 0:
            return fp
        return fp / norm

    except Exception:
        return None


def cosine_similarity(a, b):
    if a is None or b is None:
        return 0.0
    denom = (np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0:
        return 0.0
    return float(np.dot(a, b) / denom)


# ============================================================
# AUDIO ANALYSIS
# ============================================================
def analyze_audio(video_path):
    """
    Returns:
        times: np.ndarray of timestamps
        score: np.ndarray normalized excitement score
    """
    try:
        # librosa can't natively read modern .mp4 without unstable wrappers; use ffmpeg fast-extract
        temp_wav = os.path.join(BASE_DIR, "temp_analyze_audio.wav")
        subprocess.run(
            ["ffmpeg", "-y", "-i", video_path, "-ac", "1", "-ar", str(AUDIO_SR),
             "-vn", temp_wav, "-loglevel", "quiet"],
            check=False
        )
        if not os.path.exists(temp_wav):
            return np.array([]), np.array([])
            
        y, sr = librosa.load(temp_wav, sr=AUDIO_SR, mono=True)
        try: os.remove(temp_wav)
        except: pass

        if y is None or len(y) == 0:
            return np.array([]), np.array([])

        # Energy envelope
        hop_length = 512
        rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=hop_length)[0]
        rms = normalize_array(rms)

        # Onset strength catches crowd surges / sudden action
        onset = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop_length)
        onset = normalize_array(onset)

        # Weighted combined score
        combined = 0.55 * rms + 0.45 * onset
        times = librosa.frames_to_time(np.arange(len(combined)), sr=sr, hop_length=hop_length)

        return times, normalize_array(combined)
    except Exception as e:
        print(f"[WARN] Audio analysis failed for {video_path}: {e}")
        return np.array([]), np.array([])


# ============================================================
# MOTION ANALYSIS
# ============================================================
def analyze_motion(video_path):
    """
    Returns:
        times: np.ndarray of timestamps
        score: np.ndarray normalized motion score
    """
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return np.array([]), np.array([])

    fps = cap.get(cv2.CAP_PROP_FPS)
    fps = fps if fps and fps > 0 else 25.0

    motion_scores = []
    motion_times = []

    ret, prev = cap.read()
    if not ret or prev is None:
        cap.release()
        return np.array([]), np.array([])

    prev_gray = cv2.cvtColor(prev, cv2.COLOR_BGR2GRAY)
    frame_index = 1

    while True:
        ret, frame = cap.read()
        if not ret or frame is None:
            break

        if frame_index % MOTION_SAMPLE_EVERY_N_FRAMES == 0:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            diff = cv2.absdiff(prev_gray, gray)

            # Blur reduces noise
            diff = cv2.GaussianBlur(diff, (5, 5), 0)

            # Sum of changes
            score = float(np.mean(diff))
            motion_scores.append(score)
            motion_times.append(frame_index / fps)

            prev_gray = gray

        frame_index += 1

    cap.release()

    if len(motion_scores) == 0:
        return np.array([]), np.array([])

    return np.array(motion_times), normalize_array(np.array(motion_scores))


# ============================================================
# FUSE AUDIO + MOTION
# ============================================================
def resample_scores(source_times, source_scores, target_times):
    if len(source_times) == 0 or len(source_scores) == 0 or len(target_times) == 0:
        return np.zeros(len(target_times), dtype=np.float32)
    return np.interp(target_times, source_times, source_scores)


def build_event_curve(video_path, duration):
    audio_t, audio_s = analyze_audio(video_path)
    motion_t, motion_s = analyze_motion(video_path)

    if len(audio_t) == 0 and len(motion_t) == 0:
        return np.array([]), np.array([])

    # Use a common time grid
    grid_step = 0.5
    grid_t = np.arange(0.0, duration, grid_step)

    a = resample_scores(audio_t, audio_s, grid_t)
    m = resample_scores(motion_t, motion_s, grid_t)

    # Combined event signal
    combined = 0.6 * a + 0.4 * m

    # Smooth a bit so neighboring frames don't all compete
    kernel = np.ones(5, dtype=np.float32) / 5.0
    combined = np.convolve(combined, kernel, mode="same")

    return grid_t, normalize_array(combined)


# ============================================================
# STRONGER EVENT GROUPING + DUPLICATE SUPPRESSION
# ============================================================
def group_candidates_into_events(candidates):
    if not candidates:
        return []

    candidates = sorted(candidates, key=lambda x: x[0])
    events = []
    current = [candidates[0]]

    for t, score in candidates[1:]:
        last_t = current[-1][0]
        if abs(t - last_t) <= EVENT_MERGE_GAP:
            current.append((t, score))
        else:
            events.append(current)
            current = [(t, score)]

    if current:
        events.append(current)

    return events


def pick_best_moment_per_event(candidates, duration):
    if not candidates:
        return []

    events = group_candidates_into_events(candidates)
    selected = []

    for event in events:
        # STRICT: MAX_CLIPS_PER_EVENT = 1 — only the single strongest peak per event
        event_sorted = sorted(event, key=lambda x: x[1], reverse=True)
        kept = event_sorted[:MAX_CLIPS_PER_EVENT]  # enforces the constant explicitly

        for t, score in kept:
            if t < MIN_CLIP_DURATION / 2 or t > duration - MIN_CLIP_DURATION / 2:
                continue
            selected.append((t, score))

    selected.sort(key=lambda x: x[1], reverse=True)
    return selected[:MAX_CLIPS_PER_VIDEO]


def pick_candidate_moments(grid_t, combined_score, duration):
    if len(grid_t) == 0 or len(combined_score) == 0:
        return []

    raw_candidates = []

    for i in range(3, len(combined_score) - 3):
        center = combined_score[i]
        neighborhood = combined_score[i - 3:i + 4]
        if center == max(neighborhood) and center >= MIN_FINAL_SCORE_TO_KEEP:
            t = float(grid_t[i])
            if t < MIN_CLIP_DURATION / 2 or t > duration - MIN_CLIP_DURATION / 2:
                continue
            raw_candidates.append((t, float(center)))

    return pick_best_moment_per_event(raw_candidates, duration)


def assign_clip_windows(selected_moments, duration):
    """
    STRICT RULES:
    - Clip length: 7.0s–12.0s (MIN_CLIP_DURATION / MAX_CLIP_DURATION)
    - Hard cap: MAX_CLIPS_PER_VIDEO (20)
    - Target: TARGET_CLIPS_PER_VIDEO (12) — does NOT stop early; fills greedily to MAX
    """
    windows = []

    for center_t, score in selected_moments:
        # Hard stop at absolute maximum
        if len(windows) >= MAX_CLIPS_PER_VIDEO:
            break

        length = random.uniform(7.4, 10.8)

        start = center_t - length * 0.68
        end = start + length

        # Clamp to video boundaries
        start = clamp(start, 0.0, max(0.0, duration - length))
        end = start + length

        # STRICT duration enforcement against constants
        actual_len = end - start
        if actual_len < MIN_CLIP_DURATION:
            continue
        if actual_len > MAX_CLIP_DURATION:
            end = start + MAX_CLIP_DURATION

        windows.append((round(start, 3), round(end, 3), score))

    return windows


# ============================================================
# VERTICAL REFRAME
# ============================================================
def make_vertical_base(clip):
    w, h = clip.size
    target_ratio = EXPORT_W / EXPORT_H  
    source_ratio = w / h

    # MoviePy 2: v.resized
    base = clip.resized(height=EXPORT_H)

    bw, bh = base.size
    base_ratio = bw / bh

    if base_ratio > target_ratio:
        # crop width (MoviePy 2 v.cropped)
        crop_w = int(bh * target_ratio)
        x_center = bw // 2
        x1 = max(0, x_center - crop_w // 2)
        x2 = min(bw, x1 + crop_w)
        base = base.cropped(x1=x1, y1=0, x2=x2, y2=bh)
    else:
        # resize by width then crop height center
        base = base.resized(width=EXPORT_W)
        bw, bh = base.size
        if bh > EXPORT_H:
            y1 = (bh - EXPORT_H) // 2
            base = base.cropped(x1=0, y1=y1, x2=EXPORT_W, y2=y1 + EXPORT_H)
        elif bh < EXPORT_H:
            pad = CompositeVideoClip(
                [ColorClip(size=(EXPORT_W, EXPORT_H), color=(0, 0, 0), duration=base.duration),
                 base.with_position(("center", "center"))],
                size=(EXPORT_W, EXPORT_H)
            ).with_duration(base.duration)
            base = pad

    return base.resized(width=EXPORT_W, height=EXPORT_H)


def apply_visual_variation(clip):
    """
    STRICT RULES:
    - Output duration must stay within [MIN_CLIP_DURATION, MAX_CLIP_DURATION]
    - Speed variation: SPEED_OPTIONS only [0.96, 1.0, 1.04]
    - Zoom: ZOOM_MIN–ZOOM_MAX
    - Returns None if clip cannot meet duration floor after speed change.
    """
    speed_factor = random.choice(SPEED_OPTIONS)

    # MoviePy 2: v.with_effects
    out = clip.with_effects([vfx.MultiplySpeed(speed_factor)])

    # STRICT: enforce duration bounds using the constants — no exceptions
    if out.duration < MIN_CLIP_DURATION:
        return None  # reject — cannot pad, rules say no
    if out.duration > MAX_CLIP_DURATION:
        # Hard trim — never exceed MAX_CLIP_DURATION
        out = out.subclipped(0, MAX_CLIP_DURATION)

    # Final duration guard after subclip (floating point safety)
    if out.duration < MIN_CLIP_DURATION or out.duration > MAX_CLIP_DURATION:
        return None

    out = make_vertical_base(out)

    zoom = random.uniform(ZOOM_MIN, ZOOM_MAX)
    zw = int(EXPORT_W * zoom)
    zh = int(EXPORT_H * zoom)
    out = out.resized(width=zw, height=zh)

    max_x_pan = max(0, zw - EXPORT_W)
    max_y_pan = max(0, zh - EXPORT_H)

    x1 = int(max_x_pan * random.uniform(0.15, 0.85)) if max_x_pan > 0 else 0
    y1 = int(max_y_pan * random.uniform(0.15, 0.85)) if max_y_pan > 0 else 0

    out = out.cropped(x1=x1, y1=y1, x2=x1 + EXPORT_W, y2=y1 + EXPORT_H)

    return out.with_fps(EXPORT_FPS)


# ============================================================
# ON-SCREEN TEXT
# ============================================================
def add_burned_headline(clip, headline):
    banner = ColorClip(size=(EXPORT_W, 170), color=(0, 0, 0), duration=clip.duration)
    banner = banner.with_opacity(0.28).with_position((0, HEADLINE_Y - 25))

    # MoviePy 2 kwargs configuration 
    text_kwargs = dict(
        text=headline,
        font_size=HEADLINE_FONT_SIZE,
        color=HEADLINE_COLOR,
        stroke_color=HEADLINE_STROKE_COLOR,
        stroke_width=HEADLINE_STROKE_WIDTH,
        method="caption",
        size=(960, None),
        horizontal_align="center"
    )

    try:
        txt = TextClip(font=HEADLINE_FONT, **text_kwargs)
    except Exception:
        txt = TextClip(**text_kwargs)

    txt = txt.with_duration(clip.duration).with_position(("center", HEADLINE_Y))
    return CompositeVideoClip([clip, banner, txt], size=(EXPORT_W, EXPORT_H)).with_duration(clip.duration)


# ============================================================
# SAVE CAPTIONS
# ============================================================
def write_caption_file(base_output_path, choices, start, end, score):
    txt_path = f"{base_output_path}.txt"
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(f"start={start}\n")
        f.write(f"end={end}\n")
        f.write(f"duration={round(end-start, 3)}\n")
        f.write(f"score={round(score, 4)}\n\n")
        f.write("Caption options:\n")
        for i, c in enumerate(choices, start=1):
            f.write(f"{i}. {c}\n")


# ============================================================
# MAIN VIDEO PROCESSING
# ============================================================
def process_video(video_path):
    video_path = str(video_path)
    video_name = Path(video_path).stem
    clean_name = safe_name(video_name)

    print(f"\n[INFO] Processing: {video_name}")

    try:
        src = VideoFileClip(video_path)
    except Exception as e:
        print(f"[ERROR] Could not open {video_name}: {e}")
        return

    duration = float(src.duration)
    if duration < MIN_CLIP_DURATION + 1:
        print(f"[WARN] Skipping {video_name}: too short.")
        src.close()
        return

    grid_t, event_curve = build_event_curve(video_path, duration)
    moments = pick_candidate_moments(grid_t, event_curve, duration)
    windows = assign_clip_windows(moments, duration)

    if not windows:
        print(f"[WARN] No good highlight windows found for {video_name}.")
        src.close()
        return

    created = 0
    accepted_fingerprints = []

    for idx, (start, end, score) in enumerate(windows, start=1):
        # STRICT: hard cap — never exceed MAX_CLIPS_PER_VIDEO regardless of any upstream logic
        if created >= MAX_CLIPS_PER_VIDEO:
            print(f"[STRICT] Hit MAX_CLIPS_PER_VIDEO={MAX_CLIPS_PER_VIDEO}. Stopping.")
            break

        temp_probe_path = None
        try:
            # MoviePy 2.x subclipped
            raw = src.subclipped(start, end)

            # STRICT: verify the raw subclip actually respects duration rules before processing
            raw_dur = raw.duration
            if raw_dur < MIN_CLIP_DURATION or raw_dur > MAX_CLIP_DURATION:
                print(f"[SKIP] clip_{idx:02d} raw duration {raw_dur:.2f}s out of [{MIN_CLIP_DURATION}, {MAX_CLIP_DURATION}]. Skipping.")
                raw.close()
                continue

            # Keep source audio if present
            if raw.audio is not None:
                raw = raw.with_audio(raw.audio)

            stylized = apply_visual_variation(raw)
            if stylized is None:
                print(f"[SKIP] clip_{idx:02d} failed duration check after speed transform.")
                raw.close()
                continue

            # STRICT: final duration check before committing to encode
            if stylized.duration < MIN_CLIP_DURATION or stylized.duration > MAX_CLIP_DURATION:
                print(f"[SKIP] clip_{idx:02d} stylized duration {stylized.duration:.2f}s violates rules. Skipping.")
                stylized.close()
                raw.close()
                continue

            choices = get_caption_choices(5)
            headline = choices[0]
            final_clip = add_burned_headline(stylized, headline)

            base_name = f"{clean_name}_clip_{idx:02d}"

            # Put directly in OUTPUT_DIR for server.py seamless compatibility
            out_mp4 = os.path.join(OUTPUT_DIR, f"{base_name}.mp4")
            out_base = os.path.join(OUTPUT_DIR, base_name)
            temp_probe_path = os.path.join(OUTPUT_DIR, f"{base_name}_probe.mp4")

            final_clip.write_videofile(
                temp_probe_path,
                codec="libx264",
                audio_codec="aac",
                fps=EXPORT_FPS,
                preset="medium",
                threads=4,
                bitrate="5000k",
                temp_audiofile=os.path.join(OUTPUT_DIR, f"{base_name}_temp_audio.m4a"),
                remove_temp=True,
                verbose=False,
                logger=None
            )

            # STRICT: visual duplicate suppression using VISUAL_SIMILARITY_THRESHOLD
            new_fp = extract_visual_fingerprint(temp_probe_path)

            too_similar = False
            for old_fp in accepted_fingerprints:
                sim = cosine_similarity(new_fp, old_fp)
                if sim >= VISUAL_SIMILARITY_THRESHOLD:
                    too_similar = True
                    break

            if too_similar:
                print(f"[SKIP] {base_name} rejected — cosine similarity >= {VISUAL_SIMILARITY_THRESHOLD}")
                final_clip.close()
                raw.close()
                try:
                    os.remove(temp_probe_path)
                except Exception:
                    pass
                continue

            os.replace(temp_probe_path, out_mp4)
            accepted_fingerprints.append(new_fp)

            write_caption_file(out_base, choices, start, end, score)

            created += 1
            print(f"[OK] {base_name} | {round(end-start, 2)}s | clips so far: {created}/{MAX_CLIPS_PER_VIDEO}")

            final_clip.close()
            raw.close()

        except Exception as e:
            print(f"[WARN] Failed clip {idx} for {video_name}: {e}")
            if temp_probe_path and os.path.exists(temp_probe_path):
                try:
                    os.remove(temp_probe_path)
                except Exception:
                    pass

    src.close()
    print(f"[DONE] {video_name}: created {created} clips.")


# ============================================================
# RUNNER
# ============================================================
def run():
    input_files = sorted([
        p for p in Path(INPUT_DIR).glob("*")
        if p.suffix.lower() in {".mp4", ".mov", ".mkv", ".avi", ".webm"}
    ])

    if not input_files:
        print(f"[INFO] No video files found in '{INPUT_DIR}'.")
        return

    for path in input_files:
        process_video(path)

    print("\n[FINISHED] All videos processed.")


if __name__ == "__main__":
    run()
