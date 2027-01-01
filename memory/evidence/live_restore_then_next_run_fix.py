"""Live proof for BUG-032: a browser run right after a Chrome restore must start.

A. Deterministic startup race: a normal (restored-style) Chrome is launched on
   a throwaway profile with --restore-last-session and its main process is
   suspended to hold the \"still starting / ignores WM_ENDSESSION\" state; the
   next run's Bridge().take_chrome(profile=dir) must quit it (retry + taskkill
   fallback), relaunch that profile with the WinGent extension and connect.
B. Real sequence with no manual kill and no sleep: parallel run A fails right
   after take_chrome -> finally restores the dedicated WinGent profile ->
   parallel run B (2 real tasks, local mock OpenAI) starts IMMEDIATELY and must
   succeed (2/2, mock LLM called), then restores Chrome again.
The person's own normal Chrome is never closed.
"""
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "memory" / "evidence"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(EVIDENCE))

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
TMP = tempfile.mkdtemp(prefix="wg_restore_next_")
os.environ["WINGENT_DATA_DIR"] = TMP
os.environ["CUSTOM_253AF139_API_KEY"] = "sk-test"
Path(TMP, "custom_providers.json").write_text(json.dumps({
    "providers": [{"id": "custom_253af139", "name": "Fake loggings", "protocol": "openai",
                   "base_url": "http://127.0.0.1:8787/v1", "key_env": "CUSTOM_253AF139_API_KEY",
                   "context_window": 200000, "max_output": 32768, "thinking_effort": "low"}],
    "auto_fallback": False,
}), encoding="utf-8")

from live_chrome_restore_run import chrome_snap  # noqa: E402
from WinGent import browser_profile_dir  # noqa: E402

log_lines = []
checks = []
calls = []


def log(*a):
    s = " ".join(str(x) for x in a)
    log_lines.append(s)
    print(s, flush=True)


def check(name, ok, detail=""):
    checks.append((name, bool(ok)))
    log(("PASS " if ok else "FAIL ") + name + ((" :: " + str(detail)) if detail else ""))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, data):
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        return self._send(200, {"data": [{"id": "gpt-4o", "object": "model"}]})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        calls.append(time.time())
        msg = {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call_done", "type": "function",
            "function": {"name": "done", "arguments": json.dumps({"value": "Next run after restore done."})}}]}
        return self._send(200, {"id": "c1", "object": "chat.completion", "created": int(time.time()),
                                "model": "gpt-4o", "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls"}],
                                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})


def fill(snap, profile_dir):
    want = os.path.normcase(os.path.normpath(profile_dir))
    out = []
    for m in snap["mains"]:
        mm = re.search(r"--user-data-dir=(?:\"([^\"]+)\"|(\S+))", m)
        if mm and os.path.normcase(os.path.normpath(mm.group(1) or mm.group(2))) == want:
            out.append(m)
    return out


def pid_of(line):
    m = re.match(r"MAIN\s+(\d+)\s+::", line)
    return int(m.group(1)) if m else None


def pid_alive(pid):
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ 'YES' }} else {{ 'NO' }}"],
                       capture_output=True, text=True, timeout=15)
    return "YES" in (r.stdout or "")


def kill_on_profile(profile_dir):
    for m in fill(chrome_snap(), profile_dir):
        p = pid_of(m)
        if p:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p)], capture_output=True,
                           timeout=10, creationflags=0x08000000)


def chrome_mains_matching(substr):
    ps = (
        '$ErrorActionPreference = "SilentlyContinue"; '
        "$p = Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
        "Where-Object { $_.CommandLine -notmatch '--type=' -and $_.CommandLine -match $env:WgNeed } | "
        "Select-Object ProcessId, CommandLine; "
        "if ($p) { @($p) | ConvertTo-Json -Compress }"
    )
    env = os.environ.copy()
    env["WgNeed"] = substr
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, text=True, timeout=20, env=env, creationflags=0x08000000)
    out = (r.stdout or "").strip()
    if not out.startswith(("[", "{")):
        return []
    try:
        data = json.loads(out)
    except Exception:
        return []
    return data if isinstance(data, list) else [data]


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


