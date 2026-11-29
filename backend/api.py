import os
import json
import uuid
import zipfile
import asyncio
import io
import queue
from pathlib import Path
from typing import Dict, Any, Optional, List
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, BackgroundTasks, Query, Request
from fastapi.responses import JSONResponse, FileResponse, StreamingResponse
from pydantic import BaseModel

from backend.config import UPLOAD_DIR, CLIPS_DIR, EXPORT_DIR, STORAGE_DIR
from backend.db import (
    get_studio_stats, list_projects, get_project, create_project, delete_project,
    list_clips_for_project, get_clip, update_clip,
    get_all_settings, update_setting, get_setting
)
from backend.task_queue import (
    worker_instance, cancel_project_job, subscribe_to_project, unsubscribe_from_project
)
from backend.video_editor import generate_ass_subtitles, render_clip
from backend.url_downloader import fetch_video_info
from backend.document_parser import extract_text_from_document
from backend.ai_engine import generate_hinglish_clip_hook_and_captions

router = APIRouter(prefix="/api")

def dispatch_project_job(project_id: str, timeout_sec: float = 45.0):
    """
    Intelligently dispatch project processing.
    On Vercel Serverless (where daemon threads freeze upon response return),
    runs synchronously for up to timeout_sec to generate clips in-flight.
    On persistent local or VM servers, enqueues to background worker thread.
    """
    if os.getenv("VERCEL"):
        import threading
        vt = threading.Thread(target=worker_instance._process_project_pipeline, args=(project_id,), daemon=True)
        vt.start()
        vt.join(timeout=timeout_sec)
    else:
        worker_instance.enqueue_project(project_id)

# Schemas
class SettingsUpdate(BaseModel):
    gemini_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None
    preferred_provider: Optional[str] = None
    default_num_clips: Optional[int] = None
    min_clip_duration: Optional[int] = None
    max_clip_duration: Optional[int] = None
    default_aspect_ratio: Optional[str] = None
    reframe_strategy: Optional[str] = None
    caption_style: Optional[str] = None
    audio_normalization: Optional[bool] = None
    add_hook_banner: Optional[bool] = None

class ClipUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    hook: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    aspect_ratio: Optional[str] = None
    caption_style: Optional[str] = None
    reframe_strategy: Optional[str] = None

class InspectUrlRequest(BaseModel):
    url: str

class UrlProjectRequest(BaseModel):
    url: str
    title: Optional[str] = None
    auto_start: Optional[bool] = True
    aspect_ratio: Optional[str] = "9:16"
    target_clips: Optional[int] = 10
    layout: Optional[str] = "auto"

# Stats
@router.get("/stats")
async def get_stats():
    return get_studio_stats()

# Settings
@router.get("/settings")
async def get_settings():
    all_s = get_all_settings()
    # Mask API keys for security in UI responses
    masked = {}
    for k, v in all_s.items():
        if "api_key" in k and isinstance(v, str) and v:
            if len(v) > 8:
                masked[k] = v[:4] + "..." + v[-4:]
            else:
                masked[k] = "******"
            masked[f"{k}_configured"] = True
        else:
            masked[k] = v
    return masked

@router.post("/settings")
async def save_settings(payload: SettingsUpdate):
    updates = payload.model_dump(exclude_unset=True)
    for k, v in updates.items():
        if v is not None:
            # Don't overwrite with masked string
            if "api_key" in k and "..." in str(v):
                continue
            update_setting(k, v)
    return {"status": "success", "message": "Settings updated"}

# Projects
@router.get("/projects")
async def get_all_projects():
    return list_projects()

