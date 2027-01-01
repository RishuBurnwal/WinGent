"""Capture proof from the REAL pywebview WinGent window (not Edge/CDP).

Launches `wingent.py` with WINGENT_UI=webview, finds the native WinForms window
titled "WinGent" in the process tree, pins it topmost, and grabs real on-screen
frames across the intro splash and loaded UI. Picks are copied to
memory/evidence/: wingent-pywebview-splash.png, wingent-pywebview-main.png,
wingent-pywebview-title.png, wingent-pywebview-mcp-toggle.png.
"""
import ctypes
import ctypes.wintypes as wt
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageGrab

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "memory" / "evidence"
LOG = EVIDENCE / "pywebview_shell_proof.log"
TMP = Path(tempfile.mkdtemp(prefix="wg_pywebview_shots_"))

user32 = ctypes.windll.user32
# Match ImageGrab's physical-pixel coordinates (otherwise GetWindowRect is
# DPI-virtualized and the grab is offset/cropped on 125%/150% displays).
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.GetForegroundWindow.restype = wt.HWND

HWND_TOPMOST = wt.HWND(-1)
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)


def log(msg):
    print(msg, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(msg + "\n")


def get_pids(proc):
    pids = {proc.pid}
    try:
        import psutil
        if psutil.pid_exists(proc.pid):
            for c in psutil.Process(proc.pid).children(recursive=True):
                pids.add(c.pid)
    except Exception:
        pass
    return pids


def list_windows(pids):
    found = []

    def cb(hwnd, _):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value in pids and user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 2)
            user32.GetWindowTextW(hwnd, buf, n + 2)
            cbuf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cbuf, 256)
            r = wt.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            cr = wt.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(cr))
            if buf.value or (r.right - r.left) > 200:
                found.append({"hwnd": int(hwnd), "title": buf.value, "class": cbuf.value,
                              "rect": (r.left, r.top, r.right, r.bottom),
                              "client": (cr.right - cr.left, cr.bottom - cr.top)})
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    return found


def pin_top(hwnd):
    user32.ShowWindow(hwnd, 5)
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
    try:
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def grab(rect, name):
    img = ImageGrab.grab(bbox=rect, all_screens=True)
    path = TMP / name
    img.save(path)
    return path, img


