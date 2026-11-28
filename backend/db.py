import sqlite3
import json
import uuid
import datetime
from typing import Optional, Dict, Any, List
from backend.config import DB_PATH, DEFAULT_CONFIG

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS projects (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        original_filename TEXT NOT NULL,
        file_path TEXT NOT NULL,
        file_size INTEGER DEFAULT 0,
        duration REAL DEFAULT 0,
        width INTEGER DEFAULT 0,
        height INTEGER DEFAULT 0,
        fps REAL DEFAULT 0,
        status TEXT DEFAULT 'created',
        current_stage TEXT DEFAULT 'created',
        progress_percent REAL DEFAULT 0,
        stage_message TEXT DEFAULT '',
        error_message TEXT,
        transcript_json TEXT,
        scenes_json TEXT,
        source_url TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # Safe migration for existing DB
    try:
        cursor.execute("ALTER TABLE projects ADD COLUMN source_url TEXT")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE projects ADD COLUMN document_path TEXT")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE projects ADD COLUMN document_filename TEXT")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE projects ADD COLUMN document_text TEXT")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE projects ADD COLUMN target_clips INTEGER DEFAULT 1")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE projects ADD COLUMN gaming_layout_json TEXT")
    except Exception:
        pass

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS clips (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        clip_index INTEGER DEFAULT 1,
        title TEXT NOT NULL,
        description TEXT DEFAULT '',
        reason TEXT DEFAULT '',
        hook TEXT DEFAULT '',
        engagement_score INTEGER DEFAULT 80,
        start_time REAL NOT NULL,
        end_time REAL NOT NULL,
        duration REAL NOT NULL,
        aspect_ratio TEXT DEFAULT '9:16',
        caption_style TEXT DEFAULT 'bold_yellow',
        reframe_strategy TEXT DEFAULT 'blur_background',
        raw_clip_path TEXT,
        rendered_clip_path TEXT,
        subtitle_path TEXT,
        status TEXT DEFAULT 'candidate',
        error_message TEXT,
        tags TEXT DEFAULT '[]',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
    )
    """)

    # Populate default settings if not already present
    for k, v in DEFAULT_CONFIG.items():
        cursor.execute("SELECT key FROM settings WHERE key = ?", (k,))
        if not cursor.fetchone():
            cursor.execute("INSERT INTO settings (key, value) VALUES (?, ?)", (k, json.dumps(v)))

    conn.commit()
    conn.close()

# Settings Helpers
def get_all_settings() -> Dict[str, Any]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT key, value FROM settings")
    rows = cursor.fetchall()
    conn.close()
    settings = {}
    for r in rows:
        try:
            settings[r["key"]] = json.loads(r["value"])
        except Exception:
            settings[r["key"]] = r["value"]
    return settings

def get_setting(key: str, default: Any = None) -> Any:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT value FROM settings WHERE key = ?", (key,))
    row = cursor.fetchone()
    conn.close()
    if row:
        try:
            return json.loads(row["value"])
        except Exception:
            return row["value"]
    return default

def update_setting(key: str, value: Any):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP",
        (key, json.dumps(value))
    )
    conn.commit()
    conn.close()

# Project Helpers
def create_project(
    title: str, 
    original_filename: str, 
    file_path: str, 
    file_size: int = 0, 
    source_url: Optional[str] = None,
    document_path: Optional[str] = None,
    document_filename: Optional[str] = None,
    document_text: Optional[str] = None,
    target_clips: int = 1
) -> str:
    project_id = str(uuid.uuid4())
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO projects (
        id, title, original_filename, file_path, file_size, source_url, 
        document_path, document_filename, document_text, target_clips,
        status, current_stage, stage_message
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'created', 'uploaded', 'Video ready for processing')
    """, (project_id, title, original_filename, file_path, file_size, source_url, document_path, document_filename, document_text, target_clips))
    conn.commit()
    conn.close()
    return project_id

def get_project(project_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM projects WHERE id = ?", (project_id,))
    row = cursor.fetchone()
    conn.close()
    if row:
        return dict(row)
    return None

def list_projects() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM projects ORDER BY created_at DESC")
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def update_project_file_path(project_id: str, file_path: str, file_size: int = 0):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    UPDATE projects SET file_path = ?, file_size = ?, updated_at = CURRENT_TIMESTAMP
    WHERE id = ?
    """, (file_path, file_size, project_id))
    conn.commit()
    conn.close()

def update_project_metadata(project_id: str, duration: float, width: int, height: int, fps: float):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    UPDATE projects SET duration = ?, width = ?, height = ?, fps = ?, updated_at = CURRENT_TIMESTAMP
    WHERE id = ?
    """, (duration, width, height, fps, project_id))
    conn.commit()
    conn.close()