@router.post("/projects")
async def upload_video(
    file: UploadFile = File(...),
    document_file: Optional[UploadFile] = File(None),
    title: Optional[str] = Form(None),
    auto_start: Optional[bool] = Form(True),
    target_clips: int = Form(1),
    layout: Optional[str] = Form("auto")
):
    """
    Handle video file upload streaming in chunks to prevent memory bloat,
    with optional reference document (PDF, DOCX, TXT) to steer AI clipping,
    user-specified target clips count, and layout strategy.
    """
    if layout and layout.strip():
        update_setting("reframe_strategy", layout.strip())
    original_filename = file.filename or "video.mp4"
    proj_title = title if title and title.strip() else Path(original_filename).stem

    # Generate safe unique filename
    file_ext = Path(original_filename).suffix.lower() or ".mp4"
    unique_name = f"{uuid.uuid4().hex[:12]}_{original_filename}"
    save_path = UPLOAD_DIR / unique_name

    total_size = 0
    # Stream write in 1MB chunks
    with open(save_path, "wb") as f:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
            total_size += len(chunk)

    # Process optional reference document
    doc_path = None
    doc_filename = None
    doc_text = None
    if document_file and document_file.filename:
        doc_filename = document_file.filename
        doc_unique_name = f"{uuid.uuid4().hex[:12]}_{doc_filename}"
        doc_save_path = UPLOAD_DIR / doc_unique_name
        with open(doc_save_path, "wb") as df:
            while True:
                d_chunk = await document_file.read(1024 * 1024)
                if not d_chunk:
                    break
                df.write(d_chunk)
        doc_path = str(doc_save_path)
        doc_text = extract_text_from_document(doc_path)

    project_id = create_project(
        title=proj_title,
        original_filename=original_filename,
        file_path=str(save_path),
        file_size=total_size,
        document_path=doc_path,
        document_filename=doc_filename,
        document_text=doc_text,
        target_clips=target_clips
    )

    if auto_start:
        dispatch_project_job(project_id)

    return {
        "status": "success",
        "project_id": project_id,
        "title": proj_title,
        "file_size": total_size,
        "target_clips": target_clips,
        "document_attached": bool(doc_filename),
        "document_filename": doc_filename
    }

@router.post("/projects/inspect-document")
async def inspect_document_endpoint(document_file: UploadFile = File(...)):
    """
    Inspect an uploaded document, return summary info (filename, size, word count, excerpt).
    """
    filename = document_file.filename or "document.txt"
    temp_path = UPLOAD_DIR / f"temp_{uuid.uuid4().hex[:8]}_{filename}"
    with open(temp_path, "wb") as f:
        while True:
            chunk = await document_file.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
    
    text = extract_text_from_document(str(temp_path))
    words = text.split()
    preview = " ".join(words[:40]) + ("..." if len(words) > 40 else "")
    
    try:
        os.remove(temp_path)
    except Exception:
        pass

    return {
        "status": "success",
        "filename": filename,
        "word_count": len(words),
        "preview": preview
    }

@router.post("/projects/inspect-url")
async def inspect_url_endpoint(payload: InspectUrlRequest):
    """
    Fetch metadata (title, duration, thumbnail, channel) for a YouTube/video link
    to render instant preview in the UI before importing.
    """
    url = payload.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL cannot be empty")
    try:
        info = fetch_video_info(url)
        return {"status": "success", "info": info}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/projects/from-url")
async def create_project_from_url_endpoint(request: Request):
    """
    Create a new auto-clipping project directly from a YouTube video,
    YouTube live stream, or web video link, with optional reference document.
    Supports both JSON and multipart/form-data.
    """
    content_type = request.headers.get("content-type", "")
    doc_path = None
    doc_filename = None
    doc_text = None
    custom_title = None
    auto_start = True
    target_clips = 1
    layout = "auto"

    if "application/json" in content_type:
        body = await request.json()
        url = body.get("url", "").strip()
        custom_title = body.get("title")
        auto_start = body.get("auto_start", True)
        target_clips = int(body.get("target_clips") or 1)
        layout = body.get("layout", "auto")
    else:
        form = await request.form()
        url = str(form.get("url", "")).strip()
        custom_title = form.get("title")
        auto_start = str(form.get("auto_start", "true")).lower() in ("true", "1")
        target_clips = int(form.get("target_clips") or 1)
        layout = str(form.get("layout", "auto"))

        doc_upload = form.get("document_file")
        if doc_upload and hasattr(doc_upload, "filename") and doc_upload.filename:
            doc_filename = doc_upload.filename
            doc_unique_name = f"{uuid.uuid4().hex[:12]}_{doc_filename}"
            doc_save_path = UPLOAD_DIR / doc_unique_name
            with open(doc_save_path, "wb") as df:
                while True:
                    d_chunk = await doc_upload.read(1024 * 1024)
                    if not d_chunk:
                        break
                    df.write(d_chunk)
            doc_path = str(doc_save_path)
            doc_text = extract_text_from_document(doc_path)

    if layout and layout.strip():
        update_setting("reframe_strategy", layout.strip())

    if not url:
        raise HTTPException(status_code=400, detail="URL cannot be empty")

    try:
        info = fetch_video_info(url)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid video link: {str(e)}")

    proj_title = custom_title.strip() if (custom_title and custom_title.strip()) else info.get("title", "YouTube Video")
    safe_filename = "".join(c for c in proj_title if c.isalnum() or c in (" ", "-", "_")).strip()[:60] + ".mp4"

    project_id = create_project(
        title=proj_title,
        original_filename=safe_filename,
        file_path=url,  # Initially points to URL; task_queue downloads it into UPLOAD_DIR
        file_size=0,
        source_url=url,
        document_path=doc_path,
        document_filename=doc_filename,
        document_text=doc_text,
        target_clips=target_clips
    )

    if auto_start:
        dispatch_project_job(project_id)

    return {
        "status": "success",
        "project_id": project_id,
        "title": proj_title,
        "duration": info.get("duration", 0),
        "thumbnail": info.get("thumbnail", ""),
        "uploader": info.get("uploader", ""),
        "target_clips": target_clips,
        "document_attached": bool(doc_filename),
        "document_filename": doc_filename
    }