def test_suspended_startup():
    log("\n--- A. next run while restored Chrome is still starting (suspended) ---")
    ud = tempfile.mkdtemp(prefix="wg_restore_nextA_")
    try:
        subprocess.Popen([
            CHROME, "--user-data-dir=" + ud, "--no-first-run", "--no-default-browser-check",
            "--restore-last-session",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.5)
        mains = chrome_mains_matching(ud.replace("\\", "\\\\"))
        # chrome_mains_matching uses regex on cmdline; fall back to full profile path match
        want = os.path.normcase(os.path.normpath(ud))
        pids = []
        for m in chrome_mains_matching("wg_restore_nextA_"):
            cl = m.get("CommandLine") or ""
            mm = re.search(r"--user-data-dir=(\"[^\"]+\"|\S+)", cl)
            if mm and os.path.normcase(os.path.normpath(mm.group(1).strip('"'))) == want:
                pids.append(m["ProcessId"])
        check("A: normal restored-style Chrome is running on the throwaway profile", len(pids) >= 1, pids)
        pid = pids[0]
        check("A: holding the starting state (main process suspended)", suspend(pid), pid)
        from WinGent.browser.agent import Bridge
        bridge = Bridge()
        t0 = time.time()
        err = None
        try:
            bridge.take_chrome(profile=ud)
        except Exception as e:  # noqa: BLE001
            err = repr(e)
        log("A take_chrome after %.1fs err=%s" % (time.time() - t0, err))
        check("A: take_chrome quit the unresponsive restored Chrome and connected", err is None, err)
        time.sleep(0.3)
        check("A: old suspended Chrome is gone", not pid_alive(pid), pid)
        taken = chrome_mains_matching("wg_restore_nextA_")
        check("A: a taken Chrome on the same profile is running with the WinGent switch",
              any("--user-data-dir=" in (m.get("CommandLine") or "") and
                  "--disable-extensions-except=" in (m.get("CommandLine") or "") for m in taken),
              [str(m.get("CommandLine"))[:180] for m in taken])
    finally:
        for m in chrome_mains_matching("wg_restore_nextA_"):
            p = m.get("ProcessId")
            if p:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p)], capture_output=True,
                               timeout=10, creationflags=0x08000000)
        time.sleep(0.8)
        shutil.rmtree(ud, ignore_errors=True)


