"""
AutoClip Studio Launcher
Starts the FastAPI server and opens the browser to the Studio interface.
"""
import os
import sys
import webbrowser
import threading
import time
from pathlib import Path

# Add project root to sys.path
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

import uvicorn
from backend.main import app
from backend.config import DEFAULT_CONFIG
from backend.db import init_db

def open_browser(port):
    time.sleep(1.5)
    url = f"http://127.0.0.1:{port}"
    print(f"\n🚀 Opening AutoClip Studio at {url} ...\n")
    webbrowser.open(url)

if __name__ == "__main__":
    init_db()
    port = int(os.getenv("PORT", 8080))
    print("=" * 65)
    print("🎬 AI AUTO-CLIPPING STUDIO")
    print(f"📡 Server running at http://127.0.0.1:{port}")
    print("=" * 65)

    threading.Thread(target=open_browser, args=(port,), daemon=True).start()
    uvicorn.run("backend.main:app", host="127.0.0.1", port=port, reload=False)
