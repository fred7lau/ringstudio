"""
Ringtone Studio – backend
Run:  uvicorn app:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import base64
import re
import secrets
import threading
import shutil
import subprocess
import time
import traceback
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import chorus

import os
import sys
import tempfile

# When packaged with PyInstaller, bundled files live in sys._MEIPASS.
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
# Temp work files go to the system temp folder, so the portable folder stays clean
JOBS = Path(os.environ.get("RS_JOBS_DIR") or Path(tempfile.gettempdir()) / "RingtoneStudio")
JOBS.mkdir(parents=True, exist_ok=True)

MAX_SOURCE_SEC = 15 * 60          # refuse songs/videos longer than 15 min
JOB_TTL_SEC = 60 * 60             # delete temp files after 1 hour

# Ringtone rules per platform
PLATFORMS = {
    "ios":     {"recommended": 30, "max": 40, "ext": "m4r", "mime": "audio/x-m4r"},
    "android": {"recommended": 30, "max": 60, "ext": "mp3", "mime": "audio/mpeg"},
}

YT_RE = re.compile(
    r"^(https?://)?(www\.|m\.|music\.)?(youtube\.com/(watch\?v=|shorts/|live/)|youtu\.be/)[\w\-]{6,}",
    re.I,
)

app = FastAPI(title="Ringtone Studio")

# ---------------------------------------------------------------- sharing
# Optional password for visitors who come through the internet tunnel or the
# LAN. The person sitting at this PC (localhost, no tunnel) is never asked.
_PASSWORD: dict[str, str | None] = {"value": None}
# Heavy jobs (download / convert / analyse) running at the same time
_JOB_SLOTS = threading.BoundedSemaphore(int(os.environ.get("RS_MAX_JOBS", "2")))


def set_password(pw: str | None) -> None:
    _PASSWORD["value"] = (pw or "").strip() or None


def _is_remote(request: Request) -> bool:
    if request.headers.get("cf-connecting-ip"):        # came through Cloudflare tunnel
        return True
    host = request.client.host if request.client else ""
    return host not in ("127.0.0.1", "::1", "localhost")


@app.middleware("http")
async def password_gate(request: Request, call_next):
    pw = _PASSWORD["value"]
    if pw and _is_remote(request):
        ok = False
        auth = request.headers.get("authorization", "")
        if auth.startswith("Basic "):
            try:
                _, _, given = base64.b64decode(auth[6:]).decode("utf-8").partition(":")
                ok = secrets.compare_digest(given.encode(), pw.encode())
            except Exception:  # noqa: BLE001
                ok = False
        if not ok:
            return Response("Password required", status_code=401,
                            headers={"WWW-Authenticate": 'Basic realm="Ringtone Studio", charset="UTF-8"'})
    return await call_next(request)


class _Slot:
    """Limit simultaneous heavy jobs so a busy PC stays responsive."""
    def __enter__(self):
        if not _JOB_SLOTS.acquire(timeout=60):
            raise HTTPException(503, "The app is busy right now – please try again in a minute")
    def __exit__(self, *a):
        _JOB_SLOTS.release()

for tool in ("ffmpeg",):
    if not shutil.which(tool):
        print(f"\n*** WARNING: {tool} not found. Install it (winget install Gyan.FFmpeg), "
              f"then CLOSE this window and run start-windows.bat again. ***\n")


@app.exception_handler(Exception)
async def show_errors(request: Request, exc: Exception):
    """Send the real reason to the browser instead of a bare 500."""
    traceback.print_exc()
    msg = f"{type(exc).__name__}: {exc}"
    if isinstance(exc, FileNotFoundError) and "ffmpeg" in str(exc).lower() or (
            isinstance(exc, FileNotFoundError) and not shutil.which("ffmpeg")):
        msg = ("FFmpeg is not installed or not found. Run 'winget install Gyan.FFmpeg', "
               "then close the server window and run start-windows.bat again.")
    return JSONResponse(status_code=500, content={"detail": msg[:400]})


# ---------------------------------------------------------------- helpers
def cleanup_old_jobs() -> None:
    now = time.time()
    for d in JOBS.iterdir():
        if d.is_dir() and now - d.stat().st_mtime > JOB_TTL_SEC:
            shutil.rmtree(d, ignore_errors=True)


def job_dir(job_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        raise HTTPException(400, "Invalid job id")
    d = JOBS / job_id
    if not d.exists():
        raise HTTPException(404, "This session expired – please load the song again")
    return d


NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # no flashing consoles on Windows


def probe_duration(path: Path) -> float:
    """Read duration from ffmpeg's header output (no ffprobe needed)."""
    out = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path)],
                         capture_output=True, text=True, errors="replace",
                         creationflags=NO_WINDOW)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", out.stderr)
    if not m:
        raise HTTPException(400, "Could not read that audio file")
    h, mi, se = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(se)


def to_preview_mp3(src: Path, dst: Path) -> None:
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn",
                        "-ac", "2", "-ar", "44100", "-b:a", "192k", str(dst)],
                       capture_output=True, text=True, errors="replace",
                       creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise HTTPException(400, "Could not convert audio: " + r.stderr[-300:])


