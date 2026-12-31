"""Windows SendInput backing for the Remote wire input opcodes (0x01..0x09)."""

import ctypes
import ctypes.wintypes as wt
import struct
import threading

from . import display

ULONG_PTR = ctypes.c_size_t

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_XDOWN = 0x0080
MOUSEEVENTF_XUP = 0x0100
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


_LOCK = threading.RLock()
_HELD_KEYS = set()
_HELD_BUTTONS = set()

VK = {}
for _i in range(26):
    VK["Key" + chr(65 + _i)] = 0x41 + _i
for _i in range(10):
    VK["Digit%d" % _i] = 0x30 + _i
for _i in range(1, 25):
    VK["F%d" % _i] = 0x6F + _i
VK.update({
    "Enter": 0x0D, "Escape": 0x1B, "Tab": 0x09, "Space": 0x20, "Backspace": 0x08,
    "Delete": 0x2E, "Insert": 0x2D, "Home": 0x24, "End": 0x23, "PageUp": 0x21, "PageDown": 0x22,
    "ArrowLeft": 0x25, "ArrowUp": 0x26, "ArrowRight": 0x27, "ArrowDown": 0x28,
    "ShiftLeft": 0xA0, "ShiftRight": 0xA1, "ControlLeft": 0xA2, "ControlRight": 0xA3,
    "AltLeft": 0xA4, "AltRight": 0xA5, "MetaLeft": 0x5B, "MetaRight": 0x5C,
    "CapsLock": 0x14, "PrintScreen": 0x2C, "ScrollLock": 0x91, "Pause": 0x13, "ContextMenu": 0x5D,
    "NumLock": 0x90, "NumpadDivide": 0x6F, "NumpadMultiply": 0x6A, "NumpadSubtract": 0x6D,
    "NumpadAdd": 0x6B, "NumpadEnter": 0x0D, "NumpadDecimal": 0x6E,
    "Minus": 0xBD, "Equal": 0xBB, "BracketLeft": 0xDB, "BracketRight": 0xDD, "Backslash": 0xDC,
    "Semicolon": 0xBA, "Quote": 0xDE, "Backquote": 0xC0, "Comma": 0xBC, "Period": 0xBE,
    "Slash": 0xBF, "IntlBackslash": 0xE2, "IntlRo": 0xE1, "Convert": 0x1C, "NonConvert": 0x1D,
})
for _i in range(10):
    VK["Numpad%d" % _i] = 0x60 + _i
EXTENDED = {
    "Delete", "Insert", "Home", "End", "PageUp", "PageDown", "ArrowLeft", "ArrowUp", "ArrowRight",
    "ArrowDown", "ControlRight", "AltRight", "MetaLeft", "MetaRight", "ContextMenu", "NumLock",
    "PrintScreen", "NumpadDivide", "NumpadEnter",
}


def _send(inp):
    user32 = ctypes.windll.user32
    user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wt.UINT
    return user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def _mouse(flags, dx=0, dy=0, data=0):
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.u.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
    return _send(inp)


def _key_event(vk=0, scan=0, flags=0):
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki = KEYBDINPUT(vk & 0xFFFF, scan & 0xFFFF, flags, 0, 0)
    return _send(inp)


def _abs_coords(display_id, ux, uy):
    user32 = ctypes.windll.user32
    vx = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
    vy = user32.GetSystemMetrics(77)
    vw = max(1, user32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
    vh = max(1, user32.GetSystemMetrics(79))
    b = display.display_bounds(display_id)
    px = b["left"] + (max(0, min(65535, int(ux))) / 65535.0) * max(1, b["width"] - 1)
    py = b["top"] + (max(0, min(65535, int(uy))) / 65535.0) * max(1, b["height"] - 1)
    dx = int(round((px - vx) * 65535.0 / max(1, vw - 1)))
    dy = int(round((py - vy) * 65535.0 / max(1, vh - 1)))
    return dx, dy


def move(display_id, ux, uy):
    dx, dy = _abs_coords(display_id, ux, uy)
    _mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, dx, dy)


BUTTON_FLAGS = {
    0: (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    1: (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
    2: (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
}


def button(display_id, ux, uy, btn, down):
    dx, dy = _abs_coords(display_id, ux, uy)
    _mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, dx, dy)
    key = (int(btn),)
    if btn in (3, 4):
        flag = MOUSEEVENTF_XDOWN if down else MOUSEEVENTF_XUP
        _mouse(flag, data=1 if btn == 3 else 2)
    else:
        f_down, f_up = BUTTON_FLAGS.get(int(btn), BUTTON_FLAGS[0])
        _mouse(f_down if down else f_up, dx, dy)
    if down:
        _HELD_BUTTONS.add(key)
    else:
        _HELD_BUTTONS.discard(key)


def wheel(display_id, ux, uy, dx, dy, pixel=True):
    if ux is not None and uy is not None:
        mx, my = _abs_coords(display_id, ux, uy)
        _mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, mx, my)
    if dy:
        delta = int(-dy * (1 if pixel else 120))
        delta = max(-120 * 12, min(120 * 12, delta))
        if delta:
            _mouse(MOUSEEVENTF_WHEEL, data=ctypes.c_int32(delta).value)
    if dx:
        delta = int(-dx * (1 if pixel else 120))
        delta = max(-120 * 12, min(120 * 12, delta))
        if delta:
            _mouse(MOUSEEVENTF_HWHEEL, data=ctypes.c_int32(delta).value)


def key(code, down):
    vk = VK.get(code)
    if not vk:
        return False
    scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0)
    flags = KEYEVENTF_SCANCODE
    if code in EXTENDED:
        flags |= KEYEVENTF_EXTENDEDKEY
    if not down:
        flags |= KEYEVENTF_KEYUP
    _key_event(vk=0, scan=scan, flags=flags)
    if down:
        _HELD_KEYS.add((code, vk))
    else:
        _HELD_KEYS.discard((code, vk))
    return True


