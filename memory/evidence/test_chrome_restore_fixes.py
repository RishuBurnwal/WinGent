"""Focused proof for BUG-027/028 fixes in WinGent/utils/chrome_restore.py.

A. profile parser keeps a named --user-data-dir (quoted and unquoted forms).
B. _close_gracefully retries ignored WM_ENDSESSION and falls back to taskkill
   (proved on a dummy process that has no Chrome windows).
C. live throwaway Chrome with --user-data-dir + WinGent switch, restored
   IMMEDIATELY after it appears (the startup race that broke BUG-027): restore
   must close it and relaunch the same profile with --restore-last-session and
   no extension-hiding switch. Never touches the person's own Chrome profile.
"""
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
results = []
log_lines = []


def log(*a):
    s = " ".join(str(x) for x in a)
    log_lines.append(s)
    print(s, flush=True)


def check(name, ok, detail=""):
    results.append(bool(ok))
    log(("PASS " if ok else "FAIL ") + name + ((" :: " + str(detail)) if detail != "" else ""))


def chrome_mains_matching(substr):
    ps = (
        '$ErrorActionPreference = "SilentlyContinue"; '
        "$p = Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
        "Where-Object { $_.CommandLine -notmatch '--type=' -and $_.CommandLine -match $env:WgNeed } | "
        "Select-Object ProcessId, ExecutablePath, CommandLine; "
        "if ($p) { @($p) | ConvertTo-Json -Compress }"
    )
    env = os.environ.copy()
    env["WgNeed"] = substr
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, text=True, timeout=20, env=env,
                       creationflags=0x08000000)
    out = (r.stdout or "").strip()
    if not out.startswith(("[", "{")):
        return []
    try:
        data = json.loads(out)
    except Exception:
        return []
    if isinstance(data, dict):
        data = [data]
    return data


def test_profile_parser():
    log("\n--- A. profile dir parser ---")
    cases = [
        ('"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe" --restore-last-session --user-data-dir=C:\\Users\\rishu\\WinGent_data\\browser_profiles\\wingent\\chrome', "C:\\Users\\rishu\\WinGent_data\\browser_profiles\\wingent\\chrome"),
        ('chrome.exe "--user-data-dir=C:\\Users\\A B\\profile dir" --restore-last-session', "C:\\Users\\A B\\profile dir"),
        ('chrome.exe --user-data-dir="C:\\Users\\A B\\profile dir" --restore-last-session', "C:\\Users\\A B\\profile dir"),
        ('"chrome.exe" --restore-last-session --disable-extensions-except=C:\\x\\WinGentBridge', None),
    ]
    ok = True
    for cmdline, want in cases:
        got = cr._profile_dir_from_cmdline(cmdline)
        log(" ", repr(cmdline[:95]), "->", repr(got))
        if got != want:
            ok = False
    check("parses named --user-data-dir (quoted/unquoted) and None for default", ok)


def test_fallback_close():
    log("\n--- B. ignored WM_ENDSESSION fallback ---")
    dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    t0 = time.time()
    try:
        closed = cr._close_gracefully(dummy.pid, wait_s=2.0, attempts=2)
    finally:
        try:
            dummy.kill()
        except Exception:
            pass
    log("closed=%s elapsed=%.2fs alive=%s" % (closed, time.time() - t0, cr._pid_alive(dummy.pid)))
    check("dummy process with no Chrome windows is closed by retry/fallback", closed and not cr._pid_alive(dummy.pid))


def test_live_immediate_restore():
    log("\n--- C. immediate restore on a named throwaway profile ---")
    ud = tempfile.mkdtemp(prefix="wg_fix_test_")
    launched_pid = None
    try:
        proc = subprocess.Popen([
            CHROME, "--user-data-dir=" + ud, "--no-first-run", "--no-default-browser-check",
            "--restore-last-session", "--disable-extensions-except=" + EXT,
            "--disable-features=SkiaGraphite,DisableDisableExtensionsExceptCommandLineSwitch",
            "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        launched_pid = proc.pid
        # Wait only until the process is visible (the starting race), not until windows settle.
        info = None
        deadline = time.time() + 8
        while time.time() < deadline:
            info = cr.find_taken_chrome_info()
            if info and info["pid"] == launched_pid:
                break
            time.sleep(0.1)
        log("launched pid:", launched_pid, "info found:", info)
        check("detects taken Chrome with named user-data-dir",
              bool(info) and info["pid"] == launched_pid and
              os.path.normcase(os.path.normpath(info["user_data_dir"] or "")) == os.path.normcase(os.path.normpath(ud)),
              info)
        t0 = time.time()
        res = cr.restore_chrome_extensions(log=lambda *a: log("restore:", *a))
        log("restore_chrome_extensions (%.2fs): %s" % (time.time() - t0, res))
        check("restore reports success on immediate/startup race", bool(res.get("restored")), res)
        check("restore preserves the named --user-data-dir",
              os.path.normcase(os.path.normpath(res.get("user_data_dir") or "")) == os.path.normcase(os.path.normpath(ud)),
              res.get("user_data_dir"))
        time.sleep(0.5)
        check("old taken Chrome is gone", not cr._pid_alive(launched_pid))
        check("find_taken_chrome no longer finds a taken Chrome", cr.find_taken_chrome() is None)
        # The relaunched normal Chrome must carry the same profile and no switch.
        mains = []
        deadline = time.time() + 30
        while time.time() < deadline:
            mains = chrome_mains_matching(ud.replace("\\", "\\\\"))
            if any("--user-data-dir=" in (m.get("CommandLine") or "") and
                   "--disable-extensions-except=" not in (m.get("CommandLine") or "") and
                   "--restore-last-session" in (m.get("CommandLine") or "") for m in mains):
                break
            time.sleep(1.0)
        for m in mains:
            log("  main:", str(m.get("CommandLine"))[:220])
        ok = any("--user-data-dir=" in (m.get("CommandLine") or "") and
                 "--disable-extensions-except=" not in (m.get("CommandLine") or "") and
                 "--restore-last-session" in (m.get("CommandLine") or "") for m in mains)
        check("relaunched Chrome is normal, keeps --user-data-dir and adds --restore-last-session", ok)
    finally:
        # Close every Chrome using this throwaway profile.
        for m in chrome_mains_matching(ud.replace("\\", "\\\\")):
            try:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(m["ProcessId"])],
                               capture_output=True, timeout=8, creationflags=0x08000000)
            except Exception:
                pass
        time.sleep(0.8)
        shutil.rmtree(ud, ignore_errors=True)


def main():
    log("CHROME RESTORE FIX TEST —", time.strftime("%Y-%m-%d %H:%M:%S"))
    error = None
    try:
        test_profile_parser()
        test_fallback_close()
        test_live_immediate_restore()
    except Exception as e:  # noqa: BLE001
        error = repr(e)
        log("TEST ERROR:", error)
    log("\nSUMMARY %d/%d passed%s" % (sum(1 for r in results if r), len(results),
                                       (" error=" + error) if error else ""))
    log("CHROME_RESTORE_FIX_TEST:", "ALL_OK" if results and all(results) and not error else "FAILED")
    Path(__file__).with_name("test_chrome_restore_fixes.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    sys.exit(0 if results and all(results) and not error else 1)


if __name__ == "__main__":
    main()
