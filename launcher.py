"""
Ringtone Studio – portable launcher.

Starts the web server, opens the browser and shows a small control window.
Closing the window stops the app. Used as the entry point for the .exe build,
but also works with plain Python:  python launcher.py
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

APP_NAME = "Ringtone Studio"
FROZEN = getattr(sys, "frozen", False)
HOME = Path(sys.executable).parent if FROZEN else Path(__file__).parent

# ---- 1. make the bundled ffmpeg visible (portable folder: ffmpeg\ffmpeg.exe)
for d in (HOME / "ffmpeg", HOME / "ffmpeg" / "bin", HOME):
    if (d / "ffmpeg.exe").exists() or (d / "ffmpeg").is_file():
        os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
        break

# ---- 2. a windowed exe has no console: send output to a log file
LOG = HOME / "ringtone-studio.log"
if sys.stdout is None or sys.stderr is None or FROZEN:
    try:
        log = open(LOG, "a", encoding="utf-8", buffering=1)
    except OSError:                          # read-only location (e.g. CD) -> temp
        import tempfile
        LOG = Path(tempfile.gettempdir()) / "ringtone-studio.log"
        log = open(LOG, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = log
    print(f"\n===== {time.ctime()} =====")


def free_port(preferred: int = 8000) -> int:
    for port in [preferred, *range(8001, 8050)]:
        with socket.socket() as s:
            try:
                s.bind(("0.0.0.0", port))
                return port
            except OSError:
                continue
    with socket.socket() as s:
        s.bind(("0.0.0.0", 0))
        return s.getsockname()[1]


def lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))     # no packet is sent
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


PORT = free_port()
LOCAL_URL = f"http://localhost:{PORT}"
PHONE_URL = f"http://{lan_ip()}:{PORT}"

import uvicorn  # noqa: E402
import app as app_module  # noqa: E402
from app import app  # noqa: E402
from tunnel import Tunnel  # noqa: E402

tunnel = Tunnel(PORT, HOME)

server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=PORT,
                                       log_level="info", log_config=None))


def run_server():
    try:
        server.run()
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()


def wait_ready(timeout=20) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if server.started:
            return True
        time.sleep(0.1)
    return False


def main():
    threading.Thread(target=run_server, daemon=True).start()
    ok = wait_ready()
    if ok and not os.environ.get("RS_NO_BROWSER"):
        webbrowser.open(LOCAL_URL)

    gui = None
    if not os.environ.get("RS_NOGUI"):
        try:
            gui = control_window(ok)
        except Exception as e:  # noqa: BLE001  (no Tk available -> console mode)
            print("GUI unavailable:", e)
    if gui is None:
        print(f"{APP_NAME} running at {LOCAL_URL}  (phone: {PHONE_URL}). Ctrl+C to quit.")
        if os.environ.get("RS_PASSWORD"):
            app_module.set_password(os.environ["RS_PASSWORD"])
        if os.environ.get("RS_SHARE"):
            tunnel.start(on_change=lambda: print("[share]", tunnel.status, tunnel.url or ""))
        try:
            while not server.should_exit:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    tunnel.stop()
    server.should_exit = True


def control_window(ok: bool):
    import tkinter as tk
    from tkinter import messagebox, ttk

    BG, PANEL, FG, MUT, ACC = "#0f1020", "#181a30", "#eef0ff", "#9aa0c8", "#7c5cff"
    root = tk.Tk()
    root.title(APP_NAME)
    root.resizable(False, False)
    root.configure(bg=BG)
    try:
        ico = Path(getattr(sys, "_MEIPASS", HOME)) / "icon.ico"
        if ico.exists():
            root.iconbitmap(str(ico))
    except Exception:  # noqa: BLE001
        pass

    style = ttk.Style(); style.theme_use("clam")
    for name, bg, act, bold in (("A", ACC, "#6a4cf0", True), ("B", "#20233f", "#2c3058", False),
                                ("G", "#0e7a5a", "#0b6a4e", True), ("R", "#7a1e2e", "#661927", True)):
        style.configure(f"{name}.TButton", background=bg, foreground="white" if name != "B" else FG,
                        padding=(10, 7), font=("Segoe UI", 10, "bold" if bold else "normal"), borderwidth=0)
        style.map(f"{name}.TButton", background=[("active", act), ("disabled", "#2a2d4a")],
                  foreground=[("disabled", MUT)])
    style.configure("D.TCheckbutton", background=BG, foreground=FG, font=("Segoe UI", 9))
    style.map("D.TCheckbutton", background=[("active", BG)])

    pad = {"padx": 18}
    lab = lambda parent, text, **kw: tk.Label(parent, text=text, bg=kw.pop("bg", BG), **kw)

    lab(root, "🎵 " + APP_NAME, font=("Segoe UI", 15, "bold"), fg=FG).pack(anchor="w", pady=(16, 2), **pad)
    lab(root, "● Running" if ok else "● Failed to start – see ringtone-studio.log",
        font=("Segoe UI", 10), fg="#34d399" if ok else "#f87171").pack(anchor="w", **pad)

    def url_row(parent, label, url, bg=BG, width=44):
        f = tk.Frame(parent, bg=bg); f.pack(fill="x", pady=(8, 0))
        lab(f, label, font=("Segoe UI", 9), fg=MUT, bg=bg).pack(anchor="w")
        var = tk.StringVar(value=url)
        e = tk.Entry(f, textvariable=var, font=("Consolas", 10), width=width, relief="flat",
                     readonlybackground="#0d0e1c" if bg != BG else PANEL, fg=FG, bd=6, state="readonly")
        e.pack(anchor="w", side="left")
        return var, f

    top = tk.Frame(root, bg=BG); top.pack(fill="x", **pad)
    url_row(top, "On this PC", LOCAL_URL)
    url_row(top, "On your phone (same Wi-Fi)", PHONE_URL)

    # ---------------- Share online ----------------
    box = tk.Frame(root, bg=PANEL, highlightthickness=1, highlightbackground="#2c3058")
    box.pack(fill="x", pady=(16, 0), **pad)
    inner = tk.Frame(box, bg=PANEL); inner.pack(fill="x", padx=14, pady=12)
    lab(inner, "🌐 Share online", font=("Segoe UI", 11, "bold"), fg=FG, bg=PANEL).pack(anchor="w")
    lab(inner, "Let people outside your home use the app – no router setup needed.",
        font=("Segoe UI", 9), fg=MUT, bg=PANEL).pack(anchor="w")

    status_var = tk.StringVar(value="Not sharing")
    status_lbl = lab(inner, "", textvariable=status_var, font=("Segoe UI", 9, "bold"),
                     fg=MUT, bg=PANEL, wraplength=380, justify="left")
    status_lbl.pack(anchor="w", pady=(8, 0))

    link_var, link_row = url_row(inner, "Public link", "", bg=PANEL, width=54)
    link_btns = tk.Frame(inner, bg=PANEL); link_btns.pack(fill="x", pady=(6, 0))

    def copy_link():
        if link_var.get():
            root.clipboard_clear(); root.clipboard_append(link_var.get())
            copy_btn.configure(text="Copied ✓"); root.after(1500, lambda: copy_btn.configure(text="Copy link"))
    copy_btn = ttk.Button(link_btns, text="Copy link", style="A.TButton", command=copy_link)
    open_btn = ttk.Button(link_btns, text="Open", style="B.TButton",
                          command=lambda: link_var.get() and webbrowser.open(link_var.get()))
    copy_btn.pack(side="left"); open_btn.pack(side="left", padx=(8, 0))

    # password
    pw_on = tk.BooleanVar(value=False); pw_var = tk.StringVar()
    pw_row = tk.Frame(inner, bg=PANEL); pw_row.pack(fill="x", pady=(12, 0))
    ttk.Checkbutton(pw_row, text="Require a password for visitors", variable=pw_on,
                    style="D.TCheckbutton").pack(side="left")
    pw_entry = tk.Entry(pw_row, textvariable=pw_var, show="•", width=14, font=("Segoe UI", 10),
                        relief="flat", bg="#0d0e1c", fg=FG, insertbackground=FG, bd=5,
                        disabledbackground="#20233f", disabledforeground=MUT)
    pw_entry.pack(side="left", padx=(8, 0))
    pw_hint = lab(inner, "", font=("Segoe UI", 8), fg=MUT, bg=PANEL, wraplength=380, justify="left")
    pw_hint.pack(anchor="w", pady=(4, 0))

    def apply_pw(*_):
        on = pw_on.get() and pw_var.get().strip()
        app_module.set_password(pw_var.get() if on else None)
        pw_entry.configure(state="normal" if pw_on.get() else "disabled")
        pw_hint.configure(text=("Visitors sign in with any username and this password. "
                                "You on this PC are never asked." if on else
                                "Without a password, anyone who has the link can use the app."))
    pw_on.trace_add("write", apply_pw); pw_var.trace_add("write", apply_pw); apply_pw()

    share_btns = tk.Frame(inner, bg=PANEL); share_btns.pack(fill="x", pady=(12, 0))
    share_btn = ttk.Button(share_btns, text="Start sharing", style="G.TButton")
    stop_btn = ttk.Button(share_btns, text="Stop sharing", style="R.TButton")

    def refresh():
        st = tunnel.state
        status_var.set(tunnel.status)
        status_lbl.configure(fg={"on": "#34d399", "starting": "#fbbf24", "error": "#f87171"}.get(st, MUT))
        link_var.set(tunnel.url or "")
        if tunnel.url:
            link_btns.pack(fill="x", pady=(6, 0), before=pw_row)
            link_row.pack(fill="x", pady=(8, 0), before=link_btns)
        else:
            link_row.pack_forget(); link_btns.pack_forget()
        if st in ("on", "starting"):
            share_btn.pack_forget(); stop_btn.pack(side="left")
        else:
            stop_btn.pack_forget(); share_btn.pack(side="left"); share_btn.state(["!disabled"])

    def safe_refresh():
        root.after(0, refresh)

    def start_sharing():
        share_btn.state(["disabled"])
        if not tunnel.find_exe():
            if not messagebox.askyesno(
                    "Download Cloudflare Tunnel?",
                    "Sharing online uses Cloudflare's free tunnel program (cloudflared, about 60 MB).\n\n"
                    "Download it now from Cloudflare's official GitHub page?", parent=root):
                share_btn.state(["!disabled"]); return
            def dl():
                try:
                    tunnel.download(lambda p: root.after(0, lambda: status_var.set(f"Downloading… {int(p * 100)}%")))
                    root.after(0, start_sharing)
                except Exception as e:  # noqa: BLE001
                    tunnel.state, tunnel.status = "error", f"Download failed: {e}. You can also run: winget install Cloudflare.cloudflared"
                    safe_refresh()
            status_var.set("Downloading…"); status_lbl.configure(fg="#fbbf24")
            threading.Thread(target=dl, daemon=True).start()
            return
        try:
            tunnel.start(on_change=safe_refresh)
        except Exception as e:  # noqa: BLE001
            tunnel.state, tunnel.status = "error", f"Could not start: {e}"
        refresh()

    def stop_sharing():
        tunnel.stop(); refresh()

    share_btn.configure(command=start_sharing); stop_btn.configure(command=stop_sharing)
    refresh()

    # ---------------- bottom buttons ----------------
    btns = tk.Frame(root, bg=BG); btns.pack(fill="x", pady=16, **pad)

    def quit_app():
        tunnel.stop()
        server.should_exit = True
        root.after(300, root.destroy)

    ttk.Button(btns, text="Open Ringtone Studio", style="A.TButton",
               command=lambda: webbrowser.open(LOCAL_URL)).pack(side="left")
    ttk.Button(btns, text="Quit", style="B.TButton", command=quit_app).pack(side="right")
    lab(root, "Closing this window stops the app and sharing.", font=("Segoe UI", 8),
        fg=MUT).pack(anchor="w", pady=(0, 12), **pad)

    root.protocol("WM_DELETE_WINDOW", quit_app)
    root.mainloop()
    return root


if __name__ == "__main__":
    main()