def update_project_progress(project_id: str, status: str, stage: str, percent: float, message: str = "", error: Optional[str] = None):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    UPDATE projects 
    SET status = ?, current_stage = ?, progress_percent = ?, stage_message = ?, error_message = ?, updated_at = CURRENT_TIMESTAMP
    WHERE id = ?
    """, (status, stage, percent, message, error, project_id))
    conn.commit()
    conn.close()

def update_project_transcript(project_id: str, transcript_data: Dict[str, Any]):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    UPDATE projects SET transcript_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?
    """, (json.dumps(transcript_data), project_id))
    conn.commit()
    conn.close()

def update_project_scenes(project_id: str, scenes_data: List[Dict[str, Any]]):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    UPDATE projects SET scenes_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?
    """, (json.dumps(scenes_data), project_id))
    conn.commit()
    conn.close()

def update_project_gaming_layout(project_id: str, gaming_layout: Dict[str, Any]):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    UPDATE projects SET gaming_layout_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?
    """, (json.dumps(gaming_layout), project_id))
    conn.commit()
    conn.close()

def delete_project(project_id: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM clips WHERE project_id = ?", (project_id,))
    cursor.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    conn.commit()
    conn.close()

# Clip Helpers
def insert_clip(clip_data: Dict[str, Any]) -> str:
    clip_id = clip_data.get("id", str(uuid.uuid4()))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO clips (
        id, project_id, clip_index, title, description, reason, hook, 
        engagement_score, start_time, end_time, duration, aspect_ratio, 
        caption_style, reframe_strategy, raw_clip_path, rendered_clip_path, 
        subtitle_path, status, tags
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        clip_id,
        clip_data["project_id"],
        clip_data.get("clip_index", 1),
        clip_data["title"],
        clip_data.get("description", ""),
        clip_data.get("reason", ""),
        clip_data.get("hook", ""),
        clip_data.get("engagement_score", 85),
        clip_data["start_time"],
        clip_data["end_time"],
        clip_data["duration"],
        clip_data.get("aspect_ratio", "9:16"),
        clip_data.get("caption_style", "bold_yellow"),
        clip_data.get("reframe_strategy", "blur_background"),
        clip_data.get("raw_clip_path", None),
        clip_data.get("rendered_clip_path", None),
        clip_data.get("subtitle_path", None),
        clip_data.get("status", "candidate"),
        json.dumps(clip_data.get("tags", []))
    ))
    conn.commit()
    conn.close()
    return clip_id

def get_clip(clip_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM clips WHERE id = ?", (clip_id,))
    row = cursor.fetchone()
    conn.close()
    if row:
        c = dict(row)
        try:
            c["tags"] = json.loads(c["tags"])
        except Exception:
            c["tags"] = []
        return c
    return None

def list_clips_for_project(project_id: str) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM clips WHERE project_id = ? ORDER BY clip_index ASC", (project_id,))
    rows = cursor.fetchall()
    conn.close()
    res = []
    for r in rows:
        c = dict(r)
        try:
            c["tags"] = json.loads(c["tags"])
        except Exception:
            c["tags"] = []
        res.append(c)
    return res

def update_clip(clip_id: str, updates: Dict[str, Any]):
    conn = get_db_connection()
    cursor = conn.cursor()
    fields = []
    values = []
    for k, v in updates.items():
        if k == "tags" and isinstance(v, list):
            v = json.dumps(v)
        fields.append(f"{k} = ?")
        values.append(v)
    fields.append("updated_at = CURRENT_TIMESTAMP")
    values.append(clip_id)
    sql = f"UPDATE clips SET {', '.join(fields)} WHERE id = ?"
    cursor.execute(sql, tuple(values))
    conn.commit()
    conn.close()

def delete_clips_for_project(project_id: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM clips WHERE project_id = ?", (project_id,))
    conn.commit()
    conn.close()

def get_studio_stats() -> Dict[str, Any]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM projects")
    total_projects = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM clips")
    total_clips = cursor.fetchone()[0]
    cursor.execute("SELECT SUM(file_size) FROM projects")
    total_storage = cursor.fetchone()[0] or 0
    cursor.execute("SELECT COUNT(*) FROM projects WHERE status = 'processing'")
    active_jobs = cursor.fetchone()[0]
    conn.close()
    return {
        "total_projects": total_projects,
        "total_clips": total_clips,
        "total_storage_bytes": total_storage,
        "active_jobs": active_jobs
    }

# Initialize DB on module import
init_db()
