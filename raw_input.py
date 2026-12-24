"""
Win32 Raw Input reader for Magic Trackpad 2 (Precision Touchpad HID 0x0D / 0x05).

Runs in a dedicated background thread with a hidden Win32 window so gestures
are captured globally even when the configuration UI is not focused.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes as wt
import threading
import time
from typing import Callable, Optional

# ---------------------------------------------------------------------------
# Protocol constants (from vitoplantamura/MagicTrackpad2ForWindows)
# ---------------------------------------------------------------------------
RID_MULTITOUCH = 0x05
RID_RAW_BT = 0x31
N_CONTACTS = 5

X_MIN, X_MAX = -3678, 3934
Y_MIN, Y_MAX = -2479, 2586
X_RANGE = float(X_MAX - X_MIN)  # 7612
Y_RANGE = float(Y_MAX - Y_MIN)  # 5065
PRESS_MAX = 300.0

# ---------------------------------------------------------------------------
# Win32 constants & types
# ---------------------------------------------------------------------------
LRESULT = ctypes.c_ssize_t
LONG_PTR = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

RIDEV_INPUTSINK = 0x00000100
RIDEV_DEVNOTIFY = 0x00002000
RID_INPUT = 0x10000003
RIM_TYPEHID = 2

WM_INPUT = 0x00FF
WM_INPUT_DEVICE_CHANGE = 0x00FE
WM_DESTROY = 0x0002
WM_QUIT = 0x0012
WM_USER = 0x0400
WM_STOP_LISTENER = WM_USER + 1

HWND_MESSAGE = wt.HWND(-3)
CS_HREDRAW = 0x0002
CS_VREDRAW = 0x0001


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HICON),
    ]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wt.USHORT),
        ("usUsage", wt.USHORT),
        ("dwFlags", wt.DWORD),
        ("hwndTarget", wt.HWND),
    ]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wt.DWORD),
        ("dwSize", wt.DWORD),
        ("hDevice", wt.HANDLE),
        ("wParam", wt.WPARAM),
    ]


class RAWHID(ctypes.Structure):
    _fields_ = [
        ("dwSizeHid", wt.DWORD),
        ("dwCount", wt.DWORD),
        ("bRawData", ctypes.c_ubyte * 1),
    ]


class RAWINPUT(ctypes.Structure):
    _fields_ = [
        ("header", RAWINPUTHEADER),
        ("hid", RAWHID),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wt.HWND),
        ("message", wt.UINT),
        ("wParam", wt.WPARAM),
        ("lParam", wt.LPARAM),
        ("time", wt.DWORD),
        ("pt", wt.POINT),
    ]


user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE

user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT

user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wt.ATOM

user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
]
user32.CreateWindowExW.restype = wt.HWND

user32.DestroyWindow.argtypes = [wt.HWND]
user32.DestroyWindow.restype = wt.BOOL

user32.UnregisterClassW.argtypes = [wt.LPCWSTR, wt.HINSTANCE]
user32.UnregisterClassW.restype = wt.BOOL

user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = wt.BOOL

user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.TranslateMessage.restype = wt.BOOL

user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.restype = LRESULT

user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostMessageW.restype = wt.BOOL

user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.PostQuitMessage.restype = None

user32.RegisterRawInputDevices.argtypes = [
    ctypes.POINTER(RAWINPUTDEVICE), wt.UINT, wt.UINT
]
user32.RegisterRawInputDevices.restype = wt.BOOL

user32.GetRawInputData.argtypes = [
    wt.HANDLE, wt.UINT, ctypes.c_void_p,
    ctypes.POINTER(wt.UINT), wt.UINT,
]
user32.GetRawInputData.restype = wt.UINT


# ---------------------------------------------------------------------------
# HID report parsing
# ---------------------------------------------------------------------------
def _u16(b: bytes, o: int) -> int:
    return b[o] | (b[o + 1] << 8)


def _u32(b: bytes, o: int) -> int:
    return b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)


def parse_ptp(buf: bytes) -> Optional[dict]:
    if not buf or buf[0] != RID_MULTITOUCH:
        return None
    if len(buf) < 1 + N_CONTACTS * 21 + 6:
        return None
    contacts = []
    off = 1
    for _ in range(N_CONTACTS):
        b = buf[off]
        x = _u16(buf, off + 5)
        y = _u16(buf, off + 7)
        contacts.append({
            "confidence": b & 0x01,
            "tipswitch": (b >> 1) & 0x01,
            "id": _u32(buf, off + 1),
            "x": x,
            "y": y,
            "xn": max(0.0, min(1.0, x / X_RANGE)),
            "yn": max(0.0, min(1.0, y / Y_RANGE)),
            "width": _u16(buf, off + 9),
            "height": _u16(buf, off + 11),
            "pressure": _u16(buf, off + 13),
            "size": buf[off + 15],
            "touch_maj": buf[off + 16],
            "touch_min": buf[off + 17],
            "orient": buf[off + 18],
            "finger": buf[off + 19],
            "state": buf[off + 20],
        })
        off += 21

    count = buf[off + 2]
    contacts = contacts[: min(count, N_CONTACTS)]
    return {
        "ts": time.monotonic(),
        "source": "0x05",
        "contacts": contacts,
        "count": len(contacts),
        "scan_time": _u16(buf, off),
        "mech_force": _u16(buf, off + 3),
        "button": int(buf[off + 5] != 0),
    }


def parse_raw_bt(buf: bytes) -> Optional[dict]:
    if not buf or buf[0] != RID_RAW_BT or len(buf) < 4:
        return None
    contacts = []
    off = 4
    while off + 9 <= len(buf) and len(contacts) < N_CONTACTS:
        v = buf[off] | (buf[off + 1] << 8) | (buf[off + 2] << 16) | (buf[off + 3] << 24)
        x_raw = v & 0x1FFF
        y_raw = (v >> 13) & 0x1FFF
        finger = (v >> 26) & 0x07
        state = (v >> 29) & 0x07
        x = ((x_raw << 19) >> 19) - X_MIN
        y = -((y_raw << 19) >> 19) - Y_MIN
        x = max(0, x)
        y = max(0, y)
        contacts.append({
            "confidence": 1,
            "tipswitch": 1 if 3 <= state <= 5 else 0,
            "id": len(contacts),
            "x": x,
            "y": y,
            "xn": max(0.0, min(1.0, x / X_RANGE)),
            "yn": max(0.0, min(1.0, y / Y_RANGE)),
            "width": 0,
            "height": 0,
            "pressure": buf[off + 7],
            "size": buf[off + 6],
            "touch_maj": buf[off + 4],
            "touch_min": buf[off + 5],
            "orient": buf[off + 8] & 0x07,
            "finger": finger,
            "state": state,
        })
        off += 9
    if not contacts:
        return None
    return {
        "ts": time.monotonic(),
        "source": "0x31",
        "contacts": contacts,
        "count": len(contacts),
        "scan_time": 0,
        "mech_force": 0,
        "button": buf[1] & 0x01,
    }


# ---------------------------------------------------------------------------
# Background listener
# ---------------------------------------------------------------------------
class RawInputListener:
    """Listens globally for Precision Touchpad HID reports via Win32 Raw Input."""

    def __init__(self, on_report: Callable[[dict], None]) -> None:
        self._on_report = on_report
        self._thread: Optional[threading.Thread] = None
        self._hwnd: Optional[wt.HWND] = None
        self._wndproc_ref: Optional[WNDPROC] = None
        self._ready = threading.Event()
        self.error: Optional[str] = None
        self.registered: bool = False
        self.report_count: int = 0
        self.last_report_ts: float = 0.0
        self._class_name = f"MagicTrackpadGesturesRawInput_{id(self)}"

    def start(self, timeout: float = 3.0) -> bool:
        if self._thread and self._thread.is_alive():
            return self.registered
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="RawInputListener", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=timeout)
        return self.registered

    def stop(self) -> None:
        hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_STOP_LISTENER, 0, 0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _run(self) -> None:
        hinstance = kernel32.GetModuleHandleW(None)
        self._wndproc_ref = WNDPROC(self._wndproc)

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = CS_HREDRAW | CS_VREDRAW
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinstance
        wc.lpszClassName = self._class_name

        atom = user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            err = ctypes.get_last_error()
            # 1410 = ERROR_CLASS_ALREADY_EXISTS
            if err != 1410:
                self.error = f"RegisterClassExW failed ({err})"
                self._ready.set()
                return

        hwnd = user32.CreateWindowExW(
            0, self._class_name, "MT2GestureSink", 0,
            0, 0, 0, 0,
            HWND_MESSAGE, None, hinstance, None,
        )
        if not hwnd:
            self.error = f"CreateWindowExW failed ({ctypes.get_last_error()})"
            self._ready.set()
            return
        self._hwnd = hwnd

        rid = RAWINPUTDEVICE()
        rid.usUsagePage = 0x0D
        rid.usUsage = 0x05
        rid.dwFlags = RIDEV_INPUTSINK | RIDEV_DEVNOTIFY
        rid.hwndTarget = hwnd

        if not user32.RegisterRawInputDevices(ctypes.byref(rid), 1, ctypes.sizeof(rid)):
            self.error = f"RegisterRawInputDevices failed ({ctypes.get_last_error()})"
            user32.DestroyWindow(hwnd)
            self._hwnd = None
            user32.UnregisterClassW(self._class_name, hinstance)
            self._ready.set()
            return

        self.registered = True
        self._ready.set()

        msg = MSG()
        while True:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        self._hwnd = None
        user32.UnregisterClassW(self._class_name, hinstance)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_INPUT:
            try:
                self._handle_wm_input(lparam)
            except Exception:
                pass
            return 0
        if msg == WM_STOP_LISTENER:
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _handle_wm_input(self, lparam) -> None:
        size = wt.UINT(0)
        user32.GetRawInputData(
            lparam, RID_INPUT, None,
            ctypes.byref(size), ctypes.sizeof(RAWINPUTHEADER),
        )
        if size.value == 0:
            return

        buf = ctypes.create_string_buffer(size.value)
        written = user32.GetRawInputData(
            lparam, RID_INPUT, buf,
            ctypes.byref(size), ctypes.sizeof(RAWINPUTHEADER),
        )
        if written == 0 or written == 0xFFFFFFFF:
            return

        raw = ctypes.cast(buf, ctypes.POINTER(RAWINPUT)).contents
        if raw.header.dwType != RIM_TYPEHID:
            return

        n = raw.hid.dwSizeHid * raw.hid.dwCount
        if n == 0:
            return

        data = ctypes.string_at(ctypes.addressof(raw.hid.bRawData), n)
        # Note: Windows may batch multiple HID reports in a single WM_INPUT
        if raw.hid.dwCount > 1 and raw.hid.dwSizeHid > 0:
            step = raw.hid.dwSizeHid
            for i in range(raw.hid.dwCount):
                chunk = data[i * step : (i + 1) * step]
                self._dispatch_chunk(chunk)
        else:
            self._dispatch_chunk(data)

    def _dispatch_chunk(self, chunk: bytes) -> None:
        rep = parse_ptp(chunk) or parse_raw_bt(chunk)
        if rep is None:
            return
        self.report_count += 1
        self.last_report_ts = rep["ts"]
        self._on_report(rep)
