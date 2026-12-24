"""
Gesture episode segmentation, feature extraction, matching engine,
presets, and JSON persistence.
"""

from __future__ import annotations

from collections import Counter
import json
import math
from pathlib import Path
import threading
import time
from typing import Dict, List, Optional, Tuple
import uuid

DATA_FILE = Path(__file__).parent / "gestures.json"
DEFAULT_DATA_FILE = Path(__file__).parent / "gestures.default.json"

RELEASE_GRACE_SEC = 0.095  # tolerate brief dropouts while lifting fingers
RESAMPLE_POINTS = 24
COOLDOWN_SEC = 0.38
ZONE_TAP_COOLDOWN_SEC = 0.06  # fast repeated taps/clicks on quadrant buttons

ZONE_COLS = "1234"
ZONE_ROWS = "ABCD"
ALL_ZONES = [f"{c}{r}" for r in ZONE_ROWS for c in ZONE_COLS]


def zone_of(xn: float, yn: float) -> str:
    """Map normalized trackpad coordinates (0..1, 0..1) to 4x4 grid zone '1A'..'4D'."""
    col = min(3, max(0, int(xn * 4.0)))
    row = min(3, max(0, int(yn * 4.0)))
    return f"{ZONE_COLS[col]}{ZONE_ROWS[row]}"


KIND_LABELS = {
    "tap": "Toque rápido",
    "click": "Clique físico",
    "pinch_in": "Pinça fechando",
    "pinch_out": "Pinça abrindo",
    "rotate_cw": "Rotação horária",
    "rotate_ccw": "Rotação anti-horária",
    "swipe_up": "Deslize para cima",
    "swipe_down": "Deslize para baixo",
    "swipe_left": "Deslize para esquerda",
    "swipe_right": "Deslize para direita",
    "zone_hold_tap": "Segurar + tocar quadrante",
    "custom": "Trajetória livre",
}

