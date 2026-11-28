import os
import sys
import io
import time
from pathlib import Path
from starlette.testclient import TestClient

# Add project root to sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from backend.main import app
from backend.config import STORAGE_DIR

client = TestClient(app)

def test_api_full_suite():
    print("=== TESTING FASTAPI ENDPOINTS ===")

    # 1. GET /api/stats
    res = client.get("/api/stats")
    assert res.status_code == 200, f"Stats failed: {res.text}"
    stats = res.json()
    assert "total_projects" in stats and "total_clips" in stats
    print("  GET /api/stats OK:", stats)

    # 2. GET /api/settings & POST /api/settings
    res = client.get("/api/settings")
    assert res.status_code == 200
    print("  GET /api/settings OK")

    patch_settings = {
        "preferred_provider": "auto",
        "default_num_clips": 10,
        "default_aspect_ratio": "9:16",
        "min_clip_duration": 20,
        "max_clip_duration": 90,
        "caption_style": "bold_yellow",
        "add_hook_banner": True
    }
    post_res = client.post("/api/settings", json=patch_settings)
    assert post_res.status_code == 200
    print("  POST /api/settings OK")

    # 3. POST /api/projects (Upload video file)
    test_video_path = str(STORAGE_DIR / "test_synth.mp4")
    assert os.path.exists(test_video_path), "test_synth.mp4 required"

    with open(test_video_path, "rb") as vf:
        upload_res = client.post(
            "/api/projects",
            files={"file": ("test_podcast.mp4", vf, "video/mp4")},
            data={"title": "Test AI Podcast Ep 1", "auto_start": "false"}
        )
    assert upload_res.status_code == 200, f"Upload failed: {upload_res.text}"
    upload_data = upload_res.json()
    project_id = upload_data["project_id"]
    print(f"  POST /api/projects OK: Project created {project_id}")

    # 4. GET /api/projects/{id}
    proj_res = client.get(f"/api/projects/{project_id}")
    assert proj_res.status_code == 200
    proj_data = proj_res.json()
    assert proj_data["title"] == "Test AI Podcast Ep 1"
    print("  GET /api/projects/{id} OK")

    # 5. Insert mock clips to test clip endpoints
    import shutil
    from backend.db import insert_clip, list_clips_for_project
    test_rendered_clip = str(STORAGE_DIR / "clips" / f"test_clip_{project_id}.mp4")
    shutil.copyfile(test_video_path, test_rendered_clip)

    clip_id = insert_clip({
        "project_id": project_id,
        "clip_index": 1,
        "title": "Opening Secret to Viral Growth",
        "description": "Guest explains viral retention algorithms",
        "reason": "Strong curiosity gap and high energy hook",
        "hook": "Watch this before posting your next video!",
        "engagement_score": 95,
        "start_time": 1.0,
        "end_time": 6.0,
        "duration": 5.0,
        "aspect_ratio": "9:16",
        "caption_style": "bold_yellow",
        "reframe_strategy": "blur_background",
        "rendered_clip_path": test_rendered_clip,
        "status": "ready"
    })
    print(f"  Inserted test clip {clip_id}")

    # 6. GET /api/projects/{id}/clips
    clips_res = client.get(f"/api/projects/{project_id}/clips")
    assert clips_res.status_code == 200
    clips_list = clips_res.json()
    assert len(clips_list) >= 1
    print(f"  GET /api/projects/{id}/clips OK: {len(clips_list)} clips returned")

    # 7. GET /api/clips/{id}
    single_res = client.get(f"/api/clips/{clip_id}")
    assert single_res.status_code == 200
    assert single_res.json()["title"] == "Opening Secret to Viral Growth"
    print("  GET /api/clips/{id} OK")

    # 8. PATCH /api/clips/{id} (Edit trim and title)
    patch_res = client.patch(f"/api/clips/{clip_id}", json={
        "title": "Updated: Viral Growth Secrets Revealed",
        "start_time": 1.5,
        "end_time": 6.5
    })
    assert patch_res.status_code == 200
    updated_clip = patch_res.json()
    assert updated_clip["title"] == "Updated: Viral Growth Secrets Revealed"
    assert updated_clip["duration"] == 5.0
    print("  PATCH /api/clips/{id} OK")

    # 9. GET /api/clips/{id}/download
    download_res = client.get(f"/api/clips/{clip_id}/download")
    assert download_res.status_code == 200
    assert download_res.headers["content-type"] == "video/mp4"
    assert len(download_res.content) > 1000
    print(f"  GET /api/clips/{{id}}/download OK: {len(download_res.content)} bytes downloaded")

    # 10. GET /api/projects/{id}/download-zip
    zip_res = client.get(f"/api/projects/{project_id}/download-zip")
    assert zip_res.status_code == 200
    assert "zip" in zip_res.headers["content-type"].lower()
    assert len(zip_res.content) > 1000
    print(f"  GET /api/projects/{{id}}/download-zip OK: {len(zip_res.content)} bytes ZIP downloaded")

    # 11. Clean up test project
    del_res = client.delete(f"/api/projects/{project_id}")
    assert del_res.status_code == 200
    print("  DELETE /api/projects/{id} OK")

    print("=== ALL API ENDPOINTS VERIFIED & WORKING! ===")

if __name__ == "__main__":
    test_api_full_suite()
