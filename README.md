# AI AUTO-CLIPPING STUDIO
### Professional Single Best Moments Clip Engine

AI Auto-Clipping Studio is an end-to-end, production-grade AI video clipping application that analyzes long videos (1 hour, 2 hours, 3 hours+) or live streams and automatically extracts and renders the **#1 single best viral moment clip** formatted for **YouTube Shorts, Instagram Reels, and TikTok**.

---

## 🌟 Key Features

### 1. Single Best Moment AI Intelligence & Document Guidance
- **Cuts Only The Best Moment**: Identifies the single #1 highest-engagement highlight clip from the complete video timeline, avoiding repetitive clips and delivering an instant 9:16 vertical short.
- **Reference Document Upload**:
  - Attach an interview script, lecture notes, agenda, outline, or prompt notes (PDF, DOCX, TXT, MD).
  - The AI parses the document and prioritizes the exact moment matching your document's key topics and guidelines!
- **8 Core Virality Criteria Evaluation**:
  1. High curiosity & surprising content
  2. Strong narrative storytelling & payoff
  3. Entertaining & humorous moments
  4. High-value insights & actionable takeaways
  5. Emotional expression & dramatic gravity
  6. Opening hook potency within the first 3 seconds
  7. Self-contained context (no prior video knowledge required)
  8. Audience retention & re-watch potential
- **Configurable AI Providers**:
  - **Google Gemini 2.0 Flash / 1.5 Pro** (Multimodal context understanding)
  - **OpenAI (Whisper-1 + GPT-4o)**
  - **Groq (Whisper-large-v3)** (Lightning-fast speech transcription)
  - **Local Intelligent Acoustic & Scene Engine** (Zero-API-key offline fallback)

### 2. Dual Ingestion: Paste Link & Direct Video Upload
- **Direct YouTube & Live Stream Links**:
  - Paste any YouTube video, podcast episode, interview, gameplay, commentary, or live-stream URL.
  - Dedicated "Paste Link Here" comment box with instant clipboard 1-click paste (`Paste from Clipboard`).
  - Attach an optional document right beside the link input.
  - Quick 1-click **Cut Best Moment Clip** for immediate end-to-end ingestion and rendering.
- **Upload Video File Directly Under the Link Box**:
  - Seamless drag-and-drop file upload zone positioned directly beneath the paste link box.
  - Supports MP4, MOV, MKV, WebM, AVI up to 10GB.
  - Full compatibility with reference document guidance.

### 3. Professional Video Editing & Reframing
- **Export Aspect Ratios**:
  - Vertical `9:16` (Instagram Reels, YouTube Shorts, TikTok)
  - Square `1:1` (Instagram Feed)
  - Landscape `16:9` (YouTube standard)
  - Original aspect ratio
- **Speaker-Aware Reframing**:
  - **Dual-Layer Bokeh Blur**: Sharp centered video foreground over a blurred background.
  - **Speaker Tracking**: Deep-learning face detector (`cv2.FaceDetectorYN` / YuNet) automatically detects speaker coordinates and centers the vertical crop.
  - **Center Crop**: Balanced standard framing.
- **Animated Captions with Highlights**:
  - High-retention mobile typography with highlighted keyword tags.
  - 4 customizable color themes: `Bold Yellow`, `Neon Cyan Burst`, `Modern White`, `Minimal`.
  - Rendered via native Advanced SubStation Alpha (`.ass`) with DirectWrite font engine.
- **Audio Processing**:
  - Integrated `EBU R128` loudness normalization (`loudnorm`).
  - Speech-optimized 16kHz mono audio extraction.
- **Top Hook Banner Overlay**:
  - Displays a click-worthy opening hook card during the first 3.5 seconds.

### 4. Modern Dark Studio Dashboard
- **7 Seamless Views**:
  1. **Dashboard**: Metrics overview (videos processed, clips generated, storage used, active jobs) and recent projects.
  2. **Paste Link & Video Upload**: Dedicated comment-style link input, reference document attachment, and direct video file upload.
  3. **Processing Progress**: Real-time 7-stage stepper, percentage counter, and live terminal console via Server-Sent Events (SSE).
  4. **The Best Moment Clip**: Featured hero player of the single top highlight clip with engagement score, hook callout, and instant MP4 download.
  5. **Clip Editor**: Interactive trim timeline (start/end scrubber), title/hook editor, aspect ratio switcher, caption customizer, and 1-click re-render.
  6. **Export Center**: Download the rendered MP4 short or export project package.
  7. **Settings**: Secure API key management (Gemini, OpenAI, Groq), provider preferences, and clip duration defaults.

---

## 🚀 Quick Start

### 1. Run the Studio
```bash
python run_studio.py
```
Or double-click `start.bat`.

The application will launch on `http://127.0.0.1:8000` and automatically open in your default browser.

---

## 🛠️ Tech Stack & Architecture

- **Backend**: FastAPI (Python 3.15 async server), Uvicorn
- **Task Queue**: Thread-safe background worker with cancellation, retry, and SSE event broadcasting
- **Database**: SQLite with thread-safe connection pooling (`storage/studio.db`)
- **Document Parser**: `pypdf`, `python-docx` for extracting guidelines from PDF, Word, and text documents
- **Video & Audio**: FFmpeg, FFprobe, OpenCV (YuNet DNN face detector), Libass
- **AI Models**: Google GenAI SDK, OpenAI SDK, Groq Whisper-large-v3, Whisper ASR
- **Frontend**: Vanilla ES modules, Tailwind CSS, Lucide icons, HTML5 Video API

---

## 🧪 Automated Test Suite

Run the full verification suite:
```bash
# Test 1: Document attachment & single best clip extraction
python tests/test_document_and_single_clip.py

# Test 2: API REST endpoints & file upload
python tests/test_api_endpoints.py

# Test 3: YouTube / Live Stream URL inspection & metadata preview
python -m unittest tests/test_url_downloader.py

# Test 4: End-to-end async worker pipeline
python tests/test_async_worker.py
```

# Test 3: Synchronous audio extraction, transcription, 8-criteria selection & 9:16 rendering
python -m tests.test_end_to_end

# Test 4: Background worker task queue, real-time stage progression & ZIP packaging
python tests/test_async_worker.py
```
