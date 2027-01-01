"""Live UI proof: model fetch window search box (headless Edge CDP against running WinGent UI)."""
import base64
import importlib.util
import json
import os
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
PROVIDER = sys.argv[1] if len(sys.argv) > 1 else "custom_500c892b"

log_lines = []
def log(*a):
    s = " ".join(str(x) for x in a)
    log_lines.append(s)
    print(s, flush=True)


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
            if msg.get("method") == "Runtime.consoleAPICalled" and msg.get("params", {}).get("type") == "error":
                self.errors.append(msg.get("params"))
            if msg.get("id") == i:
                return msg.get("result", {})
        raise TimeoutError(method)

    def eval(self, expr, timeout=30):
        r = self.call("Runtime.evaluate", {"expression": "(function(){" + expr + "})()", "returnByValue": True, "awaitPromise": True}, timeout=timeout)
        res = r.get("result", {})
        if res.get("subtype") == "error":
            raise RuntimeError("JS error: " + str(res.get("description")) + " :: " + str(r.get("exceptionDetails")))
        return res.get("value")

    def js(self, expr, timeout=30):
        return json.loads(self.eval("return JSON.stringify((()=>{" + expr + "})())", timeout=timeout))


def connect_page(port, match_substr, timeout=20):
    deadline = time.time() + min(timeout, 8)
    first = None
    while time.time() < deadline:
        try:
            pages = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json" % port, timeout=2).read())
            for pg in pages:
                if not pg.get("webSocketDebuggerUrl"):
                    continue
                if match_substr in pg.get("url", ""):
                    return CDP(pg["webSocketDebuggerUrl"])
                if first is None and pg.get("type") == "page":
                    first = pg
        except Exception:
            pass
        time.sleep(0.3)
    if first is not None:
        # Edge opened its own first-run/sync tab instead of our URL: navigate it.
        cdp = CDP(first["webSocketDebuggerUrl"])
        cdp.call("Page.enable")
        cdp.call("Page.navigate", {"url": BASE + "/?token=" + TOKEN})
        time.sleep(5.0)
        return cdp
    raise RuntimeError("CDP target not found")


