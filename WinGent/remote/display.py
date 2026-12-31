"""Display enumeration, capture, modes and virtual display hooks (Windows)."""

import ctypes
import ctypes.wintypes as wt
import json
import os
import threading

from . import config

_LOCK = threading.RLock()
_DEVMODEW = None


class VddNotInstalled(RuntimeError):
    code = "vdd-not-installed"


def _devmode():
    global _DEVMODEW
    if _DEVMODEW is not None:
        return _DEVMODEW

    class DEVMODEW(ctypes.Structure):
        _fields_ = [
            ("dmDeviceName", wt.WCHAR * 32), ("dmSpecVersion", wt.WORD), ("dmDriverVersion", wt.WORD),
            ("dmSize", wt.WORD), ("dmDriverExtra", wt.WORD), ("dmFields", wt.DWORD),
            ("dmPositionX", ctypes.c_long), ("dmPositionY", ctypes.c_long),
            ("dmDisplayOrientation", wt.DWORD), ("dmDisplayFixedOutput", wt.DWORD),
            ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short), ("dmYResolution", ctypes.c_short),
            ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short), ("dmFormName", wt.WCHAR * 32),
            ("dmLogPixels", wt.WORD), ("dmBitsPerPel", wt.DWORD), ("dmPelsWidth", wt.DWORD),
            ("dmPelsHeight", wt.DWORD), ("dmDisplayFlags", wt.DWORD), ("dmDisplayFrequency", wt.DWORD),
            ("dmICMMethod", wt.DWORD), ("dmICMIntent", wt.DWORD), ("dmMediaType", wt.DWORD),
            ("dmDitherType", wt.DWORD), ("dmReserved1", wt.DWORD), ("dmReserved2", wt.DWORD),
            ("dmPanningWidth", wt.DWORD), ("dmPanningHeight", wt.DWORD),
        ]

    _DEVMODEW = DEVMODEW
    return DEVMODEW


def _user32():
    return ctypes.windll.user32


def _monitors_raw():
    import mss
    with mss.mss() as sct:
        return [dict(m) for m in sct.monitors[1:]]


def _restore_file():
    return config.remote_dir() / "display_restore.json"


