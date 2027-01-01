"""Probe: can Chrome 159 load the stage unpacked extension at runtime through CDP
Extensions.loadUnpacked (--enable-unsafe-extension-debugging), without
--disable-extensions-except that hides the person's other extensions?"""
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "memory" / "evidence"
sys.path.insert(0, str(EVIDENCE))
import ui_snap  # noqa: E402

CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]
chrome = next((c for c in CANDIDATES if os.path.isfile(c)), None)
print("browser:", chrome)
ext = Path(os.path.expanduser("~")) / ".WinGent" / "WinGentBridge"
print("extension:", ext, "manifest:", (ext / "manifest.json").is_file())
if not chrome or not (ext / "manifest.json").is_file():
    sys.exit(2)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


port = free_port()
ud = tempfile.mkdtemp(prefix="cdp_ext_probe_")
proc = subprocess.Popen([
    chrome, "--user-data-dir=" + ud, "--remote-debugging-port=%d" % port,
    "--enable-unsafe-extension-debugging", "--no-first-run", "--no-default-browser-check",
    "--window-size=900,700", "about:blank",
], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def cdp_call(s, cid, method, params=None, timeout=20):
    ui_snap._ws_send(s, {"id": cid, "method": method, "params": params or {}})
    deadline = time.time() + timeout
    while time.time() < deadline:
        msg = ui_snap._ws_recv(s)
        if msg.get("id") == cid:
            return msg
    raise TimeoutError(method)

try:
    ws_url = None
    for _ in range(60):
        time.sleep(0.3)
        try:
            v = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json/version" % port, timeout=2).read())
            ws_url = v.get("webSocketDebuggerUrl")
            if ws_url:
                print("version:", {k: v.get(k) for k in ("Browser", "webSocketDebuggerUrl")})
                break
        except Exception:
            pass
    if not ws_url:
        print("NO_BROWSER_WS")
        sys.exit(1)
    s = ui_snap._ws_connect(ws_url)
    r = cdp_call(s, 1, "Extensions.loadUnpacked", {"path": str(ext)})
    print("Extensions.loadUnpacked ->", json.dumps(r)[:600])
    # Check the extension's pages are known to the browser: open wake.html
    ext_id = (r.get("result") or {}).get("id")
    if ext_id:
        r2 = cdp_call(s, 2, "Target.createTarget", {"url": "chrome-extension://%s/wake.html" % ext_id})
        print("open wake.html ->", json.dumps(r2)[:300])
        time.sleep(1.5)
        pages = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json/list" % port, timeout=3).read())
        print("targets:", [p.get("url") for p in pages])
    # Also check chrome://extensions can be inspected: list extensions through manager? skip.
finally:
    try:
        proc.terminate()
    except Exception:
        pass
    time.sleep(1)
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    shutil.rmtree(ud, ignore_errors=True)
