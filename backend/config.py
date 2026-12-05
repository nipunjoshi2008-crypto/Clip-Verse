import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "backend" / "assets"
DEFAULT_BG_MUSIC = ASSETS_DIR / "bg_music.mp3"
IS_VERCEL = bool(os.getenv("VERCEL"))
STORAGE_DIR = Path("/tmp/storage") if IS_VERCEL else (BASE_DIR / "storage")
UPLOAD_DIR = STORAGE_DIR / "uploads"
AUDIO_DIR = STORAGE_DIR / "audio"
CLIPS_DIR = STORAGE_DIR / "clips"
SUBTITLE_DIR = STORAGE_DIR / "subtitles"
EXPORT_DIR = STORAGE_DIR / "exports"
DB_PATH = STORAGE_DIR / "studio.db"

# Ensure all directories exist
try:
    for folder in [STORAGE_DIR, UPLOAD_DIR, AUDIO_DIR, CLIPS_DIR, SUBTITLE_DIR, EXPORT_DIR]:
        folder.mkdir(parents=True, exist_ok=True)
except Exception:
    pass

# Default AI Configuration
DEFAULT_CONFIG = {
    "gemini_api_key": os.getenv("GEMINI_API_KEY", ""),
    "openai_api_key": os.getenv("OPENAI_API_KEY", ""),
    "groq_api_key": os.getenv("GROQ_API_KEY", ""),
    "preferred_provider": os.getenv("AI_PROVIDER", "auto"),  # 'auto', 'gemini', 'openai', 'groq', 'local'
    "default_num_clips": 1,
    "min_clip_duration": 20,
    "max_clip_duration": 90,
    "default_aspect_ratio": "9:16",  # '9:16', '1:1', '16:9', 'original'
    "reframe_strategy": "auto",  # 'auto', 'split_screen_gaming', 'blur_background', 'speaker_tracking', 'center_crop'
    "caption_style": "bold_yellow",  # 'bold_yellow', 'cyan_burst', 'modern_white', 'minimal'
    "caption_font_size": 24,
    "audio_normalization": True,
    "bg_music_enabled": True,
    "bg_music_volume": 0.14,
    "add_hook_banner": True,
    "max_upload_size_gb": 10
}
