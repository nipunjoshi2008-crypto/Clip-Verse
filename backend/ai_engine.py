import os
import json
import logging
import math
from typing import Dict, Any, List, Optional
import httpx
from openai import OpenAI
from google import genai
from google.genai import types

from backend.config import DEFAULT_CONFIG
from backend.db import get_setting
from backend.video_engine import detect_silence_intervals

logger = logging.getLogger("ai_engine")

def get_active_provider() -> str:
    pref = get_setting("preferred_provider", "auto")
    gemini_key = get_setting("gemini_api_key", os.getenv("GEMINI_API_KEY", ""))
    openai_key = get_setting("openai_api_key", os.getenv("OPENAI_API_KEY", ""))
    groq_key = get_setting("groq_api_key", os.getenv("GROQ_API_KEY", ""))

    if pref != "auto":
        return pref
    if gemini_key:
        return "gemini"
    if groq_key:
        return "groq"
    if openai_key:
        return "openai"
    return "local"

def transcribe_audio_groq(audio_path: str, api_key: str) -> Dict[str, Any]:
    url = "https://api.groq.com/openai/v1/audio/transcriptions"
    headers = {"Authorization": f"Bearer {api_key}"}

    with open(audio_path, "rb") as f:
        files = {"file": (os.path.basename(audio_path), f, "audio/wav")}
        data = {
            "model": "whisper-large-v3",
            "response_format": "verbose_json",
            "timestamp_granularities[]": ["segment", "word"]
        }
        with httpx.Client(timeout=180.0) as client:
            resp = client.post(url, headers=headers, files=files, data=data)
            if resp.status_code != 200:
                raise RuntimeError(f"Groq Whisper failed ({resp.status_code}): {resp.text}")
            return resp.json()

def transcribe_audio_openai(audio_path: str, api_key: str) -> Dict[str, Any]:
    client = OpenAI(api_key=api_key)
    with open(audio_path, "rb") as f:
        transcription = client.audio.transcriptions.create(
            model="whisper-1",
            file=f,
            response_format="verbose_json",
            timestamp_granularities=["segment", "word"]
        )
    return transcription.model_dump()

def transcribe_audio_gemini(audio_path: str, api_key: str) -> Dict[str, Any]:
    client = genai.Client(api_key=api_key)
    uploaded = client.files.upload(file=audio_path)

    prompt = (
        "Generate a complete, highly accurate, timestamped transcript of this audio. "
        "Return pure JSON conforming to this schema:\n"
        "{\n"
        '  "text": "Full concatenated text",\n'
        '  "segments": [\n'
        '    {"id": 0, "start": 0.0, "end": 4.5, "text": "Sentence text here."},\n'
        '    ...\n'
        "  ]\n"
        "}\n"
        "Every single spoken sentence must have its exact start and end timestamps in seconds. "
        "Do NOT skip any parts of the audio."
    )

    models_to_try = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    last_err = None
    for model_name in models_to_try:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=[uploaded, prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json"
                )
            )
            data = json.loads(response.text)
            return data
        except Exception as e:
            last_err = e
            logger.warning(f"Gemini transcription failed on {model_name}: {e}")

    logger.error(f"Failed to parse Gemini transcription JSON: {last_err}")
    raise last_err

HINGLISH_CADENCE_LINES = [
    "Bhai yahan se shuru hota hai real action! 🔥",
    "Dekho aage kya hone wala hai... 😱",
    "Bhai ne full speed pakad li! ⚡",
    "O bhai ye kya twist aa gaya! 😂",
    "Reaction dekho bhai ka! 🤣",
    "Ending bilkul miss mat karna! 💥",
    "Is moment pe sab chup ho gaye! 💀",
    "Bhai ka next move insane tha! 🎮",
    "Pure game ka scene badal gaya! 🚀",
    "Ye clutch sach me historical hai! 🏆",
]

