"""BUG-015 proof: sidebar MCP row no longer overlaps footer; settings nav has no Live/Active tags."""
import base64
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "memory" / "evidence"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
spec = importlib.util.spec_from_file_location("ui_snap", str(EVIDENCE / "ui_snap.py"))
ui_snap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui_snap)


class CDP:
    def __init__(self, ws):
        self.s = ui_snap._ws_connect(ws)
        self.i = 0

    def call(self, method, params=None):
        self.i += 1
        ui_snap._ws_send(self.s, {"id": self.i, "method": method, "params": params or {}})
        while True:
            msg = ui_snap._ws_recv(self.s)
            if msg.get("id") == self.i:
                return msg.get("result", {})

    def eval(self, expr):
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        if r.get("result", {}).get("subtype") == "error":
            raise RuntimeError(str(r))
        return r.get("result", {}).get("value")

    def shot(self, name):
        data = self.call("Page.captureScreenshot", {"format": "png"})["data"]
        (EVIDENCE / name).write_bytes(base64.b64decode(data))
        print("SCREENSHOT", name, flush=True)


def main():
    token = "fix015tok"
    data_dir = tempfile.mkdtemp(prefix="wg_fix015_data_")
    ud = tempfile.mkdtemp(prefix="wg_fix015_edge_")
    env = dict(os.environ, WINGENT_API_TOKEN=token, WINGENT_UI="webview", WINGENT_DATA_DIR=data_dir,
               WINGENT_AUTO_DOWNLOAD="1")
    srv = subprocess.Popen([sys.executable, str(ROOT / "wingent.py")], cwd=str(ROOT), env=env,
                           stdout=open(EVIDENCE / "bug015-app.log", "w", encoding="utf-8"), stderr=subprocess.STDOUT)
    edge = None
    cdp = None
    try:
        for _ in range(80):
            time.sleep(0.4)
            try:
                if urllib.request.urlopen("http://127.0.0.1:27321/?token=" + token, timeout=1).status == 200:
                    break
            except Exception:
                pass
        edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu", "--remote-debugging-port=29226",
                                 "--user-data-dir=" + ud, "--window-size=1220,820", "--no-first-run",
                                 "http://127.0.0.1:27321/?token=" + token],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ws = None
        for _ in range(50):
            time.sleep(0.3)
            try:
                pages = json.loads(urllib.request.urlopen("http://127.0.0.1:29226/json", timeout=2).read())
                pg = next((p for p in pages if "127.0.0.1:27321" in p.get("url", "")), None)
                if pg:
                    ws = pg["webSocketDebuggerUrl"]
                    break
            except Exception:
                pass
        assert ws, "no CDP target"
        cdp = CDP(ws)
        cdp.call("Runtime.enable")
        cdp.call("Page.enable")
        time.sleep(2.5)
        cdp.eval("var s=document.getElementById('splashOverlay'); if(s) s.remove(); true")
        time.sleep(0.8)

        geo = json.loads(cdp.eval("""
        (() => {
          const rect = (el) => { if (!el) return null; const r = el.getBoundingClientRect();
            return {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
                    top: Math.round(r.top), bottom: Math.round(r.bottom), left: Math.round(r.left), right: Math.round(r.right)}; };
          const overlap = (a, b) => !!(a && b && a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top);
          const wrap = rect(document.getElementById('mcpSidebarWrap'));
          const footer = rect(document.getElementById('leftBarFooter'));
          const cog = rect(document.getElementById('settingsBtn'));
          const gh = rect(document.getElementById('ghLink'));
          const ai = rect(document.getElementById('aiBrowserBtn'));
          const toggle = rect(document.getElementById('mcpSidebarToggle'));
          const mcpGear = rect(document.getElementById('mcpSidebarSettings'));
          return JSON.stringify({wrap, footer, cog, gh, ai, toggle, mcpGear,
            wrapFooterOverlap: overlap(wrap, footer), toggleCogOverlap: overlap(toggle, cog), toggleGhOverlap: overlap(toggle, gh),
            mcpGearAiOverlap: overlap(mcpGear, ai), wrapCogOverlap: overlap(wrap, cog),
            footerGapAbove: footer ? wrap ? footer.top - wrap.bottom : null : null});
        })()
        """))
        print("EXPANDED_GEO", json.dumps(geo), flush=True)
        cdp.shot("wingent-sidebar-fixed.png")
        for key in ("wrapFooterOverlap", "toggleCogOverlap", "toggleGhOverlap", "mcpGearAiOverlap", "wrapCogOverlap"):
            assert geo[key] is False, (key, geo)
        assert geo["wrap"] and geo["footer"] and geo["wrap"]["bottom"] <= geo["footer"]["top"], geo
        assert geo["footerGapAbove"] >= 0, geo

        # settings nav: no Live/Active tags, every nav item opens its own pane
        cdp.eval("document.dispatchEvent(new Event('open-settings')); true")
        time.sleep(1.4)
        nav = json.loads(cdp.eval("""
        (() => { const items = Array.from(document.querySelectorAll('.settings-nav-item'));
          return JSON.stringify({labels: items.map(x => x.textContent.trim()),
            tags: Array.from(document.querySelectorAll('.settings-nav-item .settings-nav-tag')).map(x => x.textContent.trim()),
            liveActiveCount: items.filter(x => /\\b(Live|Active)\\b/.test(x.textContent)).length}); })()
        """))
        print("SETTINGS_NAV", json.dumps(nav), flush=True)
        assert nav["liveActiveCount"] == 0, nav
        assert not any(t in ("Live", "Active") for t in nav["tags"]), nav
        panes = json.loads(cdp.eval("""
        (async () => { const out = [];
          for (const b of Array.from(document.querySelectorAll('.settings-nav-item'))) {
            b.click(); await new Promise(r => setTimeout(r, 250));
            const active = document.querySelector('.settings-pane.active');
            out.push({pane: b.dataset.pane, active: !!(active && active.dataset.pane === b.dataset.pane),
                      textLen: active ? active.textContent.trim().length : 0});
          }
          const first = document.querySelector('.settings-nav-item[data-pane="ai-agents"]'); if (first) first.click();
          return JSON.stringify(out);
        })()
        """))
        print("SETTINGS_PANES", json.dumps(panes), flush=True)
        assert len(panes) == len(nav["labels"]) and all(p["active"] and p["textLen"] > 0 for p in panes), panes
        cdp.shot("wingent-settings-nav-fixed.png")
        cdp.eval("document.getElementById('settingsCancelBtn').click(); true")
        time.sleep(0.7)

        # collapsed rail: MCP pill must not overlap the settings cog/footer
        cdp.eval("document.getElementById('leftBarToggle').click(); true")
        time.sleep(1.2)
        cgeo = json.loads(cdp.eval("""
        (() => {
          const rect = (el) => { if (!el) return null; const r = el.getBoundingClientRect();
            return {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
                    top: Math.round(r.top), bottom: Math.round(r.bottom), left: Math.round(r.left), right: Math.round(r.right)}; };
          const overlap = (a, b) => !!(a && b && a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top);
          const rail = rect(document.getElementById('mcpRailToggle'));
          const foot = rect(document.getElementById('leftBarFooter'));
          const cog = rect(document.getElementById('settingsBtn'));
          return JSON.stringify({bodyClass: document.body.className, rail, foot, cog,
            display: getComputedStyle(document.getElementById('mcpRailToggle')).display,
            overlapFoot: overlap(rail, foot), overlapCog: overlap(rail, cog)});
        })()
        """))
        print("COLLAPSED_GEO", json.dumps(cgeo), flush=True)
        assert "left-bar-collapsed" in cgeo["bodyClass"] and cgeo["display"] == "flex", cgeo
        assert cgeo["overlapFoot"] is False and cgeo["overlapCog"] is False, cgeo
        cdp.shot("wingent-sidebar-collapsed-fixed.png")
        print("BUG015_ALL_OK", flush=True)
    finally:
        try:
            if cdp:
                cdp.s.close()
        except Exception:
            pass
        if edge:
            edge.terminate()
            try:
                edge.wait(2)
            except Exception:
                edge.kill()
        srv.terminate()
        try:
            srv.wait(3)
        except Exception:
            srv.kill()
        shutil.rmtree(ud, ignore_errors=True)
        shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
