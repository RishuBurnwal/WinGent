"""Clipboard sync, safe file upload/download and drop-target probing for Remote Control."""

import ctypes
import ctypes.wintypes as wt
import os
import secrets
import threading
import time
from pathlib import Path

from . import config, display

CLIP_TEXT = 13
CLIP_HDROP = 15
GMEM_MOVEABLE = 0x0002
CF_HTML = ctypes.windll.user32.RegisterClipboardFormatW("HTML Format")

_LOCK = threading.RLock()
_DOWNLOADS = {}  # token -> {"path": Path, "name": str, "expires": float}


def _safe_name(name):
    name = str(name or "").replace("\\", "/").split("/")[-1].strip()
    bad = '<>:"/\\|?*\x00-\x1f'
    name = "".join(ch for ch in name if ch not in bad).strip(" .")
    if not name or name in (".", ".."):
        name = "file"
    return name[:180]


def safe_relpath(rel):
    parts = []
    for raw in str(rel or "").replace("\\", "/").split("/"):
        if raw in ("", "."):
            continue
        if raw == "..":
            continue
        part = _safe_name(raw)
        if part:
            parts.append(part)
    if not parts:
        parts = ["file"]
    return Path(*parts)


def _unique_target(base_dir: Path, rel: Path):
    target = (base_dir / rel)
    target_resolved = target.resolve()
    base_resolved = base_dir.resolve()
    if base_resolved != target_resolved and base_resolved not in target_resolved.parents:
        raise ValueError("Path escapes the destination folder")
    if target.exists() and target.is_file():
        stem, suffix = target.stem, target.suffix
        for i in range(1, 1000):
            cand = target.with_name("%s (%d)%s" % (stem, i, suffix))
            if not cand.exists():
                target = cand
                break
    return target


def uploads_root():
    return config.uploads_dir()


def upload_relative_path(safe_path: Path):
    """Relative path under the uploads folder, with forward slashes."""
    return safe_path.as_posix()


def resolve_upload_ref(ref):
    ref = str(ref or "").replace("\\", "/").lstrip("/")
    if not ref or ".." in ref.split("/"):
        raise ValueError("Invalid upload reference")
    root = uploads_root().resolve()
    target = (root / ref).resolve()
    if root not in target.parents:
        raise ValueError("Invalid upload reference")
    return target


def save_upload(headers, stream, content_length):
    """Write an upload to its destination. Returns JSON-able result."""
    leaf = _safe_name(_url_decode(headers.get("X-Filename", "file") or "file"))
    rel_raw = _url_decode(headers.get("X-Relative-Path", "") or leaf)
    is_dir = (headers.get("X-Entry-Type", "") or "").lower() == "directory"
    transfer_id = _safe_name(headers.get("X-Transfer-Id", "") or secrets.token_hex(4))
    destination = (headers.get("X-Destination", "") or "downloads").lower()
    dest_path = _url_decode(headers.get("X-Destination-Path", "") or "")
    rel = safe_relpath(rel_raw if rel_raw else leaf)
    if is_dir:
        rel = safe_relpath((Path(rel_raw) if rel_raw else Path(leaf)))
    written = 0
    if destination == "clipboard":
        base = uploads_root()
        subdir = base / transfer_id
        subdir.mkdir(parents=True, exist_ok=True)
        target = _unique_target(subdir, Path(*rel.parts[1:])) if len(rel.parts) > 1 and rel.parts[0] == transfer_id else _unique_target(subdir, rel)
        if is_dir:
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            written = _write_stream(target, stream, content_length)
        ref_path = target.resolve().relative_to(base.resolve()).as_posix()
        return {"name": target.name, "path": ref_path, "destination": destination, "size": written}
    if destination == "downloads":
        base_dir = Path.home() / "Downloads"
        if not base_dir.exists():
            base_dir = Path.home()
    elif destination == "desktop":
        base_dir = Path.home() / "Desktop"
        if not base_dir.exists():
            base_dir = Path.home()
    elif destination == "folder":
        if not dest_path or not os.path.isdir(dest_path):
            raise ValueError("Destination folder is not available")
        base_dir = Path(dest_path)
    else:
        raise ValueError("Unknown upload destination")
    target = _unique_target(base_dir, rel)
    if is_dir:
        target.mkdir(parents=True, exist_ok=True)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        written = _write_stream(target, stream, content_length)
    try:
        rel_out = target.resolve().relative_to(base_dir.resolve()).as_posix()
    except Exception:
        rel_out = target.name
    return {"name": target.name, "path": rel_out, "destination": destination, "size": written}


def _url_decode(value):
    try:
        from urllib.parse import unquote
        return unquote(value or "")
    except Exception:
        return value or ""


def _write_stream(target, stream, content_length):
    written = 0
    try:
        remaining = int(content_length or 0)
    except Exception:
        remaining = 0
    with open(target, "wb") as fh:
        while True:
            chunk = stream.read(1 << 20)
            if not chunk:
                break
            fh.write(chunk)
            written += len(chunk)
            if remaining and written >= remaining:
                break
    return written


def register_download(path, name=None):
    path = Path(path)
    token = secrets.token_urlsafe(18)
    with _LOCK:
        now = time.time()
        for old in [k for k, v in _DOWNLOADS.items() if v["expires"] < now]:
            _DOWNLOADS.pop(old, None)
        _DOWNLOADS[token] = {"path": path, "name": name or path.name, "expires": now + 900}
    return token


def open_download(token):
    with _LOCK:
        item = _DOWNLOADS.get(token)
        if not item or item["expires"] < time.time() or not item["path"].is_file():
            return None
        return item