def analyse(job: Path, title: str, platform: str) -> dict:
    src = job / "source.mp3"
    dur = probe_duration(src)
    if dur > MAX_SOURCE_SEC:
        raise HTTPException(400, "Audio is longer than 15 minutes")
    by_len: dict[int, dict] = {}
    for cfg in PLATFORMS.values():
        if cfg["recommended"] not in by_len:
            by_len[cfg["recommended"]] = chorus.find_best_segments(str(src), cfg["recommended"])
    rec = {p: by_len[cfg["recommended"]] for p, cfg in PLATFORMS.items()}
    (job / "title.txt").write_text(title, encoding="utf-8")
    return {
        "id": job.name,
        "title": title,
        "duration": round(dur, 2),
        "audio_url": f"/api/audio/{job.name}",
        "peaks": chorus.waveform_peaks(str(src)),
        "platforms": PLATFORMS,
        "suggestions": {p: r["suggestions"] for p, r in rec.items()},
        "selected_platform": platform,
    }


def safe_name(s: str) -> str:
    s = re.sub(r"[^\w\s\-]", "", s, flags=re.UNICODE).strip()
    return re.sub(r"\s+", " ", s)[:60] or "ringtone"


# ---------------------------------------------------------------- API
class FetchReq(BaseModel):
    url: str
    platform: str = "ios"


@app.post("/api/fetch")
def fetch_youtube(req: FetchReq):
    with _Slot():
        return _fetch_youtube(req)


def _fetch_youtube(req: FetchReq):
    cleanup_old_jobs()
    url = req.url.strip()
    if not YT_RE.match(url):
        raise HTTPException(400, "Please paste a valid YouTube link")

    import yt_dlp  # imported lazily so the app starts without it

    job = JOBS / uuid.uuid4().hex
    job.mkdir()
    opts = {
        "format": "bestaudio/best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "outtmpl": str(job / "download.%(ext)s"),
        "max_filesize": 200 * 1024 * 1024,
        "match_filter": yt_dlp.utils.match_filter_func(f"duration <= {MAX_SOURCE_SEC}"),
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as e:  # noqa: BLE001
        shutil.rmtree(job, ignore_errors=True)
        raise HTTPException(400, f"Could not get audio from that link ({str(e)[:160]})")

    files = list(job.glob("download.*"))
    if not files:
        shutil.rmtree(job, ignore_errors=True)
        raise HTTPException(400, "Video is unavailable or longer than 15 minutes")
    to_preview_mp3(files[0], job / "source.mp3")
    files[0].unlink(missing_ok=True)
    return analyse(job, info.get("title") or "ringtone", req.platform)


@app.post("/api/upload")
async def upload(file: UploadFile = File(...), platform: str = "ios"):
    cleanup_old_jobs()
    job = JOBS / uuid.uuid4().hex
    job.mkdir()
    raw = job / ("upload" + Path(file.filename or "x").suffix[:8])
    size = 0
    with raw.open("wb") as f:
        while chunk := await file.read(1 << 20):
            size += len(chunk)
            if size > 200 * 1024 * 1024:
                shutil.rmtree(job, ignore_errors=True)
                raise HTTPException(400, "File is larger than 200 MB")
            f.write(chunk)
    def work():
        with _Slot():
            to_preview_mp3(raw, job / "source.mp3")
            raw.unlink(missing_ok=True)
            return analyse(job, Path(file.filename or "ringtone").stem, platform)
    return await run_in_threadpool(work)


@app.get("/api/audio/{job_id}")
def get_audio(job_id: str):
    return FileResponse(job_dir(job_id) / "source.mp3", media_type="audio/mpeg")


class ExportReq(BaseModel):
    id: str
    platform: str
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    fade_in: float = Field(1.0, ge=0, le=10)    # seconds, 0 = off
    fade_out: float = Field(2.0, ge=0, le=10)


@app.post("/api/export")
def export(req: ExportReq):
    with _Slot():
        return _export(req)


def _export(req: ExportReq):
    job = job_dir(req.id)
    cfg = PLATFORMS.get(req.platform)
    if not cfg:
        raise HTTPException(400, "Unknown platform")
    src = job / "source.mp3"
    total = probe_duration(src)
    start = max(0.0, min(req.start, total))
    end = min(req.end, total)
    length = end - start
    if length < 1:
        raise HTTPException(400, "Ringtone must be at least 1 second")
    if length > cfg["max"] + 0.05:
        raise HTTPException(400, f"{req.platform} ringtones can be at most {cfg['max']} s")

    filters = []
    fi, fo = min(req.fade_in, length / 2), min(req.fade_out, length / 2)
    if fi > 0:
        filters.append(f"afade=t=in:st=0:d={fi:.2f}")
    if fo > 0:
        filters.append(f"afade=t=out:st={length - fo:.2f}:d={fo:.2f}")
    filters.append("loudnorm=I=-14:TP=-1.0:LRA=11")   # loud & clear on phone speakers

    title = safe_name((job / "title.txt").read_text(encoding="utf-8"))
    out = job / f"{title}.{cfg['ext']}"
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{length:.3f}",
           "-i", str(src), "-vn", "-af", ",".join(filters), "-ar", "44100"]
    if req.platform == "ios":
        cmd += ["-c:a", "aac", "-b:a", "256k", "-f", "ipod", str(out)]  # .m4r = AAC in MP4/iPod container
    else:
        cmd += ["-c:a", "libmp3lame", "-b:a", "256k", "-id3v2_version", "3",
                "-metadata", f"title={title}", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                       creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise HTTPException(500, "Export failed: " + r.stderr[-300:])
    return FileResponse(out, media_type=cfg["mime"], filename=out.name)


# ---------------------------------------------------------------- frontend
app.mount("/", StaticFiles(directory=BASE / "static", html=True), name="static")
