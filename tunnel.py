"""
"Share online" – runs a Cloudflare quick tunnel so people outside your home
can open the app at a public https://….trycloudflare.com address.

No router setup or account needed. The address changes every time sharing is
started. cloudflared is looked for next to the app, then on PATH; if missing,
it can be downloaded from Cloudflare's official GitHub release.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.I)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _asset_name() -> str:
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "amd64"
    if os.name == "nt":
        return f"cloudflared-windows-{arch}.exe"
    return f"cloudflared-linux-{arch}"


DOWNLOAD_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/" + _asset_name()
EXE_NAME = "cloudflared.exe" if os.name == "nt" else "cloudflared"


class Tunnel:
    def __init__(self, port: int, home: Path):
        self.port = port
        self.home = home
        self.proc: subprocess.Popen | None = None
        self.url: str | None = None
        self.status = "Not sharing"
        self.state = "off"            # off | starting | on | error
        self._lock = threading.Lock()

    # ------------------------------------------------------------ locating
    def _dirs(self) -> list[Path]:
        dirs = [self.home / "cloudflared", self.home]
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
        dirs.append(Path(base) / "RingtoneStudio")
        return dirs

    def find_exe(self) -> str | None:
        for d in self._dirs():
            if (d / EXE_NAME).is_file():
                return str(d / EXE_NAME)
        return shutil.which("cloudflared")

    def download(self, progress=None) -> str:
        """Download cloudflared into the first writable folder. Returns its path."""
        last_err = None
        for d in self._dirs():
            try:
                d.mkdir(parents=True, exist_ok=True)
                dst = d / EXE_NAME
                tmp = d / (EXE_NAME + ".part")
                with urllib.request.urlopen(DOWNLOAD_URL, timeout=60) as r, open(tmp, "wb") as f:
                    total = int(r.headers.get("Content-Length") or 0)
                    got = 0
                    while chunk := r.read(1 << 16):
                        f.write(chunk)
                        got += len(chunk)
                        if progress and total:
                            progress(got / total)
                tmp.replace(dst)
                if os.name != "nt":
                    dst.chmod(0o755)
                return str(dst)
            except PermissionError as e:
                last_err = e
                continue
        raise RuntimeError(f"Could not save cloudflared ({last_err})")

    # ------------------------------------------------------------ running
    def start(self, on_change=None) -> None:
        exe = self.find_exe()
        if not exe:
            raise FileNotFoundError("cloudflared not found")
        with self._lock:
            if self.proc and self.proc.poll() is None:
                return
            self.url, self.state, self.status = None, "starting", "Starting secure tunnel…"
            self.proc = subprocess.Popen(
                [exe, "tunnel", "--no-autoupdate", "--url", f"http://localhost:{self.port}"],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        threading.Thread(target=self._read, args=(self.proc, on_change), daemon=True).start()
        if on_change:
            on_change()

    def _read(self, proc: subprocess.Popen, on_change):
        tail: list[str] = []
        for line in proc.stdout:  # type: ignore[union-attr]
            print("[tunnel]", line.rstrip())
            tail = (tail + [line.strip()])[-5:]
            m = URL_RE.search(line)
            if m and not self.url:
                self.url, self.state = m.group(0), "on"
                self.status = "Sharing – anyone with this link can open the app"
                if on_change:
                    on_change()
        # process ended
        if proc is self.proc and self.state != "off":
            self.state = "error"
            msg = next((t for t in reversed(tail) if "ERR" in t or "error" in t.lower()), "")
            self.status = "Tunnel stopped. " + (msg[-120:] if msg else "Check your internet and try again.")
            self.url = None
            if on_change:
                on_change()

    def stop(self) -> None:
        with self._lock:
            self.state, self.status, self.url = "off", "Not sharing", None
            p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
