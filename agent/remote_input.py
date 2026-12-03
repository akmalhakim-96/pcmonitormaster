"""Suntik input tetikus & papan kekunci (Windows SendInput) untuk kawalan jauh cikgu.

Berjalan dalam sesi pelajar (agent UI). Nota: Windows tidak membenarkan input ke tetingkap
yang berjalan sebagai admin (contohnya prompt UAC); itu dijangka.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import time

from .keymap import to_absolute, vk_for

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP = 0x0020, 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0001, 0x0002, 0x0004
MAPVK_VK_TO_VSC = 0

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def _send(*inputs: INPUT) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def _screens() -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    gm = user32.GetSystemMetrics
    primary = (0, 0, gm(0), gm(1))              # SM_CXSCREEN, SM_CYSCREEN
    virtual = (gm(76), gm(77), gm(78), gm(79))  # SM_XVIRTUALSCREEN ...
    return primary, virtual


def _mouse(flags: int, x: float | None = None, y: float | None = None, data: int = 0) -> INPUT:
    inp = INPUT(type=INPUT_MOUSE)
    if x is not None and y is not None:
        primary, virtual = _screens()
        ax, ay = to_absolute(x, y, primary, virtual)
        inp.mi.dx, inp.mi.dy = ax, ay
        flags |= MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
    inp.mi.dwFlags = flags
    inp.mi.mouseData = ctypes.c_ulong(data & 0xFFFFFFFF).value
    return inp


def _key(vk: int, extended: bool, up: bool) -> INPUT:
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki.wVk = vk
    inp.ki.wScan = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)
    inp.ki.dwFlags = (KEYEVENTF_EXTENDEDKEY if extended else 0) | (KEYEVENTF_KEYUP if up else 0)
    return inp


_BUTTONS = {
    0: (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    1: (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
    2: (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
}


def handle(ev: dict) -> None:
    """Laksanakan satu peristiwa input daripada dashboard (sudah disahkan oleh server)."""
    t = ev.get("t")
    if t == "move":
        _send(_mouse(0, ev["x"], ev["y"]))
    elif t in ("down", "up"):
        down_flag, up_flag = _BUTTONS.get(ev.get("b", 0), _BUTTONS[0])
        _send(_mouse(down_flag if t == "down" else up_flag, ev["x"], ev["y"]))
    elif t == "wheel":
        _send(_mouse(0, ev["x"], ev["y"]), _mouse(MOUSEEVENTF_WHEEL, data=-int(ev.get("dy", 0))))
    elif t == "key":
        k = vk_for(ev["code"])
        if k:
            _send(_key(k[0], k[1], not ev.get("down")))
    elif t == "keys":
        keys = [k for k in (vk_for(c) for c in ev.get("seq", [])) if k]
        _send(*[_key(vk, ext, False) for vk, ext in keys])
        time.sleep(0.03)
        _send(*[_key(vk, ext, True) for vk, ext in reversed(keys)])
    elif t == "text":
        for ch in ev.get("s", ""):
            if ch == "\n":
                _send(_key(0x0D, False, False), _key(0x0D, False, True))
                continue
            data = ch.encode("utf-16-le")  # aksara di luar BMP = 2 unit (surrogate)
            for i in range(0, len(data), 2):
                code = int.from_bytes(data[i:i + 2], "little")
                down, up = INPUT(type=INPUT_KEYBOARD), INPUT(type=INPUT_KEYBOARD)
                down.ki.wScan = up.ki.wScan = code
                down.ki.dwFlags = KEYEVENTF_UNICODE
                up.ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
                _send(down, up)


def release_all() -> None:
    """Lepaskan kekunci pengubah supaya tiada yang tersangkut bila kawalan tamat."""
    for code in ("ShiftLeft", "ShiftRight", "ControlLeft", "ControlRight", "AltLeft", "AltRight", "MetaLeft"):
        k = vk_for(code)
        if k:
            _send(_key(k[0], k[1], True))
    _send(_mouse(MOUSEEVENTF_LEFTUP), _mouse(MOUSEEVENTF_RIGHTUP))
