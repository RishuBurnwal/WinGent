"""Deterministic repro of the restore->next-run race.

A restored Chrome on a dedicated profile is still starting and does not act on
WM_ENDSESSION (the BUG-027 startup state). Here its main process is suspended to
hold that state reliably, then the next run calls take_chrome(profile=<dir>).
Old code: quit_chrome_on is single-shot -> 'could not be quit from here'.
Fixed code: retries + taskkill fallback quits it and the run starts.
"""
import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

def log(*a):
    print(*a, flush=True)

def mains_on(tag):
    ps = (
        '$ErrorActionPreference = "SilentlyContinue"; '
        "$p = Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
        "Where-Object { $_.CommandLine -notmatch '--type=' -and $_.CommandLine -like '*wg_raceS_*' } | "
        "Select-Object ProcessId, CreationDate, CommandLine; "
        "'MAINS: ' + (($p | ForEach-Object { $_.ProcessId.ToString() + ' ' + $_.CommandLine }) -join ' | ')"
    )
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, text=True, timeout=20, creationflags=0x08000000)
    log(tag, (r.stdout or "").strip()[:700])

def kill_race_chrome():
    ps = (
        '$ErrorActionPreference = "SilentlyContinue"; '
        "$p = Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
        "Where-Object { $_.CommandLine -notmatch '--type=' -and $_.CommandLine -like '*wg_raceS_*' }; "
        "if ($p) { @($p) | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } }"
    )
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
                   capture_output=True, text=True, timeout=20, creationflags=0x08000000)

def main_pid_for(ud):
    ps = (
        '$ErrorActionPreference = "SilentlyContinue"; '
        "$p = Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
        "Where-Object { $_.CommandLine -notmatch '--type=' -and $_.CommandLine -like '*wg_raceS_*' } | "
        "Select-Object -First 1 -ExpandProperty ProcessId; "
        "if ($p) { $p }"
    )
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, text=True, timeout=20, creationflags=0x08000000)
    m = re.search(r"\d+", r.stdout or "")
    return int(m.group(0)) if m else None

def suspend(pid):
    k32 = ctypes.windll.kernel32
    nt = ctypes.windll.ntdll
    k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    nt.NtSuspendProcess.argtypes = [ctypes.c_void_p]
    h = k32.OpenProcess(0x0800, False, pid)
    if not h:
        return False
    try:
        return nt.NtSuspendProcess(h) == 0
    finally:
        k32.CloseHandle(h)

def main():
    ud = tempfile.mkdtemp(prefix="wg_raceS_")
    try:
        log("REPRO suspended/starting restored Chrome -> next take_chrome —", time.strftime("%Y-%m-%d %H:%M:%S"))
        log("profile:", ud)
        subprocess.Popen([
            CHROME, "--user-data-dir=" + ud, "--no-first-run", "--no-default-browser-check",
            "--restore-last-session",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.5)
        pid = main_pid_for(ud)
        log("Chrome main pid:", pid, "suspended:", suspend(pid) if pid else False)
        mains_on("before take_chrome:")
        from WinGent.browser.agent import Bridge
        bridge = Bridge()
        t1 = time.time()
        err = None
        try:
            bridge.take_chrome(profile=ud)
        except Exception as e:  # noqa: BLE001
            err = repr(e)
        log("take_chrome(profile) after %.1fs -> err=%s" % (time.time() - t1, err))
        mains_on("after take_chrome:")
        print("REPRO_RESULT:", "BUG_REPRODUCED" if err and "could not be quit" in err else ("FIXED_OK" if err is None else "OTHER_ERR"))
    finally:
        kill_race_chrome()
        time.sleep(0.8)
        shutil.rmtree(ud, ignore_errors=True)

if __name__ == "__main__":
    main()
