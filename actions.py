"""
Cross-platform action executor:
  - Windows: Win32 SendInput keyboard shortcuts, media keys, commands, URLs
  - macOS:   osascript (System Events key codes + native volume) & CoreGraphics/IOKit media keys,
             commands, URLs
"""

from __future__ import annotations

import subprocess
import sys
import webbrowser
from typing import Tuple

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

# Quick system actions catalog shown in the UI (same IDs across Windows & macOS)
QUICK_ACTIONS = [
    {"id": "task_view", "label": "Visão de Tarefas / Mission Control", "keys": "win+tab", "mac": "ctrl+up", "group": "Janelas"},
    {"id": "show_desktop", "label": "Mostrar Área de Trabalho / Mesa", "keys": "win+d", "mac": "fn+f11", "group": "Janelas"},
    {"id": "alt_tab", "label": "Alternar aplicativo (Alt/Cmd+Tab)", "keys": "alt+tab", "mac": "cmd+tab", "group": "Janelas"},
    {"id": "close_window", "label": "Fechar janela", "keys": "alt+f4", "mac": "cmd+q", "group": "Janelas"},
    {"id": "minimize_all", "label": "Minimizar janela atual", "keys": "win+down", "mac": "cmd+m", "group": "Janelas"},
    {"id": "maximize_window", "label": "Maximizar / Tela cheia", "keys": "win+up", "mac": "ctrl+cmd+f", "group": "Janelas"},
    {"id": "snap_left", "label": "Encaixar janela à esquerda", "keys": "win+left", "mac": "ctrl+win+left", "group": "Janelas"},
    {"id": "snap_right", "label": "Encaixar janela à direita", "keys": "win+right", "mac": "ctrl+win+right", "group": "Janelas"},
    {"id": "vdesk_left", "label": "Área de trabalho / Space anterior", "keys": "ctrl+win+left", "mac": "ctrl+left", "group": "Áreas de trabalho"},
    {"id": "vdesk_right", "label": "Próxima área de trabalho / Space", "keys": "ctrl+win+right", "mac": "ctrl+right", "group": "Áreas de trabalho"},
    {"id": "vdesk_new", "label": "Nova área de trabalho", "keys": "ctrl+win+d", "mac": "ctrl+up", "group": "Áreas de trabalho"},
    {"id": "close_tab", "label": "Fechar aba (Ctrl/Cmd+W)", "keys": "ctrl+w", "mac": "cmd+w", "group": "Navegação"},
    {"id": "new_tab", "label": "Nova aba (Ctrl/Cmd+T)", "keys": "ctrl+t", "mac": "cmd+t", "group": "Navegação"},
    {"id": "reopen_tab", "label": "Reabrir aba fechada", "keys": "ctrl+shift+t", "mac": "cmd+shift+t", "group": "Navegação"},
    {"id": "next_tab", "label": "Próxima aba", "keys": "ctrl+tab", "mac": "ctrl+tab", "group": "Navegação"},
    {"id": "prev_tab", "label": "Aba anterior", "keys": "ctrl+shift+tab", "mac": "ctrl+shift+tab", "group": "Navegação"},
    {"id": "nav_back", "label": "Voltar", "keys": "alt+left", "mac": "cmd+[", "group": "Navegação"},
    {"id": "nav_forward", "label": "Avançar", "keys": "alt+right", "mac": "cmd+]", "group": "Navegação"},
    {"id": "zoom_in", "label": "Zoom In", "keys": "ctrl+plus", "mac": "cmd+plus", "group": "Zoom"},
    {"id": "zoom_out", "label": "Zoom Out", "keys": "ctrl+minus", "mac": "cmd+minus", "group": "Zoom"},
    {"id": "zoom_reset", "label": "Resetar Zoom", "keys": "ctrl+0", "mac": "cmd+0", "group": "Zoom"},
    {"id": "start_menu", "label": "Menu Iniciar / Launchpad", "keys": "win", "mac": "cmd+space", "group": "Sistema"},
    {"id": "search", "label": "Pesquisa / Spotlight", "keys": "win+s", "mac": "cmd+space", "group": "Sistema"},
    {"id": "screenshot", "label": "Captura de tela (Recorte)", "keys": "win+shift+s", "mac": "cmd+shift+4", "group": "Sistema"},
    {"id": "notifications", "label": "Central de Notificações", "keys": "win+n", "mac": "win+n", "group": "Sistema"},
    {"id": "quick_settings", "label": "Configurações Rápidas", "keys": "win+a", "mac": "win+a", "group": "Sistema"},
    {"id": "task_manager", "label": "Gerenciador de Tarefas / Forçar Encerrar", "keys": "ctrl+shift+esc", "mac": "cmd+alt+esc", "group": "Sistema"},
    {"id": "explorer", "label": "Explorador de Arquivos / Finder", "keys": "win+e", "mac": "cmd+shift+a", "group": "Sistema"},
    {"id": "lock_pc", "label": "Bloquear computador", "keys": "win+l", "mac": "ctrl+cmd+q", "group": "Sistema"},
    {"id": "emoji", "label": "Seletor de Emojis", "keys": "win+.", "mac": "ctrl+cmd+space", "group": "Sistema"},
    {"id": "play_pause", "label": "Play / Pause mídia", "keys": "media_play_pause", "mac": "media_play_pause", "group": "Mídia"},
    {"id": "media_next", "label": "Próxima faixa", "keys": "media_next", "mac": "media_next", "group": "Mídia"},
    {"id": "media_prev", "label": "Faixa anterior", "keys": "media_prev", "mac": "media_prev", "group": "Mídia"},
    {"id": "vol_up", "label": "Aumentar volume", "keys": "volume_up", "mac": "volume_up", "group": "Mídia"},
    {"id": "vol_down", "label": "Diminuir volume", "keys": "volume_down", "mac": "volume_down", "group": "Mídia"},
    {"id": "vol_mute", "label": "Mudo / Desmutar", "keys": "volume_mute", "mac": "volume_mute", "group": "Mídia"},
]

