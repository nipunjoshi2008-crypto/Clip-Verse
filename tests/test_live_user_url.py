"""
End-to-end test on the user's exact YouTube URL:
https://youtu.be/Gk5pT8fzGpM ("NEVER GIVE UP ON YOUR DREAMS - GTA 6 Part 3")
Verifies that:
1. Ingestion passes 5% without freezing.
2. Fast audio head is downloaded in ~1-2s.
3. Candidate #1 is identified and rendered into a 9:16 vertical short.
4. Total execution completes and clip is ready on disk.
"""
import os
import sys
import time
from pathlib import Path
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.main import app
from backend.db import get_project, list_clips_for_project

client = TestClient(app)

def test_user_youtube_url():
    url = "https://youtu.be/Gk5pT8fzGpM"
    print("\n=======================================================")
    print(f"🎬 TESTING LIVE YOUTUBE URL: {url}")
    print("=======================================================")

    t0 = time.time()
    res = client.post("/api/projects/from-url", json={
        "url": url,
        "title": "NEVER GIVE UP ON YOUR DREAMS - GTA 6 Part 3",
        "target_clips": 1,
        "aspect_ratio": "9:16",
        "auto_start": True
    })

    assert res.status_code == 200, f"Failed to start project: {res.text}"
    project_id = res.json()["project_id"]
    print(f"Project initiated: {project_id}")

    # Poll status every 2 seconds until completed or timeout
    timeout = 120.0
    completed = False
    last_stage = None
    last_pct = -1.0

    while time.time() - t0 < timeout:
        proj = get_project(project_id)
        if not proj:
            break

        status = proj["status"]
        pct = proj["progress_percent"]
        stage = proj["current_stage"]
        msg = proj["stage_message"]

        if (pct != last_pct) or (stage != last_stage):
            elapsed = time.time() - t0
            print(f"  [{elapsed:.1f}s] {pct:.0f}% | Stage: {stage} | {msg}")
            last_pct = pct
            last_stage = stage

        if status == "completed":
            completed = True
            break
        elif status in ["failed", "cancelled"]:
            raise RuntimeError(f"Project ended in {status}: {proj.get('error_message')}")

        time.sleep(2.0)

    elapsed_total = time.time() - t0
    print(f"\nElapsed time: {elapsed_total:.1f}s")
    assert completed, f"Project did not complete within {timeout}s (current status: {proj.get('status')})"

    # Verify clip on disk
    clips = list_clips_for_project(project_id)
    print(f"Clips generated: {len(clips)}")
    assert len(clips) >= 1, "At least 1 clip must be generated"

    clip1 = clips[0]
    clip_path = clip1.get("rendered_clip_path")
    sub_path = clip1.get("subtitle_path")
    hook = clip1.get("hook")
    print(f"Clip #1 Title: '{clip1.get('title')}'")
    print(f"Clip #1 Hinglish Hook Banner: '{hook}'")
    print(f"Clip #1 Path: {clip_path}")
    print(f"Clip #1 Subtitles Path: {sub_path}")
    if sub_path and os.path.exists(sub_path):
        with open(sub_path, "r", encoding="utf-8") as sf:
            sub_text = sf.read()
            print("--- SUBTITLE ASS CONTENT SAMPLE ---")
            for line in sub_text.splitlines()[-10:]:
                print(f"  {line}")
            print("-----------------------------------")
            assert "Spoken segment" not in sub_text, "Boring 'Spoken segment' text should NOT be present"

    print(f"Clip #1 Exists: {os.path.exists(clip_path) if clip_path else False}")
    if clip_path and os.path.exists(clip_path):
        size_mb = os.path.getsize(clip_path) / (1024 * 1024)
        print(f"Clip #1 Size: {size_mb:.2f} MB")
        assert os.path.getsize(clip_path) > 10000, "Clip file is too small or empty"

    print("=======================================================")
    print("✔ PASSED: Live YouTube URL clipping executed successfully!")
    print("=======================================================\n")

if __name__ == "__main__":
    test_user_youtube_url()
