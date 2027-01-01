"""Close WinGent's extension-mode browser when a run ends.

WinGent's browser runs use its own dedicated profile in Edge (or Chrome when
Edge is absent), started with ``--disable-extensions-except=<staged
WinGentBridge>``. The person's normal Chrome is never started, flagged or
quit. When such a run ends, ``restore_chrome_extensions`` finds the browser
WinGent started (chrome.exe or msedge.exe with the switch): a dedicated profile
under ``browser_profiles`` is closed and NOT relaunched (no extra window pops
up); a legacy/named profile outside it is closed and relaunched normally with
``--restore-last-session`` so its own extensions come back. A browser that is
not WinGent's is never touched.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time

WM_ENDSESSION = 0x0016
WM_CLOSE = 0x0010
ENDSESSION_CLOSEAPP = 1
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

_TAKEN_INFO_PS = (
    '$ErrorActionPreference = "SilentlyContinue"; '
    "$p = Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" | "
    "Where-Object { $_.CommandLine -match '--disable-extensions-except=' -and "
    "$_.CommandLine -match 'WinGentBridge' } | "
    "Select-Object -First 1 ProcessId, ExecutablePath, CommandLine; "
    "if ($p) { $p | ConvertTo-Json -Compress }"
)


def _ps(args, timeout=15):
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", args],
            capture_output=True, text=True, timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return r.stdout or ""
    except Exception:
        return ""


def _profile_dir_from_cmdline(cmdline):
    """The --user-data-dir value on a Chrome command line, or None for default."""
    text = cmdline or ""
    m = re.search(r'(?:"--user-data-dir=([^"]+)"|--user-data-dir="([^"]+)"|--user-data-dir=([^\s"]+))',
                  text, re.IGNORECASE)
    if not m:
        return None
    value = next((g for g in m.groups() if g), "")
    return value.strip().rstrip('"') or None


def find_taken_chrome_info():
    """Dict {pid, exe, cmdline, user_data_dir} of a Chrome started with WinGent's
    extension switch, else None."""
    if sys.platform != "win32":
        return None
    out = _ps(_TAKEN_INFO_PS).strip()
    if not out:
        return None
    # PowerShell may print one JSON object; tolerate surrounding noise.
    start = out.find("{")
    if start < 0:
        return None
    try:
        data = json.loads(out[start:])
    except Exception:
        return None
    try:
        pid = int(data.get("ProcessId"))
    except Exception:
        return None
    exe = (data.get("ExecutablePath") or "").strip()
    cmdline = (data.get("CommandLine") or "").strip()
    return {"pid": pid, "exe": exe, "cmdline": cmdline,
            "user_data_dir": _profile_dir_from_cmdline(cmdline)}


def find_taken_chrome():
    """(pid, exe_path) of a chrome.exe started with WinGent's extension switch, else None."""
    info = find_taken_chrome_info()
    return (info["pid"], info["exe"]) if info else None


def _chrome_windows(pid):
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int

    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd, lparam):
        wpid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if wpid.value == pid and user32.IsWindowVisible(hwnd):
            cls = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls, 64)
            if cls.value.startswith("Chrome_WidgetWin"):
                found.append(hwnd)
        return True

    user32.EnumWindows(_cb, 0)
    return found


def _post_to_chrome_windows(pid, msg, wparam=0, lparam=0):
    if sys.platform != "win32":
        return 0
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    posted = 0
    for hwnd in _chrome_windows(pid):
        if user32.PostMessageW(hwnd, msg, wparam, lparam):
            posted += 1
    return posted


def _pid_alive(pid):
    """True while the process is still running (one Win32 call, no PowerShell)."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        code = wintypes.DWORD(0)
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _wait_dead(pid, seconds):
    deadline = time.time() + max(0.0, seconds)
    while time.time() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.2)
    return not _pid_alive(pid)


def _close_gracefully(pid, wait_s=12.0, attempts=3):
    """Ask Chrome to end its session, with retries for a starting Chrome, then
    fall back to WM_CLOSE, graceful taskkill and finally force kill."""
    for attempt in range(max(1, attempts)):
        if not _pid_alive(pid):
            return True
        _post_to_chrome_windows(pid, WM_ENDSESSION, ENDSESSION_CLOSEAPP, 0)
        per = max(2.0, wait_s / max(1, attempts))
        if _wait_dead(pid, per):
            return True
        if attempt + 1 < attempts:
            time.sleep(1.0)  # a relaunched Chrome may still be loading its windows
    # Fallback 1: ordinary close message.
    if _post_to_chrome_windows(pid, WM_CLOSE, 0, 0) and _wait_dead(pid, 3.0):
        return True
    if sys.platform == "win32":
        # Fallback 2: graceful taskkill (WM_CLOSE to the process tree).
        try:
            subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True,
                           timeout=8, creationflags=CREATE_NO_WINDOW)
        except Exception:
            pass
        if _wait_dead(pid, 3.0):
            return True
        # Fallback 3: last resort — force close so extensions come back.
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True,
                           timeout=8, creationflags=CREATE_NO_WINDOW)
        except Exception:
            pass
        if _wait_dead(pid, 4.0):
            return True
    return not _pid_alive(pid)


def _is_dedicated_profile(user_data_dir):
    """True for WinGent's own browser_profiles/<name>/<browser> profile folder."""
    if not user_data_dir:
        return False
    normalized = str(user_data_dir).replace("\\", "/").rstrip("/").lower()
    return "/browser_profiles/" in normalized


def restore_chrome_extensions(log=print):
    """Close the browser WinGent started with the extension-hiding switch.

    A dedicated WinGent profile (browser_profiles/...) is closed only: no normal
    browser window is opened again. Other (legacy/named) profiles are relaunched
    normally with --restore-last-session so the person's extensions are back.
    Safe no-op otherwise. Returns a small status dict (also logged)."""
    info = find_taken_chrome_info()
    if not info:
        return {"restored": False, "reason": "no WinGent browser running"}
    pid, exe, user_data_dir = info["pid"], info["exe"], info["user_data_dir"]
    if not exe or not os.path.isfile(exe):
        return {"restored": False, "reason": "browser path unknown for pid %s" % pid}
    closed = _close_gracefully(pid, wait_s=8.0, attempts=3)
    if _is_dedicated_profile(user_data_dir):
        log("[chrome] browser run ended: %s WinGent's dedicated browser (pid %s); no window reopened" %
            ("closed" if closed else "could not close", pid))
        if not closed:
            return {"restored": False, "reason": "browser pid %s did not close" % pid}
        return {"restored": True, "closed_pid": pid, "dedicated": True, "user_data_dir": user_data_dir}
    log("[chrome] browser run ended: %s WinGent-taken browser (pid %s) to restore the person's extensions" %
        ("closed" if closed else "could not close", pid))
    if not closed:
        return {"restored": False, "reason": "browser pid %s did not close" % pid}
    args = [exe]
    if user_data_dir:
        args += ["--user-data-dir=" + user_data_dir, "--no-first-run", "--no-default-browser-check"]
    args.append("--restore-last-session")
    try:
        subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
        )
        where = ("profile " + user_data_dir) if user_data_dir else "your browser"
        log("[chrome] started the browser normally with --restore-last-session (%s): all extensions are back" % where)
        return {"restored": True, "closed_pid": pid, "user_data_dir": user_data_dir}
    except Exception as e:  # noqa: BLE001
        log("[chrome] could not restart the browser: %s" % e)
        return {"restored": False, "reason": str(e)}
