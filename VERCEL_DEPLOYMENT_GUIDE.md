# 🚀 Vercel Deployment Guide

This guide explains how to deploy your **AI Auto-Clipping Studio** to **Vercel**.

---

## 📁 Files Included for Vercel

1. **[`vercel.json`](file:///c:/Users/ASUS/OneDrive/Desktop/clipping/vercel.json)**:
   - Configures Vercel routing rules:
     - `/` and HTML pages -> `frontend/index.html`
     - `/static/*`, `/css/*`, `/js/*` -> `frontend/` static assets
     - `/api/*` -> `api/index.py` serverless functions
   - Sets serverless function memory (`1024MB`) and execution timeout (`60s`).
2. **[`api/index.py`](file:///c:/Users/ASUS/OneDrive/Desktop/clipping/api/index.py)**:
   - Serverless entry point exposing the FastAPI application (`app`) to Vercel's Python runtime.
3. **[`requirements.txt`](file:///c:/Users/ASUS/OneDrive/Desktop/clipping/requirements.txt)**:
   - Minimal Python dependencies tailored for cloud deployment (using `opencv-python-headless` for serverless compatibility).
4. **[`.vercelignore`](file:///c:/Users/ASUS/OneDrive/Desktop/clipping/.vercelignore)**:
   - Excludes heavy local video files, temporary test caches, and `storage/` directory to keep the upload bundle lightweight (< 5 MB).
5. **[`Dockerfile`](file:///c:/Users/ASUS/OneDrive/Desktop/clipping/Dockerfile)**:
   - Ready-to-deploy container with FFmpeg pre-installed for dedicated hosting (Railway, Render, Fly.io, RunPod, or VPS).

---

## 🛠️ Step-by-Step: Deploy to Vercel

### Method 1: Using the Vercel CLI (Recommended)

1. Open your terminal in the project directory:
   ```bash
   cd c:\Users\ASUS\OneDrive\Desktop\clipping
   ```

2. If you don't have the Vercel CLI installed:
   ```bash
   npm install -g vercel
   ```

3. Log in to Vercel:
   ```bash
   vercel login
   ```

4. Deploy to Vercel:
   ```bash
   vercel
   ```
   - When asked **"Set up and deploy?"**, type `Y`.
   - Keep default project name or choose your own.
   - For **"In which directory is your code located?"**, press Enter (`./`).

5. For Production deployment:
   ```bash
   vercel --prod
   ```

---

### Method 2: Deploying via GitHub & Vercel Dashboard

1. Push your repository to GitHub:
   ```bash
   git init
   git add .
   git commit -m "Add Vercel deployment configuration"
   git remote add origin https://github.com/<your-username>/<repo-name>.git
   git push -u origin main
   ```
2. Go to [https://vercel.com/new](https://vercel.com/new).
3. Import your GitHub repository.
4. Set the **Framework Preset** to **Other**.
5. Add the Environment Variables (see below).
6. Click **Deploy**.

---

## 🔑 Required Environment Variables in Vercel

In the Vercel Dashboard (**Project Settings -> Environment Variables**), add:

| Key | Value | Description |
|---|---|---|
| `GEMINI_API_KEY` | `AIzaSy...` | Your Google Gemini API Key for Hinglish hook & caption generation |
| `VERCEL` | `1` | Automatically set by Vercel; configures storage paths in `/tmp` |

---

## ⚡ Important Architecture Note for Video Apps

- **Frontend on Vercel**: Vercel serves the HTML/CSS/JS frontend on a blazing-fast global edge CDN with automatic SSL.
- **Heavy Video Processing (FFmpeg)**:
  - Vercel Serverless Functions have execution timeouts (10s–60s) and do not support GPU acceleration (NVENC) or system-level FFmpeg binaries out-of-the-box.
  - If you are processing long livestreams (30–80 minutes) or require multi-thread video encoding:
    - Host the backend container using the provided **`Dockerfile`** on **Railway**, **Render**, or **Fly.io**.
    - In [`vercel.json`](file:///c:/Users/ASUS/OneDrive/Desktop/clipping/vercel.json), update the `/api/` rewrite to point directly to your video backend:
      ```json
      {
        "src": "/api/(.*)",
        "dest": "https://your-backend-app.railway.app/api/$1"
      }
      ```
    This gives you the best of both worlds: **instant global CDN frontend on Vercel** + **heavy FFmpeg GPU/CPU processing on the backend**.
