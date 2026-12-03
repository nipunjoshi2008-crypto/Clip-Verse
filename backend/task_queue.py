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
    get_hardware_encoder, sample_section_visuals
)
from backend.url_downloader import (
    download_video_from_url, download_audio_from_url, download_audio_head_from_url,
    download_clip_section_from_url, fetch_video_info
)
from backend.ai_engine import (
    transcribe_audio, generate_hinglish_clip_hook_and_captions,
    verify_clip_frames_with_gemini
)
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
    err = (extra.get("error") if extra else None) or (message if status in ("failed", "error") else None)
    update_project_progress(project_id, status, stage, percent, message, error=err)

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

        # STAGE 0: Fast Metadata Inspection & Smart Stream/Local Preparation
        first_candidate: Optional[Dict[str, Any]] = None
        audio_energy: Optional[Dict[str, Any]] = None
        candidate_windows: List[Dict[str, float]] = []
        used_window_starts: set = set()
        if has_stream_source:
            if is_cancelled(project_id): return
            broadcast_progress(
                project_id, "processing", "downloading", 5.0, 
                "Connecting to stream: Inspecting YouTube replay heatmap & metadata...",
                extra={"active_tasks": {"ingest": "running", "audio": "pending", "visual": "pending", "render": "pending"}}
            )

            try:
                # 1. Fetch metadata including Most Replayed heatmap peaks
                meta = fetch_video_info(source_url)
                duration = float(meta.get("duration", 0.0) or 0.0)
                width = int(meta.get("width", 1280) or 1280)
                height = int(meta.get("height", 720) or 720)
                fps = float(meta.get("fps", 30.0) or 30.0)
                update_project_metadata(project_id, duration, width, height, fps)

                if duration <= 0:
                    broadcast_progress(project_id, "failed", "error", 0.0, "Video duration is 0 or unreadable.")
                    return

                # 2. Build smart candidate windows (prioritize YouTube replay heatmap peaks, NEVER blind intro 0s)
                heatmap_peaks = meta.get("heatmap_peaks") or []
                max_needed_windows = max(6, target_clips + 5)
                if heatmap_peaks:
                    for peak in heatmap_peaks:
                        p_start = float(peak.get("start_time", 0.0))
                        w_len = min(60.0, max(20.0, duration - p_start))
                        w_start = max(0.0, min(max(0.0, duration - w_len), p_start + 10.0))
                        if all(abs(w_start - existing["start"]) >= 60.0 for existing in candidate_windows):
                            candidate_windows.append({"start": w_start, "length": w_len, "heatmap": float(peak.get("value", 0.8))})
                        if len(candidate_windows) >= max_needed_windows:
                            break

                # Supplement with distributed non-intro windows if needed for multi-clip extraction
                if len(candidate_windows) < max_needed_windows and duration > 300.0:
                    intro_skip = min(180.0, max(90.0, duration * 0.06))
                    step_fracs = [0.12, 0.20, 0.28, 0.36, 0.45, 0.54, 0.62, 0.70, 0.78, 0.85, 0.92, 0.16, 0.32, 0.49, 0.66, 0.82]
                    for frac in step_fracs:
                        w_start = max(intro_skip, min(duration - 65.0, duration * frac))
                        if all(abs(w_start - existing["start"]) >= 60.0 for existing in candidate_windows):
                            candidate_windows.append({"start": w_start, "length": 60.0, "heatmap": 0.5})
                        if len(candidate_windows) >= max_needed_windows:
                            break

                if not candidate_windows:
                    start_offset = min(8.0, duration * 0.05) if duration > 90.0 else 0.0
                    w_len = min(75.0, max(15.0, duration - start_offset))
                    candidate_windows.append({"start": start_offset, "length": w_len, "heatmap": 0.5})

                broadcast_progress(
                    project_id, "processing", "downloading", 12.0, 
                    f"Scanning {len(candidate_windows)} peak replay zones for streamer & crazy moments...",
                    extra={"active_tasks": {"ingest": "done", "audio": "running", "visual": "running", "render": "pending"}}
                )

                fallback_cand = None
                fallback_sec_path = None

                for idx, win in enumerate(candidate_windows[:5]):
                    if is_cancelled(project_id): return
                    w_start = win["start"]
                    w_len = win["length"]
                    used_window_starts.add(w_start)

                    # Fetch audio slice for this candidate window
                    win_raw_audio = str(AUDIO_DIR / f"{project_id}_win_{idx}")
                    win_wav_audio = str(AUDIO_DIR / f"{project_id}_win_{idx}.wav")
                    try:
                        dl_aud = download_audio_head_from_url(
                            source_url, win_raw_audio, head_seconds=w_len, start_seconds=w_start
                        )
                        ok = extract_audio(dl_aud, win_wav_audio)
                        if not ok or not os.path.exists(win_wav_audio) or os.path.getsize(win_wav_audio) == 0:
                            import shutil
                            shutil.copyfile(dl_aud, win_wav_audio)
                        if os.path.exists(dl_aud) and dl_aud != win_wav_audio:
                            try: os.remove(dl_aud)
                            except Exception: pass
                    except Exception as aud_err:
                        logger.warning(f"Audio window {idx} ({w_start:.1f}s) failed: {aud_err}")
                        continue

                    win_energy = analyze_audio_energy(win_wav_audio)
                    cand = find_instant_first_candidate(
                        audio_path=win_wav_audio,
                        duration=w_len,
                        audio_energy=win_energy,
                        gaming_layout=gaming_layout,
                        context_document=doc_text
                    )
                    # Copy window wav to main audio_path if needed downstream
                    if not os.path.exists(audio_path):
                        try:
                            import shutil
                            shutil.copyfile(win_wav_audio, audio_path)
                        except Exception:
                            pass
                    try: os.remove(win_wav_audio)
                    except Exception: pass

                    # Offset local window timestamps to global stream timestamps
                    cand["start_time"] = round(w_start + float(cand["start_time"]), 2)
                    cand["end_time"] = round(min(duration, w_start + float(cand["end_time"])), 2)
                    cand["duration"] = round(max(10.0, cand["end_time"] - cand["start_time"]), 2)

                    # Download short video section & visually verify streamer + real crazy/mystery action
                    sec_verify_path = str(UPLOAD_DIR / f"{project_id}_verify_{idx}.mp4")
                    try:
                        sec_file = download_clip_section_from_url(
                            source_url, cand["start_time"], cand["end_time"], sec_verify_path
                        )
                    except Exception as sec_err:
                        logger.warning(f"Video section download {idx} failed: {sec_err}")
                        continue

                    vis = sample_section_visuals(sec_file)
                    is_static_card = (vis["avg_motion"] < 2.5 and vis["face_hits"] == 0)

                    g_check = verify_clip_frames_with_gemini(
                        vis["frame_bytes"],
                        project_title=proj.get("title", ""),
                        category=cand.get("category", "Highlight Moment"),
                        context_document=doc_text
                    )
                    logger.info(
                        f"Candidate #{idx+1} @{cand['start_time']:.1f}s: faces={vis['face_hits']}/{vis['samples']}, "
                        f"motion={vis['avg_motion']}, gemini_valid={g_check.get('is_valid')}, "
                        f"has_streamer={g_check.get('has_streamer')}, reason={g_check.get('reason')}"
                    )

                    if g_check.get("oneliner"):
                        cand["hook"] = g_check["oneliner"]
                        cand["_verified_oneliner"] = g_check["oneliner"]
                    if g_check.get("title"):
                        cand["title"] = g_check["title"]
                    if g_check.get("reason"):
                        cand["reason"] = g_check["reason"]

                    is_good_visual = (not is_static_card) and bool(g_check.get("is_valid", True))
                    has_human_or_action = (vis["face_hits"] > 0 or bool(g_check.get("has_streamer")))

                    if is_good_visual and (has_human_or_action or vis["avg_motion"] >= 10.0):
                        cand["_precut_video_path"] = sec_file
                        first_candidate = cand
                        # Detect live gaming facecam layout right on the verified clip section!
                        try:
                            gaming_layout = detect_gaming_layout(sec_file, num_samples=6)
                            update_project_gaming_layout(project_id, gaming_layout)
                        except Exception as gl_err:
                            logger.warning(f"Verified section gaming layout probe: {gl_err}")
                        if fallback_sec_path and os.path.exists(fallback_sec_path) and fallback_sec_path != sec_file:
                            try: os.remove(fallback_sec_path)
                            except Exception: pass
                        break
                    else:
                        if fallback_cand is None and not is_static_card:
                            fallback_cand = cand
                            fallback_sec_path = sec_file
                            cand["_precut_video_path"] = sec_file
                        else:
                            if os.path.exists(sec_file):
                                try: os.remove(sec_file)
                                except Exception: pass

                if first_candidate is None and fallback_cand is not None:
                    first_candidate = fallback_cand
                    if fallback_sec_path and os.path.exists(fallback_sec_path):
                        try:
                            gaming_layout = detect_gaming_layout(fallback_sec_path, num_samples=6)
                            update_project_gaming_layout(project_id, gaming_layout)
                        except Exception:
                            pass

                if first_candidate is None:
                    raise RuntimeError("Could not verify a valid non-intro clip section from stream")

                broadcast_progress(
                    project_id, "processing", "downloading", 18.0, 
                    f"Verified highlight with streamer/action at {int(first_candidate['start_time']//60):02d}:{int(first_candidate['start_time']%60):02d}!",
                    extra={"active_tasks": {"ingest": "done", "audio": "done", "visual": "running", "render": "pending"}}
                )
            except Exception as stream_err:
                logger.warning(f"Smart stream discovery error ({stream_err}), falling back to audio track...")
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

        # Determine gaming facecam layout (for local videos if not already computed on stream section)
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
        if first_candidate is None:
            audio_energy = analyze_audio_energy(audio_path)
            first_candidate = find_instant_first_candidate(
                audio_path=audio_path,
                duration=duration,
                audio_energy=audio_energy,
                gaming_layout=gaming_layout,
                context_document=doc_text
            )
            if not has_stream_source and os.path.exists(video_path):
                vis = sample_section_visuals(
                    video_path,
                    start_time=first_candidate["start_time"],
                    end_time=first_candidate["end_time"]
                )
                g_check = verify_clip_frames_with_gemini(
                    vis["frame_bytes"],
                    project_title=proj.get("title", ""),
                    category=first_candidate.get("category", "Highlight Moment"),
                    context_document=doc_text
                )
                if g_check.get("oneliner"):
                    first_candidate["hook"] = g_check["oneliner"]
                    first_candidate["_verified_oneliner"] = g_check["oneliner"]
                if g_check.get("title"):
                    first_candidate["title"] = g_check["title"]
                if g_check.get("reason"):
                    first_candidate["reason"] = g_check["reason"]

        rendered_clips_map: Dict[str, Dict[str, Any]] = {}
        render_lock = threading.Lock()

        def render_clip_worker(clip: Dict[str, Any], segments_for_sub: List[Dict[str, Any]] = None) -> bool:
            if is_cancelled(project_id):
                return False
            clip_id = clip["id"]
            sub_filename = f"{clip_id}.ass"
            sub_path = str(SUBTITLE_DIR / sub_filename)

            # Use visually-grounded single Gemini one-liner if already verified, otherwise generate
            verified_oneliner = clip.pop("_verified_oneliner", None)
            if verified_oneliner:
                oneliner_text = verified_oneliner
            else:
                hinglish_meta = generate_hinglish_clip_hook_and_captions(
                    clip=clip,
                    project_title=proj.get("title", ""),
                    context_document=doc_text,
                    existing_transcript_segments=segments_for_sub
                )
                oneliner_text = hinglish_meta.get("oneliner") or hinglish_meta.get("hook_banner") or clip.get("hook", "")

            hook_text = oneliner_text
            clip["hook"] = oneliner_text

            # Render strictly ONE oneliner sentence on the video (zero multiple captions)
            generate_ass_subtitles(
                segments=[],
                clip_start=clip["start_time"],
                clip_end=clip["end_time"],
                output_ass_path=sub_path,
                style_name=caption_style,
                oneliner_text=oneliner_text if add_hook else None
            )

            out_clip_filename = f"{clip_id}.mp4"
            out_clip_path = str(CLIPS_DIR / out_clip_filename)

            render_video_input = video_path
            is_precut = False
            temp_section_to_clean = None

            precut_verified = clip.pop("_precut_video_path", None)
            if precut_verified and os.path.exists(precut_verified):
                render_video_input = precut_verified
                is_precut = True
                temp_section_to_clean = precut_verified
            elif has_stream_source:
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

        # Smart Stream Multi-Clip Discovery (for long streams/VODs with heatmap/distributed windows)
        if has_stream_source and candidate_windows:
            picked_starts = [first_candidate["start_time"]]
            remaining_windows = [w for w in candidate_windows if w["start"] not in used_window_starts]

            # Ensure we have plenty of diverse windows beyond what was probed for clip #1
            if len(remaining_windows) < (target_clips + 3) and duration > 300.0:
                intro_skip = min(180.0, max(90.0, duration * 0.06))
                extra_fracs = [0.08, 0.14, 0.21, 0.27, 0.34, 0.41, 0.48, 0.55, 0.62, 0.69, 0.76, 0.83, 0.90, 0.95]
                for frac in extra_fracs:
                    w_s = max(intro_skip, min(duration - 65.0, duration * frac))
                    if all(abs(w_s - ex["start"]) >= 60.0 for ex in candidate_windows) and w_s not in used_window_starts:
                        w_obj = {"start": w_s, "length": 60.0, "heatmap": 0.5}
                        candidate_windows.append(w_obj)
                        remaining_windows.append(w_obj)

            for w_idx, win in enumerate(remaining_windows):
                if is_cancelled(project_id) or len(rendered_clips_map) >= target_clips:
                    break
                w_start = win["start"]
                w_len = win["length"]
                if any(abs(w_start - ps) < 45.0 for ps in picked_starts):
                    continue

                raw_aud = str(AUDIO_DIR / f"{project_id}_bg_win_{w_idx}")
                wav_aud = str(AUDIO_DIR / f"{project_id}_bg_win_{w_idx}.wav")
                try:
                    dl_aud = download_audio_head_from_url(source_url, raw_aud, head_seconds=w_len, start_seconds=w_start)
                    ok = extract_audio(dl_aud, wav_aud)
                    if not ok or not os.path.exists(wav_aud) or os.path.getsize(wav_aud) == 0:
                        import shutil
                        shutil.copyfile(dl_aud, wav_aud)
                    if os.path.exists(dl_aud) and dl_aud != wav_aud:
                        try: os.remove(dl_aud)
                        except Exception: pass
                except Exception as aud_err:
                    logger.warning(f"Stream multi-clip audio window @{w_start:.1f}s failed: {aud_err}")
                    continue

                win_energy = analyze_audio_energy(wav_aud)
                cand = find_instant_first_candidate(
                    audio_path=wav_aud,
                    duration=w_len,
                    audio_energy=win_energy,
                    gaming_layout=gaming_layout,
                    context_document=doc_text
                )
                try: os.remove(wav_aud)
                except Exception: pass

                cand["start_time"] = round(w_start + float(cand["start_time"]), 2)
                cand["end_time"] = round(min(duration, w_start + float(cand["end_time"])), 2)
                cand["duration"] = round(max(10.0, cand["end_time"] - cand["start_time"]), 2)

                if any(abs(cand["start_time"] - ps) < 40.0 for ps in picked_starts):
                    continue

                sec_verify_path = str(UPLOAD_DIR / f"{project_id}_bg_verify_{w_idx}.mp4")
                try:
                    sec_file = download_clip_section_from_url(
                        source_url, cand["start_time"], cand["end_time"], sec_verify_path
                    )
                except Exception as sec_err:
                    logger.warning(f"Stream multi-clip video download @{cand['start_time']:.1f}s failed: {sec_err}")
                    continue

                vis = sample_section_visuals(sec_file)
                is_static_card = (vis["avg_motion"] < 2.5 and vis["face_hits"] == 0)
                g_check = verify_clip_frames_with_gemini(
                    vis["frame_bytes"],
                    project_title=proj.get("title", ""),
                    category=cand.get("category", "Highlight Moment"),
                    context_document=doc_text
                )
                if is_static_card or not bool(g_check.get("is_valid", True)):
                    logger.info(f"Rejected BG candidate @{cand['start_time']:.1f}s: {g_check.get('reason')}")
                    try: os.remove(sec_file)
                    except Exception: pass
                    continue

                if g_check.get("oneliner"):
                    cand["hook"] = g_check["oneliner"]
                    cand["_verified_oneliner"] = g_check["oneliner"]
                if g_check.get("title"):
                    cand["title"] = g_check["title"]
                if g_check.get("reason"):
                    cand["reason"] = g_check["reason"]

                cand["_precut_video_path"] = sec_file
                picked_starts.append(cand["start_time"])

                clip_id = str(uuid.uuid4())
                cand["id"] = clip_id
                cand["project_id"] = project_id
                cand["clip_index"] = len(rendered_clips_map) + 1
                cand["aspect_ratio"] = aspect_ratio
                cand["caption_style"] = caption_style
                cand["reframe_strategy"] = effective_strategy
                cand["status"] = "rendering"
                insert_clip(cand)

                render_clip_worker(cand)

            broadcast_progress(
                project_id, "completed", "completed", 100.0,
                f"Studio Complete! {len(rendered_clips_map)}/{target_clips} clip(s) rendered & ready for export.",
                extra={
                    "total_clips": target_clips,
                    "rendered_count": len(rendered_clips_map),
                    "active_tasks": {"ingest": "done", "audio": "done", "visual": "done", "render": "done"}
                }
            )
            return

        transcript_data = {"segments": [], "text": ""}
        scene_cuts = []
        motion_energy = []

        try:
            # Full timeline transcription & scene detection for remaining clips
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
                def run_bg_audio():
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
        if audio_energy is None and os.path.exists(audio_path):
            audio_energy = analyze_audio_energy(audio_path)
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