DEFAULT_PRESETS: List[dict] = [
    {
        "id": "preset-5f-pinch-in",
        "name": "5 dedos — Pinça fechando",
        "enabled": True,
        "threshold": 65,
        "allow_finger_tolerance": False,
        "require_click": False,
        "action": {"type": "quick", "value": "task_view"},
        "signature": {
            "finger_count": 5,
            "kind": "pinch_in",
            "dx": 0.0,
            "dy": 0.0,
            "path_len": 0.06,
            "spread_delta": -0.11,
            "rotation_deg": 0.0,
            "duration_ms": 280,
            "clicked": False,
            "centroid_path": [[0.0, 0.0]] * RESAMPLE_POINTS,
            "spread_series": [round(1.0 - i / (RESAMPLE_POINTS - 1), 3) for i in range(RESAMPLE_POINTS)],
        },
    },
    {
        "id": "preset-5f-pinch-out",
        "name": "5 dedos — Pinça abrindo",
        "enabled": True,
        "threshold": 65,
        "allow_finger_tolerance": False,
        "require_click": False,
        "action": {"type": "quick", "value": "show_desktop"},
        "signature": {
            "finger_count": 5,
            "kind": "pinch_out",
            "dx": 0.0,
            "dy": 0.0,
            "path_len": 0.06,
            "spread_delta": 0.11,
            "rotation_deg": 0.0,
            "duration_ms": 280,
            "clicked": False,
            "centroid_path": [[0.0, 0.0]] * RESAMPLE_POINTS,
            "spread_series": [round(i / (RESAMPLE_POINTS - 1), 3) for i in range(RESAMPLE_POINTS)],
        },
    },
    {
        "id": "preset-5f-tap",
        "name": "5 dedos — Toque rápido",
        "enabled": False,
        "threshold": 70,
        "allow_finger_tolerance": False,
        "require_click": False,
        "action": {"type": "quick", "value": "search"},
        "signature": {
            "finger_count": 5,
            "kind": "tap",
            "dx": 0.0,
            "dy": 0.0,
            "path_len": 0.01,
            "spread_delta": 0.0,
            "rotation_deg": 0.0,
            "duration_ms": 140,
            "clicked": False,
            "centroid_path": [[0.0, 0.0]] * RESAMPLE_POINTS,
            "spread_series": [0.5] * RESAMPLE_POINTS,
        },
    },
    {
        "id": "preset-4f-rot-cw",
        "name": "4 dedos — Girar horário",
        "enabled": False,
        "threshold": 65,
        "allow_finger_tolerance": False,
        "require_click": False,
        "action": {"type": "quick", "value": "vol_up"},
        "signature": {
            "finger_count": 4,
            "kind": "rotate_cw",
            "dx": 0.0,
            "dy": 0.0,
            "path_len": 0.04,
            "spread_delta": 0.0,
            "rotation_deg": 28.0,
            "duration_ms": 300,
            "clicked": False,
            "centroid_path": [[0.0, 0.0]] * RESAMPLE_POINTS,
            "spread_series": [0.5] * RESAMPLE_POINTS,
        },
    },
    {
        "id": "preset-4f-rot-ccw",
        "name": "4 dedos — Girar anti-horário",
        "enabled": False,
        "threshold": 65,
        "allow_finger_tolerance": False,
        "require_click": False,
        "action": {"type": "quick", "value": "vol_down"},
        "signature": {
            "finger_count": 4,
            "kind": "rotate_ccw",
            "dx": 0.0,
            "dy": 0.0,
            "path_len": 0.04,
            "spread_delta": 0.0,
            "rotation_deg": -28.0,
            "duration_ms": 300,
            "clicked": False,
            "centroid_path": [[0.0, 0.0]] * RESAMPLE_POINTS,
            "spread_series": [0.5] * RESAMPLE_POINTS,
        },
    },
    {
        "id": "preset-vol-down-1d1a",
        "name": "Volume − (segurar 1D + 1A)",
        "enabled": True,
        "threshold": 68,
        "allow_finger_tolerance": False,
        "require_click": False,
        "repeat_on_hold": True,
        "repeat_delay_ms": 250,
        "repeat_interval_ms": 95,
        "haptic": "light",
        "action": {"type": "quick", "value": "vol_down"},
        "signature": {
            "finger_count": 2,
            "kind": "zone_hold_tap",
            "hold_zone": "1D",
            "tap_zone": "1A",
            "dx": 0.0,
            "dy": 0.0,
            "path_len": 0.0,
            "spread_delta": 0.0,
            "rotation_deg": 0.0,
            "duration_ms": 0,
            "clicked": False,
            "centroid_path": [],
            "spread_series": [],
        },
    },
    {
        "id": "preset-vol-up-1d2a",
        "name": "Volume + (segurar 1D + 2A)",
        "enabled": True,
        "threshold": 68,
        "allow_finger_tolerance": False,
        "require_click": False,
        "repeat_on_hold": True,
        "repeat_delay_ms": 250,
        "repeat_interval_ms": 95,
        "haptic": "light",
        "action": {"type": "quick", "value": "vol_up"},
        "signature": {
            "finger_count": 2,
            "kind": "zone_hold_tap",
            "hold_zone": "1D",
            "tap_zone": "2A",
            "dx": 0.0,
            "dy": 0.0,
            "path_len": 0.0,
            "spread_delta": 0.0,
            "rotation_deg": 0.0,
            "duration_ms": 0,
            "clicked": False,
            "centroid_path": [],
            "spread_series": [],
        },
    },
    {
        "id": "preset-play-pause-1d3a",
        "name": "Play / Pause (segurar 1D + 3A)",
        "enabled": True,
        "threshold": 68,
        "allow_finger_tolerance": False,
        "require_click": False,
        "repeat_on_hold": False,
        "repeat_delay_ms": 250,
        "repeat_interval_ms": 95,
        "haptic": "medium",
        "action": {"type": "quick", "value": "play_pause"},
        "signature": {
            "finger_count": 2,
            "kind": "zone_hold_tap",
            "hold_zone": "1D",
            "tap_zone": "3A",
            "dx": 0.0,
            "dy": 0.0,
            "path_len": 0.0,
            "spread_delta": 0.0,
            "rotation_deg": 0.0,
            "duration_ms": 0,
            "clicked": False,
            "centroid_path": [],
            "spread_series": [],
        },
    },
    {
        "id": "preset-3f-click",
        "name": "3 dedos — Clique físico",
        "enabled": False,
        "threshold": 70,
        "allow_finger_tolerance": False,
        "require_click": True,
        "action": {"type": "quick", "value": "close_tab"},
        "signature": {
            "finger_count": 3,
            "kind": "click",
            "dx": 0.0,
            "dy": 0.0,
            "path_len": 0.01,
            "spread_delta": 0.0,
            "rotation_deg": 0.0,
            "duration_ms": 180,
            "clicked": True,
            "centroid_path": [[0.0, 0.0]] * RESAMPLE_POINTS,
            "spread_series": [0.5] * RESAMPLE_POINTS,
        },
    },
]


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------
def _centroid(points: List[Tuple[float, float]]) -> Tuple[float, float]:
    n = len(points)
    return sum(p[0] for p in points) / n, sum(p[1] for p in points) / n


def _spread(points: List[Tuple[float, float]], cx: float, cy: float) -> float:
    n = len(points)
    if n < 2:
        return 0.0
    # Aspect-corrected (Magic Trackpad 2 physical ratio is ~1.392 : 1)
    return sum(math.hypot((p[0] - cx) * 1.392, p[1] - cy) for p in points) / n


