"""Live end-to-end proof: WinGent UI (MCP + Remote settings + pairing modal) and Remote Web Viewer WebRTC."""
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
EVIDENCE = ROOT / "memory" / "evidence"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
sys.path.insert(0, str(ROOT))
os.chdir(str(ROOT))
urllib3 = __import__("urllib3")
urllib3.disable_warnings()
import requests

# reuse the raw CDP websocket helpers from ui_snap.py
import importlib.util
spec = importlib.util.spec_from_file_location("ui_snap", str(EVIDENCE / "ui_snap.py"))
ui_snap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui_snap)


class CDP:
    def __init__(self, ws_url):
        self.s = ui_snap._ws_connect(ws_url)
        self.cid = 0
        self.errors = []

    def call(self, method, params=None, timeout=30):
        self.cid += 1
        i = self.cid
        ui_snap._ws_send(self.s, {"id": i, "method": method, "params": params or {}})
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = ui_snap._ws_recv(self.s)
            if msg.get("method") == "Runtime.exceptionThrown":
                self.errors.append(msg.get("params"))
            if msg.get("id") == i:
                return msg.get("result", {})
        raise TimeoutError(method)

    def eval(self, expr, timeout=30):
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, timeout=timeout)
        result = r.get("result", {})
        if result.get("subtype") == "error":
            raise RuntimeError("JS error: " + str(result.get("description")) + " :: " + str(r.get("exceptionDetails")))
        return result.get("value")

    def screenshot(self, name):
        shot = self.call("Page.captureScreenshot", {"format": "png"})
        path = EVIDENCE / name
        path.write_bytes(base64.b64decode(shot["data"]))
        print("SCREENSHOT", name, path.stat().st_size, flush=True)
        return path


