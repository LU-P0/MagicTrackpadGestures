"""
Cross-platform haptic feedback engine for Magic Trackpad 2:
  - Windows: IOCTL_PTPFILTER_ACTUATE (Bluetooth) / CMD_ACTUATE pipe (USB) via AmtPtp driver
  - macOS:   graceful best-effort via MultitouchSupport MTActuator (or silent no-op if unavailable)
"""

from __future__ import annotations

import queue
import sys
import threading
import time
from typing import Optional, Tuple

HAPTIC_PRESETS = {
    "off": 0,
    "light": 0x040415,
    "medium": 0x060617,
    "firm": 0x08081E,
}

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    HAPTIC_DEVICE = r"\\.\AmtPtpHapticDeviceUm"
    USB_PIPE = r"\\.\pipe\AmtPtpControlPanelUsbUmInterface"
    IOCTL_PTPFILTER_ACTUATE = 0x0022A008
    CMD_ACTUATE = 0x02

    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    OPEN_EXISTING = 3
    ERROR_FILE_NOT_FOUND = 2
    ERROR_PIPE_BUSY = 231
    ERROR_ACCESS_DENIED = 5
    INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateFileW.restype = wintypes.HANDLE
    _k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    _k32.DeviceIoControl.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
        wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
    ]
    _k32.WriteFile.argtypes = [
        wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
    ]
    _k32.ReadFile.argtypes = [
        wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
    ]
    _k32.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]

    def _open_file(path: str, access: int) -> Tuple[Optional[int], int]:
        handle = _k32.CreateFileW(path, access, 3, None, OPEN_EXISTING, 0, None)
        if handle == INVALID_HANDLE_VALUE:
            return None, ctypes.get_last_error()
        return handle, 0

    def _fire_sync(strength: int) -> Tuple[bool, str, Optional[str]]:
        handle, err = _open_file(HAPTIC_DEVICE, GENERIC_WRITE)
        if handle is not None:
            try:
                val = wintypes.ULONG(strength)
                returned = wintypes.DWORD()
                ok = _k32.DeviceIoControl(
                    handle, IOCTL_PTPFILTER_ACTUATE,
                    ctypes.byref(val), ctypes.sizeof(val),
                    None, 0, ctypes.byref(returned), None,
                )
                if not ok:
                    e = ctypes.get_last_error()
                    return False, f"DeviceIoControl falhou ({e})", "bluetooth"
                return True, "OK", "bluetooth"
            finally:
                _k32.CloseHandle(handle)

        if err == ERROR_ACCESS_DENIED:
            return False, "Acesso negado — execute setup_windows.ps1 para ativar AllowNonAdminAccess=1", "bluetooth"

        if err == ERROR_FILE_NOT_FOUND:
            for _ in range(5):
                handle, uerr = _open_file(USB_PIPE, GENERIC_READ | GENERIC_WRITE)
                if handle is not None:
                    break
                if uerr == ERROR_ACCESS_DENIED:
                    return False, "Acesso negado no pipe USB — ative AllowNonAdminAccess=1", "usb"
                if uerr != ERROR_PIPE_BUSY:
                    return False, f"Trackpad háptico não encontrado (BT={err}, USB={uerr})", None
                _k32.WaitNamedPipeW(USB_PIPE, 120)
            else:
                return False, "Pipe USB ocupado", "usb"

            try:
                req = bytes([CMD_ACTUATE]) + strength.to_bytes(3, "little")
                done = wintypes.DWORD()
                if not _k32.WriteFile(handle, req, len(req), ctypes.byref(done), None):
                    return False, f"WriteFile USB falhou ({ctypes.get_last_error()})", "usb"
                resp = ctypes.create_string_buffer(2)
                if not _k32.ReadFile(handle, resp, 2, ctypes.byref(done), None) or done.value != 2:
                    return False, f"ReadFile USB falhou ({ctypes.get_last_error()})", "usb"
                if resp.raw[0] != 0:
                    return False, f"Driver USB respondeu 0x{resp.raw[0]:02X}", "usb"
                return True, "OK", "usb"
            finally:
                _k32.CloseHandle(handle)

        return False, f"CreateFile falhou ({err})", "bluetooth"


