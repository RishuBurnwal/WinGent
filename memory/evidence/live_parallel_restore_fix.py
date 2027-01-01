"""Live proof for BUG-029: run_parallel_web_agents restore hook is in try/finally.

A. Failure path: real headful take_chrome (attach-primary -> dedicated WinGent
   fallback) then an injected failure (shutil.rmtree) AFTER Chrome was taken.
   The exception must propagate AND the finally hook must restore Chrome.
B. Success path: 2 real parallel browser tasks share the taken Chrome using a
   local mock OpenAI server on 127.0.0.1:8787; both finish, then Chrome is
   restored (taken Chrome gone, dedicated profile relaunched normally).
The person's own normal Chrome (default profile) is never closed in either.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "memory" / "evidence"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(EVIDENCE))

TMP = tempfile.mkdtemp(prefix="wg_parallel_fix_")
os.environ["WINGENT_DATA_DIR"] = TMP
os.environ["CUSTOM_253AF139_API_KEY"] = "sk-test"
# Temp data root: provider points at the mock LLM server this script serves.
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
mock_calls = []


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
        body = self.rfile.read(length) if length else b""
        try:
            parsed = json.loads(body.decode("utf-8"))
        except Exception:
            parsed = {}
        mock_calls.append({"path": self.path, "model": parsed.get("model")})
        msg = {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call_done", "type": "function",
            "function": {"name": "done", "arguments": json.dumps({"value": "Parallel task done."})}}]}
        return self._send(200, {"id": "c1", "object": "chat.completion", "created": int(time.time()),
                                "model": "gpt-4o", "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls"}],
                                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})


def pid_of(line):
    m = re.match(r"MAIN\s+(\d+)\s+::", line)
    return int(m.group(1)) if m else None


def pid_alive(pid):
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ 'YES' }} else {{ 'NO' }}"],
                       capture_output=True, text=True, timeout=15)
    return "YES" in (r.stdout or "")


def dedicated_mains(snap, profile_dir):
    want = os.path.normcase(os.path.normpath(profile_dir))
    out = []
    for m in snap["mains"]:
        mm = re.search(r"--user-data-dir=(?:\"([^\"]+)\"|(\S+))", m)
        if mm and os.path.normcase(os.path.normpath(mm.group(1) or mm.group(2))) == want:
            out.append(m)
    return out


def wait_restored(profile_dir, timeout=60):
    deadline = time.time() + timeout
    snap = chrome_snap()
    while time.time() < deadline:
        snap = chrome_snap()
        normals = [m for m in dedicated_mains(snap, profile_dir) if "--disable-extensions-except=" not in m]
        if not snap["taken"] and normals:
            return snap, normals
        time.sleep(1.5)
    return snap, [m for m in dedicated_mains(snap, profile_dir) if "--disable-extensions-except=" not in m]


def main():
    log("LIVE PARALLEL RESTORE TRY/FINALLY TEST —", time.strftime("%Y-%m-%d %H:%M:%S"))
    profile_dir = str(browser_profile_dir("wingent"))
    log("temp data root:", TMP)
    log("dedicated wingent profile:", profile_dir)

    ThreadingHTTPServer.allow_reuse_address = True
    srv = ThreadingHTTPServer(("127.0.0.1", 8787), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log("mock OpenAI server listening on 127.0.0.1:8787")

    work = Path(tempfile.mkdtemp(prefix="wg_parallel_cwd_"))
    orig_cwd = os.getcwd()
    os.chdir(work)

    import WinGent.agent_launcher as launcher

    before = chrome_snap()
    user_mains = [m for m in before["mains"]
                  if "--disable-extensions-except=" not in m and
                  profile_dir.lower() not in m.lower()]
    user_pids = sorted(p for p in (pid_of(m) for m in user_mains) if p)
    log("before: user normal Chrome pids:", user_pids, "taken:", len(before["taken"]))
    check("before: the person's normal Chrome is running", len(user_pids) >= 1, user_pids)
    check("before: no Chrome taken by WinGent", len(before["taken"]) == 0)
    user_pid = user_pids[0]

    try:
        # ---- A. injected failure after take_chrome ------------------------
        log("\n--- A. failure after take_chrome (try/finally) ---")
        orig_rmtree = launcher.shutil.rmtree

        def boom(*a, **k):
            raise RuntimeError("injected failure after take_chrome (BUG-029)")

        launcher.shutil.rmtree = boom
        raised = None
        try:
            launcher.run_parallel_web_agents(["failure path task"], "custom_253af139", "gpt-4o", headless=False)
        except Exception as e:  # noqa: BLE001
            raised = repr(e)
        finally:
            launcher.shutil.rmtree = orig_rmtree
        log("raised:", raised)
        check("injected failure propagated out of run_parallel_web_agents", raised is not None and "injected failure" in raised, raised)
        after_a, normals_a = wait_restored(profile_dir, timeout=70)
        log("after A: taken=%d dedicated_normals=%d" % (len(after_a["taken"]), len(normals_a)))
        log(after_a["raw"].strip()[:2500])
        check("A: finally restored Chrome: no taken Chrome left", len(after_a["taken"]) == 0,
              [t[:160] for t in after_a["taken"]])
        check("A: dedicated WinGent profile Chrome relaunched normally (no switch)",
              len(normals_a) >= 1 and all("--disable-extensions-except=" not in m for m in normals_a),
              normals_a[0][:220] if normals_a else "missing")
        check("A: dedicated Chrome relaunched with --restore-last-session",
              any("--restore-last-session" in m for m in normals_a))
        check("A: person's normal Chrome pid still alive", pid_alive(user_pid), user_pid)

        # Test A's restored dedicated test-profile Chrome is ours: close it before
        # B so B starts from a clean dedicated profile (the person's Chrome stays).
        for m in dedicated_mains(chrome_snap(), profile_dir):
            if pid_of(m):
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid_of(m))],
                               capture_output=True, timeout=10, creationflags=0x08000000)
        time.sleep(2.0)

        # ---- B. real 2-task parallel run ---------------------------------
        log("\n--- B. 2 real parallel headful tasks ---")
        before_calls = len(mock_calls)
        t0 = time.time()
        res = launcher.run_parallel_web_agents(
            ["Open example.com and report its title.", "Say what a browser tab is."],
            "custom_253af139", "gpt-4o", headless=False)
        log("run_parallel_web_agents returned in %.1fs:" % (time.time() - t0), json.dumps(res)[:600])
        check("B: parallel run reported success", isinstance(res, dict) and res.get("status") == "success", res.get("status") if isinstance(res, dict) else res)
        items = res.get("results", []) if isinstance(res, dict) else []
        check("B: both tasks succeeded", len(items) == 2 and all(r.get("status") == "success" for r in items),
              [(r.get("status"), str(r.get("message"))[:80]) for r in items])
        check("B: mock LLM was called by the parallel children", len(mock_calls) > before_calls,
              f"calls before={before_calls} after={len(mock_calls)}")
        after_b, normals_b = wait_restored(profile_dir, timeout=70)
        log("after B: taken=%d dedicated_normals=%d" % (len(after_b["taken"]), len(normals_b)))
        log(after_b["raw"].strip()[:2500])
        check("B: finally restored Chrome: no taken Chrome left", len(after_b["taken"]) == 0,
              [t[:160] for t in after_b["taken"]])
        check("B: dedicated WinGent profile Chrome relaunched normally (no switch)",
              len(normals_b) >= 1 and all("--disable-extensions-except=" not in m for m in normals_b),
              normals_b[0][:220] if normals_b else "missing")
        check("B: dedicated Chrome relaunched with --restore-last-session",
              any("--restore-last-session" in m for m in normals_b))
        check("B: person's normal Chrome pid still alive", pid_alive(user_pid), user_pid)
    finally:
        os.chdir(orig_cwd)
        # Close every test Chrome that uses the temp dedicated profile.
        for l in chrome_snap()["mains"]:
            if profile_dir.lower() in l.lower() and pid_of(l):
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid_of(l))],
                               capture_output=True, timeout=10, creationflags=0x08000000)
        srv.shutdown()
        time.sleep(1.0)
        shutil.rmtree(TMP, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)

    failed = [c for c in checks if not c[1]]
    log("\nSUMMARY %d/%d passed" % (len(checks) - len(failed), len(checks)))
    log("LIVE_PARALLEL_RESTORE_FIX:", "ALL_OK" if not failed else "FAILED")
    (EVIDENCE / "live_parallel_restore_fix.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    sys.exit(0 if not failed else 1)


if __name__ == "__main__":
    main()
