import os
import sys
import time
import json
import uuid
import logging
import threading
import queue
from pathlib import Path
from typing import Dict, Any, Optional, List, Callable

import concurrent.futures
from backend.config import STORAGE_DIR, UPLOAD_DIR, AUDIO_DIR, CLIPS_DIR, SUBTITLE_DIR, EXPORT_DIR
from backend.db import (
    get_project, update_project_metadata, update_project_progress, 
    update_project_transcript, update_project_scenes, update_project_file_path,
    update_project_gaming_layout,
    insert_clip, list_clips_for_project, update_clip, get_clip, delete_clips_for_project,
    get_setting
)
from backend.video_engine import (
    probe_video, extract_audio, detect_scenes_ffmpeg,
    analyze_audio_energy, analyze_visual_motion, detect_gaming_layout,
    get_hardware_encoder
)
from backend.url_downloader import (
    download_video_from_url, download_audio_from_url, download_audio_head_from_url,
    download_clip_section_from_url, fetch_video_info
)
from backend.ai_engine import transcribe_audio, generate_hinglish_clip_hook_and_captions
from backend.clip_selector import select_best_clips, find_instant_first_candidate
from backend.video_editor import generate_ass_subtitles, render_clip

logger = logging.getLogger("task_queue")
logging.basicConfig(level=logging.INFO)

# Global in-memory subscriber lists for SSE progress streams
PROJECT_LISTENERS: Dict[str, List[queue.Queue]] = {}
CANCEL_FLAGS: Dict[str, bool] = {}

def subscribe_to_project(project_id: str) -> queue.Queue:
    q = queue.Queue(maxsize=100)
    if project_id not in PROJECT_LISTENERS:
        PROJECT_LISTENERS[project_id] = []
    PROJECT_LISTENERS[project_id].append(q)
    return q

def unsubscribe_from_project(project_id: str, q: queue.Queue):
    if project_id in PROJECT_LISTENERS and q in PROJECT_LISTENERS[project_id]:
        PROJECT_LISTENERS[project_id].remove(q)
        if not PROJECT_LISTENERS[project_id]:
            del PROJECT_LISTENERS[project_id]

def broadcast_progress(project_id: str, status: str, stage: str, percent: float, message: str, extra: Optional[Dict[str, Any]] = None):
    """
    Update database and notify all connected SSE listeners.
    """
    update_project_progress(project_id, status, stage, percent, message)

    event_data = {
        "project_id": project_id,
        "status": status,
        "stage": stage,
        "percent": round(percent, 1),
        "message": message,
        "timestamp": time.time()
    }
    if extra:
        event_data.update(extra)

    if project_id in PROJECT_LISTENERS:
        dead_queues = []
        for q in PROJECT_LISTENERS[project_id]:
            try:
                q.put_nowait(event_data)
            except queue.Full:
                dead_queues.append(q)
        for dq in dead_queues:
            if dq in PROJECT_LISTENERS[project_id]:
                PROJECT_LISTENERS[project_id].remove(dq)

def cancel_project_job(project_id: str):
    CANCEL_FLAGS[project_id] = True
    broadcast_progress(project_id, "cancelled", "cancelled", 0.0, "Processing cancelled by user")

def is_cancelled(project_id: str) -> bool:
    return CANCEL_FLAGS.get(project_id, False)