def _load_restore():
    try:
        return json.loads(_restore_file().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_restore(data):
    try:
        _restore_file().write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def _primary_mode():
    try:
        dm = _devmode()()
        dm.dmSize = ctypes.sizeof(dm)
        if _user32().EnumDisplaySettingsW(None, -1, ctypes.byref(dm)):
            return int(dm.dmPelsWidth), int(dm.dmPelsHeight), int(dm.dmDisplayFrequency) or 60, int(dm.dmBitsPerPel) or 32
    except Exception:
        pass
    return 0, 0, 60, 32


def list_displays():
    mons = _monitors_raw()
    _, _, hz, _ = _primary_mode()
    restore = _load_restore()
    rows = []
    for i, m in enumerate(mons):
        did = str(i)
        w, h = int(m["width"]), int(m["height"])
        rows.append({
            "id": did,
            "name": ("Display %d (Primary)" % (i + 1)) if i == 0 else ("Display %d" % (i + 1)),
            "width": w, "height": h,
            "pixelWidth": w, "pixelHeight": h,
            "refreshRate": hz,
            "primary": i == 0,
            "isVirtual": False,
            "canRestore": did in restore,
            "gpu": "", "hdr": False,
            "left": int(m.get("left", 0)), "top": int(m.get("top", 0)),
        })
    return rows


def get_display(display_id=None):
    rows = list_displays()
    if display_id is not None:
        for r in rows:
            if r["id"] == str(display_id):
                return r
    for r in rows:
        if r["primary"]:
            return r
    return rows[0] if rows else None


def display_bounds(display_id=None):
    d = get_display(display_id)
    if not d:
        return {"left": 0, "top": 0, "width": 1920, "height": 1080}
    return {"left": d["left"], "top": d["top"], "width": d["pixelWidth"], "height": d["pixelHeight"]}


def list_modes(display_id=None):
    if str(display_id or "0") != "0":
        d = get_display(display_id)
        return [{"width": d["pixelWidth"], "height": d["pixelHeight"]}] if d else []
    sizes = set()
    dm = _devmode()()
    dm.dmSize = ctypes.sizeof(dm)
    i = 0
    while i < 400:
        if not _user32().EnumDisplaySettingsW(None, i, ctypes.byref(dm)):
            break
        i += 1
        if int(dm.dmBitsPerPel) == 32:
            sizes.add((int(dm.dmPelsWidth), int(dm.dmPelsHeight)))
    ordered = sorted(sizes, key=lambda s: (-s[0] * s[1], -s[0]))
    return [{"width": w, "height": h} for w, h in ordered[:40]]


def set_mode(display_id, width=None, height=None, restore=False):
    if str(display_id or "0") != "0":
        raise RuntimeError("Changing modes is only supported on the primary display")
    if restore:
        saved = _load_restore().get(str(display_id or "0"))
        if not saved:
            raise RuntimeError("No saved display mode to restore")
        width, height = saved["width"], saved["height"]
    width, height = int(width or 0), int(height or 0)
    if width < 640 or height < 480 or width > 16384 or height > 16384:
        raise RuntimeError("Invalid display dimensions")
    with _LOCK:
        user32 = _user32()
        cur = _devmode()()
        cur.dmSize = ctypes.sizeof(cur)
        if not user32.EnumDisplaySettingsW(None, -1, ctypes.byref(cur)):
            raise RuntimeError("Could not read the current display mode")
        restore_map = _load_restore()
        if str(display_id or "0") not in restore_map:
            restore_map[str(display_id or "0")] = {"width": int(cur.dmPelsWidth), "height": int(cur.dmPelsHeight)}
            _save_restore(restore_map)
        target = _devmode()()
        target.dmSize = ctypes.sizeof(target)
        found = False
        i = 0
        while i < 400:
            if not user32.EnumDisplaySettingsW(None, i, ctypes.byref(target)):
                break
            i += 1
            if int(target.dmBitsPerPel) == 32 and int(target.dmPelsWidth) == width and int(target.dmPelsHeight) == height:
                found = True
                break
        if not found:
            raise RuntimeError("Mode %dx%d is not available" % (width, height))
        target.dmFields = 0x80000 | 0x100000  # DM_PELSWIDTH | DM_PELSHEIGHT
        result = user32.ChangeDisplaySettingsExW(None, ctypes.byref(target), None, 0x1, None)
        if result != 0:
            raise RuntimeError("Windows refused the display mode change (code %d)" % result)
        if restore:
            restore_map.pop(str(display_id or "0"), None)
            _save_restore(restore_map)
    row = get_display(display_id)
    if row:
        row["modes"] = list_modes(display_id)
    return row


def capture_bgr(display_id=None, max_width=None, max_height=None):
    """Capture one display as an OpenCV-style BGR uint8 array, optionally scaled to fit."""
    import mss
    import numpy as np
    mon = display_bounds(display_id)
    with mss.mss() as sct:
        raw = np.asarray(sct.grab({"left": mon["left"], "top": mon["top"], "width": mon["width"], "height": mon["height"]}))
    bgr = raw[:, :, :3].copy()
    h, w = bgr.shape[:2]
    if max_width and max_height and (w > max_width or h > max_height):
        scale = min(max_width / float(w), max_height / float(h))
        nw, nh = max(2, int(w * scale) // 2 * 2), max(2, int(h * scale) // 2 * 2)
        import cv2
        bgr = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA)
    return bgr


def virtual_display_available():
    return os.path.isdir(r"C:\VirtualDisplayDriver")


def create_virtual_display(width=1920, height=1080, hi_dpi=False):
    if not virtual_display_available():
        raise VddNotInstalled(
            "Virtual Display Driver is not installed. Install MttVDD (C:\\VirtualDisplayDriver) "
            "to add virtual displays from WinGent Remote Control."
        )
    raise RuntimeError("Creating virtual displays needs the MttVDD control pipe driver helper")


def remove_virtual_display(display_id):
    if not virtual_display_available():
        raise VddNotInstalled("Virtual Display Driver is not installed.")
    raise RuntimeError("Virtual display was not found")