def text_unicode(s):
    data = str(s).encode("utf-16-le")
    for i in range(0, len(data), 2):
        unit = int.from_bytes(data[i:i + 2], "little")
        _key_event(0, unit, KEYEVENTF_UNICODE)
        _key_event(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)


def magnify(phase, amount, display_id=None, ux=None, uy=None):
    _key_event(0, ctypes.windll.user32.MapVirtualKeyW(0x11, 0), KEYEVENTF_SCANCODE)  # Ctrl down
    try:
        if ux is not None and uy is not None:
            move(display_id, ux, uy)
        delta = int(amount * 120)
        if delta:
            _mouse(MOUSEEVENTF_WHEEL, data=ctypes.c_int32(max(-1200, min(1200, delta))).value)
    finally:
        _key_event(0, ctypes.windll.user32.MapVirtualKeyW(0x11, 0), KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP)


def release_all():
    with _LOCK:
        for code, _vk in list(_HELD_KEYS):
            key(code, False)
        for (btn,) in list(_HELD_BUTTONS):
            if btn in (3, 4):
                _mouse(MOUSEEVENTF_XUP, data=1 if btn == 3 else 2)
            else:
                _f_down, f_up = BUTTON_FLAGS.get(btn, BUTTON_FLAGS[0])
                _mouse(f_up)


def send_ctrl_v():
    scan_c = ctypes.windll.user32.MapVirtualKeyW(0x11, 0)
    scan_v = ctypes.windll.user32.MapVirtualKeyW(0x56, 0)
    _key_event(0, scan_c, KEYEVENTF_SCANCODE)
    _key_event(0, scan_v, KEYEVENTF_SCANCODE)
    _key_event(0, scan_v, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP)
    _key_event(0, scan_c, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP)


def send_sas():
    try:
        sas = ctypes.WinDLL("sas.dll")
        sas.SendSAS.argtypes = [wt.BOOL]
        sas.SendSAS.restype = None
        sas.SendSAS(False)
        return True
    except Exception:
        return False


def handle_wire(data, display_id=None, stats=None):
    """Decode one client binary input frame (opcodes 0x01..0x09) and inject it."""
    if not data or len(data) < 2:
        return None
    op = data[0]
    try:
        if op == 0x01 and len(data) >= 10:
            _op, _mods, ux, uy, _seq = struct.unpack_from("<BBHHI", data, 0)
            move(display_id, ux, uy)
            action = "move"
        elif op in (0x02, 0x03) and len(data) >= 11:
            _op, _mods, btn, ux, uy, _seq = struct.unpack_from("<BBBHH I".replace(" ", ""), data, 0)
            button(display_id, ux, uy, btn, op == 0x02)
            action = "down" if op == 0x02 else "up"
        elif op == 0x04 and len(data) >= 15:
            _op, _mods, flags, ux, uy, dx, dy = struct.unpack_from("<BBBHHff", data, 0)
            has_xy = bool(flags & 2)
            wheel(display_id, ux if has_xy else None, uy if has_xy else None, dx, dy, pixel=bool(flags & 1))
            action = "wheel"
        elif op in (0x05, 0x06) and len(data) >= 4:
            _op, _mods, _repeat, n = struct.unpack_from("<BBBB", data, 0)
            code = bytes(data[4:4 + n]).decode("utf-8", "replace")
            key(code, op == 0x05)
            action = "key"
        elif op == 0x07 and len(data) >= 3:
            n = struct.unpack_from("<H", data, 1)[0]
            text = bytes(data[3:3 + n]).decode("utf-8", "replace")
            with _LOCK:
                text_unicode(text)
            action = "text"
        elif op == 0x08 and len(data) >= 11:
            _op, phase, has_pos, ux, uy, amount = struct.unpack_from("<BBBHHf", data, 0)
            magnify(phase, amount, display_id, ux if has_pos else None, uy if has_pos else None)
            action = "magnify"
        elif op == 0x09 and len(data) >= 20:
            action = "pen"
        else:
            return None
        if stats is not None:
            stats[action] = stats.get(action, 0) + 1
        return action
    except Exception:
        return None