def generate_local_fallback_transcript(audio_path: str, duration: float) -> Dict[str, Any]:
    """
    Intelligent speech cadence & acoustic energy segmentation engine.
    Used when no API keys are configured, allowing full local offline pipeline execution.
    Extracts real speech bursts between silence intervals and creates timestamped segments
    with natural, viral Hinglish on-screen cadence lines instead of generic text.
    """
    silences = detect_silence_intervals(audio_path, noise_threshold_db=-30.0, min_silence_dur=0.4)

    speech_segments = []

    # If no silences were found (e.g. continuous audio/tone), split entire duration into 6-second segments
    if not silences:
        step = 6.0
        for idx, t in enumerate(range(0, int(duration), int(step))):
            t_end = min(duration, t + step)
            line = HINGLISH_CADENCE_LINES[idx % len(HINGLISH_CADENCE_LINES)]
            speech_segments.append({
                "id": len(speech_segments),
                "start": float(t),
                "end": round(t_end, 2),
                "text": line
            })
        return {
            "text": " ".join(seg["text"] for seg in speech_segments),
            "segments": speech_segments
        }

    current_time = 0.0
    seg_idx = 0
    for s in silences:
        if s["start"] > current_time + 0.3:
            burst_duration = s["start"] - current_time
            if burst_duration > 12.0:
                parts = math.ceil(burst_duration / 6.0)
                part_len = burst_duration / parts
                for p in range(parts):
                    p_start = current_time + p * part_len
                    p_end = p_start + part_len
                    line = HINGLISH_CADENCE_LINES[seg_idx % len(HINGLISH_CADENCE_LINES)]
                    seg_idx += 1
                    speech_segments.append({
                        "id": len(speech_segments),
                        "start": round(p_start, 2),
                        "end": round(p_end, 2),
                        "text": line
                    })
            else:
                line = HINGLISH_CADENCE_LINES[seg_idx % len(HINGLISH_CADENCE_LINES)]
                seg_idx += 1
                speech_segments.append({
                    "id": len(speech_segments),
                    "start": round(current_time, 2),
                    "end": round(s["start"], 2),
                    "text": line
                })
        current_time = s["end"]

    # Final segment up to total duration
    if current_time < duration - 0.5:
        rem = duration - current_time
        if rem > 12.0:
            parts = math.ceil(rem / 6.0)
            part_len = rem / parts
            for p in range(parts):
                p_start = current_time + p * part_len
                p_end = p_start + part_len
                line = HINGLISH_CADENCE_LINES[seg_idx % len(HINGLISH_CADENCE_LINES)]
                seg_idx += 1
                speech_segments.append({
                    "id": len(speech_segments),
                    "start": round(p_start, 2),
                    "end": round(p_end, 2),
                    "text": line
                })
        else:
            line = HINGLISH_CADENCE_LINES[seg_idx % len(HINGLISH_CADENCE_LINES)]
            seg_idx += 1
            speech_segments.append({
                "id": len(speech_segments),
                "start": round(current_time, 2),
                "end": round(duration, 2),
                "text": line
            })

    full_text = " ".join(seg["text"] for seg in speech_segments)
    return {
        "text": full_text,
        "segments": speech_segments
    }