@router.get("/projects/{project_id}")
async def get_project_details(project_id: str):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    if os.getenv("VERCEL") and proj.get("status") in ("queued", "processing"):
        # Keep worker active during serverless polling
        worker_instance.advance_processing_if_needed(project_id)
        proj = get_project(project_id) or proj

    # Parse JSON fields for clean response
    if proj.get("transcript_json"):
        try:
            proj["transcript"] = json.loads(proj["transcript_json"])
        except Exception:
            proj["transcript"] = None
    if proj.get("scenes_json"):
        try:
            proj["scenes"] = json.loads(proj["scenes_json"])
        except Exception:
            proj["scenes"] = []

    clips = list_clips_for_project(project_id)
    proj["clips"] = clips
    return proj

@router.delete("/projects/{project_id}")
async def delete_project_endpoint(project_id: str):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    # Clean up uploaded files and clips
    try:
        if os.path.exists(proj["file_path"]):
            os.remove(proj["file_path"])
    except Exception:
        pass

    clips = list_clips_for_project(project_id)
    for c in clips:
        for p in [c.get("rendered_clip_path"), c.get("subtitle_path")]:
            if p and os.path.exists(p):
                try: os.remove(p)
                except Exception: pass

    delete_project(project_id)
    return {"status": "success", "message": f"Project {project_id} deleted"}

@router.post("/projects/{project_id}/process")
async def start_processing(project_id: str):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    dispatch_project_job(project_id)
    return {"status": "success", "message": f"Project {project_id} enqueued"}

@router.post("/projects/{project_id}/cancel")
async def cancel_processing(project_id: str):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    cancel_project_job(project_id)
    return {"status": "success", "message": f"Project {project_id} cancellation requested"}

@router.post("/projects/{project_id}/retry")
async def retry_processing(project_id: str):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    dispatch_project_job(project_id)
    return {"status": "success", "message": f"Project {project_id} retrying"}

