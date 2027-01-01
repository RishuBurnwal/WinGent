"""Reality-check repro of the real sequence: parallel run A fails right after
take_chrome -> finally restores the dedicated profile -> run B starts
IMMEDIATELY (no manual kill). Same shape as live_parallel_restore_fix.py, which
had to kill Test A's restored Chrome by hand because B failed with
'Chrome is running on ... without the WinGent extension and could not be quit'.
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "memory" / "evidence"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(EVIDENCE))

TMP = tempfile.mkdtemp(prefix="wg_race3_")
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
calls = []


def log(*a):
    s = " ".join(str(x) for x in a)
    log_lines.append(s)
    print(s, flush=True)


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
            "function": {"name": "done", "arguments": json.dumps({"value": "Race task done."})}}]}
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


def main():
    log("REPRO restore-then-next-run —", time.strftime("%Y-%m-%d %H:%M:%S"))
    profile_dir = str(browser_profile_dir("wingent"))
    log("temp data root:", TMP)
    log("dedicated wingent profile:", profile_dir)
    ThreadingHTTPServer.allow_reuse_address = True
    srv = ThreadingHTTPServer(("127.0.0.1", 8787), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    work = Path(tempfile.mkdtemp(prefix="wg_race3_cwd_"))
    orig_cwd = os.getcwd()
    os.chdir(work)
    import WinGent.agent_launcher as launcher
    try:
        log("\n--- A: injected failure right after take_chrome ---")
        orig_rmtree = launcher.shutil.rmtree

        def boom(*a, **k):
            raise RuntimeError("injected failure after take_chrome")

        launcher.shutil.rmtree = boom
        raised = None
        t0 = time.time()
        try:
            launcher.run_parallel_web_agents(["A task"], "custom_253af139", "gpt-4o", headless=False)
        except Exception as e:  # noqa: BLE001
            raised = repr(e)
        finally:
            launcher.shutil.rmtree = orig_rmtree
        log("A raised after %.1fs:" % (time.time() - t0), raised)
        snap_a = chrome_snap()
        log("after A restore mains:", json.dumps(fill(snap_a, profile_dir), indent=1)[:900])
        log("after A restore taken:", len(snap_a["taken"]))

        log("\n--- B: next parallel run IMMEDIATELY after restore ---")
        before = len(calls)
        t1 = time.time()
        err = None
        res = None
        try:
            res = launcher.run_parallel_web_agents(
                ["Open example.com and report its title.", "Say what a browser tab is."],
                "custom_253af139", "gpt-4o", headless=False)
        except Exception as e:  # noqa: BLE001
            err = repr(e)
        log("B finished in %.1fs err=%s res=%s" % (time.time() - t1, err, json.dumps(res)[:400] if res else None))
        log("B mock LLM calls:", len(calls) - before)
        log("REPRO_RESULT:", "BUG_REPRODUCED" if err and "could not be quit" in err else "NO_REPRO")
    finally:
        os.chdir(orig_cwd)
        # close every test Chrome on the temp dedicated profile
        for m in fill(chrome_snap(), profile_dir):
            mm = re.match(r"MAIN\s+(\d+)\s+::", m)
            if mm:
                subprocess.run(["taskkill", "/F", "/T", "/PID", mm.group(1)],
                               capture_output=True, timeout=10, creationflags=0x08000000)
        srv.shutdown()
        time.sleep(1.0)
        shutil.rmtree(TMP, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    (EVIDENCE / "repro_restore_race2.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