def _resample_path(pts: List[Tuple[float, float]], n: int = RESAMPLE_POINTS) -> List[Tuple[float, float]]:
    if not pts:
        return [(0.0, 0.0)] * n
    if len(pts) == 1:
        return [pts[0]] * n

    dists = [0.0]
    for i in range(1, len(pts)):
        dists.append(dists[-1] + math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]))
    total = dists[-1]
    if total < 1e-6:
        return [pts[0]] * n

    out = [pts[0]]
    idx = 1
    for k in range(1, n - 1):
        target = (k / (n - 1)) * total
        while idx < len(dists) - 1 and dists[idx] < target:
            idx += 1
        d0, d1 = dists[idx - 1], dists[idx]
        span = d1 - d0
        t = 0.0 if span < 1e-9 else (target - d0) / span
        x = pts[idx - 1][0] + t * (pts[idx][0] - pts[idx - 1][0])
        y = pts[idx - 1][1] + t * (pts[idx][1] - pts[idx - 1][1])
        out.append((x, y))
    out.append(pts[-1])
    return out


def _normalize_path(pts: List[Tuple[float, float]]) -> List[List[float]]:
    res = _resample_path(pts, RESAMPLE_POINTS)
    mx = sum(p[0] for p in res) / len(res)
    my = sum(p[1] for p in res) / len(res)
    centered = [(p[0] - mx, p[1] - my) for p in res]
    max_r = max((math.hypot(p[0], p[1]) for p in centered), default=0.0)
    if max_r < 0.012:
        return [[0.0, 0.0] for _ in centered]
    return [[round(p[0] / max_r, 4), round(p[1] / max_r, 4)] for p in centered]


def _normalize_series(vals: List[float], n: int = RESAMPLE_POINTS) -> List[float]:
    if not vals:
        return [0.5] * n
    if len(vals) == 1:
        return [0.5] * n
    out = []
    for k in range(n):
        pos = (k / (n - 1)) * (len(vals) - 1)
        i = int(pos)
        frac = pos - i
        j = min(i + 1, len(vals) - 1)
        out.append(vals[i] * (1.0 - frac) + vals[j] * frac)
    lo, hi = min(out), max(out)
    if hi - lo < 0.015:
        return [0.5] * n
    return [round((v - lo) / (hi - lo), 3) for v in out]


def _unwrap_angle_diff(a: float, b: float) -> float:
    d = b - a
    while d > math.pi:
        d -= 2 * math.pi
    while d < -math.pi:
        d += 2 * math.pi
    return d


def _classify_kind(
    dx: float,
    dy: float,
    path_len: float,
    spread_delta: float,
    rotation_deg: float,
    clicked: bool,
    duration_ms: int,
) -> str:
    net_dist = math.hypot(dx * 1.392, dy)
    straightness = (net_dist / path_len) if path_len > 1e-6 else 1.0

    # Pinch has strong spread change
    if abs(spread_delta) >= 0.055 and abs(spread_delta) >= net_dist * 0.42:
        return "pinch_out" if spread_delta > 0 else "pinch_in"

    # Rotation
    if abs(rotation_deg) >= 18.0 and abs(rotation_deg) >= net_dist * 90.0:
        return "rotate_cw" if rotation_deg > 0 else "rotate_ccw"

    # Tap / Click
    if path_len < 0.065 and abs(spread_delta) < 0.045 and duration_ms < 520:
        return "click" if clicked else "tap"

    # Directional swipe
    if net_dist >= 0.085 and straightness >= 0.72:
        if abs(dx) * 1.392 >= abs(dy):
            return "swipe_right" if dx > 0 else "swipe_left"
        return "swipe_down" if dy > 0 else "swipe_up"

    if path_len >= 0.085:
        return "custom"

    return "click" if clicked else "tap"


