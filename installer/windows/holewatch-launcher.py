"""
holewatch Windows launcher.

This is a tiny PyQt / Tkinter app that:
  - Lives in the system tray
  - Right-click menu: Open Dashboard, Refresh, View Logs, Quit
  - On double-click: opens the dashboard in the default browser
  - On startup: starts the Docker container if it isn't running

It is bundled into a single .exe with PyInstaller. Build it on a
Windows machine (or via Wine on macOS/Linux):

    pip install pystray pillow
    pyinstaller --onefile --windowed --icon=holewatch.ico \
        --name "holewatch" holewatch-launcher.py

The resulting holewatch.exe is what the Inno Setup installer
references in its [Files] section.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

# Don't import the GUI libraries at module level — we want this to fail
# gracefully if they're missing (e.g. during cross-compile checks).
try:
    import tkinter as tk
    from tkinter import ttk, messagebox
    HAS_TK = True
except ImportError:
    HAS_TK = False

try:
    import pystray
    from PIL import Image
    HAS_PYSTRAY = True
except ImportError:
    HAS_PYSTRAY = False


APP_DIR = Path(__file__).parent.resolve()
DASHBOARD_URL = "http://127.0.0.1:8765/"


def run(cmd: list[str], *, check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    """Run a command. Returns the CompletedProcess."""
    return subprocess.run(cmd, capture_output=capture, text=True, check=check)


def docker_running() -> bool:
    try:
        run(["docker", "info"], check=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def container_running() -> bool:
    try:
        result = run(["docker", "compose", "ps", "-q"])
        return bool(result.stdout.strip())
    except subprocess.CalledProcessError:
        return False


def start_container() -> None:
    """Start the holewatch container."""
    run(["docker", "compose", "up", "-d"], check=False)


def stop_container() -> None:
    """Stop the holewatch container."""
    run(["docker", "compose", "down"], check=False)


def open_dashboard() -> None:
    """Open the dashboard in the default browser."""
    webbrowser.open(DASHBOARD_URL)


def refresh_data() -> None:
    """Pull fresh data from ESI and zKill."""
    start_container()
    run(["docker", "exec", "holewatch", "holewatch", "collect"], check=False)
    run(["docker", "exec", "holewatch", "holewatch", "watch", "--min-interval", "0"],
        check=False)
    run(["docker", "exec", "holewatch", "holewatch", "dashboard"], check=False)


def view_logs() -> None:
    """Open the container's logs in Notepad."""
    result = run(["docker", "compose", "logs", "--tail=200"], check=False)
    log_path = Path(os.environ.get("TEMP", ".")) / "holewatch.log"
    log_path.write_text(result.stdout + result.stderr, encoding="utf-8", errors="replace")
    os.startfile(str(log_path))  # Windows-only


# ---------------------------------------------------------------------------
# GUI: a small Tkinter window
# ---------------------------------------------------------------------------

def run_gui() -> int:
    """Show a small Tkinter window with the main actions."""
    if not HAS_TK:
        print("Tkinter not available; install Python with Tk support.", file=sys.stderr)
        return 1

    root = tk.Tk()
    root.title("holewatch")
    root.geometry("320x280")
    root.resizable(False, False)

    # Status line
    status_var = tk.StringVar(value="Checking Docker...")
    ttk.Label(root, textvariable=status_var, padding=(10, 10)).pack(fill="x")

    def update_status():
        if not docker_running():
            status_var.set("Docker Desktop is not running")
        elif not container_running():
            status_var.set("Container is stopped")
        else:
            status_var.set("Running - dashboard at 127.0.0.1:8765")
        root.after(2000, update_status)
    root.after(0, update_status)

    # Buttons
    btn_frame = ttk.Frame(root, padding=(10, 5))
    btn_frame.pack(fill="x")

    def on_open():
        start_container()
        time.sleep(2)
        open_dashboard()

    def on_refresh():
        status_var.set("Refreshing...")
        def do():
            refresh_data()
            status_var.set("Refresh complete")
        threading.Thread(target=do, daemon=True).start()

    def on_logs():
        view_logs()

    def on_stop():
        if messagebox.askyesno("Stop holewatch", "Stop the container?"):
            stop_container()
            status_var.set("Stopped")

    ttk.Button(btn_frame, text="Open Dashboard", command=on_open).pack(fill="x", pady=2)
    ttk.Button(btn_frame, text="Refresh Now",    command=on_refresh).pack(fill="x", pady=2)
    ttk.Button(btn_frame, text="View Logs",      command=on_logs).pack(fill="x", pady=2)
    ttk.Button(btn_frame, text="Stop Container", command=on_stop).pack(fill="x", pady=2)

    ttk.Separator(root, orient="horizontal").pack(fill="x", padx=10, pady=5)

    def on_quit():
        root.destroy()

    ttk.Button(root, text="Quit (container keeps running)",
               command=on_quit).pack(fill="x", padx=10, pady=5)

    # Start the container on launch
    if docker_running() and not container_running():
        start_container()

    root.mainloop()
    return 0


# ---------------------------------------------------------------------------
# System tray (if pystray is available)
# ---------------------------------------------------------------------------

def run_tray() -> int:
    """Run as a system tray app."""
    if not HAS_PYSTRAY:
        print("pystray not available; falling back to window.", file=sys.stderr)
        return run_gui()

    icon_image = Image.open(APP_DIR / "holewatch.ico")

    def on_open(icon, item):
        start_container()
        time.sleep(2)
        open_dashboard()

    def on_refresh(icon, item):
        def do():
            refresh_data()
        threading.Thread(target=do, daemon=True).start()

    def on_logs(icon, item):
        view_logs()

    def on_quit(icon, item):
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("Open Dashboard", on_open, default=True),
        pystray.MenuItem("Refresh Now", on_refresh),
        pystray.MenuItem("View Logs", on_logs),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", on_quit),
    )
    icon = pystray.Icon("holewatch", icon_image, "holewatch", menu)
    if docker_running() and not container_running():
        start_container()
    icon.run()
    return 0


def main() -> int:
    # Allow command-line override: --tray vs --window (default window)
    if "--tray" in sys.argv and HAS_PYSTRAY:
        return run_tray()
    return run_gui()


if __name__ == "__main__":
    sys.exit(main())
