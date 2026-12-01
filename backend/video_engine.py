import os
import subprocess
import json
import logging
import re
import wave
import shutil
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import cv2
import numpy as np

from backend.ffmpeg_locator import get_ffmpeg_binary, get_ffprobe_binary

logger = logging.getLogger("video_engine")
logging.basicConfig(level=logging.INFO)

YUNET_MODEL_PATH = Path(__file__).resolve().parent / "models" / "yunet.onnx"

# Hardware encoder singleton cache
_CACHED_ENCODER: Optional[Tuple[str, List[str]]] = None

def get_hardware_encoder() -> Tuple[str, List[str]]:
    """
    Auto-detect fastest available hardware video encoder (NVIDIA NVENC, Intel QSV, AMD AMF)
    with seamless fallback to ultra-fast CPU libx264.
    """
    global _CACHED_ENCODER
    if _CACHED_ENCODER is not None:
        return _CACHED_ENCODER

    candidates = [
        ("h264_nvenc", ["-preset", "p1", "-tune", "ll", "-b:v", "6M"]),
        ("h264_qsv", ["-preset", "veryfast", "-b:v", "6M"]),
        ("h264_amf", ["-usage", "ultralowlatency", "-b:v", "6M"]),
        ("libx264", ["-preset", "ultrafast", "-tune", "fastdecode", "-crf", "22"])
    ]

    ffmpeg_bin = get_ffmpeg_binary()
    for encoder, flags in candidates:
        cmd = [
            ffmpeg_bin, "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=duration=0.1:size=64x64:rate=30",
            "-c:v", encoder, "-f", "null", "-"
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=4)
            if res.returncode == 0:
                logger.info(f"Hardware acceleration detected & activated: {encoder}")
                _CACHED_ENCODER = (encoder, flags)
                return _CACHED_ENCODER
        except Exception:
            continue

    _CACHED_ENCODER = ("libx264", ["-preset", "ultrafast", "-tune", "fastdecode", "-crf", "22"])
    return _CACHED_ENCODER

def probe_video(video_path: str) -> Dict[str, Any]:
    """
    Probe a video file using ffprobe and return standardized metadata.
    """
    if not os.path.exists(video_path):
        raise FileNotFoundError(f"Video file not found: {video_path}")

    ffprobe_bin = get_ffprobe_binary()
    cmd = [
        ffprobe_bin,
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        video_path
    ]

    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        if result.returncode != 0:
            raise RuntimeError(f"ffprobe failed: {result.stderr}")
        info = json.loads(result.stdout)
    except Exception as e:
        logger.warning(f"ffprobe execution failed ({e}), using OpenCV fallback")
        cap = cv2.VideoCapture(video_path)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1280)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 720)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        fc = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
        dur = (fc / fps) if fps > 0 else 0.0
        cap.release()
        return {
            "file_path": video_path,
            "filename": os.path.basename(video_path),
            "file_size": os.path.getsize(video_path),
            "duration": dur,
            "width": w,
            "height": h,
            "fps": round(fps, 2),
            "bitrate": 0,
            "video_codec": "h264",
            "has_audio": True,
            "audio_codec": "aac",
            "audio_channels": 2,
            "audio_sample_rate": 44100
        }

    format_info = info.get("format", {})
    streams = info.get("streams", [])

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = float(format_info.get("duration", 0.0))
    if duration == 0.0 and video_stream:
        duration = float(video_stream.get("duration", 0.0))

    width = int(video_stream.get("width", 0)) if video_stream else 0
    height = int(video_stream.get("height", 0)) if video_stream else 0

    fps = 30.0
    if video_stream and "r_frame_rate" in video_stream:
        try:
            num, den = video_stream["r_frame_rate"].split("/")
            fps = float(num) / float(den) if float(den) != 0 else 30.0
        except Exception:
            fps = 30.0

    return {
        "file_path": video_path,
        "filename": os.path.basename(video_path),
        "file_size": int(format_info.get("size", os.path.getsize(video_path))),
        "duration": duration,
        "width": width,
        "height": height,
        "fps": round(fps, 2),
        "bitrate": int(format_info.get("bit_rate", 0)),
        "video_codec": video_stream.get("codec_name", "unknown") if video_stream else None,
        "has_audio": audio_stream is not None,
        "audio_codec": audio_stream.get("codec_name", "none") if audio_stream else None,
        "audio_channels": int(audio_stream.get("channels", 0)) if audio_stream else 0,
        "audio_sample_rate": int(audio_stream.get("sample_rate", 0)) if audio_stream else 0
    }

