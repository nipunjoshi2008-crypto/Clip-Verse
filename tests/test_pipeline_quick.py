import os
import subprocess
from pathlib import Path
from backend.video_engine import probe_video
from backend.video_editor import generate_ass_subtitles, render_clip

def test_quick_render():
    test_video = "storage/test_synth.mp4"
    if not os.path.exists(test_video):
        cmd = [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=duration=10:size=1280x720:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=10",
            "-c:v", "libx264", "-c:a", "aac",
            test_video
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

    meta = probe_video(test_video)
    print("Test video probed successfully:", meta["width"], "x", meta["height"], "duration:", meta["duration"])

    # Generate ASS subtitle with hook banner
    sub_path = "storage/subtitles/test_sub.ass"
    segs = [
        {"start": 1.0, "end": 4.0, "text": "Welcome to AutoClip Studio testing."},
        {"start": 4.5, "end": 8.0, "text": "This tests animated captions and 9:16 vertical reframing."}
    ]
    generate_ass_subtitles(
        segs, 1.0, 7.5, sub_path, 
        style_name="bold_yellow",
        hook_banner_text="🔥 TOP AI MOMENT REVEALED"
    )
    print("Subtitle generated at:", sub_path)

    # Render vertical 9:16 clip
    out_clip = "storage/clips/test_clip_916.mp4"
    ok = render_clip(
        video_path=test_video,
        start_time=1.0,
        end_time=7.5,
        output_path=out_clip,
        aspect_ratio="9:16",
        reframe_strategy="blur_background",
        subtitle_ass_path=sub_path,
        normalize_audio=True
    )
    print("Render clip success:", ok, "file exists:", os.path.exists(out_clip), "size:", os.path.getsize(out_clip) if os.path.exists(out_clip) else 0)

if __name__ == "__main__":
    test_quick_render()
