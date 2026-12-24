"""
Local HTTP + SSE server bridging the Win32 Raw Input gesture engine
with the modern dark web UI.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import queue
import socket
import subprocess
import sys
import threading
import time
from typing import List, Optional
from urllib.parse import urlparse
import webbrowser

from actions import QUICK_ACTIONS, describe_action, execute_action, send_hotkey
from gestures import DEFAULT_PRESETS, KIND_LABELS, GestureManager
from haptics import HapticEngine
from input_backend import create_input_listener
import shutil

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

STARTUP_DIR = Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup"
STARTUP_LINK = STARTUP_DIR / "MagicTrackpadGestures.lnk"
MAC_PLIST = Path.home() / "Library" / "LaunchAgents" / "com.magictrackpad.gestures.plist"


class EventHub:
    """Thread-safe Server-Sent Events broadcaster."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clients: List[queue.Queue] = []

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=64)
        with self._lock:
            self._clients.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)

    def publish(self, event: str, data: dict) -> None:
        msg = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")
        with self._lock:
            dead = []
            for q in self._clients:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    # Drop oldest frame to keep live view snappy
                    try:
                        q.get_nowait()
                        q.put_nowait(msg)
                    except Exception:
                        dead.append(q)
            for q in dead:
                if q in self._clients:
                    self._clients.remove(q)


class AppRuntime:
    def __init__(self) -> None:
        self.hub = EventHub()
        self.manager = GestureManager()
        self.haptics = HapticEngine()
        self.listener = create_input_listener(self._on_report)
        self._last_frame_push = 0.0
        self._stop_event = threading.Event()
        self._idle_thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self.haptics.start()
        self.listener.start()
        self._idle_thread = threading.Thread(target=self._idle_loop, daemon=True)
        self._idle_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self.listener.stop()
        self.haptics.stop()

    def _idle_loop(self) -> None:
        while not self._stop_event.is_set():
            ev = self.manager.check_idle_timeout()
            if ev is not None:
                self._handle_episode_event(ev)
            for rev in self.manager.check_hold_repeats():
                self._handle_episode_event(rev)
            time.sleep(0.02)

    def _on_report(self, rep: dict) -> None:
        now = rep["ts"]
        # Throttle Live View SSE stream to ~45 Hz
        if (now - self._last_frame_push) >= 0.022 or not any(c.get("tipswitch") for c in rep["contacts"]):
            self._last_frame_push = now
            self.hub.publish("frame", {
                "source": rep["source"],
                "button": rep["button"],
                "mech_force": rep["mech_force"],
                "contacts": [
                    {
                        "id": c["id"],
                        "xn": round(c["xn"], 4),
                        "yn": round(c["yn"], 4),
                        "pressure": c["pressure"],
                        "tipswitch": c["tipswitch"],
                    }
                    for c in rep["contacts"]
                ],
            })

        for ev in self.manager.process_report_events(rep):
            self._handle_episode_event(ev)

    def _handle_episode_event(self, ev: dict) -> None:
        if ev.get("event") == "recorded":
            self.hub.publish("recorded", {
                "signature": ev["signature"],
                "kind_label": ev["kind_label"],
            })
            return

        if ev.get("event") == "gesture":
            matched = ev.pop("matched_gesture", None)
            action_result = None
            if ev.get("triggered") and matched:
                haptic_level = matched.get("haptic", ev.get("haptic", "medium"))
                if haptic_level and haptic_level != "off":
                    self.haptics.trigger(haptic_level)
                ok, msg = execute_action(matched.get("action") or {})
                action_result = {"ok": ok, "message": msg, "label": describe_action(matched.get("action") or {})}
                ev["action_result"] = action_result
                if self.manager.recent_log:
                    self.manager.recent_log[0]["action_result"] = action_result
            self.hub.publish("gesture", ev)

    def state_payload(self) -> dict:
        return {
            "listener": {
                "registered": self.listener.registered,
                "error": self.listener.error,
                "report_count": self.listener.report_count,
                "connected": (time.monotonic() - self.listener.last_report_ts) < 30.0 if self.listener.last_report_ts > 0 else False,
            },
            "haptics": self.haptics.last_status,
            "paused": self.manager.paused,
            "recording": self.manager.recording,
            "startup_enabled": is_startup_enabled(),
            "platform": sys.platform,
            "gestures": self.manager.gestures,
            "presets": DEFAULT_PRESETS,
            "quick_actions": QUICK_ACTIONS,
            "kind_labels": KIND_LABELS,
            "recent_log": self.manager.recent_log,
        }


