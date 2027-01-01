"""Live proof: WinGentBridge loaded in the person's normal Chrome attaches without fallback.

Checks:
- normal Chrome main pid stays the same (and start time is unchanged)
- WinGentBridge is installed unpacked in Chrome Default profile
- Bridge.take_chrome() attaches (no fallback message) and is connected
- tabs request works before/after a second attach and tab list is unchanged
- no wake.html tab is opened, no msedge.exe is started
"""
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from WinGent import extension_dir
from WinGent.browser.agent import Bridge

CHROME_PID = 24736
EXT_DIR = str(extension_dir())
if sys.platform == "win32":
    _abs = os.path.abspath(EXT_DIR)
    if len(_abs) >= 2 and _abs[1] == ":":
        _abs = _abs[0].upper() + _abs[1:]
    _raw = _abs.encode("utf-16-le")
else:
    _raw = os.path.realpath(EXT_DIR).encode("utf-8")
EXT_ID = "".join(chr(ord("a") + int(c, 16)) for c in hashlib.sha256(_raw).hexdigest()[:32])


def ps_json(cmd):
    r = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
        capture_output=True, text=True, timeout=40, creationflags=0x08000000,
    )
    out = (r.stdout or "").strip()
    if not out:
        return []
    try:
        d = json.loads(out)
        return d if isinstance(d, list) else [d]
    except Exception:
        return []


def main_procs(name):
    rows = ps_json(
        "$ErrorActionPreference='SilentlyContinue'; $p=Get-CimInstance Win32_Process -Filter \"Name='%s'\" "
        "| Where-Object { $_.CommandLine -notmatch '--type=' } "
        "| Select-Object ProcessId,CreationDate,CommandLine; if($p){@($p)|ConvertTo-Json -Compress}" % name
    )
    return [r for r in rows if isinstance(r, dict)]


def chrome_ext_settings():
    base = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data\Default\Secure Preferences")
    try:
        with open(base, encoding="utf-8") as f:
            d = json.load(f)
        return d.get("extensions", {}).get("settings", {}).get(EXT_ID)
    except Exception:
        return None


def tabs_now(b):
    res = b.request({"type": "tabs"}, timeout=20)
    if isinstance(res, dict) and "tabs" in res:
        res = res["tabs"]
    return [{"id": t.get("id"), "url": t.get("url"), "title": t.get("title"), "windowId": t.get("windowId")} for t in (res or [])]


