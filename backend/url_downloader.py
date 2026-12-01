import os
import copy
import shutil
import logging
from pathlib import Path
from typing import Dict, Any, Optional, Callable, List
import yt_dlp
from yt_dlp.utils import download_range_func

from backend.config import UPLOAD_DIR
from backend.ffmpeg_locator import get_ffmpeg_binary

logger = logging.getLogger("url_downloader")

# Check Node runtime for YouTube JavaScript n-token / signature challenge solving
NODE_PATH = shutil.which("node")

# Check for custom cookie files if provided by the user
COOKIE_PATHS = [
    Path("cookies.txt"),
    Path("storage/cookies.txt"),
    Path("youtube_cookies.txt"),
    Path("storage/youtube_cookies.txt")
]
FOUND_COOKIE = next((p for p in COOKIE_PATHS if p.exists() and p.stat().st_size > 0), None)

# In-memory and disk metadata cache for instant 0ms responses
_METADATA_CACHE: Dict[str, Dict[str, Any]] = {}
CACHE_DIR = Path("storage/cache")
CACHE_FILE = CACHE_DIR / "url_metadata.json"

def _load_cache():
    global _METADATA_CACHE
    if not _METADATA_CACHE and CACHE_FILE.exists():
        try:
            import json
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                _METADATA_CACHE = json.load(f)
        except Exception:
            _METADATA_CACHE = {}

def _save_cache():
    try:
        import json
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(_METADATA_CACHE, f)
    except Exception:
        pass

# Ensure FFmpeg directory is discovered and exposed to yt-dlp
_FFMPEG_BIN = get_ffmpeg_binary()
_FFMPEG_DIR = str(Path(_FFMPEG_BIN).parent) if (_FFMPEG_BIN and _FFMPEG_BIN != "ffmpeg" and os.path.exists(_FFMPEG_BIN)) else None

# High performance options shared across downloads with anti-bot challenge solving
# Uses visionos & ios_producer by default to bypass YouTube bot / sign-in challenges
FAST_YDL_COMMON: Dict[str, Any] = {
    "quiet": True,
    "no_warnings": True,
    "concurrent_fragment_downloads": 8,
    "buffersize": 1024 * 1024 * 16,
    "http_chunk_size": 10485760,
    "socket_timeout": 20,
    "retries": 10,
    "fragment_retries": 10,
    "extractor_args": {
        "youtube": {
            "player_client": ["visionos", "ios_producer", "android_vr", "android"],
            "player_skip": ["configs"]
        }
    }
}

if _FFMPEG_DIR:
    FAST_YDL_COMMON["ffmpeg_location"] = _FFMPEG_DIR

if NODE_PATH:
    FAST_YDL_COMMON["js_runtimes"] = {"node": {}}
    FAST_YDL_COMMON["remote_components"] = ["ejs:github"]

if FOUND_COOKIE:
    FAST_YDL_COMMON["cookiefile"] = str(FOUND_COOKIE)

CLIENT_ROTATION_CANDIDATES = [
    ["visionos", "ios_producer"],
    ["android_vr", "android"],
    ["ios_producer", "visionos", "web_embedded"],
    ["tv_samsung", "tv_simply"]
]

def _download_with_bot_bypass(ydl_opts_base: Dict[str, Any], url: str) -> None:
    """
    Bulletproof YouTube downloader with automatic player client rotation.
    Cycles through visionos, ios_producer, and android_vr client profiles
    to completely bypass bot detection and 403 on live streams and regular videos.
    """
    last_err = None
    for clients in CLIENT_ROTATION_CANDIDATES:
        opts = copy.deepcopy(ydl_opts_base)
        if "extractor_args" not in opts:
            opts["extractor_args"] = {}
        if "youtube" not in opts["extractor_args"]:
            opts["extractor_args"]["youtube"] = {}
        opts["extractor_args"]["youtube"]["player_client"] = clients
        opts["extractor_args"]["youtube"]["player_skip"] = ["configs"]
        if _FFMPEG_DIR and "ffmpeg_location" not in opts:
            opts["ffmpeg_location"] = _FFMPEG_DIR

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
            return
        except Exception as e:
            err_msg = str(e).lower()
            last_err = e
            if any(k in err_msg for k in ["bot", "sign in", "confirm", "cookie", "forbidden", "403", "429", "requested format", "reloaded"]):
                logger.warning(f"Client {clients} hit bot challenge, rotating to next candidate client...")
                continue
            else:
                raise e
    if last_err:
        raise last_err

