import sys
from pathlib import Path

# Add project root to sys.path so backend package can be imported on Vercel
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import backend.ffmpeg_locator
from backend.main import app