def main():
    import random
    port = random.randint(29250, 29450)
    ud = tempfile.mkdtemp(prefix="edge_models_search_")
    edge = subprocess.Popen([
        EDGE, "--headless", "--disable-gpu", "--remote-debugging-port=%d" % port,
        "--user-data-dir=" + ud, "--window-size=1220,860", "--no-first-run",
        BASE + "/?token=" + TOKEN,
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ok_all = True
    try:
        cdp = connect_page(port, "127.0.0.1:27321")
        cdp.call("Runtime.enable")
        cdp.call("Page.enable")
        time.sleep(2.5)
        cdp.eval("var s=document.getElementById('splashOverlay'); if(s) s.remove(); true")
        cdp.eval("document.dispatchEvent(new Event('open-settings')); true")
        rows_now = []
        for _ in range(30):
            time.sleep(0.5)
            rows_now = cdp.js("return Array.from(document.querySelectorAll('.custom-provider-row')).map(r => r.dataset.provider);")
            if rows_now:
                break
        log("page:", json.dumps(cdp.js("return {url: location.href, title: document.title, ready: document.readyState, rows: Array.from(document.querySelectorAll('.custom-provider-row')).map(r => r.dataset.provider)};")))
        clicked = cdp.js("""
            const row = document.querySelector('.custom-provider-row[data-provider="%s"]');
            if (!row) return {ok:false, rows: Array.from(document.querySelectorAll('.custom-provider-row')).map(r=>r.dataset.provider)};
            const btn = row.querySelector('.custom-provider-models');
            btn.click();
            return {ok:true};
        """ % PROVIDER)
        log("clicked Models button:", clicked)
        if not clicked.get("ok"):
            raise RuntimeError("provider row not found: %s" % clicked)

        rows = 0
        for _ in range(60):
            time.sleep(0.5)
            info = cdp.js("""
                const list = document.getElementById('fetchModelsList');
                const status = document.getElementById('fetchModelsStatus');
                return {rows: list ? list.querySelectorAll('.model-pick-row').length : -1,
                        status: status ? status.textContent : ''};
            """)
            if info["rows"] > 0 or "No models fetched" in info["status"] or "Failed" in info["status"]:
                rows = info["rows"]
                break
        log("fetch window opened: rows=%s status=%r" % (rows, info["status"]))
        ok_all = ok_all and rows > 1

        def snap_state(tag):
            st = cdp.js("""
                const list = document.getElementById('fetchModelsList');
                const rows = Array.from(list.querySelectorAll('.model-pick-row'));
                const vis = rows.filter(r => !r.hidden);
                const inp = document.getElementById('fetchModelsSearch');
                const clearBtn = document.getElementById('fetchModelsSearchClear');
                const count = document.getElementById('fetchModelsSearchCount');
                const tick = document.getElementById('fetchModelsTickAll');
                return {visible: vis.map(r => r.dataset.modelId), total: rows.length,
                        query: inp ? inp.value : null,
                        clearVisible: clearBtn ? clearBtn.style.display !== 'none' : null,
                        count: count ? count.textContent : '',
                        checked: rows.filter(r => { const b = r.querySelector('input[type=checkbox]'); return b && b.checked; }).map(r => r.dataset.modelId),
                        tickAria: tick ? tick.getAttribute('aria-checked') : null,
                        emptyText: (list.querySelector('.model-search-empty') || {}).textContent || ''};
            """)
            log(tag, json.dumps({k: (v[:6] + (['...+%d' % (len(v) - 6)] if len(v) > 6 else [])) if isinstance(v, list) else v for k, v in st.items()}))
            return st

        scope = cdp.js("return {scope: (document.getElementById('fetchModelsScope') || {}).textContent || ''};")
        log("scope label:", json.dumps(scope))
        ok_all = ok_all and "Other API" in scope.get("scope", "") and PROVIDER in scope.get("scope", "")
        s0 = snap_state("ALL")
        ok_all = ok_all and len(s0["visible"]) == rows and s0["clearVisible"] is False and s0["count"] == ("%d of %d shown" % (rows, rows))

        # Type a query
        cdp.eval("""
            const i = document.getElementById('fetchModelsSearch');
            i.value = 'opus'; i.dispatchEvent(new Event('input', {bubbles:true})); true
        """)
        time.sleep(0.3)
        s1 = snap_state("SEARCH 'opus'")
        ok_all = ok_all and 0 < len(s1["visible"]) < rows and all("opus" in m.lower() for m in s1["visible"])
        ok_all = ok_all and s1["clearVisible"] is True and s1["count"] == ("%d of %d shown" % (len(s1["visible"]), rows))
        cdp.call("Page.captureScreenshot", {"format": "png"})
        shot = cdp.call("Page.captureScreenshot", {"format": "png"})
        (EVIDENCE / "live-models-search.png").write_bytes(base64.b64decode(shot["data"]))
        log("screenshot live-models-search.png")

        # Tick the first visible model while filtered
        first_visible = s1["visible"][0]
        cdp.eval("""
            const list = document.getElementById('fetchModelsList');
            const row = Array.from(list.querySelectorAll('.model-pick-row')).find(r => !r.hidden);
            const b = row.querySelector('input[type=checkbox]');
            const before = b.checked; b.checked = !before;
            b.dispatchEvent(new Event('change', {bubbles:true}));
            true
        """)
        time.sleep(0.2)

        # Query with no match
        cdp.eval("""
            const i = document.getElementById('fetchModelsSearch');
            i.value = 'zzzz-nothing'; i.dispatchEvent(new Event('input', {bubbles:true})); true
        """)
        time.sleep(0.2)
        s2 = snap_state("SEARCH 'zzzz-nothing'")
        ok_all = ok_all and len(s2["visible"]) == 0 and "No model matches" in s2["emptyText"] and s2["count"] == ("0 of %d shown" % rows)

        # Clear button restores all rows and keeps the ticked state
        cdp.eval("document.getElementById('fetchModelsSearchClear').click(); true")
        time.sleep(0.2)
        s3 = snap_state("AFTER CLEAR")
        toggled_checked = first_visible in s3["checked"]
        ok_all = ok_all and len(s3["visible"]) == rows and s3["query"] == "" and s3["clearVisible"] is False and s3["emptyText"] == ""
        log("tick survives filter/search:", toggled_checked, "(model %s)" % first_visible)
        ok_all = ok_all and toggled_checked

        # Search is case-insensitive
        cdp.eval("""
            const i = document.getElementById('fetchModelsSearch');
            i.value = 'CLAUDE'; i.dispatchEvent(new Event('input', {bubbles:true})); true
        """)
        time.sleep(0.2)
        s4 = snap_state("SEARCH 'CLAUDE' (uppercase)")
        ok_all = ok_all and 0 < len(s4["visible"]) <= rows and all("claude" in m.lower() for m in s4["visible"])

        # Restore: untick the model we toggled, clear search, close without saving
        cdp.eval("document.getElementById('fetchModelsSearchClear').click(); true")
        cdp.eval("""
            const list = document.getElementById('fetchModelsList');
            const b = Array.from(list.querySelectorAll('input[type=checkbox]')).find(b => b.value === %s);
            if (b) { b.checked = true; b.dispatchEvent(new Event('change', {bubbles:true})); }
            true
        """ % json.dumps(first_visible))
        cdp.eval("document.getElementById('fetchModelsCloseBtn').click(); true")
        time.sleep(0.3)
        closed = cdp.js("return {active: document.getElementById('fetchModelsOverlay').classList.contains('active')};")
        log("closed:", closed)
        ok_all = ok_all and closed["active"] is False
        log("console/runtime errors:", len(cdp.errors))
        if cdp.errors:
            log(json.dumps(cdp.errors)[:800])
        ok_all = ok_all and len(cdp.errors) == 0
    finally:
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(edge.pid)], capture_output=True)
        except Exception:
            pass
        time.sleep(0.5)
        import shutil
        shutil.rmtree(ud, ignore_errors=True)
    log("LIVE_MODELS_SEARCH_UI:", "ALL_OK" if ok_all else "FAILED")
    (EVIDENCE / "live_models_search_ui.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