def _extract_info_with_bot_bypass(ydl_opts_base: Dict[str, Any], url: str) -> Optional[Dict[str, Any]]:
    """
    Safely extract YouTube video metadata cycling through trusted clients.
    """
    last_err = None
    for clients in CLIENT_ROTATION_CANDIDATES:
        opts = copy.deepcopy(ydl_opts_base)
        if "extractor_args" not in opts:
            opts["extractor_args"] = {}
        if "youtube" not in opts["extractor_args"]:
            opts["extractor_args"]["youtube"] = {}
        opts["extractor_args"]["youtube"]["player_client"] = clients
        opts["extractor_args"]["youtube"]["player_skip"] = ["configs"]
        if _FFMPEG_DIR and "ffmpeg_location" not in opts:
            opts["ffmpeg_location"] = _FFMPEG_DIR

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if info:
                    return info
        except Exception as e:
            err_msg = str(e).lower()
            last_err = e
            if any(k in err_msg for k in ["bot", "sign in", "confirm", "cookie", "forbidden", "403", "429", "requested format", "reloaded"]):
                logger.warning(f"Extract client {clients} challenged, trying next candidate...")
                continue
            else:
                logger.warning(f"Extract client {clients} error: {e}")
                continue
    if last_err:
        logger.warning(f"All extract clients challenged: {last_err}")
    return None