def main():
    results = []
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        results.append((name, bool(cond), detail))
        print(("OK   " if cond else "FAIL ") + name + (" :: " + str(detail) if detail else ""))
        if not cond:
            ok = False

    chrome_before = main_procs("chrome.exe")
    edge_before = main_procs("msedge.exe")
    print("CHROME_MAIN_BEFORE", [(p.get("ProcessId"), p.get("CreationDate")) for p in chrome_before])
    print("EDGE_MAIN_BEFORE", [p.get("ProcessId") for p in edge_before])
    if not any(p.get("ProcessId") == CHROME_PID for p in chrome_before):
        print("ABORT: normal Chrome pid %s is not running; refusing to fall back to Edge" % CHROME_PID)
        sys.exit(1)
    ext = chrome_ext_settings()
    print("CHROME_EXT", {k: ext.get(k) for k in ["path", "location", "disable_reasons", "has_started_service_worker"]} if ext else None)
    check("chrome_pid_before", any(p.get("ProcessId") == CHROME_PID for p in chrome_before), [p.get("ProcessId") for p in chrome_before])
    check("extension_loaded_unpacked", bool(ext) and ext.get("location") == 4 and os.path.normcase(str(ext.get("path"))) == os.path.normcase(EXT_DIR) and not ext.get("disable_reasons"), ext and (ext.get("location"), ext.get("path")))
    check("extension_path_is_project_folder", "winGent_data".lower() not in EXT_DIR.lower() and EXT_DIR.lower().endswith("\\extension"), EXT_DIR)

    # First attach (Bridge() stages its port into config.json; the worker dials it within ~1s).
    b = Bridge()
    print("BRIDGE_PORT", b.port, "extension_id", b.extension_id, "staged", b.staged)
    check("bridge_extension_id_matches", b.extension_id == EXT_ID, (b.extension_id, EXT_ID))
    check("bridge_staged_is_project_extension", os.path.normcase(str(b.staged)) == os.path.normcase(EXT_DIR), b.staged)
    t0 = time.time()
    b.take_chrome()
    elapsed = time.time() - t0
    print("TAKE_CHROME_OK in %.2fs connected=%s" % (elapsed, b.connected()))
    check("take_chrome_fast_attach", elapsed < 15 and b.connected(), "%.2fs" % elapsed)
    check("connected_after_take", b.connected(), b.connected())
    tabs1 = tabs_now(b)
    print("TABS_1", json.dumps(tabs1, ensure_ascii=False))
    check("tabs_request_works", isinstance(tabs1, list), len(tabs1))
    check("no_wake_tab", all("wake.html" not in str(t.get("url", "")) for t in tabs1), [t.get("url") for t in tabs1])

    from WinGent.utils.chrome_restore import find_taken_chrome_info
    info = find_taken_chrome_info()
    print("TAKEN_INFO", info and {"pid": info.get("pid"), "exe": info.get("exe"), "user_data_dir": info.get("user_data_dir")})

    # Drop this bridge (its port is removed from config.json); wait, then attach a second time.
    del b
    time.sleep(1.5)
    b2 = Bridge()
    t0 = time.time()
    b2.take_chrome()
    elapsed2 = time.time() - t0
    print("TAKE_CHROME_2_OK in %.2fs connected=%s" % (elapsed2, b2.connected()))
    check("second_attach_fast", elapsed2 < 15 and b2.connected(), "%.2fs" % elapsed2)
    tabs2 = tabs_now(b2)
    print("TABS_2", json.dumps(tabs2, ensure_ascii=False))
    check("tabs_unchanged_between_attaches", tabs1 == tabs2, "%d -> %d" % (len(tabs1), len(tabs2)))

    chrome_after = main_procs("chrome.exe")
    edge_after = main_procs("msedge.exe")
    print("CHROME_MAIN_AFTER", [(p.get("ProcessId"), p.get("CreationDate")) for p in chrome_after])
    print("EDGE_MAIN_AFTER", [p.get("ProcessId") for p in edge_after])
    main_before = [p for p in chrome_before if p.get("ProcessId") == CHROME_PID]
    main_after = [p for p in chrome_after if p.get("ProcessId") == CHROME_PID]
    check("chrome_pid_unchanged", len(main_after) == 1, [p.get("ProcessId") for p in chrome_after])
    check("chrome_start_time_unchanged", bool(main_before) and bool(main_after) and main_before[0].get("CreationDate") == main_after[0].get("CreationDate"), (main_before[0].get("CreationDate") if main_before else None, main_after[0].get("CreationDate") if main_after else None))
    edge_before_ids = {p.get("ProcessId") for p in edge_before}
    new_edge = [p.get("ProcessId") for p in edge_after if p.get("ProcessId") not in edge_before_ids]
    check("no_msedge_started", not new_edge, new_edge)

    # App's idle line is still connected after the run bridge went away.
    time.sleep(1.0)
    import urllib.request
    try:
        req = urllib.request.Request("http://127.0.0.1:27321/api/browser/status", headers={"X-WinGent-Token": "livetest123"})
        st = json.load(urllib.request.urlopen(req, timeout=10))
        print("APP_BROWSER_STATUS", {k: st.get(k) for k in ["extension_connected", "extension_installed", "local_address", "profile_dir"]})
        check("app_idle_line_still_connected", bool(st.get("extension_connected")), st.get("extension_connected"))
    except Exception as e:
        check("app_idle_line_still_connected", False, str(e))

    total = len(results)
    passed = sum(1 for _, c, _ in results if c)
    print("LIVE_CHROME_ATTACH_SUCCESS %d/%d %s" % (passed, total, "ALL_OK" if ok else "FAILED"))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
