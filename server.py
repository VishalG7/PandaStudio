from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from datetime import datetime
import json
import os
import re
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

# Ensure UTF-8 output encoding on Windows consoles to prevent cp1252 / charmap crashes
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    except Exception:
        pass
if hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    except Exception:
        pass

# When packaged by PyInstaller into a standalone executable, assets are in sys._MEIPASS
# while user data (backups, logs, config) lives in the directory containing the executable.
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    BUNDLE_DIR = Path(sys._MEIPASS).resolve()
    EXE_DIR = Path(sys.executable).resolve().parent
    # If running from within a dist/ folder inside the workspace, share the workspace data dirs
    if EXE_DIR.name.lower() == "dist" and (EXE_DIR.parent / "index.html").exists():
        EXE_DIR = EXE_DIR.parent
else:
    BUNDLE_DIR = Path(__file__).resolve().parent
    EXE_DIR = BUNDLE_DIR


def load_properties_file(prop_path):
    """Parse a standard key=value .properties file (ignoring # / ; comments)."""
    props = {}
    if not prop_path or not prop_path.exists():
        return props
    try:
        for raw_line in prop_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or line.startswith(";"):
                continue
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            props[key.strip()] = val.strip()
    except Exception as e:
        print(f"[Config Warning] Could not parse {prop_path.name}: {e}")
    return props


def _resolve_dir_prop(raw_val):
    val = (raw_val or "").strip()
    if not val:
        raise RuntimeError("Missing required directory property in panda.properties")
    p = Path(val)
    return p if p.is_absolute() else (EXE_DIR / p)


def _parse_int_list_prop(raw_val):
    return [int(p.strip()) for p in str(raw_val or "").split(",") if p.strip()]


PROPERTIES_FILE = EXE_DIR / "panda.properties"
_STARTUP_PROPS = load_properties_file(
    PROPERTIES_FILE if PROPERTIES_FILE.exists() else (BUNDLE_DIR / "panda.properties")
)

BASE_DIR = EXE_DIR
BACKUP_DIR = _resolve_dir_prop(_STARTUP_PROPS.get("storage.backup_dir"))
LOGS_DIR = _resolve_dir_prop(_STARTUP_PROPS.get("storage.logs_dir"))
AUDIO_DIR = _resolve_dir_prop(_STARTUP_PROPS.get("storage.audio_dir"))
SUBTITLES_DIR = _resolve_dir_prop(_STARTUP_PROPS.get("storage.subtitles_dir"))
SONGS_DIR = _resolve_dir_prop(_STARTUP_PROPS.get("storage.songs_dir"))
VIDEOS_DIR = _resolve_dir_prop(_STARTUP_PROPS.get("storage.videos_dir"))
CONFIG_FILE = EXE_DIR / "config.json"

# Ensure runtime directories exist
AUDIO_DIR.mkdir(parents=True, exist_ok=True)
SUBTITLES_DIR.mkdir(parents=True, exist_ok=True)
SONGS_DIR.mkdir(parents=True, exist_ok=True)
VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

# When launched silently via pythonw.exe (no console attached), sys.stdout/stderr are None.
# Redirect them to backups/logs/server-service.log so print() and HTTP logs never fail.
if sys.stdout is None or sys.stderr is None:
    try:
        _service_log = open(LOGS_DIR / "server-service.log", "a", encoding="utf-8", errors="replace", buffering=1)
        if sys.stdout is None:
            sys.stdout = _service_log
        if sys.stderr is None:
            sys.stderr = _service_log
    except Exception:
        if sys.stdout is None:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
        if sys.stderr is None:
            sys.stderr = open(os.devnull, "w", encoding="utf-8")

SONG_COMFY_ROOT = Path(_STARTUP_PROPS.get("song.comfy_root") or "")
SONG_COMFY_PYTHON = Path(_STARTUP_PROPS.get("song.comfy_python") or "")
SONG_COMFY_MODELS_DIR = Path(_STARTUP_PROPS.get("song.comfy_models_dir") or "")
SONG_AUTO_DOWNLOAD_MODELS = str(_STARTUP_PROPS.get("song.auto_download_models") or "false").strip().lower() in ("1", "true", "yes", "on")
SONG_HF_BASE_URL = (_STARTUP_PROPS.get("song.hf_base_url") or "https://huggingface.co/Comfy-Org/ace_step_1.5_ComfyUI_files/resolve/main").rstrip("/")

GEMINI_URL = _STARTUP_PROPS.get("gemini.url") or "https://gemini.google.com/app"
GEMINI_PROFILE_DIR = _resolve_dir_prop(_STARTUP_PROPS.get("gemini.profile_dir") or "gemini_chrome_profile")
GEMINI_PROFILES_ROOT = EXE_DIR / "gemini_chrome_profiles"
GEMINI_TIMEOUT_SECONDS = int(_STARTUP_PROPS["gemini.timeout_seconds"]) if _STARTUP_PROPS.get("gemini.timeout_seconds") else 360

# Active host, port, and runtime configurables (loaded from panda.properties, overridden by ENV/CLI)
CURRENT_HOST = _STARTUP_PROPS.get("server.host")
CURRENT_PORT = (
    int(_STARTUP_PROPS["server.port"]) if _STARTUP_PROPS.get("server.port") else None
)
MAX_BACKUP_FILES = (
    int(_STARTUP_PROPS["storage.max_backup_files"])
    if _STARTUP_PROPS.get("storage.max_backup_files")
    else None
)
FALLBACK_PORTS = _parse_int_list_prop(_STARTUP_PROPS.get("server.fallback_ports"))
YT_COMMENTS_MAX_RESULTS = (
    int(_STARTUP_PROPS["youtube.comments_max_results"])
    if _STARTUP_PROPS.get("youtube.comments_max_results")
    else None
)
YT_RECENT_VIDEOS_MAX_RESULTS = (
    int(_STARTUP_PROPS["youtube.recent_videos_max_results"])
    if _STARTUP_PROPS.get("youtube.recent_videos_max_results")
    else None
)
YT_RYD_TIMEOUT_SECONDS = (
    int(_STARTUP_PROPS["youtube.ryd_timeout_seconds"])
    if _STARTUP_PROPS.get("youtube.ryd_timeout_seconds")
    else None
)
PROP_YOUTUBE_API_KEY = _STARTUP_PROPS.get("youtube.api_key", "")


_WHISPER_MODELS = {}
_SRT_JOBS = {}


def update_srt_job(job_id, **kwargs):
    if not job_id:
        return
    job = _SRT_JOBS.setdefault(
        job_id,
        {"status": "running", "percent": 0, "stage": "Starting...", "detail": ""},
    )
    job.update(kwargs)


def format_srt_timestamp(seconds):
    """Format float seconds into standard SRT timestamp HH:MM:SS,mmm."""
    total_ms = max(0, int(round(seconds * 1000)))
    ms = total_ms % 1000
    total_sec = total_ms // 1000
    s = total_sec % 60
    total_min = total_sec // 60
    m = total_min % 60
    h = total_min // 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def find_ffmpeg_bin():
    """Locate ffmpeg binary on PATH or common Windows install locations."""
    import shutil

    found = shutil.which("ffmpeg")
    if found:
        return found
    for candidate in [
        r"D:\Developer\FFmpeg\ffmpeg-8.1.2-full_build\bin\ffmpeg.EXE",
        r"C:\ffmpeg\bin\ffmpeg.exe",
    ]:
        if os.path.exists(candidate):
            return candidate
    return None


