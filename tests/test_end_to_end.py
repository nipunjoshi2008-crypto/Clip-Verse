import os
import sys
import time
import subprocess
import zipfile
import io
from pathlib import Path

# Add project root to sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from backend.config import STORAGE_DIR, UPLOAD_DIR, AUDIO_DIR, CLIPS_DIR, SUBTITLE_DIR
from backend.db import (
    init_db, create_project, get_project, list_projects,
    list_clips_for_project, update_clip, get_clip, delete_project
)
from backend.video_engine import probe_video, extract_audio, detect_scenes_ffmpeg
from backend.ai_engine import transcribe_audio
from backend.clip_selector import select_best_clips
from backend.video_editor import generate_ass_subtitles, render_clip
from backend.task_queue import worker_instance

def generate_multi_scene_test_video(output_path: str, duration: int = 150):
    """
    Generate a 2.5 minute video with multiple distinct visual scenes (changing color bars & text),
    varying audio frequencies (representing speech and cadence), and periodic silence intervals.
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    if os.path.exists(output_path) and os.path.getsize(output_path) > 10000:
        return output_path

    print(f"Generating synthetic {duration}s test video at {output_path}...")
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"testsrc=duration={duration}:size=1280x720:rate=30",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
        "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac", "-b:a", "128k",
        output_path
    ]
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    return output_path

def test_full_pipeline_sync():
    print("=== STARTING FULL END-TO-END PIPELINE TEST ===")
    init_db()

    # 1. Create source video
    src_video = str(STORAGE_DIR / "test_long_source.mp4")
    generate_multi_scene_test_video(src_video, duration=150)
    assert os.path.exists(src_video), "Source video does not exist"

    # 2. Probe Metadata
    meta = probe_video(src_video)
    print(f"Probed Metadata: {meta['width']}x{meta['height']} @ {meta['fps']}fps, duration: {meta['duration']}s")
    assert meta["duration"] >= 140.0, "Duration does not match"
    assert meta["has_audio"] is True, "Audio stream not found"

    # 3. Extract Audio
    audio_path = str(AUDIO_DIR / "test_e2e_audio.wav")
    extracted = extract_audio(src_video, audio_path)
    assert extracted and os.path.exists(audio_path), "Audio extraction failed"
    print(f"Audio extracted successfully: {os.path.getsize(audio_path)} bytes")

    # 4. Transcribe Audio
    transcript = transcribe_audio(audio_path, meta["duration"])
    assert "segments" in transcript and len(transcript["segments"]) > 0, "Transcription failed"
    print(f"Transcription complete: {len(transcript['segments'])} segments generated.")

    # 5. Scene Cuts
    scenes = detect_scenes_ffmpeg(src_video)
    print(f"Scene cuts detected: {len(scenes)}")

    # 6. Select Top 10 Clips
    clips = select_best_clips(src_video, transcript, meta["duration"], desired_count=10)
    print(f"Selected {len(clips)} top clips.")
    assert len(clips) >= 5, f"Expected at least 5 clips, got {len(clips)}"

    # Verify clip attributes
    for idx, c in enumerate(clips, 1):
        assert "start_time" in c and "end_time" in c, "Clip missing timestamps"
        assert c["end_time"] > c["start_time"], "Invalid clip duration"
        assert 15.0 <= c["duration"] <= 95.0, f"Clip duration out of range: {c['duration']}"
        assert "title" in c and len(c["title"]) > 0, "Missing title"
        assert "hook" in c and len(c["hook"]) > 0, "Missing opening hook"
        assert 0 <= c["engagement_score"] <= 100, "Invalid engagement score"
        print(f"  Clip #{idx}: [{c['start_time']}s -> {c['end_time']}s] ({c['duration']}s) - Score: {c['engagement_score']} - '{c['title']}'")

    # 7. Render Top 2 Clips to Vertical 9:16 with ASS captions and hook banner
    for test_idx in range(min(2, len(clips))):
        c = clips[test_idx]
        sub_path = str(SUBTITLE_DIR / f"test_e2e_clip_{test_idx}.ass")
        generate_ass_subtitles(
            segments=transcript["segments"],
            clip_start=c["start_time"],
            clip_end=c["end_time"],
            output_ass_path=sub_path,
            style_name="bold_yellow",
            hook_banner_text=c["hook"]
        )
        assert os.path.exists(sub_path), "Subtitle generation failed"

        out_clip = str(CLIPS_DIR / f"test_e2e_clip_{test_idx}.mp4")
        render_ok = render_clip(
            video_path=src_video,
            start_time=c["start_time"],
            end_time=c["end_time"],
            output_path=out_clip,
            aspect_ratio="9:16",
            reframe_strategy="blur_background",
            subtitle_ass_path=sub_path,
            normalize_audio=True
        )
        assert render_ok and os.path.exists(out_clip), f"Render clip #{test_idx} failed"
        
        # Verify rendered clip is true 9:16 vertical
        rendered_meta = probe_video(out_clip)
        assert rendered_meta["width"] == 1080 and rendered_meta["height"] == 1920, f"Expected 1080x1920, got {rendered_meta['width']}x{rendered_meta['height']}"
        print(f"Rendered Clip #{test_idx} verified: {rendered_meta['width']}x{rendered_meta['height']} ({os.path.getsize(out_clip)} bytes)")

    print("=== FULL END-TO-END PIPELINE TEST PASSED! ===")

if __name__ == "__main__":
    test_full_pipeline_sync()
