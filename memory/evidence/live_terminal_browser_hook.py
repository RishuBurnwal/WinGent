"""Live proof: the terminal single-task browser path (agent_launcher.run_agent)
restores the person's Chrome with its extensions after the run ends."""
import json
import os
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
os.chdir(str(ROOT))

import WinGent  # noqa: E402
os.environ["WINGENT_ENV_FILE"] = str(WinGent.env_file())

log_lines = []
checks = []


def log(*a):
    s = " ".join(str(x) for x in a)
    log_lines.append(s)
    print(s, flush=True)


def check(name, ok, detail=""):
    checks.append((name, bool(ok)))
    log(("PASS " if ok else "FAIL ") + name + ((" :: " + str(detail)) if detail != "" else ""))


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
        return self._send(200, {"data": [{"id": "mock-model"}]})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        msg = {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call_done", "type": "function",
            "function": {"name": "done", "arguments": json.dumps({"value": "Terminal browser run done."})}}]}
        return self._send(200, {"id": "c1", "object": "chat.completion", "created": int(time.time()),
                                "model": "mock-model", "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls"}],
                                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})


PORT = 28232
srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()

TMP = tempfile.mkdtemp(prefix="wg_term_browser_")
os.environ["WINGENT_DATA_DIR"] = TMP
(Path(TMP) / "custom_providers.json").write_text(json.dumps({
    "providers": [{"id": "custom_253af139", "name": "Fake loggings", "protocol": "openai",
                   "base_url": f"http://127.0.0.1:{PORT}/v1", "key_env": "CUSTOM_253AF139_API_KEY",
                   "context_window": 200000, "max_output": 32768, "thinking_effort": "low"}],
    "auto_fallback": False,
}), encoding="utf-8")

from WinGent.agent_launcher import run_agent  # noqa: E402
from live_chrome_restore_run import chrome_snap  # noqa: E402

log("TERMINAL BROWSER RUN_AGENT CHROME RESTORE —", time.strftime("%Y-%m-%d %H:%M:%S"))
before = chrome_snap()
log("before: taken=%d ext=%d windows=%d" % (len(before["taken"]), before["ext"], len(before["wins"])))
check("before: no WinGent-taken Chrome", len(before["taken"]) == 0)
normal_before = [m for m in before["mains"] if "--disable-extensions-except=" not in m]
check("before: Chrome running normally (no extension-hiding switch)",
      len(normal_before) >= 1 and len(before["mains"]) == len(normal_before))

result = {}


def run():
    try:
        result["resp"] = run_agent(mode="browser", provider="custom_253af139", model="mock-model",
                                   task="Report the page title in one line.", headless=False)
    except Exception as e:  # noqa: BLE001
        result["error"] = repr(e)


t = threading.Thread(target=run, daemon=True)
t.start()
seen_taken = None
deadline = time.time() + 120
while time.time() < deadline and t.is_alive():
    snap = chrome_snap()
    if snap["taken"]:
        seen_taken = snap["taken"][0]
        break
    time.sleep(1.5)
t.join(timeout=150)
log("run result:", json.dumps(result)[:500])
log("seen taken during run:", (seen_taken or "")[:160])
check("browser run took Chrome with the WinGent extension switch", bool(seen_taken))

after = None
deadline = time.time() + 70
while time.time() < deadline:
    time.sleep(3)
    after = chrome_snap()
    if not after["taken"] and after["ext"] > 0 and any("--restore-last-session" in m for m in after["mains"]):
        break
log("after: taken=%d ext=%d mains=%s" % (len(after["taken"]), after["ext"],
                                         [m[:140] for m in after["mains"] if "chrome.exe" in m]))
check("after run: WinGent-taken Chrome is gone", len(after["taken"]) == 0)
check("after run: Chrome relaunched normally with --restore-last-session",
      any("--restore-last-session" in m for m in after["mains"]))
check("after run: extension processes are active again", after["ext"] > 0, after["ext"])
check("after run: Chrome windows restored", len(after["wins"]) >= 1, len(after["wins"]))

srv.shutdown()
failed = [c for c in checks if not c[1]]
log("\nSUMMARY %d/%d passed" % (len(checks) - len(failed), len(checks)))
log("LIVE_TERMINAL_BROWSER_HOOK:", "ALL_OK" if not failed else "FAILED")
(EVIDENCE / "live_terminal_browser_hook.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
sys.exit(0 if not failed else 1)
