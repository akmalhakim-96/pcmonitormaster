"""Pemetaan kekunci pelayar (KeyboardEvent.code) ke kod Windows, dan koordinat tetikus.

Tiada kebergantungan Windows supaya mudah diuji.
"""
from __future__ import annotations

CODE_TO_VK: dict[str, int] = {
    "Backspace": 0x08, "Tab": 0x09, "Enter": 0x0D, "ShiftLeft": 0xA0, "ShiftRight": 0xA1,
    "ControlLeft": 0xA2, "ControlRight": 0xA3, "AltLeft": 0xA4, "AltRight": 0xA5,
    "Pause": 0x13, "CapsLock": 0x14, "Escape": 0x1B, "Space": 0x20, "PageUp": 0x21,
    "PageDown": 0x22, "End": 0x23, "Home": 0x24, "ArrowLeft": 0x25, "ArrowUp": 0x26,
    "ArrowRight": 0x27, "ArrowDown": 0x28, "PrintScreen": 0x2C, "Insert": 0x2D, "Delete": 0x2E,
    "MetaLeft": 0x5B, "MetaRight": 0x5C, "ContextMenu": 0x5D,
    "NumpadMultiply": 0x6A, "NumpadAdd": 0x6B, "NumpadSubtract": 0x6D, "NumpadDecimal": 0x6E,
    "NumpadDivide": 0x6F, "NumpadEnter": 0x0D, "NumLock": 0x90, "ScrollLock": 0x91,
    "Semicolon": 0xBA, "Equal": 0xBB, "Comma": 0xBC, "Minus": 0xBD, "Period": 0xBE,
    "Slash": 0xBF, "Backquote": 0xC0, "BracketLeft": 0xDB, "Backslash": 0xDC,
    "BracketRight": 0xDD, "Quote": 0xDE, "IntlBackslash": 0xE2,
}
for _i in range(26):
    CODE_TO_VK[f"Key{chr(65 + _i)}"] = 0x41 + _i
for _i in range(10):
    CODE_TO_VK[f"Digit{_i}"] = 0x30 + _i
    CODE_TO_VK[f"Numpad{_i}"] = 0x60 + _i
for _i in range(1, 25):
    CODE_TO_VK[f"F{_i}"] = 0x6F + _i

# Kekunci "extended" perlu bendera khas dalam SendInput
EXTENDED_CODES = {
    "ControlRight", "AltRight", "Insert", "Delete", "Home", "End", "PageUp", "PageDown",
    "ArrowLeft", "ArrowUp", "ArrowRight", "ArrowDown", "NumpadEnter", "NumpadDivide",
    "MetaLeft", "MetaRight", "ContextMenu", "PrintScreen", "NumLock",
}

# Nama ringkas untuk butang pintas di dashboard (contoh ["alt", "tab"])
NAMED_KEYS: dict[str, str] = {
    "win": "MetaLeft", "ctrl": "ControlLeft", "alt": "AltLeft", "shift": "ShiftLeft",
    "tab": "Tab", "esc": "Escape", "enter": "Enter", "backspace": "Backspace",
    "delete": "Delete", "space": "Space", "up": "ArrowUp", "down": "ArrowDown",
    "left": "ArrowLeft", "right": "ArrowRight", "home": "Home", "end": "End",
    "pageup": "PageUp", "pagedown": "PageDown", "f4": "F4", "f5": "F5", "f11": "F11",
    "printscreen": "PrintScreen",
}
for _c in "abcdefghijklmnopqrstuvwxyz":
    NAMED_KEYS[_c] = f"Key{_c.upper()}"
for _d in "0123456789":
    NAMED_KEYS[_d] = f"Digit{_d}"


def vk_for(code: str) -> tuple[int, bool] | None:
    """Pulangkan (kod VK, extended?) untuk KeyboardEvent.code atau nama ringkas."""
    code = NAMED_KEYS.get(code.lower(), code) if code.lower() in NAMED_KEYS else code
    vk = CODE_TO_VK.get(code)
    if vk is None:
        return None
    return vk, code in EXTENDED_CODES


def to_absolute(nx: float, ny: float, screen: tuple[int, int, int, int],
                virtual: tuple[int, int, int, int]) -> tuple[int, int]:
    """Tukar koordinat 0..1 pada skrin utama ke koordinat mutlak SendInput (0..65535).

    screen / virtual = (kiri, atas, lebar, tinggi) dalam piksel.
    """
    sx, sy, sw, sh = screen
    vx, vy, vw, vh = virtual
    px = sx + min(max(nx, 0.0), 1.0) * (sw - 1)
    py = sy + min(max(ny, 0.0), 1.0) * (sh - 1)
    ax = round((px - vx) * 65535 / max(1, vw - 1))
    ay = round((py - vy) * 65535 / max(1, vh - 1))
    return min(max(ax, 0), 65535), min(max(ay, 0), 65535)


QUALITY = {
    # lebar maksimum, kualiti JPEG, bingkai sesaat maksimum
    "low": (960, 45, 8),
    "med": (1280, 55, 12),
    "high": (1920, 70, 15),
}
