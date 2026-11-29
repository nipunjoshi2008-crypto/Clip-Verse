import os
import sys
import shutil
import logging
from pathlib import Path

logger = logging.getLogger("ffmpeg_locator")

_RESOLVED_FFMPEG = None
_RESOLVED_FFPROBE = None

def get_ffmpeg_binary() -> str:
    """
    Find or auto-configure the FFmpeg binary on any system (Windows, Linux, Vercel, Mac).
    Prepends the directory to PATH so any subprocess or library calling 'ffmpeg' works immediately.
    """
    global _RESOLVED_FFMPEG
    if _RESOLVED_FFMPEG and (_RESOLVED_FFMPEG == "ffmpeg" or os.path.exists(_RESOLVED_FFMPEG)):
        return _RESOLVED_FFMPEG

    # 1. Check system PATH
    found = shutil.which("ffmpeg")
    if found:
        _RESOLVED_FFMPEG = found
        return found

    # 2. Check imageio_ffmpeg (Bundled standalone static binary)
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            exe_dir = str(Path(exe).parent)
            if exe_dir not in os.environ.get("PATH", ""):
                os.environ["PATH"] = exe_dir + os.pathsep + os.environ.get("PATH", "")
            # Create a symlink or copy named 'ffmpeg' / 'ffmpeg.exe' in that directory if needed
            base_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
            sym = Path(exe_dir) / base_name
            if not sym.exists():
                try:
                    if hasattr(os, "symlink"):
                        os.symlink(exe, sym)
                    else:
                        shutil.copyfile(exe, sym)
                except Exception:
                    pass
            _RESOLVED_FFMPEG = str(sym) if sym.exists() else exe
            return _RESOLVED_FFMPEG
    except Exception as e:
        logger.debug(f"imageio_ffmpeg probe: {e}")

    # 3. Known common locations (Windows WinGet / Chocolatey / standard Linux paths)
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WinGet/Packages/Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe/ffmpeg-9.0.1-full_build/bin/ffmpeg.exe",
        Path("C:/ffmpeg/bin/ffmpeg.exe"),
        Path("C:/Program Files/ffmpeg/bin/ffmpeg.exe"),
        Path("C:/ProgramData/chocolatey/bin/ffmpeg.exe"),
        Path("/var/task/bin/ffmpeg"),
        Path("/tmp/bin/ffmpeg"),
        Path("/tmp/ffmpeg"),
        Path("/usr/bin/ffmpeg"),
        Path("/usr/local/bin/ffmpeg")
    ]
    for c in candidates:
        if c.exists():
            c_dir = str(c.parent)
            if c_dir not in os.environ.get("PATH", ""):
                os.environ["PATH"] = c_dir + os.pathsep + os.environ.get("PATH", "")
            _RESOLVED_FFMPEG = str(c)
            return str(c)

    _RESOLVED_FFMPEG = "ffmpeg"
    return "ffmpeg"

def get_ffprobe_binary() -> str:
    """
    Find or auto-configure the FFprobe binary.
    """
    global _RESOLVED_FFPROBE
    if _RESOLVED_FFPROBE and (_RESOLVED_FFPROBE == "ffprobe" or os.path.exists(_RESOLVED_FFPROBE)):
        return _RESOLVED_FFPROBE

    found = shutil.which("ffprobe")
    if found:
        _RESOLVED_FFPROBE = found
        return found

    ffmpeg_bin = get_ffmpeg_binary()
    if ffmpeg_bin and ffmpeg_bin != "ffmpeg":
        sibling = Path(ffmpeg_bin).parent / ("ffprobe.exe" if os.name == "nt" else "ffprobe")
        if sibling.exists():
            _RESOLVED_FFPROBE = str(sibling)
            return str(sibling)

    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WinGet/Packages/Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe/ffmpeg-9.0.1-full_build/bin/ffprobe.exe",
        Path("C:/ffmpeg/bin/ffprobe.exe"),
        Path("C:/Program Files/ffmpeg/bin/ffprobe.exe"),
        Path("/var/task/bin/ffprobe"),
        Path("/tmp/bin/ffprobe"),
        Path("/tmp/ffprobe"),
        Path("/usr/bin/ffprobe"),
        Path("/usr/local/bin/ffprobe")
    ]
    for c in candidates:
        if c.exists():
            _RESOLVED_FFPROBE = str(c)
            return str(c)

    _RESOLVED_FFPROBE = "ffprobe"
    return "ffprobe"

# Initialize PATH early on import
try:
    get_ffmpeg_binary()
    get_ffprobe_binary()
except Exception:
    pass
