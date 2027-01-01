"""Proof for WinGent/utils/chrome_restore.py on a throwaway Chrome profile:
detect a Chrome started with WinGent's extension switch, then close it gracefully
(WM_ENDSESSION) the way the runner does. Never touches the person's own Chrome."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from WinGent.utils import chrome_restore as cr  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
EXT = os.path.expanduser(r"~\.WinGent\WinGentBridge")
ud = tempfile.mkdtemp(prefix="wg_restore_test_")
results = []
def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (" :: " + str(detail) if detail else ""), flush=True)

proc = subprocess.Popen([
    CHROME, "--user-data-dir=" + ud, "--no-first-run", "--no-default-browser-check",
    "--restore-last-session",
    "--disable-extensions-except=" + EXT,
    "--disable-features=SkiaGraphite,DisableDisableExtensionsExceptCommandLineSwitch",
    "about:blank",
], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    time.sleep(3)
    found = cr.find_taken_chrome()
    print("find_taken_chrome ->", found, flush=True)
    check("detects a Chrome started with the WinGent extension switch", bool(found) and found[0] == proc.pid, found)
    check("returns the chrome.exe path", bool(found) and found[1].lower().endswith("chrome.exe"), found and found[1])
    closed = cr._close_gracefully(found[0] if found else proc.pid, wait_s=12)
    check("closes it gracefully (WM_ENDSESSION)", closed)
    time.sleep(1)
    after = cr.find_taken_chrome()
    check("no WinGent-taken Chrome left after close", after is None, after)
    check("restore is a no-op when no WinGent-taken Chrome runs",
          cr.restore_chrome_extensions(log=lambda *a: None).get("restored") is False)
finally:
    try:
        proc.kill()
    except Exception:
        pass
    time.sleep(0.5)
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    shutil.rmtree(ud, ignore_errors=True)
print("CHROME_RESTORE_TEST:", "ALL_OK" if all(results) else "FAILED")
sys.exit(0 if all(results) else 1)
