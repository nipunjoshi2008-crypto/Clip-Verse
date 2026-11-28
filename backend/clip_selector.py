import os
import re
import json
import logging
from typing import Dict, Any, List, Optional, Tuple
from google import genai
from google.genai import types
from openai import OpenAI

from backend.db import get_setting
from backend.video_engine import detect_scenes_ffmpeg, detect_silence_intervals

logger = logging.getLogger("clip_selector")

CLIP_SELECTION_SYSTEM_PROMPT = """You are an elite video editor and viral content strategist.
Your task is to analyze a timestamped video transcript and identify the single most valuable, engaging short clip for YouTube Shorts, Instagram Reels, and TikTok.

Every candidate clip must be evaluated on these 8 criteria:
1. Interesting or surprising content (curiosity gap, pattern interrupt)
2. Strong storytelling (clear beginning, escalation, payoff)
3. Funny or entertaining moments
4. High-value insight or actionable knowledge
5. Strong emotional expression or reaction
6. Powerful opening hook within the first 3 seconds
7. Self-contained context (a viewer who never watched the full video understands it completely)
8. Virality and audience retention potential

Rules:
- Clip duration must be between {min_dur} and {max_dur} seconds (ideal sweet spot: 30 to 60 seconds).
- Timestamps must accurately match spoken sentence boundaries. NEVER cut someone off mid-sentence or mid-word.
- NEVER invent dialogue or timestamps not present in the transcript.
- Return ONLY valid JSON matching this schema:
[
  {{
    "title": "Punchy click-worthy title (max 7 words)",
    "description": "Engaging 1-2 sentence description",
    "reason": "Why this moment was chosen based on the criteria",
    "hook": "The exact opening hook sentence that grabs the viewer",
    "engagement_score": 92,
    "start_time": 124.5,
    "end_time": 172.0,
    "tags": ["Insight", "Story", "Hook"]
  }}
]
"""

def extract_candidates_with_gemini(transcript_chunk: str, chunk_start: float, min_dur: int, max_dur: int, api_key: str, context_document: Optional[str] = None) -> List[Dict[str, Any]]:
    client = genai.Client(api_key=api_key)
    prompt = f"Transcript Chunk (starting at {chunk_start:.1f}s):\n\n{transcript_chunk}\n\nIdentify candidate short clips:"
    if context_document and context_document.strip():
        prompt += f"\n\nUSER REFERENCE DOCUMENT / GUIDELINES:\n{context_document[:2500]}\n\nIMPORTANT: Prioritize selecting the clip that best discusses, highlights, or aligns with the topics in the reference document."

    models_to_try = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    for m in models_to_try:
        try:
            response = client.models.generate_content(
                model=m,
                contents=[CLIP_SELECTION_SYSTEM_PROMPT.format(min_dur=min_dur, max_dur=max_dur), prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json"
                )
            )
            candidates = json.loads(response.text)
            if isinstance(candidates, list):
                return candidates
            elif isinstance(candidates, dict) and "clips" in candidates:
                return candidates["clips"]
            return []
        except Exception as e:
            logger.warning(f"Gemini clip candidate extraction error on {m}: {e}")
    return []

def extract_candidates_with_openai(transcript_chunk: str, chunk_start: float, min_dur: int, max_dur: int, api_key: str, context_document: Optional[str] = None) -> List[Dict[str, Any]]:
    client = OpenAI(api_key=api_key)
    prompt = f"Transcript Chunk (starting at {chunk_start:.1f}s):\n\n{transcript_chunk}\n\nIdentify candidate short clips:"
    if context_document and context_document.strip():
        prompt += f"\n\nUSER REFERENCE DOCUMENT / GUIDELINES:\n{context_document[:2500]}\n\nIMPORTANT: Prioritize selecting the clip that best discusses, highlights, or aligns with the topics in the reference document."

    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": CLIP_SELECTION_SYSTEM_PROMPT.format(min_dur=min_dur, max_dur=max_dur)},
                {"role": "user", "content": prompt}
            ],
            response_format={"type": "json_object"}
        )
        content = response.choices[0].message.content
        data = json.loads(content)
        if isinstance(data, list):
            return data
        for k in ["clips", "candidates", "moments"]:
            if k in data and isinstance(data[k], list):
                return data[k]
        return []
    except Exception as e:
        logger.error(f"OpenAI clip candidate extraction error: {e}")
        return []