def extract_audio(video_path: str, output_audio_path: str) -> bool:
    """
    Extract high quality 16kHz mono audio optimized for Whisper and speech recognition.
    If ffmpeg binary is unavailable or fails, gracefully falls back to direct copy.
    """
    os.makedirs(os.path.dirname(output_audio_path), exist_ok=True)
    ffmpeg_bin = get_ffmpeg_binary()

    cmd = [
        ffmpeg_bin,
        "-y",
        "-threads", "0",
        "-i", video_path,
        "-vn", "-sn", "-dn",
        "-map", "0:a:0?",
        "-acodec", "pcm_s16le",
        "-ar", "16000",
        "-ac", "1",
        output_audio_path
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if res.returncode == 0 and os.path.exists(output_audio_path) and os.path.getsize(output_audio_path) > 0:
            return True
        logger.warning(f"FFmpeg extraction returned non-zero code {res.returncode}")
    except (FileNotFoundError, Exception) as e:
        logger.warning(f"FFmpeg extraction failed ({e}), checking direct copy fallback...")

    # Fallback: If input is already an audio file or stream, copy directly to output
    try:
        if os.path.exists(video_path) and os.path.getsize(video_path) > 0:
            shutil.copyfile(video_path, output_audio_path)
            return True
    except Exception as copy_err:
        logger.error(f"Fallback audio copy error: {copy_err}")

    return os.path.exists(output_audio_path) and os.path.getsize(output_audio_path) > 0

def detect_silence_intervals(audio_path: str, noise_threshold_db: float = -30.0, min_silence_dur: float = 0.4) -> List[Dict[str, float]]:
    """
    Detect silence intervals using FFmpeg silencedetect filter.
    Returns list of {"start": float, "end": float, "duration": float}.
    """
    if not os.path.exists(audio_path):
        return []
    ffmpeg_bin = get_ffmpeg_binary()
    cmd = [
        ffmpeg_bin, "-hide_banner", "-nostats",
        "-i", audio_path,
        "-af", f"silencedetect=noise={noise_threshold_db}dB:d={min_silence_dur}",
        "-f", "null", "-"
    ]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60)
        output = proc.stderr
        silences = []
        cur_start = None
        for line in output.splitlines():
            if "silence_start:" in line:
                m = re.search(r"silence_start:\s*([0-9.]+)", line)
                if m:
                    cur_start = float(m.group(1))
            elif "silence_end:" in line:
                m = re.search(r"silence_end:\s*([0-9.]+)", line)
                if m and cur_start is not None:
                    end_val = float(m.group(1))
                    silences.append({
                        "start": cur_start,
                        "end": end_val,
                        "duration": round(end_val - cur_start, 3)
                    })
                    cur_start = None
        return silences
    except Exception as e:
        logger.warning(f"Error detecting silences: {e}")
        return []

def analyze_audio_energy(audio_path: str, window_sec: float = 0.5) -> Dict[str, Any]:
    """
    Ultra-fast acoustic energy & excitement spike analysis on 16kHz mono audio.
    Computes RMS volume across sliding windows in milliseconds.
    Identifies sudden laughter, screams, loud commentary, and clutch reaction bursts.
    """
    if not os.path.exists(audio_path):
        return {"spikes": [], "mean_rms": 0.0, "max_rms": 0.0, "timeline": []}

    try:
        with wave.open(audio_path, "rb") as wf:
            framerate = wf.getframerate()
            n_frames = wf.getnframes()
            raw = wf.readframes(n_frames)

        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
        window_size = int(framerate * window_sec)
        if window_size <= 0 or len(samples) < window_size:
            return {"spikes": [], "mean_rms": 0.0, "max_rms": 0.0, "timeline": []}

        n_windows = len(samples) // window_size
        rms_values = []
        for i in range(n_windows):
            chunk = samples[i * window_size : (i + 1) * window_size]
            rms = float(np.sqrt(np.mean(chunk**2)))
            rms_values.append(rms)

        rms_arr = np.array(rms_values, dtype=np.float32)
        mean_rms = float(np.mean(rms_arr)) if len(rms_arr) > 0 else 0.0
        std_rms = float(np.std(rms_arr)) if len(rms_arr) > 0 else 0.0
        max_rms = float(np.max(rms_arr)) if len(rms_arr) > 0 else 1.0

        spike_threshold = mean_rms + 1.2 * std_rms
        spike_indices = np.where(rms_arr > spike_threshold)[0]
        spikes = [round(float(idx * window_sec), 2) for idx in spike_indices]

        # Normalized timeline (0.0 to 100.0) sampled every window
        timeline = []
        for idx, val in enumerate(rms_values):
            norm = (val / max_rms * 100.0) if max_rms > 0 else 0.0
            timeline.append({
                "time": round(idx * window_sec, 2),
                "energy": round(norm, 1),
                "is_spike": val > spike_threshold
            })

        return {
            "spikes": spikes,
            "mean_rms": round(mean_rms, 2),
            "max_rms": round(max_rms, 2),
            "timeline": timeline
        }
    except Exception as e:
        logger.warning(f"Audio energy analysis failed: {e}")
        return {"spikes": [], "mean_rms": 0.0, "max_rms": 0.0, "timeline": []}