def _compute_rotation_deg(frames: List[List[Tuple[int, float, float]]]) -> float:
    """Compute cumulative angular rotation using matching contact IDs."""
    if len(frames) < 2:
        return 0.0
    total = 0.0
    prev_map = {cid: (x, y) for cid, x, y in frames[0]}
    prev_c = _centroid([(x, y) for _, x, y in frames[0]])
    for frame in frames[1:]:
        cur_map = {cid: (x, y) for cid, x, y in frame}
        cur_c = _centroid([(x, y) for _, x, y in frame])
        common = [cid for cid in cur_map if cid in prev_map]
        if len(common) >= 2:
            diffs = []
            for cid in common:
                px, py = prev_map[cid]
                cx, cy = cur_map[cid]
                vpx, vpy = (px - prev_c[0]) * 1.392, py - prev_c[1]
                vcx, vcy = (cx - cur_c[0]) * 1.392, cy - cur_c[1]
                if math.hypot(vpx, vpy) > 0.025 and math.hypot(vcx, vcy) > 0.025:
                    a0 = math.atan2(vpy, vpx)
                    a1 = math.atan2(vcy, vcx)
                    diffs.append(_unwrap_angle_diff(a0, a1))
            if diffs:
                # median resists single-finger jitter
                diffs.sort()
                step = diffs[len(diffs) // 2]
                if abs(step) < 0.7:
                    total += step
        prev_map = cur_map
        prev_c = cur_c
    return math.degrees(total)


def build_signature(frames: List[dict]) -> Optional[dict]:
    """Extract a normalized gesture signature from raw episode frames."""
    if not frames:
        return None

    # Find highest finger count sustained for >=2 frames (or >=1 if very short)
    counts = Counter(len(f["active"]) for f in frames if f["active"])
    if not counts:
        return None

    sustained = [c for c, freq in counts.items() if freq >= 2]
    finger_count = max(sustained) if sustained else max(counts.keys())

    # Use frames that have peak finger count (allow slight stagger at edges)
    core = [f for f in frames if len(f["active"]) == finger_count]
    if len(core) < 2:
        core = [f for f in frames if len(f["active"]) >= max(1, finger_count - 1)]
    if not core:
        return None

    centroids = []
    spreads = []
    finger_tracks = []
    for f in core:
        pts = [(c["xn"], c["yn"]) for c in f["active"]]
        cx, cy = _centroid(pts)
        centroids.append((cx, cy))
        spreads.append(_spread(pts, cx, cy))
        finger_tracks.append([(c["id"], c["xn"], c["yn"]) for c in f["active"]])

    path_len = 0.0
    for i in range(1, len(centroids)):
        path_len += math.hypot(
            (centroids[i][0] - centroids[i - 1][0]) * 1.392,
            centroids[i][1] - centroids[i - 1][1],
        )

    dx = centroids[-1][0] - centroids[0][0]
    dy = centroids[-1][1] - centroids[0][1]

    # Average first/last few samples for noise-free spread delta
    k = max(1, min(3, len(spreads) // 4))
    spread_start = sum(spreads[:k]) / k
    spread_end = sum(spreads[-k:]) / k
    spread_delta = spread_end - spread_start

    rotation_deg = _compute_rotation_deg(finger_tracks)
    duration_ms = int((frames[-1]["ts"] - frames[0]["ts"]) * 1000)
    clicked = any(f["button"] for f in frames)

    kind = _classify_kind(dx, dy, path_len, spread_delta, rotation_deg, clicked, duration_ms)

    # Also build raw centroid path normalized for SVG preview
    aspect_pts = [(p[0] * 1.392, p[1]) for p in centroids]
    norm_path = _normalize_path(aspect_pts)
    norm_spread = _normalize_series(spreads)

    return {
        "finger_count": finger_count,
        "kind": kind,
        "dx": round(dx, 4),
        "dy": round(dy, 4),
        "path_len": round(path_len, 4),
        "spread_delta": round(spread_delta, 4),
        "rotation_deg": round(rotation_deg, 1),
        "duration_ms": duration_ms,
        "clicked": clicked,
        "centroid_path": norm_path,
        "spread_series": norm_spread,
        # Preview trail in 0..1 trackpad coordinates
        "preview_path": [
            [round(p[0], 4), round(p[1], 4)]
            for p in _resample_path(centroids, 28)
        ],
    }


def _path_similarity(a: List[List[float]], b: List[List[float]]) -> float:
    """Compare two normalized 24-point centroid paths (0..100)."""
    if not a or not b or len(a) != len(b):
        return 0.0
    total_d = 0.0
    for pa, pb in zip(a, b):
        total_d += math.hypot(pa[0] - pb[0], pa[1] - pb[1])
    mean_d = total_d / len(a)
    # Direction-vector cosine similarity adds robustness to shape matching
    cos_sum = 0.0
    cos_cnt = 0
    for i in range(1, len(a)):
        va_x, va_y = a[i][0] - a[i - 1][0], a[i][1] - a[i - 1][1]
        vb_x, vb_y = b[i][0] - b[i - 1][0], b[i][1] - b[i - 1][1]
        ma = math.hypot(va_x, va_y)
        mb = math.hypot(vb_x, vb_y)
        if ma > 1e-4 and mb > 1e-4:
            cos_sum += (va_x * vb_x + va_y * vb_y) / (ma * mb)
            cos_cnt += 1
    dist_score = max(0.0, 1.0 - mean_d / 1.15)
    if cos_cnt == 0:
        return dist_score * 100.0
    dir_score = max(0.0, (cos_sum / cos_cnt + 1.0) * 0.5)
    return (0.55 * dist_score + 0.45 * dir_score) * 100.0


def match_score(obs: dict, gesture: dict) -> float:
    """Return a 0..100 similarity score between an observed signature and a saved gesture."""
    tpl = gesture.get("signature") or {}
    if not tpl:
        return 0.0

    # Finger count check
    fc_diff = abs(obs["finger_count"] - tpl.get("finger_count", 0))
    if gesture.get("allow_finger_tolerance"):
        if fc_diff > 1:
            return 0.0
        fc_penalty = 8.0 if fc_diff == 1 else 0.0
    else:
        if fc_diff != 0:
            return 0.0
        fc_penalty = 0.0

    # Optional physical click requirement
    if gesture.get("require_click") and not obs.get("clicked"):
        return 0.0

    kind_tpl = tpl.get("kind", "custom")
    kind_obs = obs.get("kind", "custom")

    # Zone hold+tap gestures are evaluated in real time, not at episode end
    if kind_tpl == "zone_hold_tap":
        return 0.0

    # Tap / Click
    if kind_tpl in ("tap", "click"):
        if kind_tpl == "click" and not obs.get("clicked"):
            return 0.0
        if obs["path_len"] > 0.095 or abs(obs["spread_delta"]) > 0.07:
            return 0.0
        if obs["duration_ms"] > 650:
            return 0.0
        score = 96.0 - obs["path_len"] * 220.0 - abs(obs["spread_delta"]) * 180.0
        return max(0.0, min(100.0, score - fc_penalty))

    # Pinch in / out
    if kind_tpl in ("pinch_in", "pinch_out"):
        sign = -1.0 if kind_tpl == "pinch_in" else 1.0
        signed_obs = obs["spread_delta"] * sign
        if signed_obs < 0.032:
            return 0.0
        tpl_mag = max(0.075, abs(tpl.get("spread_delta", 0.1)))
        mag_ratio = min(1.35, signed_obs / tpl_mag)
        base = 70.0 + min(30.0, mag_ratio * 24.0)
        if kind_obs == kind_tpl:
            base = max(base, 82.0)
        # Penalize huge unrelated translation
        if obs["path_len"] > 0.35:
            base -= (obs["path_len"] - 0.35) * 60.0
        return max(0.0, min(100.0, base - fc_penalty))

    # Rotation
    if kind_tpl in ("rotate_cw", "rotate_ccw"):
        sign = 1.0 if kind_tpl == "rotate_cw" else -1.0
        signed_rot = obs["rotation_deg"] * sign
        if signed_rot < 10.0:
            return 0.0
        tpl_mag = max(18.0, abs(tpl.get("rotation_deg", 25.0)))
        ratio = min(1.3, signed_rot / tpl_mag)
        base = 68.0 + min(32.0, ratio * 25.0)
        if kind_obs == kind_tpl:
            base = max(base, 84.0)
        return max(0.0, min(100.0, base - fc_penalty))

    # Directional swipes
    if kind_tpl.startswith("swipe_"):
        if obs["path_len"] < 0.065:
            return 0.0
        expected = {
            "swipe_up": (0.0, -1.0),
            "swipe_down": (0.0, 1.0),
            "swipe_left": (-1.0, 0.0),
            "swipe_right": (1.0, 0.0),
        }[kind_tpl]
        vx, vy = obs["dx"] * 1.392, obs["dy"]
        vm = math.hypot(vx, vy)
        if vm < 0.055:
            return 0.0
        dot = (vx * expected[0] + vy * expected[1]) / vm
        if dot < 0.55:
            return 0.0
        straightness = vm / max(obs["path_len"], 1e-6)
        shape = _path_similarity(obs["centroid_path"], tpl.get("centroid_path", []))
        score = 50.0 * max(0.0, dot) + 25.0 * min(1.0, straightness) + 25.0 * (shape / 100.0)
        return max(0.0, min(100.0, score - fc_penalty))

    # Custom drawn path
    if obs["path_len"] < 0.06:
        return 0.0
    shape = _path_similarity(obs["centroid_path"], tpl.get("centroid_path", []))
    # Factor in start-to-end angle
    tvx, tvy = tpl.get("dx", 0.0) * 1.392, tpl.get("dy", 0.0)
    ovx, ovy = obs["dx"] * 1.392, obs["dy"]
    tm, om = math.hypot(tvx, tvy), math.hypot(ovx, ovy)
    if tm > 0.06 and om > 0.06:
        ang = (tvx * ovx + tvy * ovy) / (tm * om)
        ang_score = max(0.0, (ang + 1.0) * 50.0)
        score = 0.78 * shape + 0.22 * ang_score
    else:
        score = shape
    return max(0.0, min(100.0, score - fc_penalty))


# ---------------------------------------------------------------------------
# Gesture store & recognizer
# ---------------------------------------------------------------------------
class GestureManager:
    def __init__(self, data_file: Path = DATA_FILE) -> None:
        self._data_file = data_file
        self._lock = threading.RLock()
        self.gestures: List[dict] = []
        self.paused: bool = False
        self.recording: bool = False
        self._frames: List[dict] = []
        self._last_active_ts: float = 0.0
        self._last_trigger_ts: float = 0.0
        self._prev_active_ids: set = set()
        self._prev_button: int = 0
        self._cur_active_zones: List[Tuple[int, str]] = []
        self._zone_triggered_in_episode: bool = False
        self._last_zone_trigger_ts: Dict[str, float] = {}
        self._zone_hold_state: Dict[str, dict] = {}  # gid -> {started_ts, next_ts}
        self.recent_log: List[dict] = []
        self.load()

    def load(self) -> None:
        with self._lock:
            if self._data_file.exists():
                try:
                    raw = json.loads(self._data_file.read_text(encoding="utf-8"))
                    if isinstance(raw, list):
                        self.gestures = raw
                        return
                except Exception:
                    pass
            # Load bundled defaults (5-finger pinches + 1D volume/play-pause)
            if DEFAULT_DATA_FILE.exists():
                try:
                    raw = json.loads(DEFAULT_DATA_FILE.read_text(encoding="utf-8"))
                    if isinstance(raw, list):
                        self.gestures = raw
                        self.save()
                        return
                except Exception:
                    pass
            self.gestures = json.loads(json.dumps(DEFAULT_PRESETS[:2]))
            self.save()

    def save(self) -> None:
        with self._lock:
            self._data_file.write_text(
                json.dumps(self.gestures, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

    def upsert_gesture(self, data: dict) -> dict:
        with self._lock:
            gid = data.get("id") or f"g-{uuid.uuid4().hex[:8]}"
            item = {
                "id": gid,
                "name": str(data.get("name", "Novo gesto")).strip() or "Novo gesto",
                "enabled": bool(data.get("enabled", True)),
                "threshold": max(40, min(95, int(data.get("threshold", 68)))),
                "allow_finger_tolerance": bool(data.get("allow_finger_tolerance", False)),
                "require_click": bool(data.get("require_click", False)),
                "repeat_on_hold": bool(data.get("repeat_on_hold", False)),
                "repeat_delay_ms": max(120, min(1000, int(data.get("repeat_delay_ms", 250)))),
                "repeat_interval_ms": max(50, min(600, int(data.get("repeat_interval_ms", 95)))),
                "haptic": str(data.get("haptic", "medium")).lower(),
                "action": data.get("action") or {"type": "quick", "value": "task_view"},
                "signature": data.get("signature") or {},
            }
            for i, g in enumerate(self.gestures):
                if g.get("id") == gid:
                    self.gestures[i] = item
                    self.save()
                    return item
            self.gestures.append(item)
            self.save()
            return item

    def delete_gesture(self, gid: str) -> bool:
        with self._lock:
            before = len(self.gestures)
            self.gestures = [g for g in self.gestures if g.get("id") != gid]
            if len(self.gestures) != before:
                self.save()
                return True
            return False

    def toggle_gesture(self, gid: str, enabled: Optional[bool] = None) -> Optional[dict]:
        with self._lock:
            for g in self.gestures:
                if g.get("id") == gid:
                    g["enabled"] = (not g.get("enabled", True)) if enabled is None else bool(enabled)
                    self.save()
                    return g
            return None

    def get_gesture(self, gid: str) -> Optional[dict]:
        with self._lock:
            for g in self.gestures:
                if g.get("id") == gid:
                    return g
            return None

    def add_preset(self, preset_id: str) -> Optional[dict]:
        for p in DEFAULT_PRESETS:
            if p["id"] == preset_id:
                clone = json.loads(json.dumps(p))
                clone["id"] = f"g-{uuid.uuid4().hex[:8]}"
                clone["enabled"] = True
                return self.upsert_gesture(clone)
        return None

    def start_recording(self) -> None:
        with self._lock:
            self.recording = True
            self._frames = []
            self._last_active_ts = 0.0

    def cancel_recording(self) -> None:
        with self._lock:
            self.recording = False
            self._frames = []
            self._last_active_ts = 0.0

    def process_report(self, rep: dict) -> Optional[dict]:
        """Backward-compatible wrapper returning the first emitted event if any."""
        events = self.process_report_events(rep)
        return events[0] if events else None

    def process_report_events(self, rep: dict) -> List[dict]:
        """
        Feed a parsed HID report into both the real-time zone hold+tap detector
        and the normal episode tracker. Returns 0+ events immediately.
        """
        now = rep["ts"]
        active = [c for c in rep["contacts"] if c.get("tipswitch")]
        button = int(rep.get("button", 0))
        events: List[dict] = []

        with self._lock:
            cur_ids = {c["id"] for c in active}
            new_ids = cur_ids - self._prev_active_ids
            button_rise = (button == 1 and self._prev_button == 0)
            self._cur_active_zones = [(c["id"], zone_of(c["xn"], c["yn"])) for c in active]

            # Update hold-to-repeat state continuously
            if active and not self.recording and not self.paused:
                self._sync_zone_hold_state(now)
            else:
                self._zone_hold_state.clear()

            # Evaluate real-time zone hold+tap gestures while fingers stay on pad
            if active and not self.recording and not self.paused and (new_ids or button_rise):
                zone_events = self._eval_zone_hold_tap(active, new_ids, button_rise, now)
                if zone_events:
                    self._zone_triggered_in_episode = True
                    events.extend(zone_events)

            self._prev_active_ids = cur_ids
            self._prev_button = button

            if active:
                self._frames.append({
                    "ts": now,
                    "active": active,
                    "button": button,
                })
                self._last_active_ts = now
                return events

            # No active fingers — check if an episode just ended
            if self._frames and (now - self._last_active_ts) >= RELEASE_GRACE_SEC:
                frames = self._frames
                was_zone = self._zone_triggered_in_episode
                self._frames = []
                self._zone_triggered_in_episode = False
                self._zone_hold_state.clear()
                self._cur_active_zones = []
                if not was_zone or self.recording:
                    ev = self._finalize_episode(frames, now)
                    if ev is not None:
                        events.append(ev)

        return events

    def _is_zone_pair_active(self, g: dict, contacts_z: List[Tuple[int, str]]) -> bool:
        if len(contacts_z) < 2:
            return False
        sig = g.get("signature") or {}
        hold_zone = str(sig.get("hold_zone", "")).upper()
        tap_zone = str(sig.get("tap_zone", "")).upper()
        if not hold_zone or not tap_zone:
            return False
        anchors = [cid for cid, z in contacts_z if z == hold_zone]
        if not anchors:
            return False
        anchor_id = anchors[0]
        if not any(cid != anchor_id and z == tap_zone for cid, z in contacts_z):
            return False
        if g.get("require_click") and not self._prev_button:
            return False
        return True

    def _sync_zone_hold_state(self, now: float) -> None:
        contacts_z = self._cur_active_zones
        active_gids = set()
        for g in self.gestures:
            if not g.get("enabled") or not g.get("repeat_on_hold"):
                continue
            if (g.get("signature") or {}).get("kind") != "zone_hold_tap":
                continue
            if self._is_zone_pair_active(g, contacts_z):
                gid = g["id"]
                active_gids.add(gid)
                if gid not in self._zone_hold_state:
                    delay_sec = max(0.12, float(g.get("repeat_delay_ms", 250)) / 1000.0)
                    self._zone_hold_state[gid] = {
                        "started_ts": now,
                        "next_ts": now + delay_sec,
                    }
        for gid in list(self._zone_hold_state.keys()):
            if gid not in active_gids:
                del self._zone_hold_state[gid]

    def check_hold_repeats(self) -> List[dict]:
        """Emit repeat events for any active zone_hold_tap gestures held past their delay."""
        now = time.monotonic()
        out: List[dict] = []
        with self._lock:
            if self.recording or self.paused or not self._zone_hold_state:
                return out
            contacts_z = self._cur_active_zones
            for g in self.gestures:
                gid = g["id"]
                st = self._zone_hold_state.get(gid)
                if not st or not g.get("enabled") or not g.get("repeat_on_hold"):
                    continue
                if not self._is_zone_pair_active(g, contacts_z):
                    del self._zone_hold_state[gid]
                    continue
                if now >= st["next_ts"]:
                    interval_sec = max(0.05, float(g.get("repeat_interval_ms", 95)) / 1000.0)
                    st["next_ts"] = now + interval_sec
                    self._zone_triggered_in_episode = True
                    sig = g.get("signature") or {}
                    entry = {
                        "event": "gesture",
                        "time": time.strftime("%H:%M:%S"),
                        "finger_count": len(contacts_z),
                        "kind": "zone_hold_tap",
                        "kind_label": f"Segurando {sig.get('hold_zone')} + {sig.get('tap_zone')}",
                        "hold_zone": sig.get("hold_zone"),
                        "tap_zone": sig.get("tap_zone"),
                        "spread_delta": 0.0,
                        "rotation_deg": 0.0,
                        "path_len": 0.0,
                        "duration_ms": int((now - st["started_ts"]) * 1000),
                        "clicked": bool(self._prev_button),
                        "repeat": True,
                        "haptic": g.get("haptic", "light"),
                        "best_name": g["name"],
                        "best_score": 100.0,
                        "triggered": True,
                        "matched_gesture": g,
                    }
                    # Avoid flooding log on continuous repeat — update top entry if same gesture
                    if (
                        self.recent_log
                        and self.recent_log[0].get("repeat")
                        and self.recent_log[0].get("best_name") == g["name"]
                    ):
                        self.recent_log[0]["time"] = entry["time"]
                        self.recent_log[0]["duration_ms"] = entry["duration_ms"]
                    else:
                        self.recent_log.insert(0, {k: v for k, v in entry.items() if k != "matched_gesture"})
                        if len(self.recent_log) > 40:
                            self.recent_log = self.recent_log[:40]
                    out.append(entry)
        return out

    def _eval_zone_hold_tap(
        self,
        active: List[dict],
        new_ids: set,
        button_rise: bool,
        now: float,
    ) -> List[dict]:
        if len(active) < 2:
            return []

        # Map each active contact to its 4x4 zone
        contacts_z = [(c["id"], zone_of(c["xn"], c["yn"])) for c in active]
        out: List[dict] = []

        for g in self.gestures:
            if not g.get("enabled"):
                continue
            sig = g.get("signature") or {}
            if sig.get("kind") != "zone_hold_tap":
                continue

            hold_zone = str(sig.get("hold_zone", "")).upper()
            tap_zone = str(sig.get("tap_zone", "")).upper()
            if not hold_zone or not tap_zone:
                continue

            # Must have an anchor finger held in hold_zone (that isn't the sole finger)
            # Prefer a finger that was already down (not newly landed) as the anchor
            existing_anchors = [cid for cid, z in contacts_z if z == hold_zone and cid not in new_ids]
            all_anchors = [cid for cid, z in contacts_z if z == hold_zone]
            if not all_anchors:
                continue

            gid = g["id"]
            last_t = self._last_zone_trigger_ts.get(gid, 0.0)
            require_click = bool(g.get("require_click", False))

            triggered_here = False
            if require_click:
                if button_rise:
                    anchor_id = existing_anchors[0] if existing_anchors else all_anchors[0]
                    if any(cid != anchor_id and z == tap_zone for cid, z in contacts_z):
                        triggered_here = (now - last_t) >= ZONE_TAP_COOLDOWN_SEC
            else:
                # Fire immediately when a NEW finger lands in tap_zone while anchor is held
                anchor_pool = existing_anchors if existing_anchors else all_anchors
                anchor_id = anchor_pool[0]
                if any(cid in new_ids and cid != anchor_id and z == tap_zone for cid, z in contacts_z):
                    triggered_here = (now - last_t) >= ZONE_TAP_COOLDOWN_SEC
                # Also allow repeated physical clicks while keeping the finger resting in tap_zone
                elif button_rise and any(cid != anchor_id and z == tap_zone for cid, z in contacts_z):
                    triggered_here = (now - last_t) >= 0.14

            if not triggered_here:
                continue

            self._last_zone_trigger_ts[gid] = now
            entry = {
                "event": "gesture",
                "time": time.strftime("%H:%M:%S"),
                "finger_count": len(active),
                "kind": "zone_hold_tap",
                "kind_label": f"Segurar {hold_zone} + {'clicar' if require_click else 'tocar'} {tap_zone}",
                "hold_zone": hold_zone,
                "tap_zone": tap_zone,
                "spread_delta": 0.0,
                "rotation_deg": 0.0,
                "path_len": 0.0,
                "duration_ms": 0,
                "clicked": bool(button_rise),
                "haptic": g.get("haptic", "medium"),
                "best_name": g["name"],
                "best_score": 100.0,
                "triggered": True,
                "matched_gesture": g,
            }
            self.recent_log.insert(0, {k: v for k, v in entry.items() if k != "matched_gesture"})
            if len(self.recent_log) > 40:
                self.recent_log = self.recent_log[:40]
            out.append(entry)

        return out

    def check_idle_timeout(self) -> Optional[dict]:
        """Called periodically in case the last HID packet stopped right after lift."""
        now = time.monotonic()
        with self._lock:
            if self._frames and (now - self._last_active_ts) >= RELEASE_GRACE_SEC:
                frames = self._frames
                was_zone = self._zone_triggered_in_episode
                self._frames = []
                self._zone_triggered_in_episode = False
                self._zone_hold_state.clear()
                self._cur_active_zones = []
                self._prev_active_ids = set()
                self._prev_button = 0
                if not was_zone or self.recording:
                    return self._finalize_episode(frames, now)
        return None

    def _finalize_episode(self, frames: List[dict], now: float) -> Optional[dict]:
        sig = build_signature(frames)
        if sig is None:
            return None

        if self.recording:
            self.recording = False
            return {
                "event": "recorded",
                "signature": sig,
                "kind_label": KIND_LABELS.get(sig["kind"], sig["kind"]),
            }

        # Ignore 1-finger normal cursor movement in recognition log unless user has a 1-finger gesture
        has_one_finger_gesture = any(
            g.get("enabled") and (g.get("signature") or {}).get("finger_count") == 1
            for g in self.gestures
        )
        if sig["finger_count"] == 1 and not has_one_finger_gesture:
            return None

        best_gesture = None
        best_score = 0.0
        for g in self.gestures:
            if not g.get("enabled"):
                continue
            sc = match_score(sig, g)
            if sc > best_score:
                best_score = sc
                best_gesture = g

        triggered = False
        matched_info = None
        if (
            not self.paused
            and best_gesture is not None
            and best_score >= float(best_gesture.get("threshold", 68))
            and (now - self._last_trigger_ts) >= COOLDOWN_SEC
        ):
            triggered = True
            self._last_trigger_ts = now
            matched_info = best_gesture

        entry = {
            "event": "gesture",
            "time": time.strftime("%H:%M:%S"),
            "finger_count": sig["finger_count"],
            "kind": sig["kind"],
            "kind_label": KIND_LABELS.get(sig["kind"], sig["kind"]),
            "spread_delta": sig["spread_delta"],
            "rotation_deg": sig["rotation_deg"],
            "path_len": sig["path_len"],
            "duration_ms": sig["duration_ms"],
            "clicked": sig["clicked"],
            "best_name": best_gesture["name"] if best_gesture else None,
            "best_score": round(best_score, 1),
            "haptic": best_gesture.get("haptic", "light") if best_gesture else "off",
            "triggered": triggered,
            "matched_gesture": matched_info,
        }
        self.recent_log.insert(0, {k: v for k, v in entry.items() if k != "matched_gesture"})
        if len(self.recent_log) > 40:
            self.recent_log = self.recent_log[:40]
        return entry