def is_startup_enabled() -> bool:
    if IS_WINDOWS:
        return STARTUP_LINK.exists()
    if IS_MAC:
        return MAC_PLIST.exists()
    return False


def set_startup_enabled(enable: bool) -> bool:
    if IS_WINDOWS:
        if not enable:
            if STARTUP_LINK.exists():
                STARTUP_LINK.unlink()
            return False
        STARTUP_DIR.mkdir(parents=True, exist_ok=True)
        target = str((BASE_DIR / "launcher.pyw").resolve())
        exe_path = Path(sys.executable)
        pythonw = exe_path.with_name("pythonw.exe")
        exe = str(pythonw if pythonw.exists() else exe_path)
        ps = (
            f"$ws = New-Object -ComObject WScript.Shell; "
            f"$s = $ws.CreateShortcut('{STARTUP_LINK}'); "
            f"$s.TargetPath = '{exe}'; "
            f"$s.Arguments = '\"{target}\" --background'; "
            f"$s.WorkingDirectory = '{BASE_DIR}'; "
            f"$s.Description = 'Magic Trackpad Gestures'; "
            f"$s.Save()"
        )
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], check=False)
        return STARTUP_LINK.exists()

    if IS_MAC:
        if not enable:
            if MAC_PLIST.exists():
                subprocess.run(["launchctl", "unload", str(MAC_PLIST)], check=False)
                MAC_PLIST.unlink()
            return False
        MAC_PLIST.parent.mkdir(parents=True, exist_ok=True)
        server_py = str((BASE_DIR / "server.py").resolve())
        py_exe = sys.executable or shutil.which("python3") or "/usr/bin/python3"
        plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.magictrackpad.gestures</string>
  <key>ProgramArguments</key>
  <array>
    <string>{py_exe}</string>
    <string>{server_py}</string>
    <string>--background</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>WorkingDirectory</key><string>{BASE_DIR}</string>
