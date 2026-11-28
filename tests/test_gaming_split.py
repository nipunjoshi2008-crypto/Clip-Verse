"""
Unit and integration test for:
1. Hardware-accelerated encoding (NVENC / QSV / AMF / CPU)
2. Gaming facecam & gameplay layout detection
3. 50/50 Gaming vertical split screen rendering (Top 50% Facecam + Bottom 50% Gameplay)
4. Fast audio RMS energy & visual motion analysis
5. Multi-signal highlight scoring engine with gaming reaction lexicon
"""
import os
import sys
import subprocess
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.video_engine import (
    probe_video,
    get_hardware_encoder,
    analyze_audio_energy,
    analyze_visual_motion,
    detect_gaming_layout
)
from backend.video_editor import render_clip, generate_ass_subtitles
from backend.clip_selector import extract_candidates_heuristic, select_best_clips


def create_mock_gaming_video(output_path: str, duration: int = 6):
    """
    Creates a synthetic 1920x1080 gaming stream with:
    - Main gameplay background (color bars/pattern)
    - Facecam webcam box in the top-right corner (simulating a gamer reacting)
    - Audio with high-energy burst in the middle
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    # Using ffmpeg filter to draw main screen and overlay a webcam box
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"testsrc=duration={duration}:size=1920x1080:rate=30",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
        "-vf", "drawbox=x=1440:y=60:w=420:h=320:color=red@0.8:t=fill",
        "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac",
        output_path
    ]
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)


def test_hardware_encoder_detection():
    codec, extra_flags = get_hardware_encoder()
    print(f"\n[Hardware Engine] Detected encoder: {codec} with flags: {extra_flags}")
    assert codec in ["h264_nvenc", "h264_qsv", "h264_amf", "libx264"]
    assert isinstance(extra_flags, list)


def test_audio_energy_analysis():
    test_video = "storage/test_synth.mp4"
    if not os.path.exists(test_video):
        cmd = [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=duration=5:size=640x360:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=1000:duration=5",
            "-c:v", "libx264", "-c:a", "aac",
            test_video
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

    # Extract audio to wav
    wav_path = "storage/temp/test_energy.wav"
    os.makedirs("storage/temp", exist_ok=True)
    cmd_wav = ["ffmpeg", "-y", "-i", test_video, "-vn", "-ar", "16000", "-ac", "1", wav_path]
    subprocess.run(cmd_wav, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

    energy = analyze_audio_energy(wav_path)
    print(f"[Acoustic Signals] Mean RMS: {energy['mean_rms']:.2f}, Max RMS: {energy['max_rms']:.2f}, Spikes: {len(energy['spikes'])}")
    assert "mean_rms" in energy
    assert "spikes" in energy
    assert energy["max_rms"] >= 0


def test_visual_motion_analysis():
    test_video = "storage/test_synth.mp4"
    motion_timeline = analyze_visual_motion(test_video, sample_fps=2.0)
    print(f"[Visual Signals] Motion samples: {len(motion_timeline)}")
    assert isinstance(motion_timeline, list)
    if motion_timeline:
        assert "time" in motion_timeline[0]
        assert "motion_score" in motion_timeline[0]


def test_gaming_layout_detection():
    gaming_video = "storage/temp/test_mock_gaming.mp4"
    create_mock_gaming_video(gaming_video, duration=4)

    layout = detect_gaming_layout(gaming_video)
    print(f"\n[Layout Detection] Layout info: {layout}")
    assert "is_gaming_split" in layout
    assert "cam_crop" in layout
    assert "game_crop" in layout
    assert "layout" in layout


def test_gaming_split_screen_render():
    gaming_video = "storage/temp/test_mock_gaming.mp4"
    if not os.path.exists(gaming_video):
        create_mock_gaming_video(gaming_video, duration=4)

    out_clip = "storage/clips/test_gaming_split_916.mp4"
    os.makedirs("storage/clips", exist_ok=True)

    # Test gaming split screen rendering (Top 50% webcam + Bottom 50% gameplay)
    ok = render_clip(
        video_path=gaming_video,
        start_time=0.5,
        end_time=3.5,
        output_path=out_clip,
        aspect_ratio="9:16",
        reframe_strategy="split_screen_gaming",
        normalize_audio=True
    )

    assert ok is True
    assert os.path.exists(out_clip)
    assert os.path.getsize(out_clip) > 1000

    # Probe output video to verify 1080x1920 9:16 vertical resolution
    meta = probe_video(out_clip)
    print(f"\n[Gaming Split Output] Resolution: {meta['width']}x{meta['height']}, Duration: {meta['duration']}s")
    assert meta["width"] == 1080
    assert meta["height"] == 1920
    assert meta["duration"] > 2.0


def test_multi_signal_highlight_scoring():
    # Mock transcript segments
    transcript_segments = [
        {"start": 1.0, "end": 15.0, "text": "Alright guys, welcome back to the live stream today we are playing."},
        {"start": 16.0, "end": 45.0, "text": "OH MY GOD NO WAY DID YOU SEE THAT CLUTCH HEADSHOT INSANE PLAY BRO!"},
        {"start": 46.0, "end": 80.0, "text": "Let me explain the strategy here and how the secret technique actually works."}
    ]

    audio_signals = {
        "spikes": [20.0, 25.0, 30.0],
        "mean_rms": 0.05,
        "max_rms": 0.35,
        "timeline": []
    }

    motion_signals = [
        {"time": 20.0, "motion_score": 85.0, "is_high_action": True},
        {"time": 25.0, "motion_score": 92.0, "is_high_action": True}
    ]

    scene_cuts = [15.5, 45.2]

    # Run multi-signal candidate extraction
    candidates = extract_candidates_heuristic(
        segments=transcript_segments,
        total_duration=85.0,
        scene_cuts=scene_cuts,
        min_dur=15,
        max_dur=45,
        target_count=2,
        audio_energy=audio_signals,
        motion_energy=motion_signals
    )

    print(f"\n[Multi-Signal Engine] Extracted {len(candidates)} candidates:")
    for c in candidates:
        print(f"  • [{c.get('tags', ['Highlight'])[0]}] Score: {c.get('engagement_score', 0):.1f} | '{c.get('title')}' ({c.get('start_time'):.1f}s - {c.get('end_time'):.1f}s)")

    assert len(candidates) >= 1
    # Check that highest scoring candidate captures the clutch gaming reaction
    top_candidate = candidates[0]
    assert top_candidate["engagement_score"] >= 80


if __name__ == "__main__":
    tests = [
        ("Hardware Encoder Detection", test_hardware_encoder_detection),
        ("Audio Energy RMS Analysis", test_audio_energy_analysis),
        ("Visual Motion Analysis", test_visual_motion_analysis),
        ("Gaming Layout Detection", test_gaming_layout_detection),
        ("Gaming Split Screen Render", test_gaming_split_screen_render),
        ("Multi-Signal Highlight Scoring", test_multi_signal_highlight_scoring),
    ]

    print("\n==================================================")
    print("🚀 RUNNING HIGH-SPEED GAMING & SPLIT-SCREEN TESTS")
    print("==================================================")
    passed = 0
    for name, test_func in tests:
        try:
            print(f"\n▶ Running: {name}...")
            test_func()
            print(f"✔ PASSED: {name}")
            passed += 1
        except Exception as e:
            print(f"❌ FAILED: {name} - {e}")
            import traceback
            traceback.print_exc()

    print("\n==================================================")
    print(f"🏁 RESULT: {passed}/{len(tests)} tests passed")
    print("==================================================")
    if passed != len(tests):
        exit(1)
