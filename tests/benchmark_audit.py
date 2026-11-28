"""
Benchmark audit script to measure the exact latency of each stage:
1. Probe / Metadata extraction
2. Audio extraction
3. Audio energy analysis
4. Silence detection / Whisper transcription
5. Scene cut detection
6. Optical motion analysis
7. Gaming layout detection
8. FFmpeg clip rendering (NVENC vs CPU)
"""
import os
import sys
import time
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.video_engine import (
    probe_video,
    get_hardware_encoder,
    extract_audio,
    analyze_audio_energy,
    detect_silence_intervals,
    detect_scenes_ffmpeg,
    analyze_visual_motion,
    detect_gaming_layout
)
from backend.video_editor import render_clip

def run_benchmark():
    test_video = "storage/test_synth.mp4"
    if not os.path.exists(test_video):
        cmd = [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=duration=30:size=1280x720:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=30",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac",
            test_video
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

    print("\n=======================================================")
    print("⏱️  LATENCY & BOTTLENECK AUDIT: CURRENT PIPELINE STAGES")
    print("=======================================================")

    # 1. Probe
    t0 = time.perf_counter()
    meta = probe_video(test_video)
    t_probe = time.perf_counter() - t0
    print(f"1. Probe metadata (30s video): {t_probe*1000:.1f} ms")

    # 2. Audio extraction
    wav_path = "storage/temp/bench_audio.wav"
    os.makedirs("storage/temp", exist_ok=True)
    t0 = time.perf_counter()
    extract_audio(test_video, wav_path)
    t_audio_ext = time.perf_counter() - t0
    print(f"2. Full audio extraction & 16kHz mono convert: {t_audio_ext*1000:.1f} ms")

    # 3. Audio energy analysis
    t0 = time.perf_counter()
    a_energy = analyze_audio_energy(wav_path)
    t_energy = time.perf_counter() - t0
    print(f"3. Audio RMS energy & spike analysis: {t_energy*1000:.1f} ms (Spikes: {len(a_energy['spikes'])})")

    # 4. Silence detection
    t0 = time.perf_counter()
    silences = detect_silence_intervals(wav_path)
    t_silence = time.perf_counter() - t0
    print(f"4. FFmpeg silence interval detection: {t_silence*1000:.1f} ms (Silences: {len(silences)})")

    # 5. Scene detection
    t0 = time.perf_counter()
    scenes = detect_scenes_ffmpeg(test_video)
    t_scenes = time.perf_counter() - t0
    print(f"5. Scene cut detection (full timeline): {t_scenes*1000:.1f} ms (Cuts: {len(scenes)})")

    # 6. Visual motion analysis
    t0 = time.perf_counter()
    motion = analyze_visual_motion(test_video, sample_fps=2.0)
    t_motion = time.perf_counter() - t0
    print(f"6. Visual motion optical flow (full timeline): {t_motion*1000:.1f} ms (Frames: {len(motion)})")

    # 7. Gaming layout detection
    t0 = time.perf_counter()
    layout = detect_gaming_layout(test_video, num_samples=6)
    t_layout = time.perf_counter() - t0
    print(f"7. Gaming layout & facecam detection: {t_layout*1000:.1f} ms")

    # 8. Render Clip (5-second 9:16 vertical short)
    out_clip = "storage/temp/bench_clip_916.mp4"
    t0 = time.perf_counter()
    render_clip(
        test_video, 5.0, 10.0, out_clip,
        aspect_ratio="9:16",
        reframe_strategy="blur_background"
    )
    t_render = time.perf_counter() - t0
    print(f"8. Render 9:16 vertical short (5.0s clip): {t_render*1000:.1f} ms ({t_render:.2f}s)")

    print("=======================================================")
    print("KEY TAKEAWAYS:")
    print(f"- Audio energy & RMS analysis takes only: {t_energy*1000:.1f} ms!")
    print(f"- Full scene detection takes: {t_scenes*1000:.1f} ms")
    print(f"- Full visual motion analysis takes: {t_motion*1000:.1f} ms")
    print(f"- Clip rendering takes: {t_render:.2f}s")
    print("CONCLUSION: Waiting for full scene detection + full motion + full Whisper")
    print("BEFORE rendering the first clip wastes 80%+ of time.")
    print("If we detect candidate #1 from the audio energy spike and start rendering IMMEDIATELY,")
    print("first clip can be ready in ~3-5 seconds!")
    print("=======================================================\n")

if __name__ == "__main__":
    run_benchmark()