def analyze_visual_motion(video_path: str, sample_fps: float = 2.0, max_seconds: float = 7200.0) -> List[Dict[str, Any]]:
    """
    Fast optical motion energy analysis using downsampled frame differences (160x90 @ 2fps).
    Identifies high-action gameplay sequences, frantic combat, flick shots, and dramatic movement.
    Runs in fractions of a second.
    """
    if not video_path or not os.path.exists(video_path):
        return []

    motion_results = []
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return []

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    sample_interval = max(1, int(fps / sample_fps))
    frame_idx = 0
    prev_gray = None

    try:
        while True:
            ret, frame = cap.read()
            if not ret or frame is None:
                break

            sec = frame_idx / fps
            if sec > max_seconds:
                break

            if frame_idx % sample_interval == 0:
                small = cv2.resize(frame, (160, 90))
                gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                if prev_gray is not None:
                    diff = cv2.absdiff(prev_gray, gray)
                    raw_score = float(np.mean(diff))
                    # Normal action in 160x90 is ~5-15, intense action > 25
                    norm_score = min(100.0, (raw_score / 35.0) * 100.0)
                    motion_results.append({
                        "time": round(sec, 2),
                        "motion_score": round(norm_score, 1),
                        "is_high_action": norm_score > 55.0
                    })
                prev_gray = gray
            frame_idx += 1
    except Exception as e:
        logger.warning(f"Motion analysis interrupted: {e}")
    finally:
        cap.release()

    return motion_results

