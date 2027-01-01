"""Live UI proof: Settings -> Browser shows Connected + project extension path,
and clicking "Open extension folder" opens that folder in Explorer."""
import base64
import hashlib
import importlib.util
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "memory" / "evidence"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("ui_snap", str(EVIDENCE / "ui_snap.py"))
ui_snap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui_snap)

TOKEN = "livetest123"
BASE = "http://127.0.0.1:27321"
EXT_DIR = str(ROOT / "WinGent" / "extension")
_abs = os.path.abspath(EXT_DIR)
if sys.platform == "win32" and len(_abs) >= 2 and _abs[1] == ":":
    _abs = _abs[0].upper() + _abs[1:]
_raw = _abs.encode("utf-16-le") if sys.platform == "win32" else os.path.realpath(EXT_DIR).encode("utf-8")
EXT_ID = "".join(chr(ord("a") + int(c, 16)) for c in hashlib.sha256(_raw).hexdigest()[:32])
log_lines = []


def log(*a):
    s = " ".join(str(x) for x in a)
    log_lines.append(s)
    print(s, flush=True)


class CDP:
    def __init__(self, ws_url):
        self.s = ui_snap._ws_connect(ws_url)
        self.cid = 0

    def call(self, method, params=None, timeout=30):
        self.cid += 1
        i = self.cid
        ui_snap._ws_send(self.s, {"id": i, "method": method, "params": params or {}})
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = ui_snap._ws_recv(self.s)
            if msg.get("id") == i:
                return msg.get("result", {})
        raise TimeoutError(method)

    def eval(self, expr, timeout=30):
        r = self.call("Runtime.evaluate", {"expression": "(function(){" + expr + "})()", "returnByValue": True, "awaitPromise": True}, timeout=timeout)
        res = r.get("result", {})
        if res.get("subtype") == "error":
            raise RuntimeError(str(res.get("description")))
        return res.get("value")

    def js(self, expr, timeout=30):
        return json.loads(self.eval("return JSON.stringify((()=>{" + expr + "})())", timeout=timeout))


def connect_page(port, match_substr, timeout=20):
    deadline = time.time() + min(timeout, 8)
    while time.time() < deadline:
        try:
            pages = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json" % port, timeout=2).read())
            for pg in pages:
                if not pg.get("webSocketDebuggerUrl"):
                    continue
                if match_substr in pg.get("url", ""):
                    return CDP(pg["webSocketDebuggerUrl"])
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError("CDP target not found")


def explorer_windows():
    cmd = (
        "$ErrorActionPreference='SilentlyContinue'; "
        "$ws = (New-Object -ComObject Shell.Application).Windows(); "
        "$rows = @(); foreach($w in $ws){ try { $rows += [pscustomobject]@{ Title=$w.LocationName; Url=$w.LocationURL; Hwnd=[int64]$w.HWND } } catch {} }; "
        "if($rows.Count -eq 0){ '[]' } else { ConvertTo-Json -InputObject @($rows) -Compress }"
    )
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
                       capture_output=True, text=True, timeout=30, creationflags=0x08000000)
    out = (r.stdout or "").strip()
    if not out:
        return []
    try:
        d = json.loads(out)
        return d if isinstance(d, list) else [d]
    except Exception:
        return []


def close_window(hwnd):
    cmd = (
        "$ErrorActionPreference='SilentlyContinue'; "
        "$ws = (New-Object -ComObject Shell.Application).Windows(); "
        "foreach($w in $ws){ if([int64]$w.HWND -eq %d){ $w.Quit() } }" % int(hwnd)
    )
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
                   capture_output=True, timeout=20, creationflags=0x08000000)