GAMING_REACTION_KEYWORDS = {
    "clutch", "headshot", "ace", "insane", "no way", "oh my god", "holy",
    "lets go", "let's go", "what", "how", "omg", "gg", "winner", "epic",
    "kill", "destroyed", "unreal", "clip that", "watch this", "are you kidding",
    "bro", "dude", "crazy", "screaming", "laughing", "cheering", "defuse", "quad", "triple",
    "died", "survived", "run", "jump", "shot", "sniper", "loot"
}

STORY_INSIGHT_KEYWORDS = {
    "secret", "mistake", "truth", "important", "never", "always",
    "realized", "lesson", "advice", "strategy", "revealed", "because",
    "remember", "reason", "happened", "first time", "changed"
}

HOOK_STARTERS = {
    "why", "how", "what if", "can we", "did you know", "look at", "watch this",
    "never do this", "wait until", "the craziest", "you won't believe"
}

def extract_candidates_heuristic(
    segments: List[Dict[str, Any]], 
    total_duration: float, 
    scene_cuts: List[float], 
    min_dur: int, 
    max_dur: int,
    target_count: int = 15,
    context_document: Optional[str] = None,
    audio_energy: Optional[Dict[str, Any]] = None,
    motion_energy: Optional[List[Dict[str, Any]]] = None
) -> List[Dict[str, Any]]:
    """
    Intelligent multi-signal candidate generator.
    Evaluates:
    - Audio energy bursts (screams, laughter, volume spikes)
    - Visual motion dynamics (frantic gameplay action, optical flow)
    - Speech rate and natural conversational cadence
    - Gaming and reaction keywords
    - Scene cut transitions
    - Contextual reference documents
    """
    if not segments:
        return []

    # Extract keywords from context_document if provided
    doc_keywords = set()
    if context_document and context_document.strip():
        stop_words = {
            "this", "that", "with", "from", "have", "what", "when", "where", "which", 
            "there", "their", "about", "would", "could", "should", "your", "they", "been", 
            "more", "will", "some", "them", "these", "into", "than", "other"
        }
        tokens = re.findall(r"\b[a-zA-Z]{4,}\b", context_document.lower())
        doc_keywords = {t for t in tokens if t not in stop_words}

    audio_spikes = audio_energy.get("spikes", []) if audio_energy else []

    candidates = []
    num_segs = len(segments)

    # Walk through segments creating multi-segment conversational clips between min_dur and max_dur
    for i in range(num_segs):
        start_seg = segments[i]
        start_time = float(start_seg["start"])

        accumulated_text = [start_seg.get("text", "")]
        for j in range(i + 1, min(i + 40, num_segs)):
            end_seg = segments[j]
            end_time = float(end_seg["end"])
            dur = end_time - start_time

            if dur < min_dur:
                accumulated_text.append(end_seg.get("text", ""))
                continue
            if dur > max_dur:
                break

            accumulated_text.append(end_seg.get("text", ""))

            # 1. Proximity to optimal Short length (30-50s)
            dur_score = 100 - abs(dur - 42.0) * 1.3

            # 2. Audio Energy & Spikes (Screams, laughs, volume bursts)
            spikes_in_clip = sum(1 for sp in audio_spikes if start_time <= sp <= end_time)
            audio_score = min(100.0, 65.0 + spikes_in_clip * 12.0)

            # 3. Visual Motion Energy (Action-packed gameplay)
            avg_motion = 0.0
            if motion_energy:
                m_scores = [m["motion_score"] for m in motion_energy if start_time <= m["time"] <= end_time]
                if m_scores:
                    avg_motion = float(sum(m_scores) / len(m_scores))
            motion_score = min(100.0, 50.0 + avg_motion * 1.4)

            # 4. Visual scene variety: Count scene cuts in interval
            scenes_in_clip = sum(1 for c in scene_cuts if start_time <= c <= end_time)
            visual_score = min(100.0, 70.0 + scenes_in_clip * 7.0)

            # 5. Speech density & conversational pacing
            full_clip_text = " ".join(accumulated_text)
            words = full_clip_text.split()
            wpm = (len(words) / dur) * 60 if dur > 0 else 0
            speech_rate_score = max(40.0, 100.0 - abs(wpm - 140) * 0.5)

            # 6. Gaming & Reaction Lexicon Hits
            clip_lower = full_clip_text.lower()
            gaming_hits = [kw for kw in GAMING_REACTION_KEYWORDS if kw in clip_lower]
            story_hits = [kw for kw in STORY_INSIGHT_KEYWORDS if kw in clip_lower]
            hook_hits = [kw for kw in HOOK_STARTERS if any(clip_lower.startswith(h) for h in [kw])]

            lexicon_boost = min(35.0, len(gaming_hits) * 8.0 + len(story_hits) * 5.0 + len(hook_hits) * 10.0)

            # Composite multi-signal weighted score
            total_score = int(
                0.20 * dur_score +
                0.25 * audio_score +
                0.20 * motion_score +
                0.15 * visual_score +
                0.20 * speech_rate_score +
                lexicon_boost
            )

            # Document relevance bonus
            matched_keywords = []
            if doc_keywords:
                clip_words = set(re.findall(r"\b[a-zA-Z]{4,}\b", clip_lower))
                matched = clip_words.intersection(doc_keywords)
                if matched:
                    matched_keywords = list(matched)[:4]
                    boost = min(35, len(matched) * 8)
                    total_score = min(99, total_score + boost)

            total_score = max(50, min(99, total_score))

            # Categorize the moment based on multi-signal indicators
            if spikes_in_clip >= 1 and avg_motion > 40:
                category = "Gaming Clutch"
                tags = ["Gaming Clutch", "High Energy", "Action"]
            elif spikes_in_clip >= 1 or len(gaming_hits) >= 2:
                category = "Epic Reaction"
                tags = ["Epic Reaction", "Loud", "Funny"]
            elif avg_motion > 50:
                category = "Intense Action"
                tags = ["Action", "Gameplay", "Motion"]
            elif len(story_hits) >= 2 or hook_hits:
                category = "Key Insight"
                tags = ["Insight", "Story", "Knowledge"]
            else:
                category = "Viral Highlight"
                tags = ["Highlight", "Engagement", "Clip"]

            if matched_keywords:
                tags.append("Document Match")

            # Derive punchy title and hook
            if gaming_hits:
                title = f"{gaming_hits[0].title()}! at {int(start_time // 60):02d}:{int(start_time % 60):02d}"
            elif category == "Gaming Clutch":
                title = f"Insane Clutch at {int(start_time // 60):02d}:{int(start_time % 60):02d}"
            else:
                title = f"{category} at {int(start_time // 60):02d}:{int(start_time % 60):02d}"

            hook = accumulated_text[0][:80] if accumulated_text else "Watch this incredible moment..."
            
            reason = f"{category} with {spikes_in_clip} audio volume bursts, {int(avg_motion)}% motion intensity, and {scenes_in_clip} dynamic cuts."
            if matched_keywords:
                reason = f"Aligned with reference document (matches: {', '.join(matched_keywords)}). " + reason

            desc = f"{category} spanning {dur:.1f}s at minute {int(start_time // 60)}."

            candidates.append({
                "title": title,
                "description": desc,
                "reason": reason,
                "hook": hook,
                "engagement_score": total_score,
                "start_time": round(start_time, 2),
                "end_time": round(end_time, 2),
                "duration": round(dur, 2),
                "category": category,
                "tags": tags
            })

            if len(candidates) >= 120:
                break

    return candidates