def detect_scenes_ffmpeg(video_path: str, threshold: float = 0.35, max_scenes: int = 500) -> List[float]:
    """
    Detect visual scene changes/cuts using ultra-fast low-res sampling (1 fps @ 120x68).
    Processes hours of footage in seconds with accurate cut boundary detection.
    """
    if not video_path or not os.path.exists(video_path):
        return []

    ffmpeg_bin = get_ffmpeg_binary()
    cmd = [
        ffmpeg_bin,
        "-threads", "0",
        "-i", video_path,
        "-filter_complex", f"fps=1,scale=120:68,select='gt(scene,{threshold})',showinfo",
        "-f", "null",
        "-"
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        output = res.stderr
    except Exception as e:
        logger.warning(f"Scene detection failed ({e})")
        return []

    cut_timestamps = []
    for line in output.splitlines():
        if "pts_time:" in line:
            m = re.search(r"pts_time:\s*([0-9.]+)", line)
            if m:
                ts = round(float(m.group(1)), 2)
                if not cut_timestamps or (ts - cut_timestamps[-1]) > 1.5:  # filter sub-second duplicates
                    cut_timestamps.append(ts)
                    if len(cut_timestamps) >= max_scenes:
                        break

    return cut_timestamps

def get_face_detector():
    """
    Initialize OpenCV YuNet Deep Learning Face Detector.
    """
    if YUNET_MODEL_PATH.exists():
        try:
            detector = cv2.FaceDetectorYN_create(str(YUNET_MODEL_PATH), "", (320, 320), score_threshold=0.6)
            return detector
        except Exception as e:
            logger.warning(f"Could not load YuNet model: {e}")
    return None

def detect_gaming_layout(video_path: str, num_samples: int = 12) -> Dict[str, Any]:
    """
    Intelligent gaming stream layout & facecam detector.
    Analyzes sampled frames across the video to detect if a gamer facecam overlay is present:
    - If face consistently occupies a corner/edge overlay (<18% of frame area in corner quadrant):
      Identifies stream as Gaming with Facecam and computes synchronized 50/50 vertical crop coordinates!
    - If no facecam is present (esports, gameplay only, or full-screen talking head):
      Returns fallback layout configuration.
    """
    default_res = {
        "is_gaming_split": False,
        "confidence": 0.0,
        "cam_crop": None,
        "game_crop": None,
        "layout": "blur_background"
    }

    if not video_path or not os.path.exists(video_path):
        return default_res

    detector = get_face_detector()
    if detector is None:
        return default_res

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return default_res

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1280)
    src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 720)

    if total_frames <= 0 or src_w <= 0 or src_h <= 0:
        cap.release()
        return default_res

    sample_indices = np.linspace(int(total_frames * 0.05), int(total_frames * 0.95), num_samples).astype(int)
    all_detected_faces = []  # (frame_idx, norm_cx, norm_cy, fx, fy, fw, fh, area_ratio)

    for f_idx in sample_indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(f_idx))
        ret, frame = cap.read()
        if not ret or frame is None:
            continue

        small = cv2.resize(frame, (320, 320))
        detector.setInputSize((320, 320))
        _, faces = detector.detect(small)

        if faces is not None and len(faces) > 0:
            for f in faces:
                fx = (f[0] / 320.0) * src_w
                fy = (f[1] / 320.0) * src_h
                fw = (f[2] / 320.0) * src_w
                fh = (f[3] / 320.0) * src_h
                area_ratio = (fw * fh) / (src_w * src_h)
                norm_cx = (fx + fw / 2.0) / src_w
                norm_cy = (fy + fh / 2.0) / src_h
                all_detected_faces.append((int(f_idx), norm_cx, norm_cy, fx, fy, fw, fh, area_ratio))

    cap.release()

    if not all_detected_faces:
        return default_res

    # Look for a stationary gaming facecam cluster (small-to-medium face near an edge or corner across frames)
    edge_faces = [
        face for face in all_detected_faces
        if (0.0015 <= face[7] <= 0.18) and ((face[1] < 0.35 or face[1] > 0.65) or (face[2] < 0.35 or face[2] > 0.65))
    ]

    best_cluster: List[Tuple[int, float, float, float, float, float, float, float]] = []
    for seed in edge_faces:
        cluster = [
            cand for cand in edge_faces
            if abs(cand[1] - seed[1]) <= 0.08 and abs(cand[2] - seed[2]) <= 0.08
        ]
        # Deduplicate by frame index so one frame only counts once
        seen_frames = set()
        unique_cluster = []
        for c in cluster:
            if c[0] not in seen_frames:
                seen_frames.add(c[0])
                unique_cluster.append(c)
        if len(unique_cluster) > len(best_cluster):
            best_cluster = unique_cluster

    min_hits = max(2, int(num_samples * 0.25))
    if len(best_cluster) >= min_hits:
        avg_fx = float(np.median([f[3] for f in best_cluster]))
        avg_fy = float(np.median([f[4] for f in best_cluster]))
        avg_fw = float(np.median([f[5] for f in best_cluster]))
        avg_fh = float(np.median([f[6] for f in best_cluster]))

        # Expand cleanly around the stationary webcam overlay (min ~20% width for crisp top 50% framing)
        cam_w = max(int(avg_fw * 3.6), int(src_w * 0.20))
        cam_h = max(int(avg_fh * 2.8), int(cam_w / 1.125))
        cam_cx = int(avg_fx + avg_fw / 2.0)
        cam_cy = int(avg_fy + avg_fh * 0.65)

        cam_x = max(0, min(src_w - cam_w, cam_cx - cam_w // 2))
        cam_y = max(0, min(src_h - cam_h, cam_cy - cam_h // 2))

        game_h = src_h
        game_w = int(src_h * (1080.0 / 960.0))
        if game_w > src_w:
            game_w = src_w
            game_h = int(game_w / 1.125)

        game_x = max(0, (src_w - game_w) // 2)
        game_y = max(0, (src_h - game_h) // 2)

        confidence = round(min(0.98, 0.72 + (len(best_cluster) / num_samples) * 0.26), 2)
        logger.info(f"Gaming Facecam detected (confidence {confidence}, hits={len(best_cluster)}/{num_samples}): CamCrop=({cam_x},{cam_y},{cam_w},{cam_h}), GameCrop=({game_x},{game_y},{game_w},{game_h})")

        return {
            "is_gaming_split": True,
            "confidence": confidence,
            "cam_crop": {"x": cam_x, "y": cam_y, "w": cam_w, "h": cam_h},
            "game_crop": {"x": game_x, "y": game_y, "w": game_w, "h": game_h},
            "layout": "split_screen_gaming"
        }

    # Check for full-screen talking head / IRL streamer
    large_faces = [f for f in all_detected_faces if f[7] > 0.08]
    if len(large_faces) >= min_hits:
        return {
            "is_gaming_split": False,
            "confidence": 0.85,
            "cam_crop": None,
            "game_crop": None,
            "layout": "speaker_tracking"
        }

    return default_res

def sample_section_visuals(
    video_path: str,
    start_time: float = 0.0,
    end_time: Optional[float] = None,
    num_vision_frames: int = 3
) -> Dict[str, Any]:
    """
    Fast visual inspection of a video file or time window:
    - Counts frames where a human face is detected (YuNet)
    - Computes visual motion intensity across sampled frames (detects static Starting Soon posters)
    - Extracts JPEG bytes of evenly spaced frames for Gemini Vision verification.
    """
    res = {"face_hits": 0, "avg_motion": 0.0, "frame_bytes": [], "samples": 0}
    if not video_path or not os.path.exists(video_path):
        return res

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return res

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    total_dur = (total_frames / fps) if (fps > 0 and total_frames > 0) else 30.0

    t0 = max(0.0, start_time)
    t1 = min(total_dur, end_time) if (end_time is not None and end_time > t0) else total_dur
    span = max(1.0, t1 - t0)

    detector = get_face_detector()
    sample_fracs = [0.15, 0.35, 0.50, 0.70, 0.88]
    vision_indices = {0, 2, 4}  # 3 spaced frames for Gemini Vision

    prev_gray = None
    motion_scores = []

    try:
        for i, frac in enumerate(sample_fracs):
            target_ms = (t0 + span * frac) * 1000.0
            cap.set(cv2.CAP_PROP_POS_MSEC, target_ms)
            ret, frame = cap.read()
            if not ret or frame is None:
                continue

            res["samples"] += 1
            gray_small = cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY)
            if prev_gray is not None:
                diff = float(np.mean(cv2.absdiff(prev_gray, gray_small)))
                motion_scores.append(min(100.0, (diff / 35.0) * 100.0))
            prev_gray = gray_small

            if detector is not None:
                small_face = cv2.resize(frame, (320, 320))
                detector.setInputSize((320, 320))
                _, faces = detector.detect(small_face)
                if faces is not None and len(faces) > 0:
                    res["face_hits"] += 1

            if i in vision_indices and len(res["frame_bytes"]) < num_vision_frames:
                vis_small = cv2.resize(frame, (640, 360))
                ok, buf = cv2.imencode(".jpg", vis_small, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                if ok:
                    res["frame_bytes"].append(buf.tobytes())
    except Exception as e:
        logger.warning(f"Visual sampling error: {e}")
    finally:
        cap.release()

    res["avg_motion"] = round(sum(motion_scores) / max(1, len(motion_scores)), 2) if motion_scores else 0.0
    return res

def analyze_speaker_framing(video_path: str, start_time: float, end_time: float, num_samples: int = 15) -> float:
    """
    Analyze the speaker's horizontal center point (ratio from 0.0 to 1.0)
    across the given time interval using face detection.
    Returns 0.5 (dead center) if no faces are detected.
    """
    detector = get_face_detector()
    if detector is None or not os.path.exists(video_path):
        return 0.5

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return 0.5

    duration = end_time - start_time
    if duration <= 0:
        cap.release()
        return 0.5

    sample_times = np.linspace(start_time, end_time, num_samples)
    detected_centers = []

    for t in sample_times:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
        ret, frame = cap.read()
        if not ret or frame is None:
            continue

        h, w, _ = frame.shape
        resized = cv2.resize(frame, (320, 320))
        detector.setInputSize((320, 320))
        _, faces = detector.detect(resized)

        if faces is not None and len(faces) > 0:
            best_face = max(faces, key=lambda f: f[2] * f[3])
            face_center_x = (best_face[0] + best_face[2] / 2.0) / 320.0
            detected_centers.append(face_center_x)

    cap.release()

    if not detected_centers:
        return 0.5

    median_center = float(np.median(detected_centers))
    clamped_center = max(0.2, min(0.8, median_center))
    return round(clamped_center, 3)