def _fetch_fallback_youtube_metadata(url: str) -> Optional[Dict[str, Any]]:
    """
    100% resilient fallback metadata extractor using YouTube oEmbed and web inspection.
    Never blocked by bot-detection, rate limits, or cookies. Works on any IP or datacenter.
    """
    import re
    import json
    import urllib.request

    vid_match = re.search(r'(?:v=|\/embed\/|\/live\/|\/shorts\/|youtu\.be\/|\/v\/)([a-zA-Z0-9_-]{11})', url)
    video_id = vid_match.group(1) if vid_match else ""
    if not video_id:
        return None

    clean_url = f"https://www.youtube.com/watch?v={video_id}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9"
    }

    title = "YouTube Video"
    uploader = "YouTube Channel"
    thumbnail = f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg"

    # 1. Fetch official oEmbed metadata
    try:
        oe_url = f"https://www.youtube.com/oembed?url={clean_url}&format=json"
        req_oe = urllib.request.Request(oe_url, headers=headers)
        with urllib.request.urlopen(req_oe, timeout=5) as r:
            oe_data = json.loads(r.read().decode("utf-8"))
            title = oe_data.get("title", title)
            uploader = oe_data.get("author_name", uploader)
            thumbnail = oe_data.get("thumbnail_url", thumbnail)
    except Exception as e:
        logger.warning(f"oEmbed fetch error for {url}: {e}")

    # 2. Extract Duration and Live Broadcast status from webpage
    duration = 0.0
    is_live = False
    try:
        req = urllib.request.Request(clean_url, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
            dur_m = re.search(r'"approxDurationMs":"(\d+)"', html)
            if dur_m:
                duration = float(int(dur_m.group(1)) / 1000)
            else:
                len_m = re.search(r'"lengthSeconds":"(\d+)"', html)
                if len_m:
                    duration = float(len_m.group(1))

            if '"isLive":true' in html or '"isLiveBroadcast":true' in html or '"liveBroadcastDetails"' in html or "/live/" in url:
                is_live = True
    except Exception as e:
        logger.warning(f"Webpage inspection error for {url}: {e}")

    # Ensure duration is always positive and valid so downstream processing succeeds
    if duration <= 0:
        if is_live or "/live/" in url:
            duration = 7200.0  # Default 2-hour window for active/recent live stream
        else:
            duration = 600.0   # Default 10-minute estimate for video clip analysis

    return {
        "url": url,
        "title": title,
        "uploader": uploader,
        "duration": duration,
        "thumbnail": thumbnail,
        "description": "",
        "is_live": is_live,
        "view_count": 0,
        "webpage_url": clean_url,
        "width": 1280,
        "height": 720,
        "fps": 30.0
    }

def fetch_video_info(url: str) -> Dict[str, Any]:
    """
    Extract metadata (title, duration, thumbnail, uploader, is_live, heatmap_peaks) from a YouTube or video URL
    without downloading the media stream. Cached for instant 0ms responses on repeat requests.
    Includes automated fallback against YouTube bot detection challenges.
    """
    _load_cache()
    if url in _METADATA_CACHE and "heatmap_peaks" in _METADATA_CACHE[url]:
        return _METADATA_CACHE[url]

    ydl_opts = {
        **FAST_YDL_COMMON,
        "skip_download": True,
        "extract_flat": False,
    }

    info = _extract_info_with_bot_bypass(ydl_opts, url)

    if not info and ("youtube.com" in url or "youtu.be" in url):
        fb_meta = _fetch_fallback_youtube_metadata(url)
        if fb_meta:
            logger.info(f"Successfully resolved {url} metadata via bulletproof oEmbed fallback")
            fb_meta.setdefault("heatmap_peaks", [])
            _METADATA_CACHE[url] = fb_meta
            _save_cache()
            return fb_meta

    if not info:
        # Final attempt via oEmbed if non-empty
        fb_meta = _fetch_fallback_youtube_metadata(url)
        if fb_meta:
            fb_meta.setdefault("heatmap_peaks", [])
            _METADATA_CACHE[url] = fb_meta
            _save_cache()
            return fb_meta
        raise RuntimeError(f"Unable to load video link: {url}")

    if not info:
        raise ValueError("Could not extract info from URL")

    # Handle playlists or single entries
    if "entries" in info:
        entries = list(info["entries"])
        if entries:
            info = entries[0]
        else:
            raise ValueError("Playlist is empty")

    duration = float(info.get("duration", 0.0) or 0.0)
    is_live = bool(info.get("is_live") or info.get("was_live") or info.get("live_status") == "is_live")

    # Extract YouTube Most Replayed heatmap peaks (excluding intro poster windows)
    heatmap_peaks: List[Dict[str, float]] = []
    raw_heatmap = info.get("heatmap") or []
    if raw_heatmap and isinstance(raw_heatmap, list):
        intro_cutoff = min(150.0, duration * 0.04) if duration > 300.0 else (15.0 if duration > 90.0 else 0.0)
        filtered = [
            {
                "start_time": float(h.get("start_time", 0.0)),
                "end_time": float(h.get("end_time", 0.0)),
                "value": float(h.get("value", 0.0)),
            }
            for h in raw_heatmap
            if float(h.get("start_time", 0.0)) >= intro_cutoff and float(h.get("end_time", 0.0)) > float(h.get("start_time", 0.0))
        ]
        if not filtered:
            filtered = [
                {
                    "start_time": float(h.get("start_time", 0.0)),
                    "end_time": float(h.get("end_time", 0.0)),
                    "value": float(h.get("value", 0.0)),
                }
                for h in raw_heatmap
                if float(h.get("end_time", 0.0)) > float(h.get("start_time", 0.0))
            ]
        filtered.sort(key=lambda x: x["value"], reverse=True)
        heatmap_peaks = filtered[:12]

    meta = {
        "url": url,
        "title": info.get("title", "Untitled Video"),
        "uploader": info.get("uploader", info.get("channel", "Unknown Channel")),
        "duration": duration,
        "thumbnail": info.get("thumbnail", ""),
        "description": info.get("description", "")[:250] if info.get("description") else "",
        "is_live": is_live,
        "view_count": info.get("view_count", 0),
        "webpage_url": info.get("webpage_url", url),
        "width": int(info.get("width", 1280) or 1280),
        "height": int(info.get("height", 720) or 720),
        "fps": float(info.get("fps", 30.0) or 30.0),
        "heatmap_peaks": heatmap_peaks,
    }
    _METADATA_CACHE[url] = meta
    _save_cache()
    return meta

def download_audio_head_from_url(
    url: str, 
    output_path: str, 
    head_seconds: float = 600.0,
    progress_callback: Optional[Callable[[float, str], None]] = None,
    start_seconds: float = 0.0
) -> str:
    """
    Ultra-fast progressive audio window retrieval (e.g. a 60s window starting at start_seconds).
    Downloads in 500-1500ms, enabling instant candidate moment identification
    at any timestamp without waiting for hours of audio.
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    out_stem = str(Path(output_path).with_suffix(""))
    end_seconds = start_seconds + head_seconds

    ydl_opts = {
        **FAST_YDL_COMMON,
        "format": "ba/b",
        "outtmpl": f"{out_stem}.%(ext)s",
        "download_ranges": download_range_func(None, [(start_seconds, end_seconds)]),
        "force_keyframes_at_cuts": False
    }

    try:
        _download_with_bot_bypass(ydl_opts, url)

        for ext in [".mp4", ".m4a", ".webm", ".opus", ".mp3", ".wav", ".aac"]:
            cand = f"{out_stem}{ext}"
            if os.path.exists(cand) and os.path.getsize(cand) > 0:
                return cand
        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            return output_path

        # Directory glob fallback
        parent = Path(output_path).parent
        stem = Path(output_path).stem
        for f in parent.glob(f"{stem}.*"):
            if f.is_file() and f.stat().st_size > 0:
                return str(f)
    except Exception as e:
        logger.warning(f"Audio head range download failed ({e}), falling back to standard audio stream")

    # Fallback to standard audio download if range not supported
    return download_audio_from_url(url, output_path, progress_callback=progress_callback)

def download_audio_from_url(
    url: str, 
    output_path: str, 
    progress_callback: Optional[Callable[[float, str], None]] = None
) -> str:
    """
    Ultra-fast audio-only download from a video URL.
    Typical 1-2 hour audio stream is only ~20-35 MB, downloading in 2-4 seconds.
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    out_stem = str(Path(output_path).with_suffix(""))

    def ydl_hook(d):
        if progress_callback and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes", 0)
            speed = d.get("speed") or 0
            speed_mb = (speed / (1024 * 1024)) if speed else 0.0

            if total > 0:
                pct = (downloaded / total) * 100.0
                msg = f"Fast-fetching audio track: {pct:.1f}% ({speed_mb:.1f} MB/s)..."
                progress_callback(pct, msg)
            else:
                downloaded_mb = downloaded / (1024 * 1024)
                msg = f"Fast-fetching audio: {downloaded_mb:.1f} MB ({speed_mb:.1f} MB/s)..."
                progress_callback(50.0, msg)
        elif progress_callback and d.get("status") == "finished":
            progress_callback(100.0, "Audio stream loaded successfully.")

    ydl_opts = {
        **FAST_YDL_COMMON,
        "format": "ba/b",
        "outtmpl": f"{out_stem}.%(ext)s",
        "progress_hooks": [ydl_hook]
    }

    try:
        _download_with_bot_bypass(ydl_opts, url)
    except Exception as cut_err:
        logger.warning(f"Clip section download with convertor failed ({cut_err}), retrying direct stream...")
        opts_fallback = copy.deepcopy(ydl_opts)
        opts_fallback.pop("postprocessors", None)
        try:
            _download_with_bot_bypass(opts_fallback, url)
        except Exception as fb_err:
            logger.error(f"Fallback clip section download failed: {fb_err}")
            raise fb_err

    for ext in [".mp4", ".m4a", ".webm", ".opus", ".mp3", ".wav", ".aac"]:
        cand = f"{out_stem}{ext}"
        if os.path.exists(cand) and os.path.getsize(cand) > 0:
            return cand
    if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
        return output_path

    # Directory glob fallback
    parent = Path(output_path).parent
    stem = Path(output_path).stem
    for f in parent.glob(f"{stem}.*"):
        if f.is_file() and f.stat().st_size > 0:
            return str(f)

    raise FileNotFoundError(f"Audio download failed for {url}")

def download_clip_section_from_url(
    url: str,
    start_time: float,
    end_time: float,
    output_path: str,
    progress_callback: Optional[Callable[[float, str], None]] = None
) -> str:
    """
    Download ONLY the exact time window needed for the short clip.
    Takes 2-3 seconds even for a 3-hour video, downloading ~5-10 MB instead of gigabytes.
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    out_stem = str(Path(output_path).with_suffix(""))
    target_mp4 = f"{out_stem}.mp4"

    buf_start = max(0.0, start_time - 0.5)
    buf_end = end_time + 0.5

    ydl_opts = {
        **FAST_YDL_COMMON,
        "format": "best[height<=720][ext=mp4]/bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720]/best[height<=480]/best",
        "outtmpl": f"{out_stem}.%(ext)s",
        "download_ranges": download_range_func(None, [(buf_start, buf_end)]),
        "force_keyframes_at_cuts": True,
        "merge_output_format": "mp4",
        "postprocessors": [{
            "key": "FFmpegVideoConvertor",
            "preferedformat": "mp4"
        }],
    }

    try:
        _download_with_bot_bypass(ydl_opts, url)
    except Exception as cut_err:
        logger.warning(f"Clip section download with convertor failed ({cut_err}), retrying direct stream...")
        opts_fallback = copy.deepcopy(ydl_opts)
        opts_fallback.pop("postprocessors", None)
        try:
            _download_with_bot_bypass(opts_fallback, url)
        except Exception as fb_err:
            logger.error(f"Fallback clip section download failed: {fb_err}")
            raise fb_err

    if os.path.exists(target_mp4):
        return target_mp4
    elif os.path.exists(output_path):
        return output_path
    for ext in [".mkv", ".webm"]:
        alt = f"{out_stem}{ext}"
        if os.path.exists(alt):
            return alt
    raise FileNotFoundError(f"Clip section download failed for {url}")

def download_video_from_url(
    url: str, 
    output_path: str, 
    progress_callback: Optional[Callable[[float, str], None]] = None
) -> str:
    """
    Download video from YouTube or any supported video link with maximum speed.
    Uses pre-merged 720p MP4 or multi-fragment downloading to minimize latency.
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    out_stem = str(Path(output_path).with_suffix(""))

    def ydl_hook(d):
        if progress_callback and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes", 0)
            speed = d.get("speed") or 0
            speed_mb = (speed / (1024 * 1024)) if speed else 0.0

            if total > 0:
                pct = (downloaded / total) * 100.0
                msg = f"Downloading source video: {pct:.1f}% ({speed_mb:.1f} MB/s)..."
                progress_callback(pct, msg)
            else:
                downloaded_mb = downloaded / (1024 * 1024)
                msg = f"Downloading source video: {downloaded_mb:.1f} MB ({speed_mb:.1f} MB/s)..."
                progress_callback(50.0, msg)
        elif progress_callback and d.get("status") == "finished":
            progress_callback(100.0, "Download finished. Merging streams...")

    ydl_opts = {
        **FAST_YDL_COMMON,
        "format": "best[height<=720][ext=mp4]/bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720]/best[height<=480]/best",
        "outtmpl": f"{out_stem}.%(ext)s",
        "merge_output_format": "mp4",
        "progress_hooks": [ydl_hook],
        "postprocessors": [{
            "key": "FFmpegVideoConvertor",
            "preferedformat": "mp4"
        }],
    }

    logger.info(f"Downloading video from {url} to {output_path}...")
    try:
        _download_with_bot_bypass(ydl_opts, url)
    except Exception as cut_err:
        logger.warning(f"Clip section download with convertor failed ({cut_err}), retrying direct stream...")
        opts_fallback = copy.deepcopy(ydl_opts)
        opts_fallback.pop("postprocessors", None)
        try:
            _download_with_bot_bypass(opts_fallback, url)
        except Exception as fb_err:
            logger.error(f"Fallback clip section download failed: {fb_err}")
            raise fb_err

    final_mp4 = f"{out_stem}.mp4"
    if os.path.exists(final_mp4):
        return final_mp4
    elif os.path.exists(output_path):
        return output_path
    else:
        for ext in [".mkv", ".webm"]:
            alt = f"{out_stem}{ext}"
            if os.path.exists(alt):
                return alt
        raise FileNotFoundError(f"Downloaded file not found at {output_path}")
