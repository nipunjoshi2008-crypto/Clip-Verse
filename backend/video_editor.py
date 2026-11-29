import os
import subprocess
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional

from backend.config import CLIPS_DIR, SUBTITLE_DIR, EXPORT_DIR
from backend.ffmpeg_locator import get_ffmpeg_binary
from backend.video_engine import (
    probe_video, analyze_speaker_framing, get_hardware_encoder, detect_gaming_layout
)

logger = logging.getLogger("video_editor")

COLOR_SCHEMES = {
    "bold_yellow": {
        "primary": "&H0000FFFF",     # Bright Yellow
        "highlight": "&H000080FF",   # Orange
        "outline": "&H00000000",     # Deep Black
        "font": "Arial",
        "fontsize": 38,
        "outline_w": 3.5,
        "shadow_w": 2.0
    },
    "cyan_burst": {
        "primary": "&H00FFFF00",     # Cyan Neon
        "highlight": "&H0000FFFF",   # Yellow
        "outline": "&H00000000",
        "font": "Arial",
        "fontsize": 38,
        "outline_w": 3.5,
        "shadow_w": 2.0
    },
    "modern_white": {
        "primary": "&H00FFFFFF",     # Clean White
        "highlight": "&H0000FFFF",   # Yellow highlight
        "outline": "&H001A1A1A",
        "font": "Arial",
        "fontsize": 36,
        "outline_w": 3.0,
        "shadow_w": 1.5
    },
    "minimal": {
        "primary": "&H00FFFFFF",
        "highlight": "&H0000FFFF",
        "outline": "&H00000000",
        "font": "Arial",
        "fontsize": 30,
        "outline_w": 2.0,
        "shadow_w": 1.0
    }
}