def generate_hinglish_clip_hook_and_captions(
    clip: Dict[str, Any],
    project_title: str = "",
    context_document: Optional[str] = None,
    existing_transcript_segments: Optional[List[Dict[str, Any]]] = None
) -> Dict[str, Any]:
    """
    Configures the clip details to Gemini to generate:
    EXACTLY ONE viral, high-retention ONE-LINER sentence in natural, punchy Hinglish/English.
    Strictly generates and displays ONLY ONE sentence on the video short (zero multiple captions).
    Provides robust fallback if Gemini is not configured or offline.
    """
    clip_start = float(clip.get("start_time", 0.0))
    clip_end = float(clip.get("end_time", clip_start + 30.0))
    dur = max(10.0, round(clip_end - clip_start, 2))
    category = clip.get("category", "Highlight Moment")

    # Collect any existing spoken context in this window
    spoken_context = []
    if existing_transcript_segments:
        for s in existing_transcript_segments:
            s_start = float(s.get("start", 0))
            s_end = float(s.get("end", 0))
            if s_end > clip_start and s_start < clip_end:
                txt = s.get("text", "").strip()
                if txt and not txt.startswith("Spoken segment"):
                    spoken_context.append(txt)
    spoken_summary = " ".join(spoken_context)[:600] if spoken_context else ""

    gemini_key = get_setting("gemini_api_key", os.getenv("GEMINI_API_KEY", ""))
    if gemini_key:
        client = genai.Client(api_key=gemini_key)
        start_min, start_sec = int(clip_start // 60), int(clip_start % 60)
        end_min, end_sec = int(clip_end // 60), int(clip_end % 60)

        prompt = (
            "You are an expert viral YouTube Shorts & Instagram Reels video editor for gaming, reaction, and commentary channels.\n"
            f"Video Title: \"{project_title or 'Gaming Stream Highlight'}\"\n"
            f"Clip Timestamp: {start_min}:{start_sec:02d} to {end_min}:{end_sec:02d} ({dur:.1f}s total duration)\n"
            f"Clip Category: \"{category}\"\n"
        )
        if spoken_summary:
            prompt += f"Audio / Spoken Dialogue Snippet: \"{spoken_summary}\"\n"
        if context_document and context_document.strip():
            prompt += f"Creator Guidelines: \"{context_document[:400]}\"\n"

        prompt += (
            "\nTASK:\n"
            "Generate EXACTLY ONE single, punchy, curiosity-piquing viral ONE-LINER sentence for this clip.\n"
            "CRITICAL RULES:\n"
            "- Output ONLY ONE single sentence. Max 6 to 9 words with 1-2 expressive emojis.\n"
            "- Must be natural, viral Hinglish (Romanized Hindi + English) or punchy English that grabs instant retention.\n"
            "- Examples: 'Wait for the crazy ending bhai! 😱🔥', 'Bhai ne aisi clutch maari sab shant! ⚡🏆', 'Reaction dekh ke has has ke paagal! 🤣💀', 'Pure game ka scene badal gaya! 🚀'\n"
            "- Do NOT generate multiple lines. Do NOT output a list of subtitles or captions.\n"
            "Return pure JSON conforming to this schema:\n"
            "{\n"
            '  "oneliner": "Single punchy viral sentence with emojis"\n'
            "}"
        )

        models_to_try = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.1-flash-lite"]
        for m in models_to_try:
            try:
                resp = client.models.generate_content(
                    model=m,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json")
                )
                data = json.loads(resp.text)
                if isinstance(data, dict):
                    single_line = data.get("oneliner") or data.get("hook_banner") or ""
                    single_line = str(single_line).strip()
                    if single_line:
                        logger.info(f"Gemini ({m}) generated single oneliner: {single_line}")
                        return {
                            "oneliner": single_line,
                            "hook_banner": single_line,
                            "captions": []  # Explicitly empty: single sentence only!
                        }
            except Exception as gemini_err:
                logger.warning(f"Gemini oneliner generation error on {m}: {gemini_err}")

    # Fallback: strictly ONE high-retention viral oneliner sentence
    cat_lower = category.lower()
    if "clutch" in cat_lower or "gameplay" in cat_lower:
        fallback_oneliner = "Bhai ne aisi clutch maari sab shant ho gaye! 😱🔥"
    elif "reaction" in cat_lower or "loud" in cat_lower:
        fallback_oneliner = "Bhai ka reaction dekh ke has has ke paagal! 🤣💀"
    elif "action" in cat_lower or "intense" in cat_lower:
        fallback_oneliner = "Ye scene dekh ke hosh udd gaye bhai! 💥🚀"
    else:
        fallback_oneliner = "Wait for the twist... Ending miss mat karna! 😱🔥"

    return {
        "oneliner": fallback_oneliner,
        "hook_banner": fallback_oneliner,
        "captions": []  # Explicitly empty: single sentence only!
    }

generate_gemini_oneliner = generate_hinglish_clip_hook_and_captions

def verify_clip_frames_with_gemini(
    frame_bytes_list: List[bytes],
    project_title: str = "",
    category: str = "Highlight Moment",
    context_document: Optional[str] = None
) -> Dict[str, Any]:
    """
    Multimodal visual verification using Gemini Vision.
    Ensures the clip has the main streamer/person present and a real exciting/crazy/mystery moment,
    explicitly REJECTING 'Starting Soon' posters, intro cards, BRB screens, or static waiting screens.
    Also produces ONE visually-grounded viral one-liner sentence for the clip.
    """
    if not frame_bytes_list:
        return {"is_valid": True, "has_streamer": False, "oneliner": "", "title": "", "reason": "No frames provided"}

    gemini_key = get_setting("gemini_api_key", os.getenv("GEMINI_API_KEY", ""))
    if not gemini_key:
        return {"is_valid": True, "has_streamer": False, "oneliner": "", "title": "", "reason": "Gemini key not configured"}

    client = genai.Client(api_key=gemini_key)
    image_parts = [
        types.Part.from_bytes(data=b, mime_type="image/jpeg")
        for b in frame_bytes_list if b
    ]
    if not image_parts:
        return {"is_valid": True, "has_streamer": False, "oneliner": "", "title": "", "reason": "Empty image frames"}

    prompt = (
        "You are an expert viral YouTube Shorts & Instagram Reels editor reviewing 3 frames sampled from a candidate clip.\n"
        f"Stream / Video Title: \"{project_title or 'Livestream Highlight'}\"\n"
        f"Candidate Category: \"{category}\"\n"
    )
    if context_document and context_document.strip():
        prompt += f"Creator Preferences: \"{context_document[:350]}\"\n"

    prompt += (
        "\nSTRICT QUALITY & CONTENT CHECKLIST:\n"
        "1. REJECT ('is_valid': false) IMMEDIATELY if ANY of the following apply:\n"
        "   - Shows a 'STARTING SOON', 'BE RIGHT BACK', 'STREAM ENDING', 'OFFLINE', or countdown timer screen.\n"
        "   - Shows a static logo poster, title card, thumbnail backdrop, or chat-only waiting screen.\n"
        "   - No active streamer/person/gameplay/event is happening (just a blank screen or idle loading screen).\n"
        "2. ACCEPT ('is_valid': true) ONLY IF:\n"
        "   - The main streamer/host/real person is actively visible (facecam or IRL/podcast person) AND/OR real dynamic gameplay, mystery, reaction, or crazy moment is occurring.\n"
        "3. 'has_streamer': true if a real streamer facecam or host/person is visible in the frames.\n"
        "4. 'oneliner': If valid, generate EXACTLY ONE punchy viral Hinglish/English one-liner sentence (6 to 9 words + 1-2 emojis) that specifically matches what is happening visually in these frames! Never output multiple lines.\n"
        "5. 'title': Short punchy YouTube Shorts title (max 7 words, no hashtags).\n"
        "6. 'reason': 1 short sentence describing what is visually happening.\n"
        "Return pure JSON:\n"
        "{\n"
        '  "is_valid": true,\n'
        '  "has_streamer": true,\n'
        '  "oneliner": "Single viral sentence matching the scene 😱🔥",\n'
        '  "title": "Short punchy clip title",\n'
        '  "reason": "Visual summary of the moment"\n'
        "}"
    )

    models_to_try = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.1-flash-lite"]
    for m in models_to_try:
        try:
            resp = client.models.generate_content(
                model=m,
                contents=image_parts + [prompt],
                config=types.GenerateContentConfig(response_mime_type="application/json")
            )
            data = json.loads(resp.text)
            if isinstance(data, dict):
                return {
                    "is_valid": bool(data.get("is_valid", data.get("is_valid_moment", True))),
                    "has_streamer": bool(data.get("has_streamer", False)),
                    "oneliner": str(data.get("oneliner") or "").strip(),
                    "title": str(data.get("title") or "").strip(),
                    "reason": str(data.get("reason") or "").strip()
                }
        except Exception as e:
            logger.warning(f"Gemini Vision verification failed on {m}: {e}")

    return {"is_valid": True, "has_streamer": False, "oneliner": "", "title": "", "reason": "Fallback pass"}

def transcribe_audio(audio_path: str, total_duration: float) -> Dict[str, Any]:
    provider = get_active_provider()
    gemini_key = get_setting("gemini_api_key", os.getenv("GEMINI_API_KEY", ""))
    openai_key = get_setting("openai_api_key", os.getenv("OPENAI_API_KEY", ""))
    groq_key = get_setting("groq_api_key", os.getenv("GROQ_API_KEY", ""))

    logger.info(f"Transcribing audio with provider: {provider}")

    if (provider in ["groq", "auto"]) and groq_key:
        try:
            return transcribe_audio_groq(audio_path, groq_key)
        except Exception as e:
            logger.warning(f"Groq transcription error: {e}. Trying next provider...")

    if (provider in ["gemini", "auto"]) and gemini_key:
        try:
            return transcribe_audio_gemini(audio_path, gemini_key)
        except Exception as e:
            logger.warning(f"Gemini transcription error: {e}. Trying next provider...")

    if (provider in ["openai", "auto"]) and openai_key:
        try:
            return transcribe_audio_openai(audio_path, openai_key)
        except Exception as e:
            logger.warning(f"OpenAI transcription error: {e}. Trying next provider...")

    logger.info("Using local acoustic speech segmentation for timestamps.")
    return generate_local_fallback_transcript(audio_path, total_duration)