def compute_iou(c1_start: float, c1_end: float, c2_start: float, c2_end: float) -> float:
    intersection = max(0.0, min(c1_end, c2_end) - max(c1_start, c2_start))
    union = max(c1_end, c2_end) - min(c1_start, c2_start)
    return intersection / union if union > 0 else 0.0

def find_instant_first_candidate(
    audio_path: str,
    duration: float,
    audio_energy: Optional[Dict[str, Any]] = None,
    gaming_layout: Optional[Dict[str, Any]] = None,
    context_document: Optional[str] = None
) -> Dict[str, Any]:
    """
    Stage A + B Instant Candidate Generator:
    Detects the single best initial highlight candidate in <50ms without waiting
    for full video transcription, full scene detection, or full downloads!
    Uses acoustic excitement bursts, RMS volume spikes, and smart framing.
    """
    from backend.video_engine import analyze_audio_energy, detect_silence_intervals

    if not audio_path or not os.path.exists(audio_path):
        target_dur = min(40.0, max(20.0, duration * 0.5)) if duration > 0 else 30.0
        return {
            "title": "Top Viral Moment",
            "description": "Highest-engagement opening sequence.",
            "reason": "Immediate high-energy hook and dynamic pacing.",
            "hook": "Bhai ye twist dekh ke hosh udd jayenge! 🔥",
            "engagement_score": 95,
            "start_time": 0.0,
            "end_time": round(target_dur, 2),
            "duration": round(target_dur, 2),
            "category": "Viral Highlight",
            "tags": ["Highlight", "Viral", "Instant"],
            "clip_index": 1
        }

    # 1. Fast acoustic energy analysis (<2ms)
    if audio_energy is None:
        audio_energy = analyze_audio_energy(audio_path)

    spikes = audio_energy.get("spikes", [])
    timeline = audio_energy.get("timeline", [])

    is_gaming = bool(gaming_layout and gaming_layout.get("is_gaming_split"))
    target_dur = 35.0  # ideal vertical short duration

    if spikes:
        # Pick the most intense spike in the available audio
        peak_time = spikes[0]
        if timeline:
            spike_entries = [t for t in timeline if t.get("is_spike")]
            if spike_entries:
                best_entry = max(spike_entries, key=lambda x: x.get("energy", 0))
                peak_time = best_entry.get("time", peak_time)

        # Place peak in the second third of the clip for maximum narrative escalation & payoff
        ideal_start = max(0.0, peak_time - 12.0)
        ideal_end = min(duration if duration > 0 else peak_time + 25.0, ideal_start + target_dur)
    elif timeline:
        # Find window with highest average energy
        window_size = int(target_dur / 0.5)
        best_sum = -1.0
        best_idx = 0
        energies = [t.get("energy", 0) for t in timeline]
        for idx in range(0, max(1, len(energies) - window_size)):
            w_sum = sum(energies[idx : idx + window_size])
            if w_sum > best_sum:
                best_sum = w_sum
                best_idx = idx
        ideal_start = round(best_idx * 0.5, 2)
        ideal_end = min(duration if duration > 0 else ideal_start + target_dur, ideal_start + target_dur)
    else:
        ideal_start = 0.0
        ideal_end = min(duration if duration > 0 else 35.0, 35.0)

    # 2. Refine boundaries to avoid mid-sentence cuts using fast silence intervals if available
    try:
        silences = detect_silence_intervals(audio_path, noise_threshold_db=-28.0, min_silence_dur=0.3)
        # Snap start to nearby silence
        for s in silences:
            if abs(s["end"] - ideal_start) <= 3.0:
                ideal_start = s["end"]
                break
        # Snap end to nearby silence
        for s in silences:
            if abs(s["start"] - ideal_end) <= 4.0 and (s["start"] - ideal_start) >= 20.0:
                ideal_end = s["start"]
                break
    except Exception:
        pass

    clip_dur = round(ideal_end - ideal_start, 2)
    if clip_dur < 15.0:
        ideal_end = min(duration, ideal_start + 30.0) if duration > 0 else ideal_start + 30.0
        clip_dur = round(ideal_end - ideal_start, 2)

    # Categorization, title & Hinglish hook
    if is_gaming and spikes:
        category = "Gaming Clutch"
        title = f"Insane Clutch at {int(ideal_start // 60):02d}:{int(ideal_start % 60):02d}"
        tags = ["Gaming Clutch", "High Energy", "Shorts"]
        score = 98
        hook = "Bhai ne aisi clutch maari sab shant ho gaye! 😱🔥"
    elif spikes:
        category = "Epic Reaction"
        title = f"Epic Reaction at {int(ideal_start // 60):02d}:{int(ideal_start % 60):02d}"
        tags = ["Epic Reaction", "Loud", "Trending"]
        score = 96
        hook = "Bhai ka reaction dekh ke has has ke paagal! 🤣💀"
    elif is_gaming:
        category = "Intense Action"
        title = f"Clutch Play at {int(ideal_start // 60):02d}:{int(ideal_start % 60):02d}"
        tags = ["Action", "Gameplay", "Shorts"]
        score = 94
        hook = "Ye scene dekh ke hosh udd gaye bhai! 💥🚀"
    else:
        category = "Viral Highlight"
        title = f"Top Highlight at {int(ideal_start // 60):02d}:{int(ideal_start % 60):02d}"
        tags = ["Highlight", "Viral", "Engagement"]
        score = 95
        hook = "Wait for the twist... Ending miss mat karna! 😱🔥"

    return {
        "title": title,
        "description": f"{category} featuring maximum energy and high-retention hook.",
        "reason": f"Acoustic volume peak detected with strong retention pacing.",
        "hook": hook,
        "engagement_score": score,
        "start_time": round(ideal_start, 2),
        "end_time": round(ideal_end, 2),
        "duration": clip_dur,
        "category": category,
        "tags": tags,
        "clip_index": 1
    }