class ProcessingWorker:
    def __init__(self):
        self._work_queue: queue.Queue[str] = queue.Queue()
        self._active_projects: set = set()
        self._active_lock = threading.Lock()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def enqueue_project(self, project_id: str):
        CANCEL_FLAGS[project_id] = False
        self._work_queue.put(project_id)
        broadcast_progress(project_id, "queued", "queued", 0.0, "Queued for processing")

    def advance_processing_if_needed(self, project_id: str):
        """
        Serverless execution helper for Vercel/AWS Lambda.
        Executes or unfreezes processing pipeline during incoming HTTP polling requests.
        """
        with self._active_lock:
            if project_id in self._active_projects:
                return
            self._active_projects.add(project_id)
        try:
            self._process_project_pipeline(project_id)
        except Exception as e:
            logger.exception(f"Error in stepped processing for {project_id}: {e}")
            broadcast_progress(project_id, "failed", "error", 0.0, f"Error: {str(e)}", extra={"error": str(e)})
        finally:
            with self._active_lock:
                self._active_projects.discard(project_id)

    def _run_loop(self):
        while True:
            project_id = self._work_queue.get()
            try:
                self._process_project_pipeline(project_id)
            except Exception as e:
                logger.exception(f"Unhandled error processing project {project_id}: {e}")
                broadcast_progress(project_id, "failed", "error", 0.0, f"Error: {str(e)}", extra={"error": str(e)})
            finally:
                self._work_queue.task_done()

    def _process_project_pipeline(self, project_id: str):
        with self._active_lock:
            self._active_projects.add(project_id)
        try:
            self._do_process_project_pipeline(project_id)
        finally:
            with self._active_lock:
                self._active_projects.discard(project_id)

    def _do_process_project_pipeline(self, project_id: str):
        proj = get_project(project_id)
        if not proj:
            logger.error(f"Project not found: {project_id}")
            return

        source_url = proj.get("source_url")
        video_path = proj.get("file_path", "")
        duration = 0.0

        has_stream_source = bool(source_url and (not os.path.exists(video_path) or video_path.startswith("http")))
        audio_filename = f"{project_id}_audio.wav"
        audio_path = str(AUDIO_DIR / audio_filename)
        target_clips = int(proj.get("target_clips") or 1)
        doc_text = proj.get("document_text")

        # Global layout & editor settings
        user_strategy = get_setting("reframe_strategy", "auto")
        aspect_ratio = get_setting("default_aspect_ratio", "9:16")
        caption_style = get_setting("caption_style", "bold_yellow")
        add_hook = get_setting("add_hook_banner", True)
        normalize_audio = get_setting("audio_normalization", True)

        gaming_layout = {"is_gaming_split": False, "confidence": 0.0, "layout": "blur_background"}

        # STAGE 0: Fast Metadata Inspection & Stream Preparation
        if has_stream_source:
            if is_cancelled(project_id): return
            broadcast_progress(
                project_id, "processing", "downloading", 5.0, 
                "Connecting to stream: Inspecting metadata and fast audio track...",
                extra={"active_tasks": {"ingest": "running", "audio": "pending", "visual": "pending", "render": "pending"}}
            )

            try:
                # 1. Fetch metadata (instant via cache or lightweight probe)
                meta = fetch_video_info(source_url)
                duration = float(meta.get("duration", 0.0) or 0.0)
                width = int(meta.get("width", 1280) or 1280)
                height = int(meta.get("height", 720) or 720)
                fps = float(meta.get("fps", 30.0) or 30.0)
                update_project_metadata(project_id, duration, width, height, fps)

                # 2. Fast Audio Head Ingestion (retrieve initial 75s in ~5-10s for instant highlight detection)
                head_sec = min(75.0, duration) if duration > 0 else 75.0
                raw_audio_temp = str(AUDIO_DIR / f"{project_id}_raw_audio")
                downloaded_audio = download_audio_head_from_url(source_url, raw_audio_temp, head_seconds=head_sec)

                # Convert to standard 16kHz mono WAV or use audio directly
                ok = extract_audio(downloaded_audio, audio_path)
                if not ok or not os.path.exists(audio_path) or os.path.getsize(audio_path) == 0:
                    import shutil
                    shutil.copyfile(downloaded_audio, audio_path)

                if os.path.exists(downloaded_audio) and downloaded_audio != audio_path:
                    try: os.remove(downloaded_audio)
                    except Exception: pass

                broadcast_progress(
                    project_id, "processing", "downloading", 15.0, 
                    "Audio stream head loaded! Identifying instant candidate #1...",
                    extra={"active_tasks": {"ingest": "done", "audio": "running", "visual": "pending", "render": "pending"}}
                )
            except Exception as stream_err:
                logger.warning(f"Fast stream audio head failed ({stream_err}), falling back to direct audio track...")
                try:
                    raw_audio_temp = str(AUDIO_DIR / f"{project_id}_raw_audio")
                    downloaded_audio = download_audio_from_url(source_url, raw_audio_temp)
                    ok = extract_audio(downloaded_audio, audio_path)
                    if not ok or not os.path.exists(audio_path) or os.path.getsize(audio_path) == 0:
                        import shutil
                        shutil.copyfile(downloaded_audio, audio_path)

                    if os.path.exists(downloaded_audio) and downloaded_audio != audio_path:
                        try: os.remove(downloaded_audio)
                        except Exception: pass
                    broadcast_progress(
                        project_id, "processing", "downloading", 15.0, 
                        "Audio track loaded! Identifying instant candidate #1...",
                        extra={"active_tasks": {"ingest": "done", "audio": "running", "visual": "pending", "render": "pending"}}
                    )
                except Exception as dl_err:
                    broadcast_progress(project_id, "failed", "error", 0.0, f"Failed to connect to audio stream: {str(dl_err)}")
                    return
        else:
            if not os.path.exists(video_path):
                broadcast_progress(project_id, "failed", "error", 0.0, f"Video file missing: {video_path}")
                return

            if is_cancelled(project_id): return
            broadcast_progress(
                project_id, "processing", "uploading", 5.0, 
                "Analyzing video metadata and extracting audio...",
                extra={"active_tasks": {"ingest": "running", "audio": "running", "visual": "pending", "render": "pending"}}
            )
            meta = probe_video(video_path)
            update_project_metadata(project_id, meta["duration"], meta["width"], meta["height"], meta["fps"])
            duration = meta["duration"]

            if not os.path.exists(audio_path) or os.path.getsize(audio_path) == 0:
                extract_audio(video_path, audio_path)

        if duration <= 0:
            broadcast_progress(project_id, "failed", "error", 0.0, "Video duration is 0 or unreadable.")
            return

        # Determine gaming facecam layout
        if not has_stream_source and os.path.exists(video_path):
            try:
                gaming_layout = detect_gaming_layout(video_path, num_samples=6)
                update_project_gaming_layout(project_id, gaming_layout)
            except Exception as e:
                logger.warning(f"Fast gaming layout probe: {e}")

        if user_strategy == "split_screen_gaming":
            effective_strategy = "split_screen_gaming"
        elif user_strategy == "auto" or user_strategy == "blur_background":
            if gaming_layout.get("is_gaming_split") and aspect_ratio == "9:16":
                effective_strategy = "split_screen_gaming"
            else:
                effective_strategy = "blur_background"
        else:
            effective_strategy = user_strategy

        cam_crop = gaming_layout.get("cam_crop")
        game_crop = gaming_layout.get("game_crop")

        # ---------------------------------------------------------------------
        # FAST-PATH: Instant Candidate #1 Detection & Priority Rendering
        # ---------------------------------------------------------------------
        audio_energy = analyze_audio_energy(audio_path)
        first_candidate = find_instant_first_candidate(
            audio_path=audio_path,
            duration=duration,
            audio_energy=audio_energy,
            gaming_layout=gaming_layout,
            context_document=doc_text
        )

        rendered_clips_map: Dict[str, Dict[str, Any]] = {}
        render_lock = threading.Lock()

        def render_clip_worker(clip: Dict[str, Any], segments_for_sub: List[Dict[str, Any]] = None) -> bool:
            if is_cancelled(project_id):
                return False
            clip_id = clip["id"]
            sub_filename = f"{clip_id}.ass"
            sub_path = str(SUBTITLE_DIR / sub_filename)

            # Generate punchy Hinglish hook banner and captions via Gemini
            hinglish_meta = generate_hinglish_clip_hook_and_captions(
                clip=clip,
                project_title=proj.get("title", ""),
                context_document=doc_text,
                existing_transcript_segments=segments_for_sub
            )
            hook_text = hinglish_meta.get("hook_banner") or clip.get("hook", "")
            clip["hook"] = hook_text
            hinglish_captions = hinglish_meta.get("captions") or []

            # Use generated Hinglish captions for on-screen dialogue text
            if hinglish_captions:
                segs = hinglish_captions
            else:
                segs = segments_for_sub if segments_for_sub else [
                    {"start": 0.0, "end": clip.get("duration", 30.0), "text": clip.get("title", "Highlight Moment")}
                ]

            generate_ass_subtitles(
                segments=segs,
                clip_start=clip["start_time"],
                clip_end=clip["end_time"],
                output_ass_path=sub_path,
                style_name=caption_style,
                hook_banner_text=hook_text if add_hook else None
            )

            out_clip_filename = f"{clip_id}.mp4"
            out_clip_path = str(CLIPS_DIR / out_clip_filename)

            render_video_input = video_path
            is_precut = False
            temp_section_to_clean = None

            if has_stream_source:
                temp_section_path = str(UPLOAD_DIR / f"{clip_id}_section.mp4")
                try:
                    download_clip_section_from_url(
                        source_url, clip["start_time"], clip["end_time"], temp_section_path
                    )
                    render_video_input = temp_section_path
                    is_precut = True
                    temp_section_to_clean = temp_section_path
                except Exception as sec_err:
                    logger.warning(f"Clip section download error ({sec_err}): falling back to source")

            render_ok = render_clip(
                video_path=render_video_input,
                start_time=clip["start_time"],
                end_time=clip["end_time"],
                output_path=out_clip_path,
                aspect_ratio=aspect_ratio,
                reframe_strategy=clip.get("reframe_strategy", effective_strategy),
                subtitle_ass_path=sub_path,
                normalize_audio=normalize_audio,
                is_precut_section=is_precut,
                section_start_offset=0.5 if (is_precut and clip["start_time"] >= 0.5) else 0.0,
                cam_crop=cam_crop,
                game_crop=game_crop
            )

            if temp_section_to_clean and os.path.exists(temp_section_to_clean):
                try: os.remove(temp_section_to_clean)
                except Exception: pass

            with render_lock:
                if render_ok:
                    updated_data = {
                        "status": "ready",
                        "rendered_clip_path": out_clip_path,
                        "subtitle_path": sub_path,
                        "hook": hook_text
                    }
                    update_clip(clip_id, updated_data)
                    clip.update(updated_data)
                    rendered_clips_map[clip_id] = clip

                    # Stream clip_ready immediately to UI
                    curr_done = len(rendered_clips_map)
                    pct_render = min(98.0, 30.0 + (curr_done / target_clips) * 65.0)

                    broadcast_progress(
                        project_id, "processing", "rendering_clips", pct_render,
                        f"Ready: Clip #{clip.get('clip_index', curr_done)} '{clip['title']}' ({clip.get('category', 'Highlight')})",
                        extra={
                            "clip": {
                                "id": clip_id,
                                "clip_index": clip.get("clip_index", curr_done),
                                "title": clip["title"],
                                "hook": hook_text,
                                "category": clip.get("category", "Highlight"),
                                "engagement_score": clip.get("engagement_score", 95),
                                "duration": clip.get("duration", 0),
                                "video_url": f"/api/clips/{clip_id}/stream",
                                "download_url": f"/api/clips/{clip_id}/download",
                                "rendered_clip_path": out_clip_path,
                                "reframe_strategy": clip.get("reframe_strategy", effective_strategy),
                                "aspect_ratio": aspect_ratio
                            },
                            "ready_count": curr_done,
                            "total_count": target_clips,
                            "active_tasks": {"ingest": "done", "audio": "done", "visual": "done", "render": "running"}
                        }
                    )
                else:
                    update_clip(clip_id, {
                        "status": "failed",
                        "error_message": "FFmpeg render error"
                    })

            return render_ok

        # ---------------------------------------------------------------------
        # DISPATCH FIRST CLIP (Instant First-Clip Delivery)
        # ---------------------------------------------------------------------
        delete_clips_for_project(project_id)
        clip1_id = str(uuid.uuid4())
        first_candidate["id"] = clip1_id
        first_candidate["project_id"] = project_id
        first_candidate["clip_index"] = 1
        first_candidate["aspect_ratio"] = aspect_ratio
        first_candidate["caption_style"] = caption_style
        first_candidate["reframe_strategy"] = effective_strategy
        first_candidate["status"] = "rendering"
        insert_clip(first_candidate)

        broadcast_progress(
            project_id, "processing", "finding_highlights", 25.0,
            f"⚡ Instant Discovery: Best moment detected at {int(first_candidate['start_time']//60):02d}:{int(first_candidate['start_time']%60):02d}! Priority rendering Short #1...",
            extra={
                "active_tasks": {"ingest": "done", "audio": "done", "visual": "running", "render": "running"},
                "moments_evaluated": 1
            }
        )

        # Render first clip immediately
        render_clip_worker(first_candidate)

        # If user only wanted 1 clip (Single Best Moment), WE ARE DONE IN SECONDS!
        if target_clips == 1:
            broadcast_progress(
                project_id, "completed", "completed", 100.0,
                f"Studio Complete! Best moment Short #1 rendered and ready for export.",
                extra={
                    "total_clips": 1,
                    "rendered_count": len(rendered_clips_map),
                    "active_tasks": {"ingest": "done", "audio": "done", "visual": "done", "render": "done"}
                }
            )
            return

        # ---------------------------------------------------------------------
        # PROGRESSIVE BACKGROUND PIPELINE: Discover and render Clips #2..#N
        # ---------------------------------------------------------------------
        if is_cancelled(project_id): return
        broadcast_progress(
            project_id, "processing", "analyzing", 45.0,
            f"Short #1 is ready! Progressively discovering {target_clips - 1} additional highlights in background...",
            extra={
                "active_tasks": {"ingest": "done", "audio": "running", "visual": "running", "render": "running"}
            }
        )

        transcript_data = {"segments": [], "text": ""}
        scene_cuts = []
        motion_energy = []

        try:
            # Full timeline transcription & scene detection for remaining clips
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
                def run_bg_audio():
                    # If stream and audio was only head, download full audio if needed
                    if has_stream_source and duration > 600.0:
                        try:
                            full_raw = str(AUDIO_DIR / f"{project_id}_full_audio")
                            full_dl = download_audio_from_url(source_url, full_raw)
                            extract_audio(full_dl, audio_path)
                            if os.path.exists(full_dl) and full_dl != audio_path:
                                try: os.remove(full_dl)
                                except Exception: pass
                        except Exception: pass
                    return transcribe_audio(audio_path, duration)

                def run_bg_visual():
                    if not has_stream_source and os.path.exists(video_path):
                        cuts = detect_scenes_ffmpeg(video_path, threshold=0.35, max_scenes=300)
                        motion = analyze_visual_motion(video_path, sample_fps=2.0)
                        return cuts, motion
                    return [], []

                fut_t = executor.submit(run_bg_audio)
                fut_v = executor.submit(run_bg_visual)
                try: transcript_data = fut_t.result()
                except Exception as e: logger.warning(f"Background transcription: {e}")
                try: scene_cuts, motion_energy = fut_v.result()
                except Exception as e: logger.warning(f"Background visual: {e}")
        except Exception as bg_err:
            logger.warning(f"Background analysis error: {bg_err}")

        update_project_transcript(project_id, transcript_data)
        scenes_data = [{"pts": ts} for ts in scene_cuts]
        update_project_scenes(project_id, scenes_data)

        if is_cancelled(project_id): return

        # Select remaining clips (guaranteed non-overlapping with clip #1)
        analysis_input = video_path if (os.path.exists(video_path)) else audio_path
        all_best = select_best_clips(
            analysis_input, transcript_data, duration,
            desired_count=target_clips,
            context_document=doc_text,
            audio_energy=audio_energy,
            motion_energy=motion_energy,
            scene_cuts=scene_cuts,
            existing_clips=[first_candidate]
        )

        remaining_to_render = []
        for idx, cand in enumerate(all_best, 1):
            if cand.get("id") == clip1_id or (cand["start_time"] == first_candidate["start_time"]):
                continue
            clip_id = str(uuid.uuid4())
            cand["id"] = clip_id
            cand["project_id"] = project_id
            cand["clip_index"] = len(rendered_clips_map) + len(remaining_to_render) + 1
            cand["aspect_ratio"] = aspect_ratio
            cand["caption_style"] = caption_style
            cand["reframe_strategy"] = effective_strategy
            cand["status"] = "rendering"
            insert_clip(cand)
            remaining_to_render.append(cand)

        # Render remaining clips concurrently across workers
        if remaining_to_render:
            max_workers = min(3, max(1, len(remaining_to_render)))
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as render_pool:
                futures = [
                    render_pool.submit(render_clip_worker, c, transcript_data.get("segments", []))
                    for c in remaining_to_render
                ]
                concurrent.futures.wait(futures)

        # STAGE 5: Complete
        broadcast_progress(
            project_id, "completed", "completed", 100.0,
            f"Studio Complete! {len(rendered_clips_map)}/{target_clips} clip(s) rendered & ready for export.",
            extra={
                "total_clips": target_clips,
                "rendered_count": len(rendered_clips_map),
                "active_tasks": {"ingest": "done", "audio": "done", "visual": "done", "render": "done"}
            }
        )

# Singleton Worker Instance
worker_instance = ProcessingWorker()