@router.get("/projects/{project_id}/events")
async def stream_project_events(project_id: str):
    """
    Server-Sent Events (SSE) endpoint for real-time progress updates.
    Replays current project state, active tasks, and all ready clips immediately upon connection.
    """
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    q = subscribe_to_project(project_id)

    async def event_generator():
        try:
            # Query existing clips from DB
            existing_clips = list_clips_for_project(project_id)
            ready_clips = [c for c in existing_clips if c.get("status") == "ready"]
            total_target = proj.get("target_clips") or 1

            # 1. Send initial state immediately
            initial = {
                "project_id": project_id,
                "status": proj["status"],
                "stage": proj["current_stage"],
                "percent": proj["progress_percent"],
                "message": proj["stage_message"],
                "ready_count": len(ready_clips),
                "total_count": total_target,
                "active_tasks": {
                    "ingest": "done" if proj["progress_percent"] >= 15 else "running",
                    "audio": "done" if proj["progress_percent"] >= 45 else ("running" if proj["progress_percent"] >= 15 else "pending"),
                    "visual": "done" if proj["progress_percent"] >= 70 else ("running" if proj["progress_percent"] >= 30 else "pending"),
                    "render": "done" if proj["status"] == "completed" else ("running" if proj["progress_percent"] >= 25 else "pending")
                }
            }
            yield f"data: {json.dumps(initial)}\n\n"

            # 2. Replay all clips that are already ready so client gets them immediately
            for c in ready_clips:
                clip_evt = {
                    "project_id": project_id,
                    "status": proj["status"],
                    "stage": "rendering_clips",
                    "percent": proj["progress_percent"],
                    "clip": {
                        "id": c["id"],
                        "clip_index": c.get("clip_index", 1),
                        "title": c.get("title", "Highlight"),
                        "category": c.get("category", "Highlight"),
                        "engagement_score": c.get("engagement_score", 95),
                        "duration": c.get("duration", 0),
                        "video_url": f"/api/clips/{c['id']}/stream",
                        "download_url": f"/api/clips/{c['id']}/download",
                        "rendered_clip_path": c.get("rendered_clip_path")
                    },
                    "ready_count": len(ready_clips),
                    "total_count": total_target
                }
                yield f"data: {json.dumps(clip_evt)}\n\n"

            # If project is already completed or failed, terminate cleanly
            if proj["status"] in ["completed", "failed", "cancelled"]:
                return

            while True:
                # Polling queue non-blockingly with asyncio sleep
                try:
                    event = q.get_nowait()
                    yield f"data: {json.dumps(event)}\n\n"
                    if event.get("status") in ["completed", "failed", "cancelled"]:
                        break
                except queue.Empty:
                    await asyncio.sleep(0.5)
        finally:
            unsubscribe_from_project(project_id, q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )

# Clips
@router.get("/projects/{project_id}/clips")
async def get_project_clips(project_id: str):
    return list_clips_for_project(project_id)

@router.get("/clips/{clip_id}")
async def get_single_clip(clip_id: str):
    clip = get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    return clip

@router.patch("/clips/{clip_id}")
async def patch_clip(clip_id: str, payload: ClipUpdate):
    clip = get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    updates = payload.model_dump(exclude_unset=True)
    if "start_time" in updates and "end_time" in updates:
        updates["duration"] = round(updates["end_time"] - updates["start_time"], 2)

    update_clip(clip_id, updates)
    return get_clip(clip_id)

@router.post("/clips/{clip_id}/render")
async def re_render_clip(clip_id: str, background_tasks: BackgroundTasks):
    clip = get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    proj = get_project(clip["project_id"])
    if not proj:
        raise HTTPException(status_code=404, detail="Parent project not found")

    def _render_task():
        update_clip(clip_id, {"status": "rendering"})
        
        # Load transcript for subtitles
        transcript_data = {}
        if proj.get("transcript_json"):
            try: transcript_data = json.loads(proj["transcript_json"])
            except Exception: pass

        sub_path = str(STORAGE_DIR / "subtitles" / f"{clip_id}.ass")
        hinglish_meta = generate_hinglish_clip_hook_and_captions(
            clip=clip,
            project_title=proj.get("title", ""),
            context_document=proj.get("document_text"),
            existing_transcript_segments=transcript_data.get("segments", [])
        )
        oneliner_text = clip.get("hook") or hinglish_meta.get("oneliner") or hinglish_meta.get("hook_banner")
        update_clip(clip_id, {"hook": oneliner_text})

        # Render strictly ONE oneliner sentence on the video (zero multiple captions)
        generate_ass_subtitles(
            segments=[],
            clip_start=clip["start_time"],
            clip_end=clip["end_time"],
            output_ass_path=sub_path,
            style_name=clip.get("caption_style", "bold_yellow"),
            oneliner_text=oneliner_text
        )

        out_path = str(STORAGE_DIR / "clips" / f"{clip_id}.mp4")
        ok = render_clip(
            video_path=proj["file_path"],
            start_time=clip["start_time"],
            end_time=clip["end_time"],
            output_path=out_path,
            aspect_ratio=clip.get("aspect_ratio", "9:16"),
            reframe_strategy=clip.get("reframe_strategy", "blur_background"),
            subtitle_ass_path=sub_path,
            normalize_audio=True
        )

        if ok:
            update_clip(clip_id, {
                "status": "ready",
                "rendered_clip_path": out_path,
                "subtitle_path": sub_path
            })
        else:
            update_clip(clip_id, {
                "status": "failed",
                "error_message": "Failed to re-render clip"
            })

    background_tasks.add_task(_render_task)
    return {"status": "rendering", "message": f"Clip {clip_id} re-rendering in background"}