def deduplicate_and_rank_candidates(
    candidates: List[Dict[str, Any]], 
    total_duration: float, 
    desired_count: int = 10,
    min_separation: float = 20.0
) -> List[Dict[str, Any]]:
    """
    Sort candidates by engagement score, deduplicate overlapping moments,
    and enforce balanced distribution across the entire video timeline.
    """
    if not candidates:
        return []

    # Filter invalid durations
    valid = []
    for c in candidates:
        st = float(c.get("start_time", 0))
        et = float(c.get("end_time", 0))
        dur = et - st
        if dur >= 15.0 and st >= 0 and et <= (total_duration + 2.0):
            c["duration"] = round(dur, 2)
            c["start_time"] = round(st, 2)
            c["end_time"] = round(et, 2)
            valid.append(c)

    # Sort descending by engagement score
    valid.sort(key=lambda x: x.get("engagement_score", 0), reverse=True)

    selected = []
    for cand in valid:
        c_start = cand["start_time"]
        c_end = cand["end_time"]

        # Check overlap with already selected clips
        is_duplicate = False
        for s in selected:
            iou = compute_iou(c_start, c_end, s["start_time"], s["end_time"])
            time_dist = abs(c_start - s["start_time"])
            if iou > 0.25 or time_dist < min_separation:
                is_duplicate = True
                break

        if not is_duplicate:
            cand["clip_index"] = len(selected) + 1
            selected.append(cand)
            if len(selected) >= desired_count:
                break

    # If we couldn't find desired_count due to strict min_separation, relax separation
    if len(selected) < desired_count and len(valid) > len(selected):
        for cand in valid:
            if cand in selected:
                continue
            is_overlap = any(compute_iou(cand["start_time"], cand["end_time"], s["start_time"], s["end_time"]) > 0.4 for s in selected)
            if not is_overlap:
                cand["clip_index"] = len(selected) + 1
                selected.append(cand)
                if len(selected) >= desired_count:
                    break

    # Sort chronologically by start_time for a logical presentation or keep score order
    # Let's keep rank clip_index 1..N by engagement score, but can also sort by start_time
    for idx, c in enumerate(selected, 1):
        c["clip_index"] = idx

    return selected

