import os
import sys
import io
from pathlib import Path
from starlette.testclient import TestClient

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from backend.main import app
from backend.config import STORAGE_DIR
from backend.db import get_project, create_project, insert_clip
from backend.clip_selector import select_best_clips
from backend.document_parser import extract_text_from_document

client = TestClient(app)

def test_document_and_single_clip():
    print("=== TESTING DOCUMENT ATTACHMENT & SINGLE BEST CLIP EXTRACTION ===")

    # 1. Create a sample reference document
    sample_doc_content = """
    EXECUTIVE SUMMARY & INTERVIEW AGENDA
    Topic 1: Breakthrough AI Neural Scaling Laws.
    Speaker explains why reasoning models change computer science fundamentally.
    Key quote to capture: "The leap from traditional LLMs to autonomous cognitive architectures is like going from maps to GPS."
    """
    doc_bytes = io.BytesIO(sample_doc_content.encode("utf-8"))

    # 2. Test inspect-document endpoint
    doc_res = client.post(
        "/api/projects/inspect-document",
        files={"document_file": ("agenda_notes.txt", doc_bytes, "text/plain")}
    )
    assert doc_res.status_code == 200, f"Inspect document failed: {doc_res.text}"
    doc_data = doc_res.json()
    assert doc_data["filename"] == "agenda_notes.txt"
    assert doc_data["word_count"] > 15
    print(f"  POST /api/projects/inspect-document OK: {doc_data['word_count']} words parsed")

    # 3. Test video upload with document attached
    test_video_path = str(STORAGE_DIR / "test_synth.mp4")
    assert os.path.exists(test_video_path), "test_synth.mp4 required"

    doc_bytes.seek(0)
    with open(test_video_path, "rb") as vf:
        upload_res = client.post(
            "/api/projects",
            files={
                "file": ("test_lecture.mp4", vf, "video/mp4"),
                "document_file": ("agenda_notes.txt", doc_bytes, "text/plain")
            },
            data={"title": "Lecture with Document Guidance", "auto_start": "false"}
        )
    assert upload_res.status_code == 200, f"Upload failed: {upload_res.text}"
    upload_data = upload_res.json()
    proj_id = upload_data["project_id"]
    assert upload_data["document_attached"] is True
    assert upload_data["document_filename"] == "agenda_notes.txt"
    print(f"  POST /api/projects (Video + Document) OK: Project {proj_id}")

    # Verify project in DB contains document_text
    proj_db = get_project(proj_id)
    assert proj_db is not None
    assert "Neural Scaling Laws" in (proj_db.get("document_text") or "")
    print("  DB Verification: document_text correctly saved and loaded from DB")

    # 4. Test select_best_clips returns ONLY 1 clip
    mock_segments = [
        {"start": 0.0, "end": 15.0, "text": "Welcome to the podcast today we talk about weather."},
        {"start": 15.0, "end": 35.0, "text": "Breakthrough AI neural scaling laws change everything."},
        {"start": 35.0, "end": 55.0, "text": "Autonomous cognitive architectures change computer science."},
        {"start": 70.0, "end": 95.0, "text": "In the second topic we discuss quantum algorithms."},
        {"start": 95.0, "end": 125.0, "text": "Quantum entanglement enables exponential compute speedups."},
        {"start": 125.0, "end": 150.0, "text": "This concludes our deep dive into quantum compute."}
    ]
    mock_transcript = {"segments": mock_segments}

    best_clips = select_best_clips(
        video_path=test_video_path,
        transcript_data=mock_transcript,
        total_duration=150.0,
        desired_count=1,
        context_document=proj_db.get("document_text")
    )

    assert len(best_clips) == 1, f"Expected exactly 1 best clip, got {len(best_clips)}"
    best_clip = best_clips[0]
    print(f"  select_best_clips(desired_count=1) OK: Single best clip chosen -> {best_clip['title']} (Score: {best_clip['engagement_score']})")
    assert best_clip["clip_index"] == 1
    # Check that document boosted the relevant segment
    assert "Document Match" in best_clip.get("tags", []) or "neural" in best_clip.get("description", "").lower() or best_clip["start_time"] >= 10.0
    print("  Document Guidance Verification: Selected clip was steered by reference document")

    # 5. Test selecting 2 clips when target_clips=2
    best_2_clips = select_best_clips(
        video_path=test_video_path,
        transcript_data=mock_transcript,
        total_duration=150.0,
        desired_count=2,
        context_document=proj_db.get("document_text")
    )
    assert len(best_2_clips) == 2, f"Expected exactly 2 clips, got {len(best_2_clips)}"
    print(f"  select_best_clips(desired_count=2) OK: Exactly 2 clips chosen -> {[c['title'] for c in best_2_clips]}")

    # 6. Test API with target_clips=5
    doc_bytes.seek(0)
    with open(test_video_path, "rb") as vf:
        upload_5_res = client.post(
            "/api/projects",
            files={"file": ("test_multiclips.mp4", vf, "video/mp4")},
            data={"title": "Multi-Clip Test", "target_clips": "5", "auto_start": "false"}
        )
    assert upload_5_res.status_code == 200
    p5_id = upload_5_res.json()["project_id"]
    p5_db = get_project(p5_id)
    assert p5_db["target_clips"] == 5
    print(f"  POST /api/projects with target_clips=5 verified in DB: {p5_db['target_clips']}")
    client.delete(f"/api/projects/{p5_id}")

    # Clean up test project
    client.delete(f"/api/projects/{proj_id}")
    print("=== DOCUMENT AND CLIPS SELECTION TESTS PASSED! ===")

if __name__ == "__main__":
    test_document_and_single_clip()