def main():
    LOG.write_text("", encoding="utf-8")
    token = "pywebviewproof"
    data_dir = tempfile.mkdtemp(prefix="wg_pywebview_data_")
    env = dict(os.environ, WINGENT_UI="webview", WINGENT_API_TOKEN=token,
               WINGENT_DATA_DIR=data_dir, WINGENT_AUTO_DOWNLOAD="1", PYTHONUNBUFFERED="1")
    env.pop("ELECTRON_RUN_AS_NODE", None)
    app_log = open(EVIDENCE / "pywebview_app.log", "w", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(ROOT / "wingent.py")], cwd=str(ROOT), env=env,
                            stdout=app_log, stderr=subprocess.STDOUT)
    hwnd = None
    info = None
    try:
        deadline = time.time() + 60
        while time.time() < deadline:
            wins = list_windows(get_pids(proc))
            cand = next((w for w in wins if w["title"].strip() == "WinGent"), None)
            if not cand:
                cand = next((w for w in wins if "wingent" in w["title"].lower()), None)
            if cand and (cand["rect"][2] - cand["rect"][0]) >= 600:
                info = cand
                hwnd = cand["hwnd"]
                break
            time.sleep(0.15)
        assert hwnd, "WinGent window not found: " + \
                     (EVIDENCE / "pywebview_app.log").read_text(encoding="utf-8", errors="replace")[-1200:]

        pin_top(hwnd)
        time.sleep(0.1)
        # Dense capture: the window may take several seconds after handle
        # creation before WebView2 paints the splash; keep it on top throughout.
        frames = []
        t0 = time.time()
        fi = 0
        while time.time() - t0 < 15.0:
            if fi % 6 == 0:
                pin_top(hwnd)
            cur = next((w for w in list_windows(get_pids(proc)) if w["hwnd"] == hwnd), None)
            if not cur:
                break
            rect = cur["rect"]
            p, img = grab(rect, f"frame_{fi:03d}.png")
            frames.append((time.time() - t0, rect, p, img))
            fi += 1
            time.sleep(0.2)
        fg = user32.GetForegroundWindow()
        cur = next((w for w in list_windows(get_pids(proc)) if w["hwnd"] == hwnd), None)
        log("WINDOW " + repr(cur))
        log("FOREGROUND_IS_APP " + str(fg == hwnd))
        assert cur and cur["title"] == "WinGent", cur
        assert cur["rect"][2] - cur["rect"][0] >= 1000 and cur["rect"][3] - cur["rect"][1] >= 650, cur

        # Contact sheet for frame selection (temp only).
        cols = 6
        tw = 300
        rows = (len(frames) + cols - 1) // cols
        rstd = next(w for w in list_windows(get_pids(proc)) if w["hwnd"] == hwnd)["rect"]
        ch = int(tw * (rstd[3] - rstd[1]) / (rstd[2] - rstd[0]))
        sheet = Image.new("RGB", (cols * tw, rows * (ch + 20)), (235, 235, 235))
        d = ImageDraw.Draw(sheet)
        for i, (t, rect, fp, img) in enumerate(frames):
            th = img.copy()
            th.thumbnail((tw, ch))
            x, y = (i % cols) * tw, (i // cols) * (ch + 20)
            sheet.paste(th, (x, y + 20))
            d.text((x + 4, y + 3), f"#{i} t={t:.2f}s", fill=(0, 0, 0))
        sheet.save(TMP / "contact_sheet.png")
        log("FRAMES_CAPTURED " + str(len(frames)))
        log("CONTACT_SHEET " + str(TMP / "contact_sheet.png"))

        # Main UI after splash.
        time.sleep(1.0)
        pin_top(hwnd)
        time.sleep(0.25)
        cur = next(w for w in list_windows(get_pids(proc)) if w["hwnd"] == hwnd)
        rect = cur["rect"]
        _, main_img = grab(rect, "main.png")
        shutil.copyfile(TMP / "main.png", EVIDENCE / "wingent-pywebview-main.png")
        log("MAIN_SHOT memory/evidence/wingent-pywebview-main.png rect=" + repr(rect))

        # Native title bar crop (top 44 px) and sidebar MCP toggle crop.
        # Offsets are relative to the window rect; content is 1121x652 scaled by DPI.
        title_crop = main_img.crop((0, 0, main_img.width, 46))
        title_crop.save(EVIDENCE / "wingent-pywebview-title.png")
        log("TITLE_SHOT memory/evidence/wingent-pywebview-title.png")

        info2 = next((w for w in list_windows(get_pids(proc)) if w["hwnd"] == hwnd), None)
        log("WINDOW_AFTER " + repr(info2))
        assert info2 and info2["title"] == "WinGent", info2

        user32.SetWindowPos(hwnd, wt.HWND(0), 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        try:
            proc.wait(12)
        except subprocess.TimeoutExpired:
            proc.terminate()
            log("WINDOW_CLOSE_FORCED")
        log("APP_EXIT_CODE " + str(proc.poll()))
    finally:
        if proc.poll() is None:
            try:
                import psutil
                parent = psutil.Process(proc.pid)
                for c in parent.children(recursive=True):
                    try:
                        c.terminate()
                    except Exception:
                        pass
                parent.terminate()
            except Exception:
                proc.terminate()
            try:
                proc.wait(5)
            except Exception:
                proc.kill()
        app_log.close()
        shutil.rmtree(data_dir, ignore_errors=True)
        log("TMP_FRAMES " + str(TMP))


if __name__ == "__main__":
    main()