def main():
    log("LIVE RESTORE -> IMMEDIATE NEXT RUN PROOF —", time.strftime("%Y-%m-%d %H:%M:%S"))
    profile_dir = str(browser_profile_dir("wingent"))
    log("temp data root:", TMP)
    log("dedicated wingent profile:", profile_dir)
    ThreadingHTTPServer.allow_reuse_address = True
    srv = ThreadingHTTPServer(("127.0.0.1", 8787), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log("mock OpenAI server listening on 127.0.0.1:8787")

    work = Path(tempfile.mkdtemp(prefix="wg_restore_next_cwd_"))
    orig_cwd = os.getcwd()
    os.chdir(work)
    import WinGent.agent_launcher as launcher
    error = None
    try:
        before = chrome_snap()
        user_mains = [m for m in before["mains"]
                      if "--disable-extensions-except=" not in m and
                      profile_dir.lower() not in m.lower()]
        user_pids = sorted(p for p in (pid_of(m) for m in user_mains) if p)
        log("before: user normal Chrome pids:", user_pids, "taken:", len(before["taken"]))
        check("before: the person's normal Chrome is running", len(user_pids) >= 1, user_pids)
        check("before: no Chrome taken by WinGent", len(before["taken"]) == 0)
        user_pid = user_pids[0]

        test_suspended_startup()

        log("\n--- B. real run A fails -> restore -> run B immediately ---")
        orig_rmtree = launcher.shutil.rmtree

        def boom(*a, **k):
            raise RuntimeError("injected failure after take_chrome")

        launcher.shutil.rmtree = boom
        raised = None
        try:
            launcher.run_parallel_web_agents(["failure path task"], "custom_253af139", "gpt-4o", headless=False)
        except Exception as e:  # noqa: BLE001
            raised = repr(e)
        finally:
            launcher.shutil.rmtree = orig_rmtree
        log("A raised:", raised)
        check("A: injected failure propagated", raised is not None and "injected failure" in raised, raised)
        snap_a = chrome_snap()
        normals_a = [m for m in fill(snap_a, profile_dir) if "--disable-extensions-except=" not in m]
        log("after A restore: taken=%d dedicated_normals=%d" % (len(snap_a["taken"]), len(normals_a)))
        log(normals_a[0][:240] if normals_a else "missing restored dedicated Chrome")
        check("A: finally restored the dedicated profile normally (no switch, --restore-last-session)",
              len(snap_a["taken"]) == 0 and len(normals_a) >= 1 and
              all("--disable-extensions-except=" not in m for m in normals_a) and
              any("--restore-last-session" in m for m in normals_a),
              [m[:200] for m in normals_a])

        # NO manual kill, NO sleep: the next run starts while that restored Chrome
        # is still starting.
        before_calls = len(calls)
        t0 = time.time()
        err_b = None
        res = None
        try:
            res = launcher.run_parallel_web_agents(
                ["Open example.com and report its title.", "Say what a browser tab is."],
                "custom_253af139", "gpt-4o", headless=False)
        except Exception as e:  # noqa: BLE001
            err_b = repr(e)
        log("B run_parallel_web_agents returned in %.1fs err=%s res=%s" %
            (time.time() - t0, err_b, json.dumps(res)[:500] if res else None))
        check("B: next parallel run right after restore did not error", err_b is None, err_b)
        check("B: parallel run reported success", isinstance(res, dict) and res.get("status") == "success",
              res.get("status") if isinstance(res, dict) else res)
        items = res.get("results", []) if isinstance(res, dict) else []
        check("B: both tasks succeeded", len(items) == 2 and all(r.get("status") == "success" for r in items),
              [(r.get("status"), str(r.get("message"))[:80]) for r in items])
        check("B: mock LLM was called by the parallel children", len(calls) > before_calls,
              f"calls before={before_calls} after={len(calls)}")
        snap_b = chrome_snap()
        normals_b = [m for m in fill(snap_b, profile_dir) if "--disable-extensions-except=" not in m]
        log("after B: taken=%d dedicated_normals=%d" % (len(snap_b["taken"]), len(normals_b)))
        log(normals_b[0][:240] if normals_b else "missing restored dedicated Chrome")
        check("B: run end restored Chrome again: no taken Chrome left", len(snap_b["taken"]) == 0,
              [t[:160] for t in snap_b["taken"]])
        check("B: dedicated Chrome relaunched normally with --restore-last-session",
              len(normals_b) >= 1 and all("--disable-extensions-except=" not in m for m in normals_b) and
              any("--restore-last-session" in m for m in normals_b))
        check("B: person's normal Chrome pid still alive", pid_alive(user_pid), user_pid)
    except Exception as e:  # noqa: BLE001
        error = repr(e)
        log("TEST ERROR:", error)
    finally:
        os.chdir(orig_cwd)
        kill_on_profile(profile_dir)
        for m in chrome_mains_matching("wg_restore_nextA_"):
            p = m.get("ProcessId")
            if p:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p)], capture_output=True,
                               timeout=10, creationflags=0x08000000)
        srv.shutdown()
        time.sleep(1.0)
        shutil.rmtree(TMP, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)

    failed = [c for c in checks if not c[1]]
    log("\nSUMMARY %d/%d passed%s" % (len(checks) - len(failed), len(checks),
                                       (" error=" + error) if error else ""))
    log("LIVE_RESTORE_THEN_NEXT_RUN_FIX:", "ALL_OK" if not failed and not error else "FAILED")
    (EVIDENCE / "live_restore_then_next_run_fix.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    sys.exit(0 if not failed and not error else 1)


if __name__ == "__main__":
    main()