</dict>
</plist>
"""
        MAC_PLIST.write_text(plist, encoding="utf-8")
        subprocess.run(["launchctl", "load", str(MAC_PLIST)], check=False)
        return MAC_PLIST.exists()

    return False


def make_handler(runtime: AppRuntime):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_json(self, payload: dict, status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception:
                return {}

        def _serve_static(self, rel_path: str) -> None:
            if rel_path in ("", "/"):
                rel_path = "/index.html"
            target = (STATIC_DIR / rel_path.lstrip("/")).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
                self.send_response(404)
                self.end_headers()
                return
            mime, _ = mimetypes.guess_type(str(target))
            body = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/api/state":
                return self._send_json(runtime.state_payload())

            if path == "/api/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                q = runtime.hub.subscribe()
                try:
                    hello = f"event: hello\ndata: {json.dumps(runtime.state_payload(), ensure_ascii=False)}\n\n".encode("utf-8")
                    self.wfile.write(hello)
                    self.wfile.flush()
                    while True:
                        try:
                            msg = q.get(timeout=15.0)
                            self.wfile.write(msg)
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": ping\n\n")
                            self.wfile.flush()
                except Exception:
                    pass
                finally:
                    runtime.hub.unsubscribe(q)
                return

            return self._serve_static(path)

        def do_POST(self):
            path = urlparse(self.path).path
            body = self._read_json()

            if path == "/api/pause":
                paused = body.get("paused")
                runtime.manager.paused = (not runtime.manager.paused) if paused is None else bool(paused)
                runtime.hub.publish("state", runtime.state_payload())
                return self._send_json({"paused": runtime.manager.paused})

            if path == "/api/record/start":
                runtime.manager.start_recording()
                runtime.hub.publish("recording", {"recording": True})
                return self._send_json({"recording": True})

            if path == "/api/record/cancel":
                runtime.manager.cancel_recording()
                runtime.hub.publish("recording", {"recording": False})
                return self._send_json({"recording": False})

            if path == "/api/gestures":
                item = runtime.manager.upsert_gesture(body)
                runtime.hub.publish("state", runtime.state_payload())
                return self._send_json({"gesture": item})

            if path.startswith("/api/gestures/") and path.endswith("/toggle"):
                gid = path.split("/")[3]
                item = runtime.manager.toggle_gesture(gid, body.get("enabled"))
                if not item:
                    return self._send_json({"error": "Not found"}, 404)
                runtime.hub.publish("state", runtime.state_payload())
                return self._send_json({"gesture": item})

            if path.startswith("/api/gestures/") and path.endswith("/test"):
                gid = path.split("/")[3]
                item = runtime.manager.get_gesture(gid)
                if not item:
                    return self._send_json({"error": "Not found"}, 404)
                ok, msg = execute_action(item.get("action") or {})
                return self._send_json({"ok": ok, "message": msg})

            if path == "/api/presets/add":
                item = runtime.manager.add_preset(str(body.get("id", "")))
                if not item:
                    return self._send_json({"error": "Preset not found"}, 404)
                runtime.hub.publish("state", runtime.state_payload())
                return self._send_json({"gesture": item})

            if path == "/api/hotkey/test":
                ok, msg = send_hotkey(str(body.get("keys", "")))
                return self._send_json({"ok": ok, "message": msg})

            if path == "/api/haptics/test":
                ok, msg = runtime.haptics.trigger_now(str(body.get("level", "medium")))
                runtime.hub.publish("state", runtime.state_payload())
                return self._send_json({"ok": ok, "message": msg, "haptics": runtime.haptics.last_status})

            if path == "/api/settings/startup":
                enabled = set_startup_enabled(bool(body.get("enabled", False)))
                runtime.hub.publish("state", runtime.state_payload())
                return self._send_json({"startup_enabled": enabled})

            return self._send_json({"error": "Unknown endpoint"}, 404)

        def do_DELETE(self):
            path = urlparse(self.path).path
            if path.startswith("/api/gestures/"):
                gid = path.split("/")[3]
                ok = runtime.manager.delete_gesture(gid)
                runtime.hub.publish("state", runtime.state_payload())
                return self._send_json({"deleted": ok})
            return self._send_json({"error": "Not found"}, 404)

    return Handler


def find_free_port(preferred: int = 8765) -> int:
    for p in (preferred, 8766, 8767, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return s.getsockname()[1]
            except OSError:
                continue
    return 0


def open_app_window(url: str) -> None:
    if IS_WINDOWS:
        candidates = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / r"Google\Chrome\Application\chrome.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / r"Google\Chrome\Application\chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / r"Google\Chrome\Application\chrome.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / r"Microsoft\Edge\Application\msedge.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / r"Microsoft\Edge\Application\msedge.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / r"BraveSoftware\Brave-Browser\Application\brave.exe",
        ]
        for browser in candidates:
            if browser.exists():
                subprocess.Popen([str(browser), f"--app={url}", "--window-size=1240,820"])
                return
    elif IS_MAC:
        mac_candidates = [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"),
        ]
        for browser in mac_candidates:
            if browser.exists():
                subprocess.Popen([str(browser), f"--app={url}", "--window-size=1240,820"])
                return
    webbrowser.open(url)


def is_port_serving(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.35):
            return True
    except OSError:
        return False


def main(open_browser: bool = True) -> None:
    if is_port_serving(8765):
        if open_browser:
            open_app_window("http://127.0.0.1:8765")
        return

    port = find_free_port(8765)
    runtime = AppRuntime()
    runtime.start()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(runtime))
    url = f"http://127.0.0.1:{port}"
    if sys.stdout is not None:
        print(f"Magic Trackpad Gestures running at {url}")
        print(f"Raw Input registered: {runtime.listener.registered} | error: {runtime.listener.error}")

    if open_browser:
        threading.Timer(0.35, lambda: open_app_window(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        runtime.stop()
        server.server_close()


if __name__ == "__main__":
    bg = "--background" in sys.argv
    main(open_browser=not bg)
