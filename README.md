# Ringtone Studio

A web app (works on Windows PCs and on phones) that turns a YouTube link or an audio file into a ringtone for **iPhone (.m4r)** or **Android (.mp3)**.

1. Choose your phone: iPhone or Android
2. Paste a YouTube link (or upload a file) and press **Make my ringtone**
3. The app suggests the chorus automatically. Pick one of 3 suggestions or drag the handles to cut it yourself.
4. Press **Confirm**, then **Download** or **Share** (the phone share sheet on mobile)

## Portable version (no install needed)

On a PC where the app already runs (Python + FFmpeg installed), double-click **`build-portable.bat`**. It takes about 2–4 minutes and creates:

- `dist\Ringtone Studio\Ringtone Studio.exe` (FFmpeg is included)
- `RingtoneStudio-Portable.zip` (about 60–120 MB, depending on your FFmpeg build)

Copy the folder or the zip to any Windows 10/11 PC or USB drive and double-click **Ringtone Studio.exe**. A small window shows the PC and phone addresses, and the browser opens by itself. Close the window to quit. Temp files go to the Windows temp folder, and errors are written to `ringtone-studio.log` next to the exe.

> YouTube changes often. If links stop working, run `build-portable.bat` again to bundle the newest yt-dlp.

## Share online (let people outside your home use it)

In the portable app's small window, click **Start sharing**. You get a public `https://….trycloudflare.com` link that anyone can open from anywhere. You don't need router settings, an account or a domain.

- It uses Cloudflare's free quick tunnel (`cloudflared`). If it isn't bundled or installed, the app offers to download it the first time (about 60 MB). You can also install it yourself with `winget install Cloudflare.cloudflared` before running `build-portable.bat`, and it will be bundled.
- **The link changes every time you start sharing.** For a permanent address you need your own domain on Cloudflare and a named tunnel.
- Tick **Require a password for visitors** to keep it private. Visitors sign in with any username plus your password. You, on this PC, are never asked.
- At most 2 heavy jobs (download/convert) run at once, so the PC stays responsive. Change this with the `RS_MAX_JOBS` environment variable.
- Your PC must stay on and awake while sharing. Set Windows Sleep to *Never*.
- Console mode: `RS_NOGUI=1 RS_SHARE=1 RS_PASSWORD=secret python launcher.py`

## Run it on Windows (developer mode)

1. Install **Python 3.10+** from python.org (tick "Add to PATH").
2. Install **FFmpeg**: `winget install Gyan.FFmpeg` (then reopen the terminal).
3. Double-click `start-windows.bat`.
4. Open <http://localhost:8000> on this PC. On a phone on the same Wi-Fi, open `http://<your-PC-IP>:8000`.

Manual run:
```bash
python -m venv .venv && .venv\Scripts\activate      # (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```

Docker: `docker build -t ringtone-studio . && docker run -p 8000:8000 ringtone-studio`

> Keep yt-dlp up to date (`pip install -U yt-dlp`). YouTube changes often, and an old version stops working.

## How it works

| Part | File | What it does |
|---|---|---|
| Frontend | `static/index.html` | Single page with no build step. Pick OS → link/upload → waveform editor (touch + mouse) → download/share (Web Share API) |
| API | `app.py` (FastAPI) | `/api/fetch` (YouTube via yt-dlp), `/api/upload`, `/api/audio/{id}`, `/api/export` |
| "AI" cut | `chorus.py` (numpy) | Finds the chorus (see below) |
| Encoding | ffmpeg | iOS: AAC 256k in an iPod/MP4 container → `.m4r`. Android: MP3 256k. Fade in/out and loudness normalisation (-14 LUFS) so it sounds loud on phone speakers |

**Chorus detection.** The song is split into 0.5 s windows. Each window gets a pitch-class (chroma) fingerprint and a loudness value. A self-similarity matrix then shows which passages repeat. Every possible start point is scored on:
- how strongly the segment repeats elsewhere in the song (choruses repeat)
- loudness/energy
- whether the first ~10 s are strong, so the ringtone starts on a hook
- whether a new section starts there (novelty), so it doesn't begin mid-phrase

The start is then snapped to the nearest beat/onset. The 3 best non-overlapping segments are returned. A 5-minute song takes about 1–2 s.

## Platform rules (edit `PLATFORMS` in `app.py`)
| | Format | Recommended | Max |
|---|---|---|---|
| iPhone | .m4r (AAC) | 30 s | 40 s (iOS limit) |
| Android | .mp3 | 30 s | 60 s (app limit; Android itself has none) |

## Before going public
- **Legal:** Downloading audio from YouTube goes against YouTube's Terms of Service, and most music is copyrighted. Using this for your own personal ringtones is low risk. A **public** service is a different matter: you could get DMCA notices, and hosting providers may suspend you. Consider making file upload the main path, or limiting it to music you have rights to.
- Add rate limiting (e.g. `slowapi`) and put the app behind HTTPS (Caddy/Nginx). The Web Share API and clipboard paste need HTTPS on phones.
- Temp files in `jobs/` are deleted automatically after 1 hour.
- Datacenter IPs are often blocked by YouTube ("Sign in to confirm you're not a bot"). yt-dlp supports cookies/proxies if you hit this.

## Ideas for v2
- A "Both phones" button that exports .m4r + .mp3 together in a zip
- Fade-length sliders, a zoomed waveform for fine trimming
- Swap `chorus.py` for an ML model (e.g. `allin1` structure analysis) if you want better accuracy on complex songs