QUICK_ACTION_MAP = {a["id"]: a for a in QUICK_ACTIONS}

# ---------------------------------------------------------------------------
# Windows implementation (SendInput)
# ---------------------------------------------------------------------------
if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes as wt

    INPUT_KEYBOARD = 1
    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002
    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wt.WORD),
            ("wScan", wt.WORD),
            ("dwFlags", wt.DWORD),
            ("time", wt.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wt.LONG),
            ("dy", wt.LONG),
            ("mouseData", wt.DWORD),
            ("dwFlags", wt.DWORD),
            ("time", wt.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wt.DWORD),
            ("wParamL", wt.WORD),
            ("wParamH", wt.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("ki", KEYBDINPUT),
            ("mi", MOUSEINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [
            ("type", wt.DWORD),
            ("u", _INPUT_UNION),
        ]

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    _user32.SendInput.restype = wt.UINT
    _user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
    _user32.MapVirtualKeyW.restype = wt.UINT

    VK_MAP = {
        "ctrl": 0x11, "control": 0x11, "lctrl": 0xA2, "rctrl": 0xA3,
        "alt": 0x12, "menu": 0x12, "lalt": 0xA4, "ralt": 0xA5, "option": 0x12,
        "shift": 0x10, "lshift": 0xA0, "rshift": 0xA1,
        "win": 0x5B, "lwin": 0x5B, "rwin": 0x5C, "meta": 0x5B, "cmd": 0x5B,
        "tab": 0x09, "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B,
        "space": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
        "insert": 0x2D, "home": 0x24, "end": 0x23,
        "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22,
        "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
        "printscreen": 0x2C, "prtsc": 0x2C,
        "plus": 0xBB, "=": 0xBB, "equal": 0xBB,
        "minus": 0xBD, "-": 0xBD,
        "comma": 0xBC, ",": 0xBC,
        "period": 0xBE, ".": 0xBE,
        "slash": 0xBF, "/": 0xBF,
        "semicolon": 0xBA, ";": 0xBA,
        "backtick": 0xC0, "`": 0xC0,
        "[": 0xDB, "]": 0xDD, "\\": 0xDC, "'": 0xDE,
        "numpadplus": 0x6B, "numpadminus": 0x6D,
        "volume_mute": 0xAD, "mute": 0xAD,
        "volume_down": 0xAE, "voldown": 0xAE,
        "volume_up": 0xAF, "volup": 0xAF,
        "media_next": 0xB0, "next": 0xB0,
        "media_prev": 0xB1, "prev": 0xB1,
        "media_stop": 0xB2,
        "media_play_pause": 0xB3, "playpause": 0xB3,
    }
    for _c in range(ord("a"), ord("z") + 1):
        VK_MAP[chr(_c)] = _c - 32
    for _d in range(10):
        VK_MAP[str(_d)] = 0x30 + _d
    for _f in range(1, 25):
        VK_MAP[f"f{_f}"] = 0x70 + (_f - 1)

    EXTENDED_VKS = {
        0x5B, 0x5C,
        0x21, 0x22, 0x23, 0x24,
        0x25, 0x26, 0x27, 0x28,
        0x2D, 0x2E, 0x2C,
        0xA3, 0xA5,
        0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3,
    }

    def _make_key_input(vk: int, key_up: bool = False) -> INPUT:
        flags = 0
        if vk in EXTENDED_VKS:
            flags |= KEYEVENTF_EXTENDEDKEY
        if key_up:
            flags |= KEYEVENTF_KEYUP
        scan = _user32.MapVirtualKeyW(vk, 0)
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
        return inp

    def send_hotkey(hotkey: str) -> Tuple[bool, str]:
        parts = [p.strip().lower() for p in hotkey.split("+") if p.strip()]
        if not parts:
            return False, "Atalho vazio"
        vks = []
        for p in parts:
            vk = VK_MAP.get(p)
            if vk is None:
                return False, f"Tecla desconhecida: '{p}'"
            vks.append(vk)
        seq = [_make_key_input(vk, False) for vk in vks] + [_make_key_input(vk, True) for vk in reversed(vks)]
        arr = (INPUT * len(seq))(*seq)
        sent = _user32.SendInput(len(seq), arr, ctypes.sizeof(INPUT))
        if sent != len(seq):
            return False, f"SendInput enviou {sent}/{len(seq)} eventos"
        return True, f"Enviado: {hotkey}"

# ---------------------------------------------------------------------------
# macOS implementation (osascript + native volume + media key events)
# ---------------------------------------------------------------------------
elif IS_MAC:
    _MAC_KEYCODES = {
        "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
        "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
        "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "plus": 24,
        "9": 25, "7": 26, "-": 27, "minus": 27, "8": 28, "0": 29,
        "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35,
        "enter": 36, "return": 36, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41,
        "\\": 42, ",": 43, "comma": 43, "/": 44, "slash": 44, "n": 45, "m": 46,
        ".": 47, "period": 47, "tab": 48, "space": 49, "`": 50, "backtick": 50,
        "backspace": 51, "esc": 53, "escape": 53,
        "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
        "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
        "delete": 117, "del": 117, "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
        "left": 123, "right": 124, "down": 125, "up": 126,
    }

    def _run_osascript(script: str) -> Tuple[bool, str]:
        try:
            r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=3)
            if r.returncode != 0:
                return False, (r.stderr or r.stdout or "osascript erro").strip()
            return True, "OK"
        except Exception as exc:
            return False, str(exc)

    def _mac_volume_delta(delta: int) -> Tuple[bool, str]:
        script = (
            f"set v to output volume of (get volume settings)\n"
            f"set nv to v + ({delta})\n"
            f"if nv > 100 then set nv to 100\n"
            f"if nv < 0 then set nv to 0\n"
            f"set volume output volume nv"
        )
        return _run_osascript(script)

    def _mac_media_key(kind: str) -> Tuple[bool, str]:
        # Try native NX media key event via pyobjc/AppKit if present, else AppleScript fallback
        nx_map = {"media_play_pause": 16, "media_next": 17, "media_prev": 18}
        code = nx_map.get(kind)
        if code is not None:
            # Swift/JXA-free fallback: use AppleScript on active player (Music/Spotify) or space for fallback
            if kind == "media_play_pause":
                return _run_osascript(
                    'if application "Spotify" is running then\n'
                    '  tell application "Spotify" to playpause\n'
                    'else if application "Music" is running then\n'
                    '  tell application "Music" to playpause\n'
                    'else\n'
                    '  tell application "System Events" to key code 49\n'
                    'end if'
                )
            if kind == "media_next":
                return _run_osascript(
                    'if application "Spotify" is running then\n'
                    '  tell application "Spotify" to next track\n'
                    'else if application "Music" is running then\n'
                    '  tell application "Music" to next track\n'
                    'end if'
                )
            if kind == "media_prev":
                return _run_osascript(
                    'if application "Spotify" is running then\n'
                    '  tell application "Spotify" to previous track\n'
                    'else if application "Music" is running then\n'
                    '  tell application "Music" to previous track\n'
                    'end if'
                )
        return False, f"Tecla de mídia não suportada: {kind}"

    def send_hotkey(hotkey: str) -> Tuple[bool, str]:
        norm = hotkey.strip().lower()
        if norm in ("volume_up", "volup"):
            return _mac_volume_delta(6)
        if norm in ("volume_down", "voldown"):
            return _mac_volume_delta(-6)
        if norm in ("volume_mute", "mute"):
            return _run_osascript(
                "set m to output muted of (get volume settings)\n"
                "set volume output muted (not m)"
            )
        if norm in ("media_play_pause", "playpause", "media_next", "media_prev"):
            return _mac_media_key(norm)

        parts = [p.strip() for p in norm.split("+") if p.strip()]
        if not parts:
            return False, "Atalho vazio"

        mods = []
        key_part = None
        for p in parts:
            if p in ("cmd", "win", "meta", "command"):
                mods.append("command down")
            elif p in ("ctrl", "control"):
                mods.append("control down")
            elif p in ("alt", "option"):
                mods.append("option down")
            elif p == "shift":
                mods.append("shift down")
            elif p == "fn":
                continue
            else:
                key_part = p

        if not key_part:
            return False, f"Atalho sem tecla principal: {hotkey}"

        kc = _MAC_KEYCODES.get(key_part)
        if kc is not None:
            using = f" using {{{', '.join(mods)}}}" if mods else ""
            ok, msg = _run_osascript(f'tell application "System Events" to key code {kc}{using}')
        else:
            using = f" using {{{', '.join(mods)}}}" if mods else ""
            ok, msg = _run_osascript(f'tell application "System Events" to keystroke "{key_part}"{using}')
        return (True, f"Enviado: {hotkey}") if ok else (False, msg)

else:
    def send_hotkey(hotkey: str) -> Tuple[bool, str]:
        return False, f"send_hotkey não implementado em {sys.platform}"


def execute_action(action: dict) -> Tuple[bool, str]:
    """Execute a configured gesture action dictionary on Windows or macOS."""
    if not isinstance(action, dict):
        return False, "Ação inválida"

    atype = action.get("type", "quick")
    value = str(action.get("value", "")).strip()

    if atype == "quick":
        qa = QUICK_ACTION_MAP.get(value)
        if not qa:
            return False, f"Ação rápida desconhecida: {value}"
        keys = qa.get("mac", qa["keys"]) if IS_MAC else qa["keys"]
        return send_hotkey(keys)

    if atype == "hotkey":
        if not value:
            return False, "Nenhum atalho configurado"
        return send_hotkey(value)

    if atype == "command":
        if not value:
            return False, "Nenhum comando configurado"
        try:
            subprocess.Popen(value, shell=True)
            return True, f"Comando iniciado: {value}"
        except Exception as exc:
            return False, f"Erro ao executar comando: {exc}"

    if atype == "url":
        if not value:
            return False, "Nenhuma URL configurada"
        url = value if value.startswith(("http://", "https://")) else f"https://{value}"
        try:
            webbrowser.open(url)
            return True, f"URL aberta: {url}"
        except Exception as exc:
            return False, f"Erro ao abrir URL: {exc}"

    return False, f"Tipo de ação desconhecido: {atype}"


def describe_action(action: dict) -> str:
    if not isinstance(action, dict):
        return "Sem ação"
    atype = action.get("type", "quick")
    value = str(action.get("value", "")).strip()
    if atype == "quick":
        qa = QUICK_ACTION_MAP.get(value)
        return qa["label"] if qa else value
    if atype == "hotkey":
        return f"Atalho: {value.upper()}" if value else "Atalho vazio"
    if atype == "command":
        return f"Programa: {value}"
    if atype == "url":
        return f"Site: {value}"
    return value