def main():
    port = random.randint(29460, 29640)
    ud = tempfile.mkdtemp(prefix="edge_browser_settings_")
    edge = subprocess.Popen([
        EDGE, "--headless", "--disable-gpu", "--remote-debugging-port=%d" % port,
        "--user-data-dir=" + ud, "--window-size=1220,900", "--no-first-run",
        BASE + "/?token=" + TOKEN,
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ok = True
    try:
        cdp = connect_page(port, "127.0.0.1:27321")
        cdp.call("Runtime.enable")
        cdp.call("Page.enable")
        time.sleep(2.5)
        cdp.eval("var s=document.getElementById('splashOverlay'); if(s) s.remove(); true")
        cdp.eval("document.dispatchEvent(new Event('open-settings')); true")
        time.sleep(0.8)
        cdp.eval("document.querySelector('.settings-nav-item[data-pane=\"browser\"]').click(); true")
        st = {}
        for _ in range(30):
            time.sleep(0.4)
            st = cdp.js("""
                return {
                    status: (document.getElementById('browserExtStatus')||{}).textContent,
                    dot: (document.getElementById('browserStatusDot')||{}).className,
                    extPath: (document.getElementById('browserExtensionPath')||{}).textContent,
                    extId: (document.getElementById('browserExtensionId')||{}).textContent,
                    extState: (document.getElementById('browserExtensionState')||{}).textContent,
                    local: (document.getElementById('browserLocalAddress')||{}).textContent,
                };
            """)
            if "connected" in str(st.get("status", "")).lower():
                break
        log("BROWSER_PANE", json.dumps(st, ensure_ascii=False))
        if "connected" not in str(st.get("status", "")).lower():
            ok = False
        if os.path.normcase(str(st.get("extPath", "")).strip()) != os.path.normcase(EXT_DIR):
            ok = False
        if not str(st.get("extId", "")).strip().startswith(EXT_ID):
            ok = False
        if "verified" not in str(st.get("extId", "")).lower():
            ok = False
        shot = cdp.call("Page.captureScreenshot", {"format": "png"})["data"]
        (EVIDENCE / "bug039-browser-settings.png").write_bytes(base64.b64decode(shot))
        log("SCREENSHOT memory/evidence/bug039-browser-settings.png")
        before_exp = explorer_windows()
        target_url = "file:///" + EXT_DIR.replace("\\", "/").lower()
        # close any leftover window of ours to the same folder so the click opens a fresh one
        for w in before_exp:
            if str(w.get("Url", "")).rstrip("/").lower() == target_url.rstrip("/"):
                close_window(w.get("Hwnd"))
        time.sleep(0.8)
        before_exp = explorer_windows()
        log("EXPLORER_BEFORE", before_exp)
        before_handles = {w.get("Hwnd") for w in before_exp}
        clicked = cdp.js("""
            const b = document.getElementById('browserOpenFolderBtn');
            if (!b) return {ok:false};
            b.click();
            return {ok:true, text: b.textContent};
        """)
        log("CLICK_OPEN_FOLDER", clicked)
        opened = None
        for _ in range(24):
            time.sleep(0.5)
            now = explorer_windows()
            new = [w for w in now
                   if w.get("Hwnd") not in before_handles
                   and str(w.get("Url", "")).rstrip("/").lower() == target_url.rstrip("/")]
            if new:
                opened = new
                break
        log("EXPLORER_OPENED", opened)
        if not opened:
            ok = False
        for w in (opened or []):
            close_window(w.get("Hwnd"))
        log("LIVE_BROWSER_SETTINGS", "ALL_OK" if ok else "FAILED")
    finally:
        edge.terminate()
        try:
            edge.wait(timeout=5)
        except Exception:
            edge.kill()
        # headless Edge's real browser process is detached from Popen on Windows:
        # kill every process using this run's temp profile, then remove the profile.
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                        "$ErrorActionPreference='SilentlyContinue'; "
                        "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | "
                        "Where-Object { $_.CommandLine -like '*edge_browser_settings_*' } | "
                        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
                       capture_output=True, timeout=30, creationflags=0x08000000)
        time.sleep(0.5)
        import shutil
        shutil.rmtree(ud, ignore_errors=True)
    (EVIDENCE / "live_browser_settings.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
