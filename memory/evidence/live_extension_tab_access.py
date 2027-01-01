"""Live proof: WinGentBridge gives the agent tab access in the person's normal Chrome.

Creates one background tab through the extension (purple WinGent group), reads it
with wait_load / run_script / scan, sees it in the extension `tabs` request, then
closes it so the person's tabs/windows are left as they were.
"""
import json
import os
import sys
import time

from WinGent import extension_dir
from WinGent.browser.agent import Bridge

ok = True


def check(name, cond, detail=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + (" :: " + str(detail) if detail else ""), flush=True)
    if not cond:
        ok = False


b = Bridge()
t0 = time.time()
b.take_chrome()
check("take_chrome_fast_attach", time.time() - t0 < 15 and b.connected(), "%.2fs" % (time.time() - t0))
check("staged_project_extension", os.path.normcase(str(b.staged)) == os.path.normcase(str(extension_dir())), b.staged)
before = b.request({"type": "tabs"}, timeout=20)
print("TABS_BEFORE", json.dumps(before, ensure_ascii=False), flush=True)
check("tabs_request_before_is_list", isinstance(before, list), type(before).__name__)

tab_id = None
try:
    tab = b.request({"type": "new_tab", "url": "https://example.com/"}, timeout=20)
    print("NEW_TAB", json.dumps(tab, ensure_ascii=False), flush=True)
    tab_id = tab.get("id") if isinstance(tab, dict) else None
    check("extension_created_tab", isinstance(tab_id, int), tab)
    if isinstance(tab_id, int):
        loaded = b.request({"type": "wait_load", "tabId": tab_id, "timeoutMs": 20000}, timeout=30)
        print("WAIT_LOAD", json.dumps(loaded, ensure_ascii=False), flush=True)
        title = b.request({"type": "run_script", "tabId": tab_id, "code": "document.title"}, timeout=20)
        print("RUN_SCRIPT_TITLE", json.dumps(title, ensure_ascii=False), flush=True)
        check("extension_read_tab_title", isinstance(title, dict) and "Example" in str(title.get("result", title)), title)
        scan = b.request({"type": "scan", "tabId": tab_id}, timeout=30)
        print("SCAN_KEYS", sorted(scan.keys()) if isinstance(scan, dict) else type(scan).__name__, flush=True)
        print("SCAN_URL_TITLE", (scan.get("url"), scan.get("title")) if isinstance(scan, dict) else None, flush=True)
        check("extension_scan_reads_tab", isinstance(scan, dict) and "example.com" in str(scan.get("url", "")), scan.get("url") if isinstance(scan, dict) else None)
        tabs_mid = b.request({"type": "tabs"}, timeout=20)
        ids = [t.get("id") for t in (tabs_mid or []) if isinstance(t, dict)]
        print("TABS_MID", [(t.get("id"), t.get("url"), t.get("title"), t.get("given")) for t in (tabs_mid or [])], flush=True)
        check("extension_tabs_lists_agent_tab", tab_id in ids, ids)
        closed = b.request({"type": "close_tab", "tabId": tab_id}, timeout=20)
        print("CLOSE_TAB", json.dumps(closed, ensure_ascii=False), flush=True)
        check("extension_closed_tab", bool(closed), closed)
        tab_id = None
        time.sleep(0.5)
finally:
    # safety: never leave our tab behind even if a request above raised
    if isinstance(tab_id, int):
        try:
            closed = b.request({"type": "close_tab", "tabId": tab_id}, timeout=20)
            print("CLOSE_TAB_FINALLY", json.dumps(closed, ensure_ascii=False), flush=True)
        except Exception as e:
            print("CLOSE_TAB_FINALLY_ERR", e, flush=True)
    try:
        after = b.request({"type": "tabs"}, timeout=20)
        print("TABS_AFTER", json.dumps(after, ensure_ascii=False), flush=True)
    except Exception as e:
        print("TABS_AFTER_ERR", e, flush=True)

del b
time.sleep(0.8)
print("LIVE_EXTENSION_TAB_ACCESS", "ALL_OK" if ok else "FAILED", flush=True)
sys.exit(0 if ok else 1)
