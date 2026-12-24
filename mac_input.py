"""
macOS multitouch reader using Apple's MultitouchSupport.framework via ctypes.

Zero external packages required. Works with Python 3 on macOS (Apple Silicon & Intel)
for Magic Trackpad 2 (Bluetooth/USB) and built-in MacBook trackpads.

Normalized coordinates match the Windows backend:
  - xn: 0.0 (left)  -> 1.0 (right)
  - yn: 0.0 (top/A) -> 1.0 (bottom/D)
"""

from __future__ import annotations

import ctypes
import threading
import time
from typing import Callable, List, Optional

_FRAMEWORK_PATH = "/System/Library/PrivateFrameworks/MultitouchSupport.framework/MultitouchSupport"

# MTTouch state constants on macOS
_STATE_MAKE_TOUCH = 3
_STATE_TOUCHING = 4
_STATE_BREAK_TOUCH = 5


class MTPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_float), ("y", ctypes.c_float)]


class MTVector(ctypes.Structure):
    _fields_ = [("position", MTPoint), ("velocity", MTPoint)]


class MTTouch(ctypes.Structure):
    _fields_ = [
        ("frame", ctypes.c_int32),
        ("timestamp", ctypes.c_double),
        ("path_index", ctypes.c_int32),
        ("state", ctypes.c_uint32),
        ("finger_id", ctypes.c_int32),
        ("hand_id", ctypes.c_int32),
        ("normalized_vector", MTVector),
        ("z_total", ctypes.c_float),
        ("field9", ctypes.c_int32),
        ("angle", ctypes.c_float),
        ("major_axis", ctypes.c_float),
        ("minor_axis", ctypes.c_float),
        ("absolute_vector", MTVector),
        ("field14", ctypes.c_int32),
        ("field15", ctypes.c_int32),
        ("z_density", ctypes.c_float),
    ]


MTContactCallback = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.POINTER(MTTouch),
    ctypes.c_int,
    ctypes.c_double,
    ctypes.c_int,
)


class MacMultitouchListener:
    """Listens for multitouch frames on macOS via MultitouchSupport.framework."""

    def __init__(self, on_report: Callable[[dict], None]) -> None:
        self._on_report = on_report
        self._lock = threading.Lock()
        self._lib = None
        self._cf = None
        self._devices: List[int] = []
        self._callback_ref = None
        self._running = False
        self.registered: bool = False
        self.error: Optional[str] = None
        self.report_count: int = 0
        self.last_report_ts: float = 0.0

    def start(self, timeout: float = 3.0) -> bool:
        with self._lock:
            if self._running:
                return self.registered
            try:
                self._cf = ctypes.CDLL(
                    "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
                )
                self._cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
                self._cf.CFArrayGetCount.restype = ctypes.c_long
                self._cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
                self._cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
                self._cf.CFRetain.argtypes = [ctypes.c_void_p]
                self._cf.CFRetain.restype = ctypes.c_void_p
                self._cf.CFRelease.argtypes = [ctypes.c_void_p]

                self._lib = ctypes.CDLL(_FRAMEWORK_PATH)
                self._lib.MTDeviceCreateList.restype = ctypes.c_void_p
                self._lib.MTRegisterContactFrameCallback.argtypes = [
                    ctypes.c_void_p,
                    MTContactCallback,
                ]
                self._lib.MTUnregisterContactFrameCallback.argtypes = [
                    ctypes.c_void_p,
                    MTContactCallback,
                ]
                self._lib.MTDeviceStart.argtypes = [ctypes.c_void_p, ctypes.c_int]
                self._lib.MTDeviceStop.argtypes = [ctypes.c_void_p]

                dev_list = self._lib.MTDeviceCreateList()
                if not dev_list:
                    self.error = "MTDeviceCreateList retornou vazio (verifique permissões de Entrada/Trackpad)"
                    return False

                count = self._cf.CFArrayGetCount(dev_list)
                if count <= 0:
                    self.error = "Nenhum trackpad Apple detectado no macOS"
                    return False

                self._callback_ref = MTContactCallback(self._handle_frame)
                for i in range(count):
                    dev = self._cf.CFArrayGetValueAtIndex(dev_list, i)
                    if not dev:
                        continue
                    self._cf.CFRetain(dev)
                    self._lib.MTRegisterContactFrameCallback(dev, self._callback_ref)
                    self._lib.MTDeviceStart(dev, 0)
                    self._devices.append(dev)

                self._cf.CFRelease(dev_list)
                if not self._devices:
                    self.error = "Falha ao iniciar dispositivos Multitouch"
                    return False

                self._running = True
                self.registered = True
                self.error = None
                return True
            except Exception as exc:
                self.error = f"MultitouchSupport erro: {exc}"
                self.registered = False
                return False

    def stop(self) -> None:
        with self._lock:
            if not self._lib:
                return
            for dev in self._devices:
                try:
                    if self._callback_ref is not None:
                        self._lib.MTUnregisterContactFrameCallback(dev, self._callback_ref)
                    self._lib.MTDeviceStop(dev)
                    if self._cf is not None:
                        self._cf.CFRelease(dev)
                except Exception:
                    pass
            self._devices.clear()
            self._running = False
            self.registered = False

    def _handle_frame(self, device, touches_ptr, num_touches: int, timestamp: float, frame: int) -> int:
        try:
            contacts = []
            max_n = min(int(num_touches), 5)
            for i in range(max_n):
                t = touches_ptr[i]
                state = int(t.state)
                tipswitch = 1 if state in (_STATE_MAKE_TOUCH, _STATE_TOUCHING, _STATE_BREAK_TOUCH) else 0
                xn = max(0.0, min(1.0, float(t.normalized_vector.position.x)))
                # macOS normalized Y=0 is bottom, Y=1 is top -> flip to match Windows (top='A', bottom='D')
                yn = max(0.0, min(1.0, 1.0 - float(t.normalized_vector.position.y)))
                pressure = max(0, min(300, int(float(t.z_total) * 140.0)))
                contacts.append({
                    "confidence": 1,
                    "tipswitch": tipswitch,
                    "id": int(t.finger_id if t.finger_id >= 0 else t.path_index),
                    "x": int(xn * 7612),
                    "y": int(yn * 5065),
                    "xn": xn,
                    "yn": yn,
                    "width": 0,
                    "height": 0,
                    "pressure": pressure,
                    "size": 0,
                    "touch_maj": int(max(0.0, float(t.major_axis)) * 10),
                    "touch_min": int(max(0.0, float(t.minor_axis)) * 10),
                    "orient": 0,
                    "finger": i,
                    "state": state,
                })

            now = time.monotonic()
            rep = {
                "ts": now,
                "source": "macMT",
                "contacts": contacts,
                "count": len(contacts),
                "scan_time": 0,
                "mech_force": 0,
                "button": 0,
            }
            self.report_count += 1
            self.last_report_ts = now
            self._on_report(rep)
        except Exception:
            pass
        return 0