def cleanup_old_backups(max_files=None):
    """Keep only the newest `max_files` library-backup-*.json files in BACKUP_DIR."""
    limit = max_files if max_files is not None else MAX_BACKUP_FILES
    if not BACKUP_DIR.exists() or limit < 1:
        return []
    backup_files = sorted(
        list(BACKUP_DIR.glob("library-backup-*.json")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    removed = []
    for old_file in backup_files[limit:]:
        try:
            old_file.unlink()
            removed.append(old_file.name)
            print(
                f"[Backup Cleanup] Deleted old backup (limit {limit}): {old_file.name}"
            )
        except Exception as e:
            print(f"[Backup Cleanup Warning] Could not delete {old_file.name}: {e}")
    return removed


def normalize_rate(val):
    if not val:
        return "+0%"
    val = str(val).strip()
    if val.endswith("%"):
        if not val.startswith(("+", "-")):
            val = f"+{val}"
        return val
    try:
        f = float(val.replace("x", ""))
        pct = int(round((f - 1.0) * 100))
        return f"+{pct}%" if pct >= 0 else f"{pct}%"
    except Exception:
        return "+0%"


def normalize_pitch(val):
    if not val:
        return "+0Hz"
    val = str(val).strip()
    if val.endswith("Hz"):
        if not val.startswith(("+", "-")):
            val = f"+{val}"
        return val
    return "+0Hz"


VOICE_CATALOG = [
    # Featured Voices
    {
        "id": "en-US-JennyNeural",
        "name": "Jenny (US English, Warm & Conversational)",
        "gender": "Female",
        "locale": "en-US",
        "category": "Featured",
    },
    {
        "id": "en-US-GuyNeural",
        "name": "Guy (US English, Casual & Natural)",
        "gender": "Male",
        "locale": "en-US",
        "category": "Featured",
    },
    {
        "id": "en-US-AriaNeural",
        "name": "Aria (US English, Expressive & Broadcast)",
        "gender": "Female",
        "locale": "en-US",
        "category": "Featured",
    },
    {
        "id": "en-GB-SoniaNeural",
        "name": "Sonia (British English, Clear & Elegant)",
        "gender": "Female",
        "locale": "en-GB",
        "category": "Featured",
    },
    {
        "id": "en-GB-RyanNeural",
        "name": "Ryan (British English, Natural & Crisp)",
        "gender": "Male",
        "locale": "en-GB",
        "category": "Featured",
    },
    {
        "id": "en-IN-NeerjaNeural",
        "name": "Neerja (Indian English, Natural & Professional)",
        "gender": "Female",
        "locale": "en-IN",
        "category": "Featured",
    },
    {
        "id": "en-IN-PrabhatNeural",
        "name": "Prabhat (Indian English, Confident & Warm)",
        "gender": "Male",
        "locale": "en-IN",
        "category": "Featured",
    },
    # US English
    {
        "id": "en-US-ChristopherNeural",
        "name": "Christopher (US English, Authoritative Narration)",
        "gender": "Male",
        "locale": "en-US",
        "category": "US English",
    },
    {
        "id": "en-US-EricNeural",
        "name": "Eric (US English, Documentary Style)",
        "gender": "Male",
        "locale": "en-US",
        "category": "US English",
    },
    {
        "id": "en-US-MichelleNeural",
        "name": "Michelle (US English, Storyteller & Friendly)",
        "gender": "Female",
        "locale": "en-US",
        "category": "US English",
    },
    {
        "id": "en-US-RogerNeural",
        "name": "Roger (US English, Deep Storyteller)",
        "gender": "Male",
        "locale": "en-US",
        "category": "US English",
    },
    {
        "id": "en-US-BrianNeural",
        "name": "Brian (US English, Professional Voiceover)",
        "gender": "Male",
        "locale": "en-US",
        "category": "US English",
    },
    {
        "id": "en-US-EmmaNeural",
        "name": "Emma (US English, Bright & Cheerful)",
        "gender": "Female",
        "locale": "en-US",
        "category": "US English",
    },
    {
        "id": "en-US-DavisNeural",
        "name": "Davis (US English, Calm & Relaxed)",
        "gender": "Male",
        "locale": "en-US",
        "category": "US English",
    },
    {
        "id": "en-US-AmberNeural",
        "name": "Amber (US English, Dynamic & Energetic)",
        "gender": "Female",
        "locale": "en-US",
        "category": "US English",
    },
    {
        "id": "en-US-AnaNeural",
        "name": "Ana (US English, Young & Animated)",
        "gender": "Female",
        "locale": "en-US",
        "category": "US English",
    },
    {
        "id": "en-US-AndrewNeural",
        "name": "Andrew (US English, Confident & Smooth)",
        "gender": "Male",
        "locale": "en-US",
        "category": "US English",
    },
    {
        "id": "en-US-SteffanNeural",
        "name": "Steffan (US English, Casual & Youthful)",
        "gender": "Male",
        "locale": "en-US",
        "category": "US English",
    },
    # UK English
    {
        "id": "en-GB-LibbyNeural",
        "name": "Libby (British English, Gentle & Storyteller)",
        "gender": "Female",
        "locale": "en-GB",
        "category": "UK English",
    },
    {
        "id": "en-GB-ThomasNeural",
        "name": "Thomas (British English, Formal & Prestigious)",
        "gender": "Male",
        "locale": "en-GB",
        "category": "UK English",
    },
    {
        "id": "en-GB-BellaNeural",
        "name": "Bella (British English, Warm & Bright)",
        "gender": "Female",
        "locale": "en-GB",
        "category": "UK English",
    },
    {
        "id": "en-GB-AlfieNeural",
        "name": "Alfie (British English, Youthful)",
        "gender": "Male",
        "locale": "en-GB",
        "category": "UK English",
    },
    {
        "id": "en-GB-ElliotNeural",
        "name": "Elliot (British English, Narrative)",
        "gender": "Male",
        "locale": "en-GB",
        "category": "UK English",
    },
    {
        "id": "en-GB-MaisieNeural",
        "name": "Maisie (British English, Child/Young)",
        "gender": "Female",
        "locale": "en-GB",
        "category": "UK English",
    },
    {
        "id": "en-GB-OliverNeural",
        "name": "Oliver (British English, Conversational)",
        "gender": "Male",
        "locale": "en-GB",
        "category": "UK English",
    },
    # Indian English & Hindi
    {
        "id": "hi-IN-SwaraNeural",
        "name": "Swara (Hindi, Clear & Melodic)",
        "gender": "Female",
        "locale": "hi-IN",
        "category": "Hindi & Indian",
    },
    {
        "id": "hi-IN-MadhurNeural",
        "name": "Madhur (Hindi, Deep & Expressive)",
        "gender": "Male",
        "locale": "hi-IN",
        "category": "Hindi & Indian",
    },
    # Australia & Canada
    {
        "id": "en-AU-NatashaNeural",
        "name": "Natasha (Australian English, Warm)",
        "gender": "Female",
        "locale": "en-AU",
        "category": "Australia & Canada",
    },
    {
        "id": "en-AU-WilliamNeural",
        "name": "William (Australian English, Clear)",
        "gender": "Male",
        "locale": "en-AU",
        "category": "Australia & Canada",
    },
    {
        "id": "en-CA-ClaraNeural",
        "name": "Clara (Canadian English, Clear)",
        "gender": "Female",
        "locale": "en-CA",
        "category": "Australia & Canada",
    },
    {
        "id": "en-CA-LiamNeural",
        "name": "Liam (Canadian English, Natural)",
        "gender": "Male",
        "locale": "en-CA",
        "category": "Australia & Canada",
    },
    # European & Global
    {
        "id": "es-ES-ElviraNeural",
        "name": "Elvira (Spanish - Spain, Natural)",
        "gender": "Female",
        "locale": "es-ES",
        "category": "European & Global",
    },
    {
        "id": "es-ES-AlvaroNeural",
        "name": "Alvaro (Spanish - Spain, Rich)",
        "gender": "Male",
        "locale": "es-ES",
        "category": "European & Global",
    },
    {
        "id": "es-MX-DaliaNeural",
        "name": "Dalia (Spanish - Mexico, Warm)",
        "gender": "Female",
        "locale": "es-MX",
        "category": "European & Global",
    },
    {
        "id": "fr-FR-DeniseNeural",
        "name": "Denise (French - France, Eloquent)",
        "gender": "Female",
        "locale": "fr-FR",
        "category": "European & Global",
    },
    {
        "id": "fr-FR-HenriNeural",
        "name": "Henri (French - France, Deep)",
        "gender": "Male",
        "locale": "fr-FR",
        "category": "European & Global",
    },
    {
        "id": "de-DE-KatjaNeural",
        "name": "Katja (German - Germany, Crisp)",
        "gender": "Female",
        "locale": "de-DE",
        "category": "European & Global",
    },
    {
        "id": "de-DE-ConradNeural",
        "name": "Conrad (German - Germany, Authoritative)",
        "gender": "Male",
        "locale": "de-DE",
        "category": "European & Global",
    },
    {
        "id": "it-IT-ElsaNeural",
        "name": "Elsa (Italian - Italy, Melodic)",
        "gender": "Female",
        "locale": "it-IT",
        "category": "European & Global",
    },
    {
        "id": "it-IT-DiegoNeural",
        "name": "Diego (Italian - Italy, Expressive)",
        "gender": "Male",
        "locale": "it-IT",
        "category": "European & Global",
    },
    {
        "id": "pt-BR-FranciscaNeural",
        "name": "Francisca (Portuguese - Brazil, Warm)",
        "gender": "Female",
        "locale": "pt-BR",
        "category": "European & Global",
    },
    # Asian Languages
    {
        "id": "ja-JP-NanamiNeural",
        "name": "Nanami (Japanese, Gentle & Clear)",
        "gender": "Female",
        "locale": "ja-JP",
        "category": "Asian Languages",
    },
    {
        "id": "ja-JP-KeitaNeural",
        "name": "Keita (Japanese, Calm & Natural)",
        "gender": "Male",
        "locale": "ja-JP",
        "category": "Asian Languages",
    },
    {
        "id": "ko-KR-SunHiNeural",
        "name": "Sun-Hi (Korean, Clear)",
        "gender": "Female",
        "locale": "ko-KR",
        "category": "Asian Languages",
    },
    {
        "id": "zh-CN-XiaoxiaoNeural",
        "name": "Xiaoxiao (Chinese Mandarin, Expressive)",
        "gender": "Female",
        "locale": "zh-CN",
        "category": "Asian Languages",
    },
    {
        "id": "zh-CN-YunxiNeural",
        "name": "Yunxi (Chinese Mandarin, Dynamic)",
        "gender": "Male",
        "locale": "zh-CN",
        "category": "Asian Languages",
    },
]


class LocalLibraryHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BUNDLE_DIR), **kwargs)

    def translate_path(self, path):
        # Clean query string
        clean = path.split("?")[0]
        # Route /backups/ requests directly to user's BACKUP_DIR on disk
        if clean.startswith("/backups/"):
            rel = clean[len("/backups/") :].lstrip("/")
            return str(BACKUP_DIR / rel)
        # Route /audio/ or /api/audio/ requests directly to user's AUDIO_DIR on disk
        if clean.startswith("/audio/"):
            rel = clean[len("/audio/") :].lstrip("/")
            return str(AUDIO_DIR / rel)
        if clean.startswith("/api/audio/"):
            rel = clean[len("/api/audio/") :].lstrip("/")
            return str(AUDIO_DIR / rel)
        if clean.startswith("/subtitles/"):
            rel = clean[len("/subtitles/") :].lstrip("/")
            return str(SUBTITLES_DIR / rel)
        if clean.startswith("/songs/"):
            rel = clean[len("/songs/") :].lstrip("/")
            return str(SONGS_DIR / rel)
        # Check if file exists in EXE_DIR (allows user customization outside the bundle)
        exe_target = EXE_DIR / clean.lstrip("/")
        if exe_target.exists() and not exe_target.is_dir():
            return str(exe_target)
        return super().translate_path(path)

    def end_headers(self):
        # Enable CORS for local cross-origin development flexibility
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        if self.path.split("?")[0].endswith((".js", ".css", ".html", "/")):
            self.send_header("Cache-Control", "no-cache, must-revalidate")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        clean_path = self.path.split("?")[0].rstrip("/")
        if clean_path == "/save-backup":
            self.handle_save_backup()
        elif clean_path == "/api/update-backup":
            self.handle_update_backup()
        elif clean_path == "/api/log":
            self.handle_log()
        elif clean_path in ("/api/open-folder", "/api/open-logs", "/api/open-audio"):
            self.handle_open_folder()
        elif clean_path == "/api/tts/generate":
            self.handle_tts_generate()
        elif clean_path == "/api/tts/delete":
            self.handle_tts_delete()
        elif clean_path == "/api/srt/generate":
            self.handle_srt_generate()
        elif clean_path == "/api/srt/save":
            self.handle_srt_save()
        elif clean_path == "/api/srt/delete":
            self.handle_srt_delete()
        elif clean_path == "/api/yt/config":
            self.handle_save_yt_config()
        elif clean_path == "/api/yt/info":
            self.handle_yt_info()
        elif clean_path == "/api/timers":
            self.handle_save_timers()
        elif clean_path == "/api/song/generate":
            self.handle_song_generate()
        elif clean_path == "/api/song/download-models":
            self.handle_song_download_models()
        elif clean_path == "/api/song/delete":
            self.handle_song_delete()
        elif clean_path == "/api/gemini/login":
            self.handle_gemini_login()
        elif clean_path == "/api/gemini/profiles":
            self.handle_gemini_profiles()
        elif clean_path == "/api/gemini/generate":
            self.handle_gemini_generate()
        elif clean_path == "/api/gemini/delete":
            self.handle_gemini_delete()
        else:
            self.send_json_response(
                {"success": False, "error": f"Endpoint not found: {clean_path}"}, 404
            )

    def handle_open_folder(self):
        target_dir = LOGS_DIR
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            clean_path = self.path.split("?")[0].rstrip("/")
            folder_target = "audio" if clean_path == "/api/open-audio" else "logs"
            if content_length > 0:
                body = self.rfile.read(content_length)
                try:
                    payload = json.loads(body.decode("utf-8"))
                    folder_target = payload.get("folder", folder_target)
                except Exception:
                    pass

            if folder_target == "audio":
                target_dir = AUDIO_DIR
            elif folder_target == "subtitles":
                target_dir = SUBTITLES_DIR
            elif folder_target == "songs":
                target_dir = SONGS_DIR
            elif folder_target == "videos":
                target_dir = VIDEOS_DIR
            elif folder_target == "backups":
                target_dir = BACKUP_DIR
            else:
                target_dir = LOGS_DIR
            target_dir.mkdir(parents=True, exist_ok=True)

            opened = False
            if sys.platform.startswith("win"):
                try:
                    os.startfile(str(target_dir))
                    opened = True
                except Exception:
                    try:
                        import subprocess

                        subprocess.Popen(["explorer", str(target_dir)])
                        opened = True
                    except Exception:
                        pass
            elif sys.platform.startswith("darwin"):
                import subprocess

                subprocess.Popen(["open", str(target_dir)])
                opened = True
            else:
                import subprocess

                subprocess.Popen(["xdg-open", str(target_dir)])
                opened = True

            print(f"[Folder] Opened in Explorer: {target_dir}")
            self.send_json_response(
                {"success": True, "opened": opened, "path": str(target_dir)}
            )
        except Exception as e:
            print(f"[Folder Error] Could not open {target_dir}: {e}")
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_log(self):
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length <= 0:
                self.send_json_response({"success": False, "error": "Empty body"}, 400)
                return

            body = self.rfile.read(content_length)
            payload = json.loads(body.decode("utf-8"))

            LOGS_DIR.mkdir(parents=True, exist_ok=True)
            today_str = datetime.now().strftime("%Y-%m-%d")
            log_file = LOGS_DIR / f"app-{today_str}.log"

            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            tab = payload.get("tab", "app")
            action = payload.get("action", "")
            details = payload.get("details", None)

            detail_str = ""
            if details is not None:
                if isinstance(details, (dict, list)):
                    try:
                        detail_str = (
                            f" | Details: {json.dumps(details, ensure_ascii=False)}"
                        )
                    except Exception:
                        detail_str = f" | Details: {str(details)}"
                else:
                    detail_str = f" | Details: {str(details)}"

            line = f"[{timestamp}] [{tab}] {action}{detail_str}\n"

            with open(log_file, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception:
                    pass

            print(f"[Log] [{tab}] {action}")
            self.send_json_response({"success": True, "file": log_file.name})
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_update_backup(self):
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length <= 0:
                self.send_json_response({"success": False, "error": "Empty body"}, 400)
                return

            body = self.rfile.read(content_length)
            payload = json.loads(body.decode("utf-8"))

            data = payload.get("data")
            if not data:
                self.send_json_response(
                    {"success": False, "error": "Missing backup data"}, 400
                )
                return

            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            overwrite = payload.get("overwrite", False)
            target_filename = payload.get("filename")

            if (
                overwrite
                and target_filename
                and (BACKUP_DIR / target_filename).exists()
            ):
                filename = target_filename
            else:
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                filename = f"library-backup-{timestamp}.json"

            backup_path = BACKUP_DIR / filename
            with open(backup_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

            cleaned_up = cleanup_old_backups()
            print(f"[Backup Update] Saved to: {backup_path}")
            self.send_json_response(
                {
                    "success": True,
                    "filename": filename,
                    "path": str(backup_path),
                    "overwritten": overwrite,
                    "cleanedUp": cleaned_up,
                }
            )
        except Exception as e:
            print(f"[Backup Update Error] {e}")
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_save_backup(self):
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length <= 0:
                self.send_json_response({"success": False, "error": "Empty body"}, 400)
                return

            body = self.rfile.read(content_length)
            data = json.loads(body.decode("utf-8"))

            BACKUP_DIR.mkdir(parents=True, exist_ok=True)

            query_str = self.path.split("?")[1] if "?" in self.path else ""
            is_auto = "auto=1" in query_str
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = (
                "library-backup-auto.json"
                if is_auto
                else f"library-backup-{timestamp}.json"
            )
            backup_path = BACKUP_DIR / filename

            with open(backup_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

            cleaned_up = cleanup_old_backups()
            tag = "Auto-Backup" if is_auto else "Backup"
            print(f"[{tag}] Successfully saved: {backup_path} ({len(body)} bytes)")

            self.send_json_response(
                {
                    "success": True,
                    "filename": filename,
                    "path": str(backup_path),
                    "mtime": backup_path.stat().st_mtime,
                    "timestamp": timestamp,
                    "auto": is_auto,
                    "cleanedUp": cleaned_up,
                }
            )

        except Exception as e:
            print(f"[Backup Error] {e}")
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def do_GET(self):
        clean_path = self.path.split("?")[0].rstrip("/")
        if clean_path == "/api/status":
            self.send_json_response(
                {
                    "status": "online",
                    "app": "Panda Studio",
                    "host": CURRENT_HOST,
                    "port": CURRENT_PORT,
                    "url": f"http://localhost:{CURRENT_PORT}",
                    "backup_dir": str(BACKUP_DIR),
                    "logs_dir": str(LOGS_DIR),
                    "audio_dir": str(AUDIO_DIR),
                    "subtitles_dir": str(SUBTITLES_DIR),
                }
            )
            return
        elif clean_path == "/api/latest-backup":
            self.handle_get_latest_backup()
            return
        elif clean_path == "/api/logs":
            self.handle_get_logs()
            return
        elif clean_path in ("/api/open-folder", "/api/open-logs", "/api/open-audio"):
            self.handle_open_folder()
            return
        elif clean_path == "/api/tts/voices":
            self.handle_get_tts_voices()
            return
        elif clean_path == "/api/tts/history":
            self.handle_get_tts_history()
            return
        elif clean_path == "/api/srt/history":
            self.handle_get_srt_history()
            return
        elif clean_path == "/api/srt/progress":
            self.handle_get_srt_progress()
            return
        elif clean_path == "/api/yt/config":
            self.handle_get_yt_config()
            return
        elif clean_path == "/api/timers":
            self.handle_get_timers()
            return
        elif clean_path == "/api/song/config":
            self.handle_get_song_config()
            return
        elif clean_path == "/api/song/history":
            self.handle_get_song_history()
            return
        elif clean_path == "/api/song/progress":
            self.handle_get_song_progress()
            return
        elif clean_path == "/api/gemini/config":
            self.handle_get_gemini_config()
            return
        elif clean_path == "/api/gemini/history":
            self.handle_get_gemini_history()
            return
        elif clean_path == "/api/gemini/progress":
            self.handle_get_gemini_progress()
            return
        if clean_path.startswith("/subtitles/"):
            self.handle_srt_download()
            return
        if clean_path.startswith("/videos/") or clean_path.startswith("/api/videos/"):
            self.handle_audio_stream(base_dir=VIDEOS_DIR, prefix="/videos/")
            return
        if clean_path.startswith("/songs/") or clean_path.startswith("/api/songs/"):
            self.handle_audio_stream(base_dir=SONGS_DIR, prefix="/songs/")
            return
        if clean_path.startswith("/audio/") or clean_path.startswith("/api/audio/"):
            self.handle_audio_stream()
            return
        if clean_path.startswith("/api/"):
            self.send_json_response(
                {"success": False, "error": f"Endpoint not found: {clean_path}"}, 404
            )
            return
        super().do_GET()

    def do_HEAD(self):
        clean_path = self.path.split("?")[0].rstrip("/")
        if clean_path.startswith("/videos/") or clean_path.startswith("/api/videos/"):
            self.handle_audio_stream(is_head=True, base_dir=VIDEOS_DIR, prefix="/videos/")
            return
        if clean_path.startswith("/songs/") or clean_path.startswith("/api/songs/"):
            self.handle_audio_stream(is_head=True, base_dir=SONGS_DIR, prefix="/songs/")
            return
        if clean_path.startswith("/audio/") or clean_path.startswith("/api/audio/"):
            self.handle_audio_stream(is_head=True)
            return
        super().do_HEAD()

    def handle_audio_stream(self, is_head=False, base_dir=None, prefix="/audio/"):
        target_root = base_dir or AUDIO_DIR
        clean_path = self.path.split("?")[0]
        api_prefix = "/api" + prefix
        if clean_path.startswith(api_prefix):
            filename = clean_path[len(api_prefix) :].lstrip("/")
        elif clean_path.startswith(prefix):
            filename = clean_path[len(prefix) :].lstrip("/")
        else:
            filename = Path(clean_path).name

        clean_filename = Path(filename).name
        target_file = target_root / clean_filename
        if not target_file.exists():
            fallback = EXE_DIR.parent / "audio" / clean_filename
            if fallback.exists():
                target_file = fallback

        if not target_file.exists() or not target_file.is_file():
            self.send_error(404, f"Audio file not found: {clean_filename}")
            return

        file_size = target_file.stat().st_size
        query_str = self.path.split("?")[1] if "?" in self.path else ""
        is_download = "download=1" in query_str or "download=" in query_str

        range_header = self.headers.get("Range")
        start = 0
        end = file_size - 1
        status_code = 200

        if range_header and range_header.startswith("bytes="):
            try:
                ranges = range_header[len("bytes=") :].split("-")
                if ranges[0]:
                    start = int(ranges[0])
                if len(ranges) > 1 and ranges[1]:
                    end = int(ranges[1])
                if start > end or start >= file_size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.end_headers()
                    return
                status_code = 206
            except ValueError:
                start = 0
                end = file_size - 1
                status_code = 200

        content_length = (end - start) + 1

        ext = target_file.suffix.lower()
        mime_type = {
            ".mp4": "video/mp4",
            ".webm": "video/webm",
            ".wav": "audio/wav",
            ".ogg": "audio/ogg",
        }.get(ext, "audio/mpeg")

        self.send_response(status_code)
        self.send_header("Content-Type", mime_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(content_length))
        self.send_header("Cache-Control", "no-cache")

        if status_code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")

        if is_download:
            self.send_header(
                "Content-Disposition", f'attachment; filename="{clean_filename}"'
            )

        self.end_headers()

        if is_head:
            return

        try:
            with open(target_file, "rb") as f:
                if start > 0:
                    f.seek(start)
                remaining = content_length
                chunk_size = 65536
                while remaining > 0:
                    read_bytes = min(remaining, chunk_size)
                    buf = f.read(read_bytes)
                    if not buf:
                        break
                    self.wfile.write(buf)
                    remaining -= len(buf)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass
        except Exception as e:
            print(f"[Audio Stream Warning] {clean_filename}: {e}")

    def handle_get_latest_backup(self):
        try:
            if not BACKUP_DIR.exists():
                self.send_json_response(
                    {"success": False, "error": "Backups directory does not exist yet."}
                )
                return

            backup_files = sorted(
                list(BACKUP_DIR.glob("library-backup-*.json"))
                or list(BACKUP_DIR.glob("*.json")),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            # Filter out non-backup files (ensure it has items and groups)
            valid_backups = []
            for bf in backup_files:
                try:
                    with open(bf, "r", encoding="utf-8") as f:
                        test_load = json.load(f)
                    if (
                        isinstance(test_load, dict)
                        and "items" in test_load
                        and "groups" in test_load
                    ):
                        valid_backups.append((bf, test_load))
                except Exception:
                    continue

            if not valid_backups:
                self.send_json_response(
                    {"success": False, "error": "No valid backup JSON files found."}
                )
                return

            latest_file, data = valid_backups[0]

            self.send_json_response(
                {
                    "success": True,
                    "filename": latest_file.name,
                    "mtime": latest_file.stat().st_mtime,
                    "data": data,
                }
            )
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_get_logs(self):
        try:
            if not LOGS_DIR.exists():
                self.send_json_response(
                    {"success": True, "files": [], "logs_dir": str(LOGS_DIR)}
                )
                return

            log_files = sorted(
                list(LOGS_DIR.glob("*.log")),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            files_meta = [
                {"name": f.name, "size": f.stat().st_size, "mtime": f.stat().st_mtime}
                for f in log_files
            ]
            self.send_json_response(
                {"success": True, "files": files_meta, "logs_dir": str(LOGS_DIR)}
            )
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def send_json_response(self, payload, code=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_get_tts_voices(self):
        try:
            self.send_json_response(
                {
                    "success": True,
                    "voices": VOICE_CATALOG,
                    "total": len(VOICE_CATALOG),
                    "defaultVoice": "en-US-JennyNeural",
                }
            )
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_get_tts_history(self):
        try:
            dirs_to_scan = [AUDIO_DIR]
            parent_audio = EXE_DIR.parent / "audio"
            if parent_audio.exists() and parent_audio.resolve() != AUDIO_DIR.resolve():
                dirs_to_scan.append(parent_audio)

            seen_names = set()
            mp3_files = []
            for d in dirs_to_scan:
                if d.exists():
                    for p in d.glob("*.mp3"):
                        if p.name not in seen_names:
                            seen_names.add(p.name)
                            mp3_files.append(p)

            mp3_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)

            history = []
            for f in mp3_files:
                meta_file = f.with_suffix(".json")
                item = {
                    "filename": f.name,
                    "url": f"/audio/{f.name}",
                    "size": f.stat().st_size,
                    "mtime": f.stat().st_mtime,
                    "createdAt": int(f.stat().st_mtime * 1000),
                    "voice": "en-US-JennyNeural",
                    "text": "",
                }
                if meta_file.exists():
                    try:
                        with open(meta_file, "r", encoding="utf-8") as mf:
                            loaded_meta = json.load(mf)
                            item.update(loaded_meta)
                    except Exception:
                        pass
                history.append(item)

            self.send_json_response(
                {"success": True, "files": history, "audio_dir": str(AUDIO_DIR)}
            )
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    @staticmethod
    def _extract_delete_filenames(payload):
        raw_list = payload.get("filenames")
        if isinstance(raw_list, list):
            return [Path(str(f)).name for f in raw_list if str(f).strip()]
        single = str(payload.get("filename") or "").strip()
        return [Path(single).name] if single else []

    def handle_tts_delete(self):
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length <= 0:
                self.send_json_response({"success": False, "error": "Empty body"}, 400)
                return

            body = self.rfile.read(content_length)
            payload = json.loads(body.decode("utf-8"))
            names = self._extract_delete_filenames(payload)

            if not names:
                self.send_json_response(
                    {"success": False, "error": "Filename(s) required"}, 400
                )
                return

            deleted_files = []
            for clean_name in names:
                target = AUDIO_DIR / clean_name
                meta_target = target.with_suffix(".json")
                removed = False
                if target.exists() and target.is_file():
                    target.unlink()
                    removed = True
                if meta_target.exists() and meta_target.is_file():
                    meta_target.unlink()
                if removed:
                    deleted_files.append(clean_name)

            print(f"[TTS Delete] Deleted {len(deleted_files)} file(s): {deleted_files}")
            self.send_json_response(
                {
                    "success": True,
                    "deleted": len(deleted_files) > 0,
                    "deletedCount": len(deleted_files),
                    "deletedFiles": deleted_files,
                    "filename": names[0] if len(names) == 1 else "",
                }
            )
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_tts_generate(self):
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length <= 0:
                self.send_json_response(
                    {"success": False, "error": "Empty request body"}, 400
                )
                return

            body = self.rfile.read(content_length)
            payload = json.loads(body.decode("utf-8"))

            text = payload.get("text", "").strip()
            if not text:
                self.send_json_response(
                    {"success": False, "error": "Text is required to generate speech"},
                    400,
                )
                return

            voice = (
                payload.get("voice", "en-US-JennyNeural").strip() or "en-US-JennyNeural"
            )
            rate = normalize_rate(payload.get("rate", "+0%"))
            pitch = normalize_pitch(payload.get("pitch", "+0Hz"))
            volume = payload.get("volume", "+0%").strip() or "+0%"

            AUDIO_DIR.mkdir(parents=True, exist_ok=True)
            timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
            voice_short = voice.split("-")[-1].replace("Neural", "").lower()

            custom_name = payload.get("filename", "").strip()
            if custom_name:
                base_clean = (
                    "".join(
                        c for c in custom_name if c.isalnum() or c in ("-", "_", " ")
                    )
                    .strip()
                    .replace(" ", "_")
                )
                if not base_clean:
                    base_clean = f"tts_{timestamp_str}_{voice_short}"
                filename = (
                    f"{base_clean}.mp3"
                    if not base_clean.lower().endswith(".mp3")
                    else base_clean
                )
            else:
                filename = f"tts_{timestamp_str}_{voice_short}.mp3"

            output_file = AUDIO_DIR / filename
            counter = 1
            stem = output_file.stem
            while output_file.exists():
                output_file = AUDIO_DIR / f"{stem}_{counter}.mp3"
                counter += 1
            filename = output_file.name

            # Generate speech using edge-tts
            try:
                import edge_tts
                import asyncio

                # Detect if text contains non-Latin scripts and auto-select a matching voice
                def _detect_script_mismatch(txt, vc):
                    """Check if text script doesn't match the voice locale."""
                    import unicodedata

                    non_latin = 0
                    latin = 0
                    devanagari = 0
                    for ch in txt:
                        if ch.isalpha():
                            try:
                                name = unicodedata.name(ch, "")
                            except ValueError:
                                name = ""
                            if "DEVANAGARI" in name:
                                devanagari += 1
                                non_latin += 1
                            elif "LATIN" in name:
                                latin += 1
                            else:
                                non_latin += 1

                    total = latin + non_latin
                    if total == 0:
                        return None, None

                    # If majority is Devanagari (Hindi) but voice is not hi-IN, suggest Hindi voice
                    if devanagari > latin and not vc.startswith("hi-IN"):
                        return (
                            "hi-IN-SwaraNeural",
                            "Hindi text detected but an English voice was selected. Auto-switching to Hindi voice.",
                        )

                    return None, None

                fallback_voice, mismatch_msg = _detect_script_mismatch(text, voice)
                actual_voice = voice

                async def _speak(v):
                    communicate = edge_tts.Communicate(
                        text=text, voice=v, rate=rate, pitch=pitch, volume=volume
                    )
                    await communicate.save(str(output_file))

                try:
                    asyncio.run(_speak(voice))
                except Exception as first_err:
                    # If the selected voice failed and we have a fallback, try it
                    if fallback_voice and fallback_voice != voice:
                        print(
                            f"[TTS] Primary voice '{voice}' failed ({first_err}). Retrying with '{fallback_voice}'..."
                        )
                        actual_voice = fallback_voice
                        asyncio.run(_speak(fallback_voice))
                    else:
                        raise first_err

                # Update voice to what was actually used (for metadata)
                if actual_voice != voice:
                    print(
                        f"[TTS] Used fallback voice: {actual_voice} (original: {voice})"
                    )
                    voice = actual_voice

            except ImportError:
                self.send_json_response(
                    {
                        "success": False,
                        "error": "The 'edge-tts' package is missing. Please run 'pip install edge-tts'.",
                    },
                    500,
                )
                return
            except Exception as tts_err:
                err_msg = str(tts_err)
                print(f"[TTS Error] Generation failed: {err_msg}")

                # Give a helpful hint if it's the "No audio" error
                if "No audio was received" in err_msg:
                    hint = (
                        "The selected voice may not support this text's language/script. "
                        "For Hindi text, use a Hindi voice (e.g. Swara or Madhur). "
                        "For English text, use an English voice."
                    )
                else:
                    hint = "Please verify your internet connection."

                self.send_json_response(
                    {
                        "success": False,
                        "error": f"TTS synthesis failed: {err_msg}. {hint}",
                    },
                    500,
                )
                return

            if not output_file.exists() or output_file.stat().st_size == 0:
                self.send_json_response(
                    {
                        "success": False,
                        "error": "Audio file was not generated or is empty.",
                    },
                    500,
                )
                return

            file_size = output_file.stat().st_size
            now_ms = int(datetime.now().timestamp() * 1000)

            # Save metadata .json alongside the .mp3
            meta = {
                "filename": filename,
                "voice": voice,
                "text": text,
                "rate": rate,
                "pitch": pitch,
                "volume": volume,
                "size": file_size,
                "createdAt": now_ms,
            }
            meta_path = output_file.with_suffix(".json")
            try:
                with open(meta_path, "w", encoding="utf-8") as mf:
                    json.dump(meta, mf, ensure_ascii=False, indent=2)
            except Exception as e:
                print(f"[TTS Warning] Could not save metadata: {e}")

            print(
                f"[TTS] Generated audio: {filename} ({file_size} bytes, voice: {voice})"
            )

            self.send_json_response(
                {
                    "success": True,
                    "filename": filename,
                    "url": f"/audio/{filename}",
                    "size": file_size,
                    "voice": voice,
                    "rate": rate,
                    "pitch": pitch,
                    "text": text,
                    "createdAt": now_ms,
                }
            )

        except Exception as e:
            print(f"[TTS Error] Request failed: {e}")
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_get_srt_progress(self):
        from urllib.parse import parse_qs

        query_str = self.path.split("?")[1] if "?" in self.path else ""
        params = parse_qs(query_str)
        job_id = params.get("jobId", [""])[0]
        job = _SRT_JOBS.get(
            job_id,
            {"status": "pending", "percent": 0, "stage": "Waiting...", "detail": ""},
        )
        self.send_json_response({"success": True, **job})

    def handle_get_srt_history(self):
        try:
            SUBTITLES_DIR.mkdir(parents=True, exist_ok=True)
            srt_files = sorted(
                list(SUBTITLES_DIR.glob("*.srt")),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            history = []
            for f in srt_files:
                preview = ""
                try:
                    with open(f, "r", encoding="utf-8") as sf:
                        preview = sf.read(300)
                except Exception:
                    pass
                history.append(
                    {
                        "filename": f.name,
                        "url": f"/subtitles/{f.name}",
                        "size": f.stat().st_size,
                        "createdAt": int(f.stat().st_mtime * 1000),
                        "preview": preview,
                    }
                )
            self.send_json_response(
                {"success": True, "files": history, "subtitles_dir": str(SUBTITLES_DIR)}
            )
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_srt_download(self):
        clean_path = self.path.split("?")[0]
        filename = Path(clean_path[len("/subtitles/") :].lstrip("/")).name
        target_file = SUBTITLES_DIR / filename
        if not target_file.exists() or not target_file.is_file():
            self.send_error(404, f"Subtitle file not found: {filename}")
            return

        data = target_file.read_bytes()
        query_str = self.path.split("?")[1] if "?" in self.path else ""
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        if "download=1" in query_str:
            self.send_header(
                "Content-Disposition", f'attachment; filename="{filename}"'
            )
        self.end_headers()
        try:
            self.wfile.write(data)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def handle_srt_save(self):
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length <= 0:
                self.send_json_response({"success": False, "error": "Empty body"}, 400)
                return
            payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
            filename = Path(payload.get("filename", "")).name
            srt_text = payload.get("srtText", "")
            if not filename or not filename.lower().endswith(".srt"):
                self.send_json_response(
                    {"success": False, "error": "Invalid .srt filename"}, 400
                )
                return
            SUBTITLES_DIR.mkdir(parents=True, exist_ok=True)
            target = SUBTITLES_DIR / filename
            target.write_text(srt_text, encoding="utf-8")
            self.send_json_response(
                {
                    "success": True,
                    "filename": filename,
                    "size": target.stat().st_size,
                    "url": f"/subtitles/{filename}",
                }
            )
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_srt_delete(self):
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length <= 0:
                self.send_json_response({"success": False, "error": "Empty body"}, 400)
                return
            payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
            names = self._extract_delete_filenames(payload)
            if not names:
                self.send_json_response(
                    {"success": False, "error": "Filename(s) required"}, 400
                )
                return

            deleted_files = []
            for clean_name in names:
                target = SUBTITLES_DIR / clean_name
                if target.exists() and target.is_file():
                    target.unlink()
                    deleted_files.append(clean_name)

            self.send_json_response(
                {
                    "success": True,
                    "deleted": len(deleted_files) > 0,
                    "deletedCount": len(deleted_files),
                    "deletedFiles": deleted_files,
                    "filename": names[0] if len(names) == 1 else "",
                }
            )
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_srt_generate(self):
        import tempfile
        import subprocess
        from urllib.parse import parse_qs

        temp_media_path = None
        temp_wav_path = None
        job_id = ""

        try:
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length <= 0:
                self.send_json_response(
                    {"success": False, "error": "No media file received"}, 400
                )
                return

            query_str = self.path.split("?")[1] if "?" in self.path else ""
            params = parse_qs(query_str)
            orig_name = Path(params.get("filename", ["video.mp4"])[0]).name
            model_size = params.get("model", ["base"])[0].strip() or "base"
            language = params.get("language", ["auto"])[0].strip() or "auto"
            task = params.get("task", ["transcribe"])[0].strip() or "transcribe"
            vad_filter = params.get("vad", ["1"])[0] != "0"
            job_id = params.get("jobId", [""])[0].strip()

            update_srt_job(
                job_id,
                status="running",
                percent=15,
                stage="Saving uploaded media...",
                detail=orig_name,
            )

            if model_size not in (
                "tiny",
                "base",
                "small",
                "medium",
                "large-v3",
                "large-v3-turbo",
            ):
                model_size = "small"
            if task not in ("transcribe", "translate"):
                task = "transcribe"

            ext = Path(orig_name).suffix or ".mp4"
            with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tf:
                temp_media_path = tf.name
                remaining = content_length
                while remaining > 0:
                    chunk = self.rfile.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        break
                    tf.write(chunk)
                    remaining -= len(chunk)

            # Extract 16kHz mono WAV via ffmpeg and load as float32 numpy array (bypasses PyAV metadata_errors bug)
            audio_input = temp_media_path
            ffmpeg_bin = find_ffmpeg_bin()
            if ffmpeg_bin:
                update_srt_job(
                    job_id,
                    percent=22,
                    stage="Extracting audio track with ffmpeg...",
                    detail="Converting to 16kHz mono WAV",
                )
                with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as wf:
                    temp_wav_path = wf.name
                cmd = [
                    ffmpeg_bin,
                    "-y",
                    "-i",
                    temp_media_path,
                    "-vn",
                    "-acodec",
                    "pcm_s16le",
                    "-ar",
                    "16000",
                    "-ac",
                    "1",
                    temp_wav_path,
                ]
                proc = subprocess.run(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE
                )
                if proc.returncode == 0 and Path(temp_wav_path).stat().st_size > 0:
                    import wave
                    import numpy as np

                    with wave.open(temp_wav_path, "rb") as w:
                        audio_input = (
                            np.frombuffer(
                                w.readframes(w.getnframes()), dtype=np.int16
                            ).astype(np.float32)
                            / 32768.0
                        )

            try:
                from faster_whisper import WhisperModel
            except ImportError:
                update_srt_job(
                    job_id, status="error", stage="faster-whisper not installed"
                )
                self.send_json_response(
                    {
                        "success": False,
                        "error": "The 'faster-whisper' package is not installed. Run 'python -m pip install faster-whisper'.",
                    },
                    500,
                )
                return

            if model_size not in _WHISPER_MODELS:
                update_srt_job(
                    job_id,
                    percent=28,
                    stage=f"Loading Whisper '{model_size}' model...",
                    detail="First run downloads the model once; future runs are 100% offline.",
                )
                print(f"[SRT] Loading Whisper model '{model_size}' (int8, CPU)...")
                _WHISPER_MODELS[model_size] = WhisperModel(
                    model_size, device="cpu", compute_type="int8"
                )
            model = _WHISPER_MODELS[model_size]

            update_srt_job(
                job_id,
                percent=35,
                stage="Analyzing audio & detecting speech...",
                detail=f"Model: {model_size}",
            )
            lang_arg = None if language == "auto" else language
            custom_hint = params.get("hint", [""])[0].strip()
            initial_prompt = custom_hint or None
            if language == "hi" and task == "transcribe" and not initial_prompt:
                initial_prompt = "यह हिंदी भाषा में शुद्ध देवनागरी लिपि का स्पष्ट पाठ है।"

            print(
                f"[SRT] Transcribing '{orig_name}' (model={model_size}, lang={language}, task={task}, vad={vad_filter})..."
            )
            segments_iter, info = model.transcribe(
                audio_input,
                language=lang_arg,
                task=task,
                vad_filter=vad_filter,
                beam_size=5,
                initial_prompt=initial_prompt,
            )

            total_dur = max(float(info.duration or 0), 0.1)
            segments = []
            srt_blocks = []
            for idx, seg in enumerate(segments_iter, start=1):
                text_clean = (seg.text or "").strip()
                if text_clean:
                    start_ts = format_srt_timestamp(seg.start)
                    end_ts = format_srt_timestamp(seg.end)
                    segments.append(
                        {
                            "index": len(segments) + 1,
                            "start": seg.start,
                            "end": seg.end,
                            "startTs": start_ts,
                            "endTs": end_ts,
                            "text": text_clean,
                        }
                    )
                    srt_blocks.append(
                        f"{len(segments)}\n{start_ts} --> {end_ts}\n{text_clean}"
                    )

                ratio = min(1.0, float(seg.end or 0) / total_dur)
                pct = 35 + int(60 * ratio)
                update_srt_job(
                    job_id,
                    percent=pct,
                    stage=f"Transcribing speech... ({len(segments)} lines)",
                    detail=f"{format_srt_timestamp(seg.end or 0)[:8]} / {format_srt_timestamp(total_dur)[:8]} • Lang: {info.language}",
                )

            srt_text = "\n\n".join(srt_blocks) + ("\n" if srt_blocks else "")

            SUBTITLES_DIR.mkdir(parents=True, exist_ok=True)
            stem = Path(orig_name).stem or "subtitles"
            suffix = "_en" if task == "translate" else ""
            out_name = f"{stem}{suffix}.srt"
            out_path = SUBTITLES_DIR / out_name
            out_path.write_text(srt_text, encoding="utf-8")

            update_srt_job(
                job_id,
                status="done",
                percent=100,
                stage=f"Complete! Generated {len(segments)} subtitle lines",
                detail=out_name,
            )
            print(
                f"[SRT] Generated {out_name} ({len(segments)} segments, lang={info.language})"
            )
            self.send_json_response(
                {
                    "success": True,
                    "filename": out_name,
                    "url": f"/subtitles/{out_name}",
                    "srtText": srt_text,
                    "segments": segments,
                    "detectedLanguage": info.language,
                    "languageProbability": round(
                        float(info.language_probability or 0), 3
                    ),
                    "duration": round(float(info.duration or 0), 2),
                    "size": out_path.stat().st_size,
                }
            )
        except Exception as e:
            print(f"[SRT Error] {e}")
            update_srt_job(
                job_id, status="error", stage="Transcription failed", detail=str(e)
            )
            self.send_json_response({"success": False, "error": str(e)}, 500)
        finally:
            for p in (temp_media_path, temp_wav_path):
                if p and os.path.exists(p):
                    try:
                        os.unlink(p)
                    except Exception:
                        pass

    def _read_config_dict(self):
        if CONFIG_FILE.exists():
            try:
                return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def _mask_api_key(self, key):
        key = str(key or "").strip()
        if not key:
            return ""
        if len(key) <= 8:
            return "*" * len(key)
        return f"{key[:4]}...{key[-4:]}"

    _ACE_STEP_MODEL_SPECS = [
        {
            "key": "turbo",
            "label": "ACE-Step 1.5 XL Turbo (Diffusion)",
            "subdir": "diffusion_models",
            "filename": "acestep_v1.5_xl_turbo_bf16.safetensors",
            "repo_path": "split_files/diffusion_models/acestep_v1.5_xl_turbo_bf16.safetensors",
            "sizeLabel": "~9.3 GB",
            "requiredFor": ["turbo"],
        },
        {
            "key": "sft",
            "label": "ACE-Step 1.5 XL SFT (Diffusion)",
            "subdir": "diffusion_models",
            "filename": "acestep_v1.5_xl_sft_bf16.safetensors",
            "repo_path": "split_files/diffusion_models/acestep_v1.5_xl_sft_bf16.safetensors",
            "sizeLabel": "~9.3 GB",
            "requiredFor": ["sft"],
        },
        {
            "key": "qwen06",
            "label": "Qwen 0.6B ACE Text Encoder",
            "subdir": "text_encoders",
            "filename": "qwen_0.6b_ace15.safetensors",
            "repo_path": "split_files/text_encoders/qwen_0.6b_ace15.safetensors",
            "sizeLabel": "~1.1 GB",
            "requiredFor": ["turbo", "sft"],
        },
        {
            "key": "qwen4b",
            "label": "Qwen 4B ACE Text Encoder",
            "subdir": "text_encoders",
            "filename": "qwen_4b_ace15.safetensors",
            "repo_path": "split_files/text_encoders/qwen_4b_ace15.safetensors",
            "sizeLabel": "~7.8 GB",
            "requiredFor": ["turbo", "sft"],
        },
        {
            "key": "vae",
            "label": "ACE-Step 1.5 Audio VAE",
            "subdir": "vae",
            "filename": "ace_1.5_vae.safetensors",
            "repo_path": "split_files/vae/ace_1.5_vae.safetensors",
            "sizeLabel": "~0.3 GB",
            "requiredFor": ["turbo", "sft"],
        },
    ]

    def _get_song_models_dir(self):
        if str(SONG_COMFY_MODELS_DIR).strip() and str(SONG_COMFY_MODELS_DIR) != ".":
            return SONG_COMFY_MODELS_DIR
        return EXE_DIR / "models"

    def _inspect_song_models(self, model_choice="turbo"):
        models_dir = self._get_song_models_dir()
        status_map = {}
        missing = []
        for spec in self._ACE_STEP_MODEL_SPECS:
            target = models_dir / spec["subdir"] / spec["filename"]
            exists = target.exists() and target.is_file() and target.stat().st_size > 0
            status_map[spec["key"]] = exists
            if not exists and model_choice in spec["requiredFor"]:
                missing.append(spec)
        return models_dir, status_map, missing

    def _download_missing_song_models(self, specs_to_download, prog_file, finish_on_complete=True):
        models_dir = self._get_song_models_dir()
        total_files = len(specs_to_download)
        for idx, spec in enumerate(specs_to_download, start=1):
            dest_dir = models_dir / spec["subdir"]
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest_path = dest_dir / spec["filename"]
            part_path = dest_path.with_suffix(dest_path.suffix + ".part")
            url = f"{SONG_HF_BASE_URL}/{spec['repo_path']}"

            prog_file.write_text(json.dumps({
                "status": "running",
                "percent": max(2, int(((idx - 1) / max(1, total_files)) * 100)),
                "stage": f"Downloading AI model ({idx}/{total_files}): {spec['filename']}",
                "detail": f"From HuggingFace ({spec['sizeLabel']})...",
            }), encoding="utf-8")

            req = urllib.request.Request(url, headers={"User-Agent": "PandaStudio/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                total_bytes = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                last_pct = -1
                with open(part_path, "wb") as out_f:
                    while True:
                        chunk = resp.read(1024 * 1024)
                        if not chunk:
                            break
                        out_f.write(chunk)
                        downloaded += len(chunk)
                        if total_bytes > 0:
                            file_frac = downloaded / total_bytes
                            overall_pct = int((((idx - 1) + file_frac) / max(1, total_files)) * 100)
                            if overall_pct != last_pct:
                                last_pct = overall_pct
                                mb_done = downloaded / (1024 * 1024)
                                mb_total = total_bytes / (1024 * 1024)
                                prog_file.write_text(json.dumps({
                                    "status": "running",
                                    "percent": min(99, overall_pct),
                                    "stage": f"Downloading ({idx}/{total_files}): {spec['filename']}",
                                    "detail": f"{mb_done:.1f} MB / {mb_total:.1f} MB",
                                }), encoding="utf-8")
            part_path.replace(dest_path)

        if finish_on_complete:
            prog_file.write_text(json.dumps({
                "status": "done",
                "percent": 100,
                "stage": "All required AI models downloaded!",
                "detail": str(models_dir),
            }), encoding="utf-8")

    def handle_get_song_config(self):
        models_dir, status_map, missing_turbo = self._inspect_song_models("turbo")
        env_ok = SONG_COMFY_ROOT.exists() and SONG_COMFY_PYTHON.exists()
        models_ok = env_ok and len(missing_turbo) == 0
        error_msg = ""
        if not env_ok:
            error_msg = "ComfyUI environment missing (check song.comfy_* in panda.properties)"
        elif missing_turbo:
            error_msg = f"{len(missing_turbo)} ACE-Step 1.5 model file(s) missing"
        self.send_json_response({
            "success": True,
            "available": models_ok,
            "envAvailable": env_ok,
            "autoDownloadDefault": SONG_AUTO_DOWNLOAD_MODELS,
            "modelsStatus": status_map,
            "missingModels": missing_turbo,
            "comfyRoot": str(SONG_COMFY_ROOT),
            "modelsDir": str(models_dir),
            "error": error_msg,
        })

    def handle_song_download_models(self):
        import uuid
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            payload = json.loads(body.decode("utf-8"))
            model_choice = str(payload.get("model") or "turbo")

            _, _, missing = self._inspect_song_models(model_choice)
            if not missing:
                self.send_json_response({"success": True, "alreadyPresent": True})
                return

            SONGS_DIR.mkdir(parents=True, exist_ok=True)
            job_id = "dl_" + uuid.uuid4().hex[:8]
            prog_file = SONGS_DIR / f".progress_{job_id}.json"
            prog_file.write_text(json.dumps({
                "status": "running",
                "percent": 1,
                "stage": f"Preparing to download {len(missing)} model file(s)...",
                "detail": "",
            }), encoding="utf-8")

            def _run_dl():
                try:
                    self._download_missing_song_models(missing, prog_file, finish_on_complete=True)
                except Exception as ex:
                    prog_file.write_text(json.dumps({
                        "status": "error",
                        "percent": 0,
                        "stage": "Model download failed",
                        "detail": str(ex),
                    }), encoding="utf-8")

            threading.Thread(target=_run_dl, daemon=True).start()
            self.send_json_response({"success": True, "alreadyPresent": False, "jobId": job_id, "count": len(missing)})
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_get_song_history(self):
        try:
            SONGS_DIR.mkdir(parents=True, exist_ok=True)
            files = []
            for f in SONGS_DIR.iterdir():
                if f.is_file() and f.suffix.lower() in (".mp3", ".wav", ".ogg"):
                    stat = f.stat()
                    meta = {}
                    meta_path = f.with_suffix(".json")
                    if meta_path.exists():
                        try:
                            meta = json.loads(meta_path.read_text(encoding="utf-8"))
                        except Exception:
                            pass
                    files.append({
                        "filename": f.name,
                        "url": f"/songs/{f.name}",
                        "size": stat.st_size,
                        "createdAt": meta.get("createdAt") or int(stat.st_mtime * 1000),
                        "title": meta.get("title") or f.stem,
                        "tags": meta.get("tags") or "",
                        "lyrics": meta.get("lyrics") or "",
                        "duration": meta.get("duration"),
                        "bpm": meta.get("bpm"),
                        "model": meta.get("model") or "turbo",
                        "language": meta.get("language") or "en",
                    })
            files.sort(key=lambda x: x["createdAt"], reverse=True)
            self.send_json_response({"success": True, "files": files})
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_get_song_progress(self):
        from urllib.parse import parse_qs
        qs = parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
        job_id = Path((qs.get("jobId") or [""])[0]).name
        if not job_id:
            self.send_json_response({"status": "idle", "percent": 0, "stage": "", "detail": ""})
            return
        prog_path = SONGS_DIR / f".progress_{job_id}.json"
        if not prog_path.exists():
            self.send_json_response({"status": "running", "percent": 2, "stage": "Starting worker...", "detail": ""})
            return
        try:
            self.send_json_response(json.loads(prog_path.read_text(encoding="utf-8")))
        except Exception:
            self.send_json_response({"status": "running", "percent": 5, "stage": "Working...", "detail": ""})

    def handle_song_delete(self):
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length <= 0:
                self.send_json_response({"success": False, "error": "Empty body"}, 400)
                return
            payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
            names = self._extract_delete_filenames(payload)
            if not names:
                self.send_json_response({"success": False, "error": "Filename(s) required"}, 400)
                return

            deleted_files = []
            for clean_name in names:
                target = SONGS_DIR / clean_name
                meta_target = target.with_suffix(".json")
                removed = False
                if target.exists() and target.is_file():
                    target.unlink()
                    removed = True
                if meta_target.exists() and meta_target.is_file():
                    meta_target.unlink()
                if removed:
                    deleted_files.append(clean_name)

            self.send_json_response({
                "success": True,
                "deleted": len(deleted_files) > 0,
                "deletedCount": len(deleted_files),
                "deletedFiles": deleted_files,
                "filename": names[0] if len(names) == 1 else "",
            })
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_song_generate(self):
        import subprocess
        import tempfile
        import uuid

        try:
            if not SONG_COMFY_PYTHON.exists() or not SONG_COMFY_ROOT.exists():
                self.send_json_response({
                    "success": False,
                    "error": "ComfyUI environment not found. Check song.comfy_* settings in panda.properties."
                }, 400)
                return

            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            payload = json.loads(body.decode("utf-8"))

            model_choice = str(payload.get("model") or "turbo")
            auto_download = bool(payload.get("autoDownload", SONG_AUTO_DOWNLOAD_MODELS))
            models_dir, _, missing_models = self._inspect_song_models(model_choice)

            if missing_models and not auto_download:
                names = ", ".join(m["filename"] for m in missing_models)
                self.send_json_response({
                    "success": False,
                    "missingModels": missing_models,
                    "error": f"Missing AI model(s): {names}. Enable 'Auto-download missing AI models' or download them first."
                }, 400)
                return

            SONGS_DIR.mkdir(parents=True, exist_ok=True)
            job_id = uuid.uuid4().hex[:10]
            raw_title = re.sub(r"[^A-Za-z0-9_-]+", "_", str(payload.get("title") or "").strip()).strip("_")
            ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
            stem = f"{raw_title}_{ts_str}" if raw_title else f"song_{ts_str}"
            output_path = SONGS_DIR / f"{stem}.mp3"

            job_data = {
                "title": payload.get("title") or stem,
                "tags": str(payload.get("tags") or "pop, melodic").strip(),
                "lyrics": str(payload.get("lyrics") or "[Instrumental]").strip(),
                "model": model_choice,
                "language": str(payload.get("language") or "en"),
                "duration": float(payload.get("duration") or 30.0),
                "bpm": int(payload.get("bpm") or 120),
                "keyscale": str(payload.get("keyscale") or "C major"),
                "seed": int(payload.get("seed") or 0),
                "outputPath": str(output_path),
                "createdAt": int(datetime.now().timestamp() * 1000),
            }

            job_file = SONGS_DIR / f".job_{job_id}.json"
            prog_file = SONGS_DIR / f".progress_{job_id}.json"
            job_file.write_text(json.dumps(job_data, indent=2, ensure_ascii=False), encoding="utf-8")
            prog_file.write_text(json.dumps({
                "status": "running",
                "percent": 2,
                "stage": "Checking & downloading missing models..." if missing_models else "Launching ACE-Step 1.5 worker...",
                "detail": output_path.name,
            }), encoding="utf-8")

            worker_script = BUNDLE_DIR / "song_worker.py"
            if not worker_script.exists():
                worker_script = EXE_DIR / "song_worker.py"

            def _run_worker():
                try:
                    if missing_models:
                        self._download_missing_song_models(missing_models, prog_file, finish_on_complete=False)
                    proc = subprocess.run(
                        [
                            str(SONG_COMFY_PYTHON),
                            str(worker_script),
                            "--comfy-root", str(SONG_COMFY_ROOT),
                            "--models-dir", str(models_dir),
                            "--job-file", str(job_file),
                            "--progress-file", str(prog_file),
                        ],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                    )
                    if proc.returncode != 0:
                        err_tail = (proc.stderr or proc.stdout or "Worker exited with error")[-400:]
                        prog_file.write_text(json.dumps({
                            "status": "error",
                            "percent": 0,
                            "stage": "Song generation failed",
                            "detail": err_tail,
                        }), encoding="utf-8")
                except Exception as ex:
                    prog_file.write_text(json.dumps({
                        "status": "error",
                        "percent": 0,
                        "stage": "Worker launch failed",
                        "detail": str(ex),
                    }), encoding="utf-8")
                finally:
                    try:
                        if job_file.exists():
                            job_file.unlink()
                    except Exception:
                        pass

            threading.Thread(target=_run_worker, daemon=True).start()
            self.send_json_response({"success": True, "jobId": job_id, "filename": output_path.name})
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def _get_gemini_worker_script(self):
        p = BUNDLE_DIR / "gemini_video_worker.py"
        return p if p.exists() else (EXE_DIR / "gemini_video_worker.py")

    def _get_gemini_profiles(self):
        profiles = [
            {
                "id": "default",
                "name": "Default Profile",
                "path": str(GEMINI_PROFILE_DIR),
                "initialized": GEMINI_PROFILE_DIR.exists() and any(GEMINI_PROFILE_DIR.iterdir()),
                "isDefault": True,
            }
        ]
        cfg = self._read_config_dict()
        extra = cfg.get("gemini_profiles")
        if isinstance(extra, list):
            for p in extra:
                if not isinstance(p, dict) or not p.get("id"):
                    continue
                pid = re.sub(r"[^A-Za-z0-9_-]+", "_", str(p["id"])).strip("_")
                if not pid or pid == "default":
                    continue
                p_dir = GEMINI_PROFILES_ROOT / pid
                profiles.append({
                    "id": pid,
                    "name": str(p.get("name") or pid),
                    "path": str(p_dir),
                    "initialized": p_dir.exists() and any(p_dir.iterdir()),
                    "isDefault": False,
                })
        return profiles

    def _resolve_gemini_profile_dir(self, profile_id):
        pid = str(profile_id or "default").strip()
        for p in self._get_gemini_profiles():
            if p["id"] == pid:
                return Path(p["path"]), p["name"]
        return GEMINI_PROFILE_DIR, "Default Profile"

    def handle_get_gemini_config(self):
        try:
            import playwright  # noqa: F401
            pw_ok = True
        except ImportError:
            pw_ok = False
        profiles = self._get_gemini_profiles()
        self.send_json_response({
            "success": True,
            "playwrightAvailable": pw_ok,
            "profileInitialized": any(p["initialized"] for p in profiles),
            "profiles": [
                {
                    "id": p["id"],
                    "name": p["name"],
                    "initialized": p["initialized"],
                    "isDefault": p["isDefault"],
                }
                for p in profiles
            ],
            "videosDir": str(VIDEOS_DIR),
        })

    def handle_gemini_profiles(self):
        import shutil
        import uuid
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            payload = json.loads(body.decode("utf-8"))
            action = str(payload.get("action") or "").strip().lower()

            cfg = self._read_config_dict()
            extra = cfg.get("gemini_profiles")
            if not isinstance(extra, list):
                extra = []

            if action == "add":
                name = str(payload.get("name") or "").strip()[:32]
                if not name:
                    self.send_json_response({"success": False, "error": "Profile name is required"}, 400)
                    return
                slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "account"
                pid = f"{slug}_{uuid.uuid4().hex[:4]}"
                p_dir = GEMINI_PROFILES_ROOT / pid
                p_dir.mkdir(parents=True, exist_ok=True)
                extra.append({"id": pid, "name": name})
                cfg["gemini_profiles"] = extra
                CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
                self.send_json_response({"success": True, "createdId": pid, "profiles": self._get_gemini_profiles()})
                return

            if action == "delete":
                pid = str(payload.get("id") or "").strip()
                if not pid or pid == "default":
                    self.send_json_response({"success": False, "error": "Cannot delete Default Profile"}, 400)
                    return
                cfg["gemini_profiles"] = [p for p in extra if p.get("id") != pid]
                CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
                p_dir = GEMINI_PROFILES_ROOT / pid
                if p_dir.exists():
                    shutil.rmtree(p_dir, ignore_errors=True)
                self.send_json_response({"success": True, "profiles": self._get_gemini_profiles()})
                return

            self.send_json_response({"success": False, "error": f"Unknown action: {action}"}, 400)
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_gemini_login(self):
        import subprocess
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            payload = json.loads(body.decode("utf-8")) if body.strip() else {}
            profile_dir, profile_name = self._resolve_gemini_profile_dir(payload.get("profileId"))
            profile_dir.mkdir(parents=True, exist_ok=True)

            worker = self._get_gemini_worker_script()
            subprocess.Popen([
                sys.executable,
                str(worker),
                "--mode", "login",
                "--profile-dir", str(profile_dir),
                "--gemini-url", GEMINI_URL,
            ])
            self.send_json_response({"success": True, "profileName": profile_name})
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_get_gemini_history(self):
        try:
            VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
            files = []
            for f in VIDEOS_DIR.iterdir():
                if f.is_file() and f.suffix.lower() in (".mp4", ".webm"):
                    stat = f.stat()
                    meta = {}
                    meta_path = f.with_suffix(".json")
                    if meta_path.exists():
                        try:
                            meta = json.loads(meta_path.read_text(encoding="utf-8"))
                        except Exception:
                            pass
                    files.append({
                        "filename": f.name,
                        "url": f"/videos/{f.name}",
                        "size": stat.st_size,
                        "createdAt": meta.get("createdAt") or int(stat.st_mtime * 1000),
                        "title": meta.get("title") or f.stem,
                        "prompt": meta.get("prompt") or "",
                    })
            files.sort(key=lambda x: x["createdAt"], reverse=True)
            self.send_json_response({"success": True, "files": files})
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_get_gemini_progress(self):
        from urllib.parse import parse_qs
        qs = parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
        job_id = Path((qs.get("jobId") or [""])[0]).name
        if not job_id:
            self.send_json_response({"status": "idle", "percent": 0, "stage": "", "detail": ""})
            return
        prog_path = VIDEOS_DIR / f".progress_{job_id}.json"
        if not prog_path.exists():
            self.send_json_response({"status": "running", "percent": 2, "stage": "Starting Gemini worker...", "detail": ""})
            return
        try:
            self.send_json_response(json.loads(prog_path.read_text(encoding="utf-8")))
        except Exception:
            self.send_json_response({"status": "running", "percent": 5, "stage": "Working...", "detail": ""})

    def handle_gemini_delete(self):
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length <= 0:
                self.send_json_response({"success": False, "error": "Empty body"}, 400)
                return
            payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
            names = self._extract_delete_filenames(payload)
            if not names:
                self.send_json_response({"success": False, "error": "Filename(s) required"}, 400)
                return
            deleted_files = []
            for clean_name in names:
                target = VIDEOS_DIR / clean_name
                meta_target = target.with_suffix(".json")
                removed = False
                if target.exists() and target.is_file():
                    target.unlink()
                    removed = True
                if meta_target.exists() and meta_target.is_file():
                    meta_target.unlink()
                if removed:
                    deleted_files.append(clean_name)
            self.send_json_response({
                "success": True,
                "deleted": len(deleted_files) > 0,
                "deletedCount": len(deleted_files),
                "deletedFiles": deleted_files,
            })
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_gemini_generate(self):
        import base64
        import subprocess
        import uuid

        try:
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            payload = json.loads(body.decode("utf-8"))
            items = payload.get("items") or []
            if not items:
                self.send_json_response({"success": False, "error": "No items provided"}, 400)
                return

            VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
            job_id = uuid.uuid4().hex[:10]
            temp_imgs = []
            prepared_items = []

            for idx, it in enumerate(items, start=1):
                img_path = ""
                b64_str = it.get("imageBase64") or ""
                if isinstance(b64_str, str) and b64_str.startswith("data:") and "," in b64_str:
                    header, b64_data = b64_str.split(",", 1)
                    ext = ".png" if "png" in header.lower() else ".jpg"
                    img_file = VIDEOS_DIR / f".tmp_img_{job_id}_{idx}{ext}"
                    img_file.write_bytes(base64.b64decode(b64_data))
                    img_path = str(img_file)
                    temp_imgs.append(img_file)
                prepared_items.append({
                    "id": it.get("id") or "",
                    "title": it.get("title") or f"item_{idx}",
                    "text": it.get("text") or "",
                    "imagePath": img_path,
                })

            selected_profile_dir, _ = self._resolve_gemini_profile_dir(payload.get("profileId"))
            rotate_profiles = bool(payload.get("rotateProfiles", False))
            if rotate_profiles:
                all_profiles = self._get_gemini_profiles()
                init_dirs = [p["path"] for p in all_profiles if p["initialized"]]
                profile_dirs = init_dirs if init_dirs else [str(selected_profile_dir)]
            else:
                profile_dirs = [str(selected_profile_dir)]

            job_file = VIDEOS_DIR / f".job_{job_id}.json"
            prog_file = VIDEOS_DIR / f".progress_{job_id}.json"
            job_file.write_text(json.dumps({
                "items": prepared_items,
                "videosDir": str(VIDEOS_DIR),
                "profileDirs": profile_dirs,
                "promptPrefix": str(payload.get("promptPrefix") or "").strip(),
                "animationStyle": str(payload.get("animationStyle") or "").strip(),
                "headless": bool(payload.get("headless", False)),
            }, ensure_ascii=False), encoding="utf-8")
            prog_file.write_text(json.dumps({
                "status": "running",
                "percent": 2,
                "stage": "Launching Gemini Playwright worker...",
                "detail": f"{len(prepared_items)} item(s)",
            }), encoding="utf-8")

            worker = self._get_gemini_worker_script()

            def _run_gv():
                try:
                    proc = subprocess.run(
                        [
                            sys.executable,
                            str(worker),
                            "--mode", "generate",
                            "--profile-dir", str(selected_profile_dir),
                            "--gemini-url", GEMINI_URL,
                            "--job-file", str(job_file),
                            "--progress-file", str(prog_file),
                            "--timeout-seconds", str(GEMINI_TIMEOUT_SECONDS),
                        ],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                    )
                    if proc.returncode != 0:
                        existing_error = False
                        try:
                            cur_prog = json.loads(prog_file.read_text(encoding="utf-8"))
                            existing_error = cur_prog.get("status") == "error" and bool(cur_prog.get("detail"))
                        except Exception:
                            pass
                        if not existing_error:
                            err_tail = (proc.stderr or proc.stdout or "Worker exited with error")[-400:]
                            prog_file.write_text(json.dumps({
                                "status": "error",
                                "percent": 0,
                                "stage": "Gemini automation failed",
                                "detail": err_tail,
                            }), encoding="utf-8")
                except Exception as ex:
                    prog_file.write_text(json.dumps({
                        "status": "error",
                        "percent": 0,
                        "stage": "Worker launch failed",
                        "detail": str(ex),
                    }), encoding="utf-8")
                finally:
                    for p in [job_file] + temp_imgs:
                        try:
                            if p.exists():
                                p.unlink()
                        except Exception:
                            pass

            threading.Thread(target=_run_gv, daemon=True).start()
            self.send_json_response({"success": True, "jobId": job_id})
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_get_timers(self):
        cfg = self._read_config_dict()
        timers = cfg.get("timers")
        if not isinstance(timers, list):
            timers = []
        self.send_json_response({"success": True, "timers": timers[:3]})

    def handle_save_timers(self):
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            payload = json.loads(body.decode("utf-8"))
            timers = payload.get("timers")
            if not isinstance(timers, list):
                timers = []
            cleaned = []
            for t in timers[:3]:
                if not isinstance(t, dict):
                    continue
                cleaned.append(
                    {
                        "id": str(t.get("id") or ""),
                        "name": str(t.get("name") or "")[:10],
                        "startTime": str(t.get("startTime") or "05:42"),
                        "intervalHours": float(t.get("intervalHours") or 1),
                        "anchorTs": int(t["anchorTs"])
                        if t.get("anchorTs") is not None
                        else None,
                    }
                )
            cfg = self._read_config_dict()
            cfg["timers"] = cleaned
            CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            self.send_json_response({"success": True, "timers": cleaned})
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    def handle_get_yt_config(self):
        cfg = self._read_config_dict()
        key = str(
            PROP_YOUTUBE_API_KEY
            or cfg.get("youtube_api_key")
            or os.environ.get("YOUTUBE_API_KEY")
            or ""
        ).strip()
        self.send_json_response(
            {
                "success": True,
                "hasApiKey": bool(key),
                "maskedKey": self._mask_api_key(key),
            }
        )

    def handle_save_yt_config(self):
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            payload = json.loads(body.decode("utf-8"))
            api_key = str(payload.get("apiKey") or "").strip()

            cfg = self._read_config_dict()
            if api_key:
                cfg["youtube_api_key"] = api_key
            else:
                cfg.pop("youtube_api_key", None)

            CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            self.send_json_response(
                {
                    "success": True,
                    "hasApiKey": bool(api_key),
                    "maskedKey": self._mask_api_key(api_key),
                }
            )
        except Exception as e:
            self.send_json_response({"success": False, "error": str(e)}, 500)

    @staticmethod
    def _extract_youtube_video_id(raw_url):
        text = str(raw_url or "").strip()
        if not text:
            return None
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", text):
            return text
        if not re.match(r"^https?://", text, re.IGNORECASE):
            text = "https://" + text
        try:
            parsed = urllib.parse.urlparse(text)
        except Exception:
            return None
        host = (parsed.hostname or "").lower()
        path = parsed.path or ""
        if host in ("youtu.be", "www.youtu.be"):
            seg = path.lstrip("/").split("/")[0]
            if re.fullmatch(r"[A-Za-z0-9_-]{11}", seg):
                return seg
        if "youtube.com" in host or "youtube-nocookie.com" in host:
            qs = urllib.parse.parse_qs(parsed.query)
            if "v" in qs and qs["v"]:
                cand = qs["v"][0].strip()
                if re.fullmatch(r"[A-Za-z0-9_-]{11}", cand):
                    return cand
            m = re.match(r"^/(?:shorts|embed|v|live)/([A-Za-z0-9_-]{11})", path)
            if m:
                return m.group(1)
        m = re.search(
            r"(?:v=|youtu\.be/|/shorts/|/embed/|/live/)([A-Za-z0-9_-]{11})", text
        )
        return m.group(1) if m else None

    @staticmethod
    def _parse_iso8601_duration(iso_str):
        if not iso_str:
            return {"seconds": 0, "formatted": "0:00"}
        m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", str(iso_str).strip())
        if not m:
            return {"seconds": 0, "formatted": str(iso_str)}
        h = int(m.group(1) or 0)
        mins = int(m.group(2) or 0)
        secs = int(m.group(3) or 0)
        total = h * 3600 + mins * 60 + secs
        if h > 0:
            formatted = f"{h}:{mins:02d}:{secs:02d}"
        else:
            formatted = f"{mins}:{secs:02d}"
        return {"seconds": total, "formatted": formatted}

    @staticmethod
    def _format_seconds_duration(total_seconds):
        try:
            total = max(0, int(float(total_seconds)))
        except Exception:
            return "0:00"
        h = total // 3600
        m = (total % 3600) // 60
        s = total % 60
        return f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m}:{s:02d}"

    @staticmethod
    def _fetch_url_text(url, timeout=15):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")

    @staticmethod
    def _fetch_ryd_dislikes(video_id):
        try:
            url = f"https://returnyoutubedislikeapi.com/votes?videoId={urllib.parse.quote(video_id)}"
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "PandaStudio/1.0", "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=YT_RYD_TIMEOUT_SECONDS) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return {
                "dislikeCount": data.get("dislikes"),
                "rydLikes": data.get("likes"),
                "rydRating": data.get("rating"),
            }
        except Exception:
            return {"dislikeCount": None, "rydLikes": None, "rydRating": None}

    def handle_yt_info(self):
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            payload = json.loads(body.decode("utf-8"))
            raw_url = str(payload.get("url") or "").strip()
            video_id = self._extract_youtube_video_id(raw_url)
            if not video_id:
                self.send_json_response(
                    {"success": False, "error": "Invalid YouTube URL or Video ID."}, 400
                )
                return

            cfg = self._read_config_dict()
            api_key = str(
                payload.get("apiKey")
                or PROP_YOUTUBE_API_KEY
                or cfg.get("youtube_api_key")
                or os.environ.get("YOUTUBE_API_KEY")
                or ""
            ).strip()

            watch_url = f"https://www.youtube.com/watch?v={video_id}"
            embed_url = f"https://www.youtube.com/embed/{video_id}"

            if api_key:
                params = urllib.parse.urlencode(
                    {
                        "part": "snippet,contentDetails,statistics,status,topicDetails,recordingDetails,liveStreamingDetails,localizations",
                        "id": video_id,
                        "key": api_key,
                    }
                )
                api_url = f"https://www.googleapis.com/youtube/v3/videos?{params}"
                try:
                    raw_text = self._fetch_url_text(api_url)
                    yt_data = json.loads(raw_text)
                except urllib.error.HTTPError as he:
                    err_body = he.read().decode("utf-8", errors="replace")
                    err_msg = f"YouTube API HTTP {he.code}"
                    try:
                        err_json = json.loads(err_body)
                        err_msg = err_json.get("error", {}).get("message") or err_msg
                    except Exception:
                        pass
                    self.send_json_response(
                        {"success": False, "error": err_msg},
                        he.code if 400 <= he.code < 600 else 502,
                    )
                    return

                items = yt_data.get("items") or []
                if not items:
                    self.send_json_response(
                        {
                            "success": False,
                            "error": f"No video found for ID '{video_id}' (it may be private or deleted).",
                        },
                        404,
                    )
                    return

                item = items[0]
                snippet = item.get("snippet") or {}
                content = item.get("contentDetails") or {}
                stats = item.get("statistics") or {}
                status = item.get("status") or {}
                topics = item.get("topicDetails") or {}
                recording = item.get("recordingDetails") or {}
                live_details = item.get("liveStreamingDetails") or {}
                localizations = item.get("localizations") or {}
                dur = self._parse_iso8601_duration(content.get("duration"))

                # Fetch channel details + uploads playlist (non-fatal)
                channel_info = {
                    "id": snippet.get("channelId") or "",
                    "title": snippet.get("channelTitle") or "",
                    "url": f"https://www.youtube.com/channel/{snippet.get('channelId')}"
                    if snippet.get("channelId")
                    else "",
                }
                uploads_playlist_id = ""
                if snippet.get("channelId"):
                    try:
                        ch_params = urllib.parse.urlencode(
                            {
                                "part": "snippet,statistics,contentDetails",
                                "id": snippet["channelId"],
                                "key": api_key,
                            }
                        )
                        ch_data = json.loads(
                            self._fetch_url_text(
                                f"https://www.googleapis.com/youtube/v3/channels?{ch_params}",
                                timeout=10,
                            )
                        )
                        ch_items = ch_data.get("items") or []
                        if ch_items:
                            ch = ch_items[0]
                            ch_snip = ch.get("snippet") or {}
                            ch_stats = ch.get("statistics") or {}
                            ch_thumbs = ch_snip.get("thumbnails") or {}
                            uploads_playlist_id = (
                                (ch.get("contentDetails") or {}).get("relatedPlaylists")
                                or {}
                            ).get("uploads") or ""
                            channel_info.update(
                                {
                                    "customUrl": ch_snip.get("customUrl") or "",
                                    "description": ch_snip.get("description") or "",
                                    "country": ch_snip.get("country") or "",
                                    "publishedAt": ch_snip.get("publishedAt") or "",
                                    "thumbnail": (
                                        ch_thumbs.get("high")
                                        or ch_thumbs.get("medium")
                                        or ch_thumbs.get("default")
                                        or {}
                                    ).get("url", ""),
                                    "subscriberCount": ch_stats.get("subscriberCount"),
                                    "hiddenSubscriberCount": bool(
                                        ch_stats.get("hiddenSubscriberCount")
                                    ),
                                    "videoCount": ch_stats.get("videoCount"),
                                    "viewCount": ch_stats.get("viewCount"),
                                }
                            )
                    except Exception:
                        pass

                # Fetch category name (non-fatal)
                category_id = snippet.get("categoryId") or ""
                category_name = ""
                if category_id:
                    try:
                        cat_params = urllib.parse.urlencode(
                            {"part": "snippet", "id": category_id, "key": api_key}
                        )
                        cat_data = json.loads(
                            self._fetch_url_text(
                                f"https://www.googleapis.com/youtube/v3/videoCategories?{cat_params}",
                                timeout=8,
                            )
                        )
                        cat_items = cat_data.get("items") or []
                        if cat_items:
                            category_name = (cat_items[0].get("snippet") or {}).get(
                                "title"
                            ) or ""
                    except Exception:
                        pass

                # Fetch top comments (non-fatal)
                top_comments = []
                comments_disabled = False
                try:
                    cm_params = urllib.parse.urlencode(
                        {
                            "part": "snippet",
                            "videoId": video_id,
                            "order": "relevance",
                            "maxResults": YT_COMMENTS_MAX_RESULTS,
                            "textFormat": "plainText",
                            "key": api_key,
                        }
                    )
                    cm_data = json.loads(
                        self._fetch_url_text(
                            f"https://www.googleapis.com/youtube/v3/commentThreads?{cm_params}",
                            timeout=10,
                        )
                    )
                    for c_item in cm_data.get("items") or []:
                        top_snip = (
                            (c_item.get("snippet") or {}).get("topLevelComment") or {}
                        ).get("snippet") or {}
                        top_comments.append(
                            {
                                "author": top_snip.get("authorDisplayName") or "User",
                                "authorAvatar": top_snip.get("authorProfileImageUrl")
                                or "",
                                "authorChannelUrl": top_snip.get("authorChannelUrl")
                                or "",
                                "text": top_snip.get("textDisplay") or "",
                                "likeCount": top_snip.get("likeCount") or 0,
                                "publishedAt": top_snip.get("publishedAt") or "",
                                "replyCount": (c_item.get("snippet") or {}).get(
                                    "totalReplyCount"
                                )
                                or 0,
                            }
                        )
                except urllib.error.HTTPError as ce:
                    if ce.code == 403:
                        comments_disabled = True
                except Exception:
                    pass

                # Fetch recent uploads from channel (non-fatal)
                recent_videos = []
                if uploads_playlist_id:
                    try:
                        pl_params = urllib.parse.urlencode(
                            {
                                "part": "snippet,contentDetails",
                                "playlistId": uploads_playlist_id,
                                "maxResults": YT_RECENT_VIDEOS_MAX_RESULTS + 1,
                                "key": api_key,
                            }
                        )
                        pl_data = json.loads(
                            self._fetch_url_text(
                                f"https://www.googleapis.com/youtube/v3/playlistItems?{pl_params}",
                                timeout=10,
                            )
                        )
                        for p_item in pl_data.get("items") or []:
                            p_snip = p_item.get("snippet") or {}
                            p_vid_id = (
                                (p_item.get("contentDetails") or {}).get("videoId")
                                or (p_snip.get("resourceId") or {}).get("videoId")
                                or ""
                            )
                            if not p_vid_id or p_vid_id == video_id:
                                continue
                            p_thumbs = p_snip.get("thumbnails") or {}
                            recent_videos.append(
                                {
                                    "id": p_vid_id,
                                    "title": p_snip.get("title") or "",
                                    "publishedAt": p_snip.get("publishedAt") or "",
                                    "thumbnail": (
                                        p_thumbs.get("medium")
                                        or p_thumbs.get("high")
                                        or p_thumbs.get("default")
                                        or {}
                                    ).get("url", ""),
                                    "url": f"https://www.youtube.com/watch?v={p_vid_id}",
                                }
                            )
                            if len(recent_videos) >= YT_RECENT_VIDEOS_MAX_RESULTS:
                                break
                    except Exception:
                        pass

                ryd = self._fetch_ryd_dislikes(video_id)

                self.send_json_response(
                    {
                        "success": True,
                        "source": "youtube_api_v3",
                        "video": {
                            "id": video_id,
                            "title": snippet.get("title") or "",
                            "description": snippet.get("description") or "",
                            "publishedAt": snippet.get("publishedAt") or "",
                            "channelId": snippet.get("channelId") or "",
                            "channelTitle": snippet.get("channelTitle") or "",
                            "categoryId": category_id,
                            "categoryName": category_name,
                            "tags": snippet.get("tags") or [],
                            "thumbnails": snippet.get("thumbnails") or {},
                            "defaultLanguage": snippet.get("defaultLanguage") or "",
                            "defaultAudioLanguage": snippet.get("defaultAudioLanguage")
                            or "",
                            "liveBroadcastContent": snippet.get("liveBroadcastContent")
                            or "none",
                            "durationIso": content.get("duration") or "",
                            "durationSeconds": dur["seconds"],
                            "durationFormatted": dur["formatted"],
                            "definition": (content.get("definition") or "").upper(),
                            "caption": content.get("caption") == "true",
                            "licensedContent": bool(content.get("licensedContent")),
                            "dimension": content.get("dimension") or "",
                            "projection": content.get("projection") or "",
                            "contentRating": content.get("contentRating") or {},
                            "viewCount": stats.get("viewCount"),
                            "likeCount": stats.get("likeCount"),
                            "dislikeCount": ryd.get("dislikeCount"),
                            "rydRating": ryd.get("rydRating"),
                            "commentCount": stats.get("commentCount"),
                            "privacyStatus": status.get("privacyStatus") or "",
                            "license": status.get("license") or "",
                            "embeddable": status.get("embeddable"),
                            "publicStatsViewable": status.get("publicStatsViewable"),
                            "madeForKids": status.get("madeForKids"),
                            "topicCategories": topics.get("topicCategories") or [],
                            "recordingDate": recording.get("recordingDate") or "",
                            "recordingLocation": recording.get("locationDescription")
                            or "",
                            "liveStreamingDetails": live_details,
                            "localizationLanguages": sorted(list(localizations.keys())),
                            "watchUrl": watch_url,
                            "embedUrl": embed_url,
                        },
                        "channel": channel_info,
                        "comments": top_comments,
                        "commentsDisabled": comments_disabled,
                        "recentVideos": recent_videos,
                        "raw": item,
                    }
                )
                return

            # Public fallback (oEmbed + watch page player response) when no API key is configured
            oembed_data = {}
            try:
                oembed_url = f"https://www.youtube.com/oembed?url={urllib.parse.quote(watch_url, safe='')}&format=json"
                oembed_data = json.loads(self._fetch_url_text(oembed_url, timeout=10))
            except Exception:
                pass

            player_details = {}
            microformat = {}
            try:
                html_text = self._fetch_url_text(watch_url, timeout=12)
                m = re.search(
                    r"ytInitialPlayerResponse\s*=\s*(\{.*?\});\s*(?:var|const|let|<\/script>)",
                    html_text,
                    re.DOTALL,
                )
                if m:
                    pr = json.loads(m.group(1))
                    player_details = pr.get("videoDetails") or {}
                    microformat = (pr.get("microformat") or {}).get(
                        "playerMicroformatRenderer"
                    ) or {}
            except Exception:
                pass

            if not oembed_data and not player_details:
                self.send_json_response(
                    {
                        "success": False,
                        "error": "Could not fetch video metadata. Please add a YouTube Data API v3 key or verify the video URL is public.",
                    },
                    502,
                )
                return

            length_sec = (
                player_details.get("lengthSeconds")
                or microformat.get("lengthSeconds")
                or 0
            )
            thumbs = {
                "maxres": {
                    "url": f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg",
                    "width": 1280,
                    "height": 720,
                },
                "standard": {
                    "url": f"https://i.ytimg.com/vi/{video_id}/sddefault.jpg",
                    "width": 640,
                    "height": 480,
                },
                "high": {
                    "url": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
                    "width": 480,
                    "height": 360,
                },
                "medium": {
                    "url": f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg",
                    "width": 320,
                    "height": 180,
                },
            }
            ch_id = (
                player_details.get("channelId")
                or microformat.get("externalChannelId")
                or ""
            )
            ch_name = (
                player_details.get("author") or oembed_data.get("author_name") or ""
            )

            self.send_json_response(
                {
                    "success": True,
                    "source": "public_fallback",
                    "notice": "Fetched using public YouTube metadata. Add a YouTube Data API v3 key above for official API stats (likes, comments, channel subscribers, audio language, etc.).",
                    "video": {
                        "id": video_id,
                        "title": player_details.get("title")
                        or oembed_data.get("title")
                        or "",
                        "description": player_details.get("shortDescription")
                        or (microformat.get("description") or {}).get("simpleText")
                        or "",
                        "publishedAt": microformat.get("publishDate")
                        or microformat.get("uploadDate")
                        or "",
                        "channelId": ch_id,
                        "channelTitle": ch_name,
                        "categoryId": "",
                        "categoryName": microformat.get("category") or "",
                        "tags": player_details.get("keywords") or [],
                        "thumbnails": thumbs,
                        "defaultLanguage": "",
                        "defaultAudioLanguage": "",
                        "liveBroadcastContent": "live"
                        if player_details.get("isLiveContent")
                        else "none",
                        "durationIso": "",
                        "durationSeconds": int(float(length_sec or 0)),
                        "durationFormatted": self._format_seconds_duration(length_sec),
                        "definition": "",
                        "caption": False,
                        "licensedContent": False,
                        "dimension": "",
                        "projection": "",
                        "viewCount": player_details.get("viewCount"),
                        "likeCount": None,
                        "commentCount": None,
                        "privacyStatus": "unlisted"
                        if microformat.get("isUnlisted")
                        else "public",
                        "license": "",
                        "embeddable": True,
                        "publicStatsViewable": True,
                        "madeForKids": microformat.get("isFamilySafe") is False,
                        "topicCategories": [],
                        "watchUrl": watch_url,
                        "embedUrl": embed_url,
                    },
                    "channel": {
                        "id": ch_id,
                        "title": ch_name,
                        "url": oembed_data.get("author_url")
                        or (
                            f"https://www.youtube.com/channel/{ch_id}" if ch_id else ""
                        ),
                    },
                    "raw": {
                        "oembed": oembed_data,
                        "videoDetails": player_details,
                        "microformat": microformat,
                    },
                }
            )
        except Exception as e:
            print(f"[YT Info Error] {e}")
            self.send_json_response({"success": False, "error": str(e)}, 500)


def _parse_bool_prop(val, default=True):
    if val is None or val == "":
        return default
    return str(val).strip().lower() in ("1", "true", "yes", "on")


def load_configuration(cli_args=None):
    """
    Resolves host, port, and app configurables using precedence:
    1. CLI arguments (-p, --port, or positional port)
    2. Environment variables (PORT, PANDA_PORT, HOST)
    3. panda.properties (user directory first, then bundled fallback)
    4. config.json (legacy/runtime fallback)
    5. Default: host 127.0.0.1, port 6700
    """
    global CURRENT_HOST, CURRENT_PORT, MAX_BACKUP_FILES, FALLBACK_PORTS
    global \
        YT_COMMENTS_MAX_RESULTS, \
        YT_RECENT_VIDEOS_MAX_RESULTS, \
        YT_RYD_TIMEOUT_SECONDS, \
        PROP_YOUTUBE_API_KEY

    host = CURRENT_HOST
    port = CURRENT_PORT
    auto_open = True
    config_source = "panda.properties"

    # 1a. Legacy/runtime config.json fallback
    target_config = (
        CONFIG_FILE if CONFIG_FILE.exists() else (BUNDLE_DIR / "config.json")
    )
    if target_config.exists():
        try:
            with open(target_config, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if isinstance(cfg, dict):
                if "port" in cfg and isinstance(cfg["port"], (int, str)):
                    port = int(cfg["port"])
                    config_source = f"config.json ({target_config.name})"
                if "host" in cfg and isinstance(cfg["host"], str):
                    host = cfg["host"]
                if "auto_open_browser" in cfg:
                    auto_open = bool(cfg["auto_open_browser"])
                if "max_backup_files" in cfg and isinstance(
                    cfg["max_backup_files"], (int, str)
                ):
                    MAX_BACKUP_FILES = max(1, int(cfg["max_backup_files"]))
        except Exception as e:
            print(f"[Config Warning] Could not parse config.json: {e}")

    # 1b. panda.properties (preferred user-editable configurables file)
    target_props = (
        PROPERTIES_FILE
        if PROPERTIES_FILE.exists()
        else (BUNDLE_DIR / "panda.properties")
    )
    if target_props.exists():
        props = load_properties_file(target_props)
        if props:
            if props.get("server.port"):
                try:
                    port = int(props["server.port"])
                    config_source = f"panda.properties ({target_props.name})"
                except ValueError:
                    pass
            if props.get("server.host"):
                host = props["server.host"]
            if "server.auto_open_browser" in props:
                auto_open = _parse_bool_prop(
                    props["server.auto_open_browser"], auto_open
                )
            if props.get("server.fallback_ports"):
                parsed_fallbacks = []
                for p in props["server.fallback_ports"].split(","):
                    p = p.strip()
                    if p:
                        try:
                            parsed_fallbacks.append(int(p))
                        except ValueError:
                            pass
                if parsed_fallbacks:
                    FALLBACK_PORTS = parsed_fallbacks
            if props.get("storage.max_backup_files"):
                try:
                    MAX_BACKUP_FILES = max(1, int(props["storage.max_backup_files"]))
                except ValueError:
                    pass
            if (
                props.get("youtube.api_key") is not None
                and props.get("youtube.api_key", "").strip()
            ):
                PROP_YOUTUBE_API_KEY = props.get("youtube.api_key", "").strip()
            if props.get("youtube.comments_max_results"):
                try:
                    YT_COMMENTS_MAX_RESULTS = max(
                        1, min(50, int(props["youtube.comments_max_results"]))
                    )
                except ValueError:
                    pass
            if props.get("youtube.recent_videos_max_results"):
                try:
                    YT_RECENT_VIDEOS_MAX_RESULTS = max(
                        1, min(20, int(props["youtube.recent_videos_max_results"]))
                    )
                except ValueError:
                    pass
            if props.get("youtube.ryd_timeout_seconds"):
                try:
                    YT_RYD_TIMEOUT_SECONDS = max(
                        2, min(30, int(props["youtube.ryd_timeout_seconds"]))
                    )
                except ValueError:
                    pass

    # 2. Check environment variables
    env_port = os.environ.get("PORT") or os.environ.get("PANDA_PORT")
    if env_port:
        try:
            port = int(env_port)
            config_source = f"environment variable (PORT={env_port})"
        except ValueError:
            pass

    env_host = os.environ.get("HOST") or os.environ.get("PANDA_HOST")
    if env_host:
        host = env_host

    # 3. Check CLI arguments
    import argparse

    parser = argparse.ArgumentParser(description="Panda Studio Local Server")
    parser.add_argument("port_pos", nargs="?", type=int, help="Port number (e.g. 6700)")
    parser.add_argument("-p", "--port", type=int, help="Port number (e.g. 6700)")
    parser.add_argument(
        "-H", "--host", type=str, help="Host address (default: 127.0.0.1)"
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open browser on startup",
    )

    parsed, _ = parser.parse_known_args(cli_args)
    cli_port = parsed.port or parsed.port_pos
    if cli_port:
        port = cli_port
        config_source = f"command-line argument (--port {port})"

    if parsed.host:
        host = parsed.host

    if parsed.no_browser:
        auto_open = False

    CURRENT_HOST = host
    CURRENT_PORT = port

    return host, port, auto_open, config_source


def main():
    global CURRENT_PORT
    host, port, auto_open, source = load_configuration()

    candidate_ports = [port] + [p for p in FALLBACK_PORTS if p != port]
    server = None
    last_err = None
    for cand in candidate_ports:
        try:
            server = ThreadingHTTPServer((host, cand), LocalLibraryHandler)
            break
        except (PermissionError, OSError) as err:
            last_err = err
            continue

    if server is None:
        raise last_err

    actual_port = server.server_address[1]
    CURRENT_PORT = actual_port

    print()
    print("=" * 60)
    print(" 🐼 Panda Studio - Content Creation Platform")
    print("=" * 60)
    print(f" Directory  : {BASE_DIR}")
    print(f" Backups    : {BACKUP_DIR}")
    print(f" Logs       : {LOGS_DIR}")
    if actual_port != port:
        print(
            f" Port Notice: {port} unavailable (Windows reserved/in use) -> using {actual_port}"
        )
    print(f" Port Source: {source}")
    print(f" Local URL  : http://localhost:{actual_port}")
    print(f" Network    : http://{host}:{actual_port}")
    print("=" * 60)
    print(" Press Ctrl+C in this terminal window to stop.")
    print("=" * 60)
    print()

    if auto_open:
        threading.Timer(
            0.8, lambda: webbrowser.open(f"http://localhost:{actual_port}")
        ).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server gracefully...")
        server.server_close()
        sys.exit(0)


if __name__ == "__main__":
    main()