def select_best_clips(
    video_path: str,
    transcript_data: Dict[str, Any], 
    total_duration: float, 
    desired_count: int = 1,
    context_document: Optional[str] = None,
    audio_energy: Optional[Dict[str, Any]] = None,
    motion_energy: Optional[List[Dict[str, Any]]] = None,
    scene_cuts: Optional[List[float]] = None,
    existing_clips: Optional[List[Dict[str, Any]]] = None
) -> List[Dict[str, Any]]:
    """
    Main entrypoint for AI clip selection.
    Combines multi-modal signals:
    - Audio energy & excitement bursts (spikes)
    - Visual motion dynamics
    - Whisper speech transcript & gaming keywords
    - Scene transitions & pacing
    - Optional reference document alignment
    Returns the top desired_count non-repetitive clips.
    """
    min_dur = int(get_setting("min_clip_duration", 20))
    max_dur = int(get_setting("max_clip_duration", 90))
    gemini_key = get_setting("gemini_api_key", os.getenv("GEMINI_API_KEY", ""))
    openai_key = get_setting("openai_api_key", os.getenv("OPENAI_API_KEY", ""))

    segments = transcript_data.get("segments", [])
    logger.info(f"Analyzing {len(segments)} transcript segments over {total_duration:.1f}s for top {desired_count} clip(s).")
    if context_document:
        logger.info(f"Guiding clip selection using reference document ({len(context_document.split())} words).")

    # Detect scene cuts if not pre-computed
    if scene_cuts is None:
        scene_cuts = detect_scenes_ffmpeg(video_path, threshold=0.35, max_scenes=300)

    all_candidates = list(existing_clips) if existing_clips else []

    # Determine if we have AI provider credentials
    has_gemini = bool(gemini_key)
    has_openai = bool(openai_key)

    if has_gemini or has_openai:
        # Split into chunks of 8 minutes with 45-second sliding overlap
        chunk_window = 480.0
        overlap = 45.0
        current_offset = 0.0

        while current_offset < total_duration:
            chunk_end = min(total_duration, current_offset + chunk_window)
            chunk_segs = [
                s for s in segments 
                if (float(s.get("start", 0)) >= max(0.0, current_offset - overlap)) and 
                   (float(s.get("end", 0)) <= min(total_duration, chunk_end + overlap))
            ]

            if chunk_segs:
                chunk_transcript = "\n".join(
                    f"[{float(s.get('start', 0)):.1f}s - {float(s.get('end', 0)):.1f}s]: {s.get('text', '')}"
                    for s in chunk_segs
                )

                if has_gemini:
                    cands = extract_candidates_with_gemini(chunk_transcript, current_offset, min_dur, max_dur, gemini_key, context_document=context_document)
                else:
                    cands = extract_candidates_with_openai(chunk_transcript, current_offset, min_dur, max_dur, openai_key, context_document=context_document)

                all_candidates.extend(cands)

            current_offset += (chunk_window - overlap)

    # Supplement or fallback to intelligent multi-signal heuristic engine
    if len(all_candidates) < desired_count:
        logger.info("Supplementing candidates with multi-signal audio/motion/scene intelligence...")
        heuristic_cands = extract_candidates_heuristic(
            segments, total_duration, scene_cuts, min_dur, max_dur, 
            target_count=max(15, desired_count * 2), 
            context_document=context_document,
            audio_energy=audio_energy,
            motion_energy=motion_energy
        )
        all_candidates.extend(heuristic_cands)

    final_clips = deduplicate_and_rank_candidates(all_candidates, total_duration, desired_count=desired_count)
    selected_clips = final_clips[:desired_count]
    logger.info(f"Selected {len(selected_clips)} top non-repetitive clip(s).")
    return selected_clips
