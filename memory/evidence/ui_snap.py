"""Headless Edge CDP helper to launch the app, inspect DOM/console, and save screenshots."""
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def _ws_connect(url: str):
    hp = url.split("ws://", 1)[1]
    hostport, path = hp.split("/", 1)
    host, port = hostport.split(":")
    s = socket.create_connection((host, int(port)), timeout=15)
    key = base64.b64encode(os.urandom(16)).decode()
    s.sendall(
        f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\n"
        f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode()
    )
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += s.recv(4096)
    return s


def _ws_send(s, obj):
    data = json.dumps(obj).encode("utf-8")
    mask = os.urandom(4)
    hdr = bytearray([0x81])
    n = len(data)
    if n < 126:
        hdr.append(0x80 | n)
    elif n < 65536:
        hdr.extend([0x80 | 126, n >> 8, n & 0xFF])
    else:
        hdr.extend([0x80 | 127] + list(struct.pack(">Q", n)))
    hdr.extend(mask)
    s.sendall(bytes(hdr) + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))


def _ws_recv(s):
    def rx(k):
        buf = bytearray()
        while len(buf) < k:
            chunk = s.recv(k - len(buf))
            if not chunk:
                raise EOFError("ws closed")
            buf.extend(chunk)
        return bytes(buf)

    first = rx(2)
    fin = (first[0] & 0x80) != 0
    ln = first[1] & 0x7F
    if ln == 126:
        ln = struct.unpack(">H", rx(2))[0]
    elif ln == 127:
        ln = struct.unpack(">Q", rx(8))[0]
    if first[1] & 0x80:
        rx(4)
    payload = rx(ln)
    while not fin:
        nxt = rx(2)
        fin = (nxt[0] & 0x80) != 0
        ln2 = nxt[1] & 0x7F
        if ln2 == 126:
            ln2 = struct.unpack(">H", rx(2))[0]
        elif ln2 == 127:
            ln2 = struct.unpack(">Q", rx(8))[0]
        if nxt[1] & 0x80:
            rx(4)
        payload += rx(ln2)
    return json.loads(payload.decode("utf-8"))


def main():
    entry = sys.argv[1] if len(sys.argv) > 1 else "autocua.py"
    out_png = sys.argv[2] if len(sys.argv) > 2 else str(ROOT / "memory" / "evidence" / "rc-settings-ai.png")
    js_action = sys.argv[3] if len(sys.argv) > 3 else (
        "var s=document.getElementById('splashOverlay'); if(s) s.remove();"
        "document.getElementById('settingsBtn').click();"
    )

    token = "rctest123"
    data_dir = tempfile.mkdtemp(prefix="wg_ui_snap_")
    ud = tempfile.mkdtemp(prefix="edge_cdp_")
    env = dict(os.environ, AUTOCUA_API_TOKEN=token, WINGENT_API_TOKEN=token,
               AUTOCUA_UI="webview", WINGENT_UI="webview",
               AutoCua_DATA_DIR=data_dir, WINGENT_DATA_DIR=data_dir)
    srv = subprocess.Popen([sys.executable, str(ROOT / entry)], cwd=str(ROOT),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    ep = None
    try:
        port = None
        for _ in range(40):
            time.sleep(0.4)
            for p in (27321,):
                try:
                    if urllib.request.urlopen(f"http://127.0.0.1:{p}/?token={token}", timeout=1).status == 200:
                        port = p
                        break
                except Exception:
                    pass
            if port:
                break
        if not port:
            raise RuntimeError("App server did not respond on 27321")

        ep = subprocess.Popen([
            EDGE, "--headless", "--disable-gpu", "--remote-debugging-port=29222",
            f"--user-data-dir={ud}", "--window-size=1140,760",
            f"http://127.0.0.1:{port}/?token={token}",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        ws_url = None
        for _ in range(40):
            time.sleep(0.3)
            try:
                pages = json.loads(urllib.request.urlopen("http://127.0.0.1:29222/json", timeout=1).read())
                pg = next((x for x in pages if f"127.0.0.1:{port}" in x.get("url", "")), None)
                if pg:
                    ws_url = pg["webSocketDebuggerUrl"]
                    break
            except Exception:
                pass
        if not ws_url:
            raise RuntimeError("Edge CDP target not found")

        s = _ws_connect(ws_url)
        cid = [0]
        errors = []

        def call(method, params=None):
            cid[0] += 1
            i = cid[0]
            _ws_send(s, {"id": i, "method": method, "params": params or {}})
            while True:
                msg = _ws_recv(s)
                if msg.get("method") == "Runtime.exceptionThrown":
                    errors.append(msg.get("params"))
                if msg.get("id") == i:
                    return msg.get("result", {})

        call("Runtime.enable")
        call("Page.enable")
        time.sleep(2.5)
        call("Runtime.evaluate", {"expression": js_action, "returnByValue": True})
        time.sleep(1.5)
        shot = call("Page.captureScreenshot", {"format": "png"})
        Path(out_png).write_bytes(base64.b64decode(shot["data"]))
        info = call("Runtime.evaluate", {
            "expression": "JSON.stringify({"
                          "title: document.title,"
                          "modelBlock: !!document.getElementById('modelSelectionBlock'),"
                          "navItems: Array.from(document.querySelectorAll('.settings-nav-item')).map(x=>x.textContent.trim()),"
                          "providers: Array.from(document.querySelectorAll('.settings-provider-row')).map(x=>x.dataset.provider)"
                          "})",
            "returnByValue": True,
        })
        print("UI_INFO:", info.get("result", {}).get("value"))
        print("CONSOLE_ERRORS:", len(errors), errors[:3])
        s.close()
    finally:
        if ep:
            ep.terminate()
            try:
                ep.wait(2)
            except Exception:
                ep.kill()
        srv.terminate()
        try:
            srv.wait(2)
        except Exception:
            srv.kill()
        shutil.rmtree(ud, ignore_errors=True)
        shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