def connect_page(port, match_substr, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            pages = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json" % port, timeout=2).read())
            for pg in pages:
                if match_substr in pg.get("url", "") and pg.get("webSocketDebuggerUrl"):
                    return CDP(pg["webSocketDebuggerUrl"])
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError("CDP target not found on port %d for %s" % (port, match_substr))


def main():
    token = "rclive123"
    data_dir = tempfile.mkdtemp(prefix="wg_live_data_")
    ud_main = tempfile.mkdtemp(prefix="edge_live_main_")
    ud_view = tempfile.mkdtemp(prefix="edge_live_view_")
    APP_H = {"X-WinGent-Token": token}
    env = dict(os.environ, WINGENT_API_TOKEN=token, WINGENT_UI="webview", WINGENT_DATA_DIR=data_dir,
               WINGENT_AUTO_DOWNLOAD="1")
    for k in ("AUTOCUA_API_TOKEN", "AutoCua_UI", "AutoCua_DATA_DIR", "AUTOCUA_UI"):
        env.pop(k, None)
    srv = subprocess.Popen([sys.executable, str(ROOT / "wingent.py")], cwd=str(ROOT), env=env,
                           stdout=open(EVIDENCE / "live-full-app.log", "w", encoding="utf-8"), stderr=subprocess.STDOUT)
    edge_main = edge_view = None
    cdp_main = cdp_view = None
    from WinGent.remote import transfer as remote_transfer
    old_clip = ""
    try:
        ok = False
        for _ in range(80):
            time.sleep(0.4)
            try:
                if urllib.request.urlopen("http://127.0.0.1:27321/?token=%s" % token, timeout=1).status == 200:
                    ok = True
                    break
            except Exception:
                if srv.poll() is not None:
                    raise RuntimeError("App exited early; see live-full-app.log")
        if not ok:
            raise RuntimeError("App did not answer on 27321")
        print("APP_UP", flush=True)

        edge_main = subprocess.Popen([
            EDGE, "--headless", "--disable-gpu", "--remote-debugging-port=29223",
            "--user-data-dir=" + ud_main, "--window-size=1220,820", "--no-first-run",
            "http://127.0.0.1:27321/?token=" + token,
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cdp_main = connect_page(29223, "127.0.0.1:27321")
        cdp_main.call("Runtime.enable")
        cdp_main.call("Page.enable")
        time.sleep(2.5)
        cdp_main.eval("var s=document.getElementById('splashOverlay'); if(s) s.remove(); true")
        cdp_main.screenshot("wingent-home-ui.png")
        cdp_main.eval("document.dispatchEvent(new Event('open-settings')); true")
        time.sleep(1.5)
        ai_info = json.loads(cdp_main.eval("JSON.stringify({modelBlock: !!document.getElementById('modelSelectionBlock'),"
                                           "nav: Array.from(document.querySelectorAll('.settings-nav-item')).map(x=>x.textContent.trim()),"
                                           "providers: Array.from(document.querySelectorAll('.settings-provider-row')).map(x=>x.dataset.provider),"
                                           "title: document.title})"))
        print("AI_PANE_INFO", json.dumps(ai_info), flush=True)
        cdp_main.screenshot("wingent-settings-ai.png")
        assert ai_info["modelBlock"] is False
        assert any("MCP Server" in n for n in ai_info["nav"]) and any("Remote Control" in n for n in ai_info["nav"])

        # ---- MCP settings pane + live toggle
        cdp_main.eval("document.querySelector('.settings-nav-item[data-pane=\"mcp\"]').click(); true")
        time.sleep(1.2)
        cdp_main.screenshot("wingent-settings-mcp-off.png")
        cdp_main.eval("document.getElementById('mcpEnabledToggle').click(); true")
        mcp_status = None
        for _ in range(25):
            time.sleep(0.5)
            try:
                mcp_status = requests.get("http://127.0.0.1:27321/api/mcp/status", headers=APP_H, timeout=3).json()
                if mcp_status.get("running"):
                    break
            except Exception:
                pass
        print("MCP_STATUS", json.dumps({k: mcp_status.get(k) for k in ("enabled", "running", "url", "port")}) if mcp_status else None, flush=True)
        assert mcp_status and mcp_status.get("running") and mcp_status.get("enabled")
        token_mcp = mcp_status["token"]
        auth_headers = {"Authorization": "Bearer " + token_mcp, "Content-Type": "application/json",
                        "Accept": "application/json, text/event-stream"}
        mcp_url = mcp_status["url"]
        init = requests.post(mcp_url, headers=auth_headers, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "live-ui", "version": "1"}}}, timeout=10)
        sid = init.headers.get("mcp-session-id")
        if sid:
            auth_headers["Mcp-Session-Id"] = sid
        auth_headers["MCP-Protocol-Version"] = "2025-03-26"
        requests.post(mcp_url, headers=auth_headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"}, timeout=10)
        tl = requests.post(mcp_url, headers=auth_headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, timeout=10).json()
        live_tools = [t["name"] for t in tl["result"]["tools"]]
        print("LIVE_MCP_TOOLS", len(live_tools), live_tools, flush=True)
        assert len(live_tools) >= 13 and "wingent_list_services" in live_tools and "wingent_start_service" in live_tools
        call = requests.post(mcp_url, headers=auth_headers, json={"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                                                  "params": {"name": "wingent_status", "arguments": {}}}, timeout=30).json()
        assert call.get("result", {}).get("content"), call
        print("LIVE_MCP_CALL_OK", flush=True)
        time.sleep(1.0)
        cdp_main.screenshot("wingent-settings-mcp-on.png")
        mcp_ui = json.loads(cdp_main.eval("JSON.stringify({state: document.getElementById('mcpRunStatus').textContent,"
                                          "aria: document.getElementById('mcpEnabledToggle').getAttribute('aria-checked'),"
                                          "snippet: document.getElementById('mcpClientSnippet').textContent.slice(0,80)})"))
        print("MCP_UI", json.dumps(mcp_ui), flush=True)
        assert mcp_ui["aria"] == "true"

        # ---- sidebar expanded + collapsed MCP toggle
        cdp_main.eval("document.getElementById('settingsCancelBtn').click(); true")
        time.sleep(0.8)
        cdp_main.screenshot("wingent-sidebar-expanded.png")
        exp = json.loads(cdp_main.eval("JSON.stringify({pressed: document.getElementById('mcpSidebarToggle').getAttribute('aria-pressed'),"
                                       "state: document.getElementById('mcpSidebarState').textContent,"
                                       "label: document.getElementById('mcpSidebarToggle').title})"))
        print("SIDEBAR_EXPANDED", json.dumps(exp), flush=True)
        assert exp["pressed"] == "true" and exp["state"] == "Active"
        cdp_main.eval("document.getElementById('leftBarToggle').click(); true")
        time.sleep(1.2)
        collapsed = json.loads(cdp_main.eval("JSON.stringify({bodyClass: document.body.className,"
                                             "railDisplay: getComputedStyle(document.getElementById('mcpRailToggle')).display,"
                                             "railOpacity: getComputedStyle(document.getElementById('mcpRailToggle')).opacity,"
                                             "railPressed: document.getElementById('mcpRailToggle').getAttribute('aria-pressed'),"
                                             "wrapVis: getComputedStyle(document.getElementById('mcpSidebarWrap')).visibility})"))
        print("SIDEBAR_COLLAPSED", json.dumps(collapsed), flush=True)
        cdp_main.screenshot("wingent-sidebar-collapsed-mcp.png")
        assert "left-bar-collapsed" in collapsed["bodyClass"]
        assert collapsed["railDisplay"] == "flex" and collapsed["railPressed"] == "true"
        # toggle off from the rail, then back on from the rail
        cdp_main.eval("document.getElementById('mcpRailToggle').click(); true")
        time.sleep(1.5)
        off_state = json.loads(cdp_main.eval("JSON.stringify({pressed: document.getElementById('mcpRailToggle').getAttribute('aria-pressed'),"
                                             "state: document.getElementById('mcpSidebarState').textContent})"))
        print("RAIL_OFF", json.dumps(off_state), flush=True)
        assert off_state["pressed"] == "false" and off_state["state"] == "Off"
        cdp_main.eval("document.getElementById('mcpRailToggle').click(); true")
        on_state = None
        for _ in range(20):
            time.sleep(0.5)
            on_state = cdp_main.eval("document.getElementById('mcpRailToggle').getAttribute('aria-pressed')")
            if on_state == "true":
                break
            if _ == 3:
                cdp_main.eval("document.getElementById('mcpRailToggle').click(); true") if False else None
        print("RAIL_ON", on_state, flush=True)
        assert on_state == "true", "MCP rail re-enable did not apply"
        cdp_main.eval("document.getElementById('leftBarToggle').click(); true")
        time.sleep(1.0)

        # ---- Remote settings: enable host + direct, QR, pairing modal
        cdp_main.eval("document.dispatchEvent(new Event('open-settings')); true")
        time.sleep(1.0)
        cdp_main.eval("document.querySelector('.settings-nav-item[data-pane=\"remote\"]').click(); true")
        time.sleep(1.2)
        cdp_main.eval("document.getElementById('remoteHostToggle').click(); true")
        time.sleep(2.0)
        cdp_main.eval("document.getElementById('remoteDirectToggle').click(); true")
        time.sleep(2.5)
        st = requests.get("http://127.0.0.1:27321/api/remote/status", headers=APP_H, timeout=10).json()
        print("REMOTE_STATUS_ENABLED", json.dumps({k: st[k] for k in ("enabled", "running")}),
              "direct:", {k: st["direct"].get(k) for k in ("enabled", "running", "port", "share_url", "host_key")},
              "qr_len:", len(st["direct"].get("qr_png_data_url", "")), flush=True)
        assert st["enabled"] and st["direct"]["enabled"] and st["direct"]["running"]
        assert st["direct"]["qr_png_data_url"].startswith("data:image/png;base64,")
        time.sleep(1.5)
        cdp_main.screenshot("wingent-settings-remote.png")
        remote_ui = json.loads(cdp_main.eval("JSON.stringify({host: document.getElementById('remoteHostStatus').textContent,"
                                             "direct: document.getElementById('remoteDirectStatus').textContent,"
                                             "pass: document.getElementById('remotePasscode').value,"
                                             "qrVisible: (function(){var i=document.getElementById('remoteQrImage'); return !!(i && i.src && i.src.indexOf('data:image/png')===0 && i.naturalWidth>0);})(),"
                                             "share: document.getElementById('remoteShareUrl').textContent})"))
        print("REMOTE_UI", json.dumps(remote_ui), flush=True)
        assert remote_ui["qrVisible"], remote_ui

        # System services card: inspect Windows services and find Tailscale
        cdp_main.eval("var si=document.getElementById('serviceSearchInput'); if(si){si.value='Tailscale';} var sb=document.getElementById('serviceSearchBtn'); if(sb) sb.click(); true")
        svc_ui = None
        for _ in range(16):
            time.sleep(0.4)
            svc_ui = json.loads(cdp_main.eval("JSON.stringify({status: (document.getElementById('serviceStatusLine')||{}).textContent||'', "
                                              "options: Array.from(document.querySelectorAll('#serviceSelect option')).map(function(o){return o.value;})})"))
            if any("Tailscale" in x for x in svc_ui.get("options", [])):
                break
        print("SERVICE_UI", json.dumps(svc_ui), flush=True)
        assert any("Tailscale" in x for x in svc_ui.get("options", [])), svc_ui
        assert "service(s) found" in svc_ui.get("status", ""), svc_ui
        cdp_main.screenshot("wingent-settings-remote-services.png")
        port = st["direct"]["port"]
        code = st["direct"]["passcode"]
        direct_base = "https://127.0.0.1:%d" % port

        # pairing request from an unauthenticated device; main UI modal appears
        pair_sess = requests.Session()
        pr = pair_sess.post(direct_base + "/api/pair-request", json={"name": "QA Laptop", "platform": "web"}, timeout=10, verify=False)
        assert pr.status_code == 202, pr.text
        handle = pr.json()["request"]
        modal_ok = False
        for _ in range(12):
            time.sleep(0.5)
            vis = cdp_main.eval("(function(){var o=document.getElementById('pairingApprovalOverlay'); return o && !o.hidden;})()")
            if vis:
                modal_ok = True
                break
        print("PAIRING_MODAL_VISIBLE", modal_ok, flush=True)
        assert modal_ok
        cdp_main.screenshot("wingent-pairing-modal.png")
        cdp_main.eval("document.getElementById('pairingOnceBtn').click(); true")
        time.sleep(0.8)
        prr = pair_sess.post(direct_base + "/api/pair-result", json={"request": handle}, timeout=10, verify=False)
        print("PAIR_RESULT", prr.status_code, prr.text[:120], flush=True)
        assert prr.status_code == 200 and prr.json().get("ok")

        # ---- Remote Web Viewer live WebRTC proof
        share_url = "https://127.0.0.1:%d/T/%s" % (port, code)
        edge_view = subprocess.Popen([
            EDGE, "--headless", "--disable-gpu", "--ignore-certificate-errors", "--remote-debugging-port=29224",
            "--user-data-dir=" + ud_view, "--window-size=1220,780", "--no-first-run", "--autoplay-policy=no-user-gesture-required",
            share_url,
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cdp_view = connect_page(29224, "127.0.0.1:%d" % port, timeout=25)
        cdp_view.call("Runtime.enable")
        cdp_view.call("Page.enable")
        time.sleep(1.0)
        old_clip = remote_transfer.get_text()
        video_info = None
        for _ in range(60):
            time.sleep(0.5)
            try:
                info = json.loads(cdp_view.eval(
                    "JSON.stringify({url: location.href, title: document.title,"
                    "w: (document.getElementById('screen')||{}).videoWidth||0,"
                    "h: (document.getElementById('screen')||{}).videoHeight||0,"
                    "rs: (document.getElementById('screen')||{}).readyState||0,"
                    "overlayHidden: (document.getElementById('connection')||{}).hidden,"
                    "connText: (document.getElementById('connection')||{}).textContent||'',"
                    "hasTrack: !!(document.getElementById('screen') && document.getElementById('screen').srcObject && document.getElementById('screen').srcObject.getVideoTracks().length),"
                    "titleBrand: document.title})"))
                if info["w"] > 0 and info["h"] > 0 and info["rs"] >= 2:
                    video_info = info
                    break
                if _ in (10, 20, 30):
                    print("VIEWER_WAIT", _, json.dumps(info)[:260], flush=True)
            except Exception as exc:
                if _ % 10 == 0:
                    print("VIEWER_EVAL_ERR", exc, flush=True)
        print("VIEWER_VIDEO", json.dumps(video_info), flush=True)
        assert video_info, "viewer video never decoded frames"
        cdp_view.screenshot("wingent-remote-viewer-live.png")
        # wait a bit and read backend session stats (framesEncoded rising)
        time.sleep(2.0)
        st2 = requests.get("http://127.0.0.1:27321/api/remote/status", headers=APP_H, timeout=10).json()
        sessions_now = st2.get("sessions", [])
        print("VIEWER_SESSIONS", json.dumps(sessions_now)[:500], flush=True)
        assert sessions_now and sessions_now[0]["framesEncoded"] > 0, sessions_now
        frames_a = sessions_now[0]["framesEncoded"]

        # mouse move input through the viewer stage
        cdp_view.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 520, "y": 380})
        time.sleep(0.4)
        cdp_view.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 560, "y": 420})
        time.sleep(1.5)
        # clipboard + upload from viewer session
        clip_marker = "WinGent live viewer clipboard " + str(int(time.time()))
        clip_res = cdp_view.eval(
            "(async()=>{const r=await fetch('/api/clipboard',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:%s})}); return r.status+' '+await r.text();})()" % json.dumps(clip_marker))
        print("VIEWER_CLIPBOARD_POST", clip_res, flush=True)
        time.sleep(0.4)
        host_clip = remote_transfer.get_text()
        print("HOST_CLIPBOARD_MATCH", host_clip == clip_marker, repr(host_clip[:60]), flush=True)
        assert host_clip == clip_marker
        up_marker = "live viewer upload proof " + str(int(time.time()))
        up_json = cdp_view.eval(
            "(async()=>{const r=await fetch('/api/files/upload',{method:'POST',headers:{'X-Filename':'viewer-proof.txt','X-Destination':'clipboard','X-Transfer-Id':'liveviewer'},body:new Blob([%s])}); return await r.text();})()" % json.dumps(up_marker))
        print("VIEWER_UPLOAD", up_json, flush=True)
        up = json.loads(up_json)
        stored = Path(data_dir) / "remote" / "uploads" / up["path"]
        assert stored.read_text(encoding="utf-8") == up_marker, stored
        st3 = requests.get("http://127.0.0.1:27321/api/remote/status", headers=APP_H, timeout=10).json()
        sess3 = st3["sessions"][0]
        print("VIEWER_STATS_AFTER", json.dumps({k: sess3.get(k) for k in ("connected", "framesEncoded", "inputCounts", "videoReady", "codec", "width", "height")}), flush=True)
        assert sess3["framesEncoded"] > frames_a, (frames_a, sess3["framesEncoded"])
        assert sess3["inputCounts"].get("move", 0) >= 1, sess3

        # Close settings and prove the new sidebar Logs option opens the log panel.
        requests.post("http://127.0.0.1:27321/api/logs/clear", headers=APP_H, timeout=10)
        cdp_main.eval("var c=document.getElementById('settingsCancelBtn'); if(c) c.click(); true")
        time.sleep(0.8)
        cdp_main.eval("var lb=document.getElementById('sidebarLogsBtn'); if(lb) lb.click(); true")
        time.sleep(0.8)
        logs_ui = json.loads(cdp_main.eval(
            "JSON.stringify({overlayHidden:(document.getElementById('logsOverlay')||{}).hidden, "
            "sidebarBtn:!!document.getElementById('sidebarLogsBtn'), count:(document.getElementById('logsCount')||{}).textContent||'', "
            "text:((document.getElementById('logsList')||{}).textContent||'').slice(0,300), "
            "rows:document.querySelectorAll('#logsList .logs-row').length})"))
        print("LOGS_UI", json.dumps(logs_ui), flush=True)
        assert logs_ui["sidebarBtn"] and logs_ui["overlayHidden"] is False and logs_ui["rows"] >= 1, logs_ui
        assert "Logs cleared" in logs_ui["text"], logs_ui
        cdp_main.screenshot("wingent-logs-panel.png")
        print("LIVE_UI_REMOTE_ALL_OK", flush=True)
    finally:
        try:
            if cdp_main:
                cdp_main.s.close()
            if cdp_view:
                cdp_view.s.close()
        except Exception:
            pass
        for p in (edge_main, edge_view):
            if p:
                p.terminate()
                try:
                    p.wait(2)
                except Exception:
                    p.kill()
        srv.terminate()
        try:
            srv.wait(3)
        except Exception:
            srv.kill()
        try:
            if old_clip:
                remote_transfer.set_text(old_clip)
        except Exception:
            pass
        for d in (ud_main, ud_view, data_dir):
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    main()