def format_ass_time(seconds: float) -> str:
    """Format seconds into ASS timestamp H:MM:SS.cs"""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    cs = int(round((seconds - int(seconds)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

def generate_ass_subtitles(
    segments: List[Dict[str, Any]], 
    clip_start: float, 
    clip_end: float, 
    output_ass_path: str,
    style_name: str = "bold_yellow",
    video_width: int = 1080,
    video_height: int = 1920,
    hook_banner_text: Optional[str] = None
) -> str:
    """
    Generate Advanced SubStation Alpha (.ass) subtitle file formatted specifically
    for mobile vertical video with word-level highlights and optional top hook banner.
    """
    os.makedirs(os.path.dirname(output_ass_path), exist_ok=True)
    style = COLOR_SCHEMES.get(style_name, COLOR_SCHEMES["bold_yellow"])

    clip_dur = max(0.1, clip_end - clip_start)
    clip_segs = []

    # Check if incoming segments are already relative (0.0 to clip_dur)
    is_already_relative = False
    if segments:
        max_end = max(float(s.get("end", 0)) for s in segments)
        if max_end <= clip_dur + 5.0 and clip_start > 10.0:
            is_already_relative = True

    for s in segments:
        s_start = float(s.get("start", 0))
        s_end = float(s.get("end", 0))
        if is_already_relative:
            rel_start = max(0.0, s_start)
            rel_end = min(clip_dur, s_end)
            if rel_end > rel_start + 0.15:
                clip_segs.append({
                    "start": rel_start,
                    "end": rel_end,
                    "text": s.get("text", "").strip()
                })
        else:
            if s_end > clip_start and s_start < clip_end:
                rel_start = max(0.0, s_start - clip_start)
                rel_end = min(clip_dur, s_end - clip_start)
                if rel_end > rel_start + 0.15:
                    clip_segs.append({
                        "start": rel_start,
                        "end": rel_end,
                        "text": s.get("text", "").strip()
                    })

    ass_content = f"""[Script Info]
Title: AutoClip Studio Captions
ScriptType: v4.00+
PlayResX: {video_width}
PlayResY: {video_height}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{style['font']},{style['fontsize']},{style['primary']},{style['highlight']},{style['outline']},&H80000000,-1,0,0,0,100,100,0,0,1,{style['outline_w']},{style['shadow_w']},2,40,40,240,1
Style: HookBanner,{style['font']},42,&H0000FFFF,&H0000FFFF,&H00000000,&HA0000000,-1,0,0,0,100,100,0,0,3,14,0,8,60,60,150,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    # Add hook banner as top dialogue event (first 4.5 seconds for maximum impact)
    if hook_banner_text:
        clean_hook = hook_banner_text.strip().replace("\n", " ")
        if len(clean_hook) > 65:
            clean_hook = clean_hook[:62] + "..."
        ass_content += f"Dialogue: 1,0:00:00.00,0:00:04.50,HookBanner,,0,0,0,,{clean_hook}\n"

    for seg in clip_segs:
        start_ts = format_ass_time(seg["start"])
        end_ts = format_ass_time(seg["end"])
        raw_text = seg["text"]

        words = raw_text.split()
        if not words:
            continue

        styled_words = []
        for idx, w in enumerate(words):
            clean_w = w.strip(".,!?:;\"'")
            if len(clean_w) > 5 or (idx % 4 == 1):
                styled_words.append(r"{\c" + style["highlight"] + r"}" + w + r"{\c" + style["primary"] + r"}")
            else:
                styled_words.append(w)

        formatted_line = " ".join(styled_words)
        ass_content += f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{formatted_line}\n"

    with open(output_ass_path, "w", encoding="utf-8") as f:
        f.write(ass_content)

    return output_ass_path

def render_clip(
    video_path: str,
    start_time: float,
    end_time: float,
    output_path: str,
    aspect_ratio: str = "9:16",
    reframe_strategy: str = "blur_background",
    subtitle_ass_path: Optional[str] = None,
    normalize_audio: bool = True,
    is_precut_section: bool = False,
    section_start_offset: float = 0.0,
    cam_crop: Optional[Dict[str, int]] = None,
    game_crop: Optional[Dict[str, int]] = None
) -> bool:
    """
    Cut and render video clip with exact aspect ratio reframing,
    optimized bokeh blurred background, speaker tracking, or 50/50 gaming split screen.
    Uses auto-detected hardware acceleration (NVIDIA NVENC / Intel QSV / AMD AMF) with CPU fallback.
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    meta = probe_video(video_path)
    src_w = meta["width"]
    src_h = meta["height"]
    clip_dur = max(1.0, end_time - start_time)

    # Determine target resolution
    if aspect_ratio == "9:16":
        target_w, target_h = 1080, 1920
    elif aspect_ratio == "1:1":
        target_w, target_h = 1080, 1080
    elif aspect_ratio == "16:9":
        target_w, target_h = 1920, 1080
    else:  # original
        target_w, target_h = src_w, src_h

    # Format subtitle filter if path provided
    sub_filter = ""
    if subtitle_ass_path and os.path.exists(subtitle_ass_path):
        rel_sub = os.path.relpath(subtitle_ass_path, os.getcwd()).replace("\\", "/")
        sub_filter = f",ass=f={rel_sub}"

    # Build filter complex
    if aspect_ratio == "9:16" and reframe_strategy == "split_screen_gaming":
        # Professional 50/50 Gaming Short:
        # Top 50% (1080x960): Facecam reaction
        # Bottom 50% (1080x960): Gameplay action
        if not cam_crop or not game_crop:
            try:
                gl = detect_gaming_layout(video_path)
                if gl.get("is_gaming_split"):
                    cam_crop = gl.get("cam_crop")
                    game_crop = gl.get("game_crop")
            except Exception as e:
                logger.warning(f"Auto gaming layout detection error: {e}")

        cw = int(cam_crop.get("w", int(src_w * 0.28))) if cam_crop else int(src_w * 0.28)
        ch = int(cam_crop.get("h", int(src_h * 0.38))) if cam_crop else int(src_h * 0.38)
        cx = int(cam_crop.get("x", 0)) if cam_crop else 0
        cy = int(cam_crop.get("y", 0)) if cam_crop else 0

        gw = int(game_crop.get("w", int(src_h * 1.125))) if game_crop else int(src_h * 1.125)
        gh = int(game_crop.get("h", src_h)) if game_crop else src_h
        gx = int(game_crop.get("x", max(0, (src_w - gw) // 2))) if game_crop else max(0, (src_w - gw) // 2)
        gy = int(game_crop.get("y", 0)) if game_crop else 0

        # Clamp inside boundaries
        cw = max(16, min(cw, src_w - cx))
        ch = max(16, min(ch, src_h - cy))
        gw = max(16, min(gw, src_w - gx))
        gh = max(16, min(gh, src_h - gy))

        filter_complex = (
            f"[0:v]crop={cw}:{ch}:{cx}:{cy},scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960[cam];"
            f"[0:v]crop={gw}:{gh}:{gx}:{gy},scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960[game];"
            f"[cam][game]vstack=inputs=2[stacked];"
            f"[stacked]null{sub_filter}"
        )
    elif aspect_ratio == "9:16" and src_w > src_h:  # Landscape input converted to 9:16 Vertical
        if reframe_strategy == "speaker_tracking":
            speaker_center = analyze_speaker_framing(video_path, start_time, end_time)
            crop_w = int(src_h * (9.0 / 16.0))
            ideal_x = int(src_w * speaker_center - crop_w / 2.0)
            crop_x = max(0, min(src_w - crop_w, ideal_x))
            filter_complex = f"[0:v]crop={crop_w}:{src_h}:{crop_x}:0,scale={target_w}:{target_h}{sub_filter}"
        elif reframe_strategy == "center_crop":
            crop_w = int(src_h * (9.0 / 16.0))
            crop_x = int((src_w - crop_w) / 2.0)
            filter_complex = f"[0:v]crop={crop_w}:{src_h}:{crop_x}:0,scale={target_w}:{target_h}{sub_filter}"
        else:  # blur_background (high performance dual-layer bokeh)
            filter_complex = (
                f"[0:v]split=2[bg][fg];"
                f"[bg]scale=360:640:force_original_aspect_ratio=increase,crop=360:640,"
                f"boxblur=4:2,scale={target_w}:{target_h}[blurred];"
                f"[fg]scale={target_w}:-1:force_original_aspect_ratio=decrease[sharp];"
                f"[blurred][sharp]overlay=(W-w)/2:(H-h)/2{sub_filter}"
            )
    elif aspect_ratio == "1:1" and src_w != src_h:
        crop_size = min(src_w, src_h)
        filter_complex = f"[0:v]crop={crop_size}:{crop_size}:(in_w-{crop_size})/2:(in_h-{crop_size})/2,scale={target_w}:{target_h}{sub_filter}"
    elif aspect_ratio == "16:9" and src_h > src_w:
        filter_complex = (
            f"[0:v]split=2[bg][fg];"
            f"[bg]scale=640:360:force_original_aspect_ratio=increase,crop=640:360,"
            f"boxblur=4:2,scale={target_w}:{target_h}[blurred];"
            f"[fg]scale=-1:{target_h}:force_original_aspect_ratio=decrease[sharp];"
            f"[blurred][sharp]overlay=(W-w)/2:(H-h)/2{sub_filter}"
        )
    else:
        if (target_w, target_h) != (src_w, src_h):
            base = f"[0:v]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2"
            filter_complex = f"{base}{sub_filter}"
        else:
            filter_complex = f"[0:v]null{sub_filter}"

    seek_time = section_start_offset if is_precut_section else start_time
    ffmpeg_bin = get_ffmpeg_binary()

    def build_cmd(encoder_name: str, encoder_flags: List[str]):
        c = [
            ffmpeg_bin,
            "-y",
            "-threads", "0",
        ]
        if seek_time > 0:
            c.extend(["-ss", str(seek_time)])
        c.extend([
            "-i", video_path,
            "-t", str(clip_dur),
            "-filter_complex", filter_complex
        ])
        if normalize_audio and meta["has_audio"]:
            c.extend(["-af", "dynaudnorm=f=150:g=15"])
        c.extend(["-c:v", encoder_name])
        c.extend(encoder_flags)
        c.extend([
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            output_path
        ])
        return c

    # 1. Attempt hardware acceleration
    hw_encoder, hw_flags = get_hardware_encoder()
    cmd = build_cmd(hw_encoder, hw_flags)

    logger.info(f"Rendering clip ({aspect_ratio}, {reframe_strategy}) with [{hw_encoder}] -> {output_path}")
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError:
        logger.error(f"FFmpeg binary not found at '{ffmpeg_bin}'.")
        return False

    # 2. Seamless fallback to CPU libx264 if hardware encoder failed
    if res.returncode != 0 and hw_encoder != "libx264":
        err_msg = res.stderr.decode("utf-8", errors="ignore")
        logger.warning(f"Hardware encoding with {hw_encoder} failed ({err_msg[:120]}). Falling back to CPU libx264...")
        cpu_cmd = build_cmd("libx264", ["-preset", "ultrafast", "-tune", "fastdecode", "-crf", "22"])
        try:
            res = subprocess.run(cpu_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except FileNotFoundError:
            logger.error(f"FFmpeg binary not found at '{ffmpeg_bin}'.")
            return False

    if res.returncode != 0 and sub_filter:
        err_msg = res.stderr.decode("utf-8", errors="ignore")
        if any(k in err_msg.lower() for k in ["ass", "subtitles", "filter"]):
            logger.warning("ASS subtitle filter unavailable, rendering clean video short...")
            clean_filter_complex = filter_complex.replace(sub_filter, "")
            clean_cmd = build_cmd("libx264", ["-preset", "ultrafast", "-crf", "22"])
            # Replace filter_complex in clean_cmd
            for i, arg in enumerate(clean_cmd):
                if arg == "-filter_complex" and i + 1 < len(clean_cmd):
                    clean_cmd[i + 1] = clean_filter_complex
            try:
                res = subprocess.run(clean_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            except Exception as e:
                logger.error(f"Fallback render error: {e}")

    if res.returncode != 0:
        err_msg = res.stderr.decode("utf-8", errors="ignore")
        logger.error(f"FFmpeg render error: {err_msg}")
        return False

    return os.path.exists(output_path) and os.path.getsize(output_path) > 0