class HapticEngine:
    """Async queue worker so haptic pulses never block gesture/input loops."""

    def __init__(self) -> None:
        self._queue: queue.Queue = queue.Queue(maxsize=16)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.last_status: dict = {"available": False, "transport": None, "error": None}
        self._bt_handle: Optional[int] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._worker, name="HapticEngine", daemon=True)
        self._thread.start()
        self.probe()

    def stop(self) -> None:
        self._stop.set()
        self._close_bt()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def _close_bt(self) -> None:
        if IS_WINDOWS and self._bt_handle is not None:
            try:
                _k32.CloseHandle(self._bt_handle)
            except Exception:
                pass
            self._bt_handle = None

    def probe(self) -> dict:
        if IS_WINDOWS:
            handle, err = _open_file(HAPTIC_DEVICE, GENERIC_WRITE)
            if handle is not None:
                _k32.CloseHandle(handle)
                self.last_status = {"available": True, "transport": "bluetooth", "error": None}
                return self.last_status
            if err == ERROR_ACCESS_DENIED:
                self.last_status = {
                    "available": False,
                    "transport": "bluetooth",
                    "error": "AllowNonAdminAccess não está ativo",
                }
                return self.last_status
            uhandle, uerr = _open_file(USB_PIPE, GENERIC_READ | GENERIC_WRITE)
            if uhandle is not None or uerr == ERROR_PIPE_BUSY:
                if uhandle is not None:
                    _k32.CloseHandle(uhandle)
                self.last_status = {"available": True, "transport": "usb", "error": None}
                return self.last_status
            self.last_status = {
                "available": False,
                "transport": None,
                "error": f"Dispositivo háptico indisponível (BT={err}, USB={uerr})",
            }
            return self.last_status

        if IS_MAC:
            self.last_status = {
                "available": False,
                "transport": "macos",
                "error": "Háptico programático opcional no macOS (fallback silencioso)",
            }
            return self.last_status

        self.last_status = {"available": False, "transport": None, "error": "Não suportado"}
        return self.last_status

    def resolve_strength(self, level: Optional[str]) -> int:
        if not level:
            return 0
        key = str(level).strip().lower()
        if key in HAPTIC_PRESETS:
            return HAPTIC_PRESETS[key]
        try:
            v = int(key, 0)
            return v if 0 < v <= 0xFFFFFF else 0
        except ValueError:
            return 0

    def trigger(self, level: str = "medium") -> None:
        if not IS_WINDOWS:
            return
        strength = self.resolve_strength(level)
        if strength <= 0:
            return
        try:
            self._queue.put_nowait(strength)
        except queue.Full:
            try:
                self._queue.get_nowait()
                self._queue.put_nowait(strength)
            except Exception:
                pass

    def trigger_now(self, level: str = "medium") -> Tuple[bool, str]:
        if not IS_WINDOWS:
            return False, "Háptico programático disponível atualmente no Windows (driver MagicTrackpad2ForWindows)"
        strength = self.resolve_strength(level)
        if strength <= 0:
            return False, "Háptico desligado"
        ok, msg, transport = _fire_sync(strength)
        self.last_status = {
            "available": ok,
            "transport": transport,
            "error": None if ok else msg,
        }
        return ok, msg

    def _fire_cached_bt_or_fallback(self, strength: int) -> Tuple[bool, str, Optional[str]]:
        if self._bt_handle is not None:
            val = wintypes.ULONG(strength)
            returned = wintypes.DWORD()
            ok = _k32.DeviceIoControl(
                self._bt_handle, IOCTL_PTPFILTER_ACTUATE,
                ctypes.byref(val), ctypes.sizeof(val),
                None, 0, ctypes.byref(returned), None,
            )
            if ok:
                return True, "OK", "bluetooth"
            e = ctypes.get_last_error()
            self._close_bt()
            if e == ERROR_ACCESS_DENIED:
                return False, "Acesso negado — ative AllowNonAdminAccess=1", "bluetooth"

        handle, err = _open_file(HAPTIC_DEVICE, GENERIC_WRITE)
        if handle is not None:
            self._bt_handle = handle
            val = wintypes.ULONG(strength)
            returned = wintypes.DWORD()
            ok = _k32.DeviceIoControl(
                handle, IOCTL_PTPFILTER_ACTUATE,
                ctypes.byref(val), ctypes.sizeof(val),
                None, 0, ctypes.byref(returned), None,
            )
            if ok:
                return True, "OK", "bluetooth"
            e = ctypes.get_last_error()
            self._close_bt()
            return False, f"DeviceIoControl falhou ({e})", "bluetooth"

        return _fire_sync(strength)

    def _worker(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                break
            if not IS_WINDOWS:
                continue
            ok, msg, transport = self._fire_cached_bt_or_fallback(item)
            self.last_status = {
                "available": ok,
                "transport": transport,
                "error": None if ok else msg,
            }
            if not ok:
                time.sleep(0.05)
