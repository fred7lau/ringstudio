"""
Build the portable Windows version of Ringtone Studio.

Run on the Windows PC that already runs the app (Python + FFmpeg installed):
    double-click  build-portable.bat
Result:
    dist\\Ringtone Studio\\Ringtone Studio.exe   (+ ffmpeg inside)
    RingtoneStudio-Portable.zip                (copy to any Windows PC / USB)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import venv
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
NAME = "Ringtone Studio"
ENV = ROOT / ".buildenv"
DIST = ROOT / "dist" / NAME
ZIP = ROOT / "RingtoneStudio-Portable.zip"
WIN = os.name == "nt"


def step(msg):
    print(f"\n=== {msg} ===", flush=True)


def run(*cmd):
    print(">", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT)


def find_ffmpeg() -> Path:
    exe = shutil.which("ffmpeg")
    if not exe:
        sys.exit("\nERROR: ffmpeg not found. Install it with:  winget install Gyan.FFmpeg\n"
                 "then open a NEW window and run this again.")
    real = Path(os.path.realpath(exe))
    # winget puts a link in ...\WinGet\Links – follow it to the real file
    return real


def main():
    step("1/5  Checking FFmpeg")
    ff = find_ffmpeg()
    print("Found:", ff)

    step("2/5  Creating build environment (first time takes 1-2 min)")
    py = ENV / ("Scripts/python.exe" if WIN else "bin/python")
    if not py.exists():
        venv.create(ENV, with_pip=True)
    run(py, "-m", "pip", "install", "-q", "--upgrade", "pip")
    run(py, "-m", "pip", "install", "-q", "-r", "requirements.txt", "pyinstaller>=6.0")

    step("3/5  Building Ringtone Studio.exe")
    sep = ";" if WIN else ":"
    run(py, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
        "--windowed" if WIN else "--console",
        "--name", NAME,
        "--icon", "icon.ico",
        "--add-data", f"static{sep}static",
        "--add-data", f"icon.ico{sep}.",
        "--hidden-import", "app", "--hidden-import", "chorus", "--hidden-import", "tunnel",
        "--collect-submodules", "uvicorn",
        "--collect-all", "yt_dlp",
        "--exclude-module", "matplotlib", "--exclude-module", "PIL",
        "launcher.py")

    step("4/5  Adding FFmpeg")
    dst = DIST / "ffmpeg"
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ff, dst / ff.name)
    # shared builds need their DLLs next to ffmpeg.exe
    for dll in ff.parent.glob("*.dll"):
        shutil.copy2(dll, dst / dll.name)
    # "Share online": bundle cloudflared if it's installed on this PC
    cf = shutil.which("cloudflared")
    if cf:
        (DIST / "cloudflared").mkdir(exist_ok=True)
        shutil.copy2(os.path.realpath(cf), DIST / "cloudflared" / Path(cf).name)
        print("Bundled cloudflared for Share online")
    else:
        print("cloudflared not installed - the app will offer to download it on first Share")
    (DIST / "READ ME.txt").write_text(
        "Ringtone Studio (portable)\r\n"
        "==========================\r\n\r\n"
        "1. Double-click  'Ringtone Studio.exe'\r\n"
        "2. Your browser opens the app. Use the address shown in the small window\r\n"
        "   to open it on your phone (same Wi-Fi). Allow it if Windows Firewall asks.\r\n"
        "3. Share online: click 'Start sharing' to get a public https link anyone\r\n"
        "   can open (your PC must stay on). Tick 'Require a password' to limit access.\r\n"
        "4. Close the small window to quit.\r\n\r\n"
        "Nothing is installed. You can copy this whole folder to another PC or a USB drive.\r\n"
        "Keep the 'ffmpeg' and '_internal' folders next to the .exe.\r\n"
        "If YouTube links stop working, rebuild with the latest yt-dlp (build-portable.bat).\r\n"
        "Problems? See ringtone-studio.log in this folder.\r\n", encoding="utf-8")

    step("5/5  Creating zip")
    if ZIP.exists():
        ZIP.unlink()
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in DIST.rglob("*"):
            if f.is_file() and f.suffix != ".log":
                z.write(f, Path(NAME) / f.relative_to(DIST))

    size = ZIP.stat().st_size / 1e6
    print(f"\nDONE!\n  Folder: {DIST}\n  Zip:    {ZIP}  ({size:.0f} MB)\n")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        sys.exit(f"\nBuild step failed (exit code {e.returncode}). Scroll up for the error.")