# ---------------------------------------------------------------------------
# Windows clipboard
# ---------------------------------------------------------------------------

def _user32():
    return ctypes.windll.user32


def _kernel32():
    return ctypes.windll.kernel32


def get_text():
    user32, kernel32 = _user32(), _kernel32()
    kernel32.GlobalLock.argtypes = [wt.HANDLE]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wt.HANDLE]
    user32.GetClipboardData.argtypes = [wt.UINT]
    user32.GetClipboardData.restype = wt.HANDLE
    for _ in range(10):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.02)
    else:
        return ""
    try:
        handle = user32.GetClipboardData(CLIP_TEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    except Exception:
        return ""
    finally:
        user32.CloseClipboard()


def _set_clipboard_bytes(fmt, data):
    user32, kernel32 = _user32(), _kernel32()
    kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wt.HANDLE
    kernel32.GlobalLock.argtypes = [wt.HANDLE]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wt.HANDLE]
    user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
    user32.SetClipboardData.restype = wt.HANDLE
    h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h:
        raise RuntimeError("GlobalAlloc failed")
    ptr = kernel32.GlobalLock(h)
    if not ptr:
        raise RuntimeError("GlobalLock failed")
    ctypes.memmove(ptr, data, len(data))
    kernel32.GlobalUnlock(h)
    if not user32.SetClipboardData(fmt, h):
        raise RuntimeError("SetClipboardData failed")


def _open_clipboard():
    user32 = _user32()
    for _ in range(20):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def set_text(text):
    user32 = _user32()
    if not _open_clipboard():
        raise RuntimeError("Clipboard is busy")
    try:
        user32.EmptyClipboard()
        raw = (str(text) + "\x00").encode("utf-16-le")
        _set_clipboard_bytes(CLIP_TEXT, raw)
    finally:
        user32.CloseClipboard()


def set_html(html, text=""):
    # Minimal CF_HTML payload with the required header offsets.
    html = str(html or "")
    header_tpl = "Version:0.9\r\nStartHTML:{sh:08d}\r\nEndHTML:{eh:08d}\r\nStartFragment:{sf:08d}\r\nEndFragment:{ef:08d}\r\n"
    pre = "<html><body><!--StartFragment-->"
    post = "<!--EndFragment--></body></html>"
    dummy = header_tpl.format(sh=0, eh=0, sf=0, ef=0)
    sh = len(dummy.encode("utf-8"))
    sf = sh + len(pre.encode("utf-8"))
    ef = sf + len(html.encode("utf-8"))
    eh = ef + len(post.encode("utf-8"))
    header = header_tpl.format(sh=sh, eh=eh, sf=sf, ef=ef)
    payload = (header + pre + html + post + "\x00").encode("utf-8")
    user32 = _user32()
    if not _open_clipboard():
        raise RuntimeError("Clipboard is busy")
    try:
        user32.EmptyClipboard()
        _set_clipboard_bytes(CF_HTML, payload)
        try:
            _set_clipboard_bytes(CLIP_TEXT, (str(text) + "\x00").encode("utf-16-le"))
        except Exception:
            pass
    finally:
        user32.CloseClipboard()


def set_files(paths):
    """Put existing files on the Windows clipboard as CF_HDROP."""
    existing = []
    for raw in paths or []:
        try:
            p = resolve_upload_ref(raw) if not os.path.isabs(str(raw)) else Path(raw)
        except Exception:
            continue
        if p.is_file():
            existing.append(str(p.resolve()))
    if not existing:
        raise ValueError("No uploaded files are available for the clipboard")
    files_blob = ("\x00".join(existing) + "\x00\x00").encode("utf-16-le")
    # DROPFILES: pFiles(4)=20, pt.x(4), pt.y(4), fNC(4), fWide(4)=1
    import struct
    drop = struct.pack("<IiiII", 20, 0, 0, 0, 1)
    user32 = _user32()
    if not _open_clipboard():
        raise RuntimeError("Clipboard is busy")
    try:
        user32.EmptyClipboard()
        _set_clipboard_bytes(CLIP_HDROP, drop + files_blob)
    finally:
        user32.CloseClipboard()
    return existing


def drop_target(x, y, display_id=None):
    try:
        nx, ny = float(x), float(y)
    except Exception:
        raise ValueError("Supply finite x and y coordinates.")
    if not (0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0):
        raise ValueError("Coordinates must be normalized between 0 and 1")
    b = display.display_bounds(display_id)
    px = int(b["left"] + nx * max(1, b["width"] - 1))
    py = int(b["top"] + ny * max(1, b["height"] - 1))
    user32 = _user32()
    try:
        point = wt.POINT(px, py)
        hwnd = user32.WindowFromPoint(point)
        root = user32.GetAncestor(hwnd, 2) if hwnd else 0
        cls = ctypes.create_unicode_buffer(128)
        title = ctypes.create_unicode_buffer(512)
        if root:
            user32.GetClassNameW(root, cls, 128)
            user32.GetWindowTextW(root, title, 512)
        cname = cls.value.lower()
        ttl = title.value.strip()
        if cname in ("progman", "workerw", "syslistview32") or not ttl:
            return {"kind": "desktop", "label": "Desktop", "pasteShortcut": "Ctrl+V"}
        if cname == "cabinetwclass":
            return {"kind": "app", "label": ttl, "pasteShortcut": "Ctrl+V"}
        return {"kind": "app", "label": ttl, "pasteShortcut": "Ctrl+V"}
    except Exception:
        return {"kind": "downloads", "label": "Downloads", "pasteShortcut": "Ctrl+V"}