@router.get("/clips/{clip_id}/download")
async def download_clip_file(clip_id: str):
    clip = get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    path = clip.get("rendered_clip_path")
    if not path or not os.path.exists(path):
        # On-demand fast render if downloading candidate clip
        proj = get_project(clip["project_id"])
        if not proj or not os.path.exists(proj["file_path"]):
            raise HTTPException(status_code=404, detail="Source video file not available")
        transcript_data = {}
        if proj.get("transcript_json"):
            try:
                transcript_data = json.loads(proj["transcript_json"])
            except Exception:
                pass
        sub_path = str(STORAGE_DIR / "subtitles" / f"{clip_id}.ass")
        hinglish_meta = generate_hinglish_clip_hook_and_captions(
            clip=clip,
            project_title=proj.get("title", ""),
            context_document=proj.get("document_text"),
            existing_transcript_segments=transcript_data.get("segments", [])
        )
        oneliner_text = clip.get("hook") or hinglish_meta.get("oneliner") or hinglish_meta.get("hook_banner")
        update_clip(clip_id, {"hook": oneliner_text})

        # Render strictly ONE oneliner sentence on the video (zero multiple captions)
        generate_ass_subtitles(
            segments=[],
            clip_start=clip["start_time"],
            clip_end=clip["end_time"],
            output_ass_path=sub_path,
            style_name=clip.get("caption_style", "bold_yellow"),
            oneliner_text=oneliner_text
        )
        out_path = str(STORAGE_DIR / "clips" / f"{clip_id}.mp4")
        ok = render_clip(
            video_path=proj["file_path"],
            start_time=clip["start_time"],
            end_time=clip["end_time"],
            output_path=out_path,
            aspect_ratio=clip.get("aspect_ratio", "9:16"),
            reframe_strategy=clip.get("reframe_strategy", "blur_background"),
            subtitle_ass_path=sub_path,
            normalize_audio=True
        )
        if ok:
            update_clip(clip_id, {
                "status": "ready",
                "rendered_clip_path": out_path,
                "subtitle_path": sub_path
            })
            path = out_path
        else:
            raise HTTPException(status_code=500, detail="Failed to render clip for download")

    safe_title = "".join(c for c in clip["title"] if c.isalnum() or c in (" ", "-", "_")).strip()
    download_filename = f"{clip['clip_index']:02d}_{safe_title}.mp4"

    return FileResponse(
        path=path,
        media_type="video/mp4",
        filename=download_filename
    )

@router.get("/clips/{clip_id}/stream")
async def stream_clip_file(clip_id: str):
    clip = get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    path = clip.get("rendered_clip_path")
    if not path or not os.path.exists(path):
        fallback_path = str(STORAGE_DIR / "clips" / f"{clip_id}.mp4")
        if os.path.exists(fallback_path):
            path = fallback_path
        else:
            raise HTTPException(status_code=404, detail="Clip media file not found")

    return FileResponse(
        path=path,
        media_type="video/mp4",
        filename=f"clip_{clip_id[:8]}.mp4"
    )

@router.get("/projects/{project_id}/download-zip")
async def download_all_clips_zip(project_id: str):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    clips = list_clips_for_project(project_id)
    ready_clips = [c for c in clips if c.get("rendered_clip_path") and os.path.exists(c["rendered_clip_path"])]

    if not ready_clips:
        raise HTTPException(status_code=400, detail="No rendered clips available for download yet")

    # Create in-memory zip archive
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for c in ready_clips:
            safe_title = "".join(ch for ch in c["title"] if ch.isalnum() or ch in (" ", "-", "_")).strip()
            arcname = f"Clip_{c['clip_index']:02d}_{safe_title}.mp4"
            zf.write(c["rendered_clip_path"], arcname=arcname)

    zip_buffer.seek(0)
    safe_proj_title = "".join(ch for ch in proj["title"] if ch.isalnum() or ch in (" ", "-", "_")).strip() or "clips"
    zip_filename = f"{safe_proj_title}_all_clips.zip"

    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{zip_filename}"'}
    )
