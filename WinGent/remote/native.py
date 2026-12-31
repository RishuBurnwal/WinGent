"""ctypes bindings to wg_remote_native.dll (TailVision + MiniQr + TailOpus)."""

import base64
import ctypes
import io
import os
import threading

_LOCK = threading.Lock()
_DLL = None
_LOAD_ERROR = None
MINIQR_BUF_LEN = 408
MINIQR_MAX_SIZE = 57


def _load():
    global _DLL, _LOAD_ERROR
    if _DLL is not None or _LOAD_ERROR is not None:
        return _DLL
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wg_remote_native.dll")
    try:
        dll = ctypes.WinDLL(path)
        dll.miniqr_encode.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint8)]
        dll.miniqr_encode.restype = ctypes.c_bool
        dll.miniqr_getSize.argtypes = [ctypes.POINTER(ctypes.c_uint8)]
        dll.miniqr_getSize.restype = ctypes.c_int
        dll.miniqr_getModule.argtypes = [ctypes.POINTER(ctypes.c_uint8), ctypes.c_int, ctypes.c_int]
        dll.miniqr_getModule.restype = ctypes.c_bool
        dll.tailvision_bitrate_limit.argtypes = [ctypes.c_bool, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint16, ctypes.c_uint32]
        dll.tailvision_bitrate_limit.restype = ctypes.c_uint32
        _DLL = dll
    except Exception as error:  # pragma: no cover - platform specific
        _LOAD_ERROR = str(error)
    return _DLL


def available():
    return _load() is not None


def load_error():
    return _LOAD_ERROR


def miniqr_matrix(text):
    """Encode text to a QR matrix with the native MiniQr encoder. Returns list[list[bool]] or None."""
    dll = _load()
    if dll is None:
        return None
    data = str(text).encode("utf-8")
    buf = (ctypes.c_uint8 * MINIQR_BUF_LEN)()
    if not dll.miniqr_encode(data, len(data), buf):
        return None
    size = dll.miniqr_getSize(buf)
    if size <= 0 or size > MINIQR_MAX_SIZE:
        return None
    return [[bool(dll.miniqr_getModule(buf, x, y)) for x in range(size)] for y in range(size)]


def qr_png(text, scale=6, border=4):
    """Render a QR PNG with MiniQr + Pillow. Returns PNG bytes or None."""
    matrix = miniqr_matrix(text)
    if not matrix:
        return None
    try:
        from PIL import Image
    except Exception:
        return None
    n = len(matrix)
    dim = (n + border * 2) * scale
    img = Image.new("L", (dim, dim), 255)
    px = img.load()
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                x0 = (x + border) * scale
                y0 = (y + border) * scale
                for dy in range(scale):
                    for dx in range(scale):
                        px[x0 + dx, y0 + dy] = 0
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def qr_data_url(text, scale=6, border=4):
    png = qr_png(text, scale=scale, border=border)
    if not png:
        return ""
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def bitrate_limit(data_saver, width, height, fps, maximum_bps=12_000_000):
    dll = _load()
    if dll is None:
        return int(maximum_bps) if not data_saver else min(3_000_000, int(maximum_bps))
    return int(dll.tailvision_bitrate_limit(bool(data_saver), int(width), int(height), int(fps), int(maximum_bps)))


def selftest():
    """Small proof helper: encode a code, verify matrix, and run tailvision limits."""
    m = miniqr_matrix("WINGENT-QR-TEST")
    info = {
        "dll_available": available(),
        "load_error": _LOAD_ERROR,
        "qr_modules": len(m) if m else 0,
        "qr_center_dark": bool(m and m[len(m) // 2][len(m) // 2]),
        "bitrate_saver": bitrate_limit(True, 1920, 1080, 30),
        "bitrate_full": bitrate_limit(False, 1920, 1080, 60),
    }
    try:
        import numpy as np
        dll = _load()
        if dll is not None:
            dll.tailopus_create.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
            dll.tailopus_create.restype = ctypes.c_void_p
            dll.tailopus_destroy.argtypes = [ctypes.c_void_p]
            dll.tailopus_encode_i16.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.POINTER(ctypes.c_uint8), ctypes.c_int]
            dll.tailopus_encode_i16.restype = ctypes.c_int
            enc = dll.tailopus_create(48000, 2, 64000)
            if enc:
                pcm = np.zeros(960 * 2, dtype=np.int16)
                out = (ctypes.c_uint8 * 512)()
                n = dll.tailopus_encode_i16(enc, pcm.ctypes.data_as(ctypes.POINTER(ctypes.c_int16)), 960, out, 512)
                dll.tailopus_destroy(enc)
                info["tailopus_packet_bytes"] = int(n)
    except Exception as error:
        info["tailopus_error"] = str(error)
    return info
