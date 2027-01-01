"""Live proof for the attach-primary Chrome mode (BUG-027 rework).

The person's normal Chrome is already open (default profile). No persistent
WinGentBridge worker is active there, so attach must fail over WITHOUT closing
the person's Chrome to the dedicated WinGent profile, run the browser agent,
then restore the dedicated profile Chrome normally (same profile, tabs restored).
If the normal Chrome can attach, the run must complete with the person's Chrome
pid unchanged and no taken Chrome. Either outcome is checked and recorded.

Uses the live app on 127.0.0.1:27321 with provider custom_253af139 (base_url
http://127.0.0.1:8787/v1); this script serves the mock OpenAI endpoint.
"""
import json
import os
import re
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
sys.path.insert(0, str(EVIDENCE))
from live_chrome_restore_run import chrome_snap  # noqa: E402

BASE = "http://127.0.0.1:27321"
TOKEN = "livetest123"
PROVIDER = "custom_253af139"
MODEL = "gpt-4o"
APP_LOG = Path(tempfile.gettempdir()) / "wingent_live7.log"
WINGENT_PROFILE = "browser_profiles\\wingent\\chrome"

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
        return self._send(200, {"data": [{"id": MODEL, "object": "model"}]})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        try:
            parsed = json.loads(body.decode("utf-8"))
        except Exception:
            parsed = {}
        mock_calls.append({"path": self.path, "model": parsed.get("model"), "n_msgs": len(parsed.get("messages") or [])})
        msg = {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call_done", "type": "function",
            "function": {"name": "done", "arguments": json.dumps({"value": "Attach-mode browser run done."})}}]}
        return self._send(200, {"id": "c1", "object": "chat.completion", "created": int(time.time()),
                                "model": MODEL, "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls"}],
                                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})


def api(method, path, data=None, timeout=20):
    req = urllib.request.Request(BASE + path, method=method, headers={
        "X-WinGent-Token": TOKEN, "Content-Type": "application/json"})
    body = json.dumps(data).encode("utf-8") if data is not None else None
    with urllib.request.urlopen(req, data=body, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def chats():
    try:
        _, d = api("GET", "/api/chats")
        return d if isinstance(d, list) else (d.get("chats") or [])
    except Exception:
        return []


def pid_of(main_line):
    m = re.match(r"MAIN\s+(\d+)\s+::", main_line)
    return int(m.group(1)) if m else None


def pid_alive(pid):
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ 'YES' }} else {{ 'NO' }}"],
                       capture_output=True, text=True, timeout=15)
    return "YES" in (r.stdout or "")


def chat_done(chat_id):
    try:
        _, d = api("GET", "/api/chats/" + chat_id)
        return bool(d.get("last_done_message") or d.get("exchanges")), d
    except Exception:
        return False, {}


def main():
    log("LIVE ATTACH-PRIMARY CHROME MODE RUN —", time.strftime("%Y-%m-%d %H:%M:%S"))
    try:
        ThreadingHTTPServer.allow_reuse_address = True
        srv = ThreadingHTTPServer(("127.0.0.1", 8787), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        log("mock OpenAI server listening on 127.0.0.1:8787")
    except Exception as e:  # noqa: BLE001
        srv = None
        log("WARN: mock server bind failed:", repr(e))

    before_chats = {c.get("id") for c in chats()}
    before = chrome_snap()
    user_mains = [m for m in before["mains"] if "--disable-extensions-except=" not in m and WINGENT_PROFILE not in m]
    user_pids = sorted(p for p in (pid_of(m) for m in user_mains) if p)
    log("\n--- BEFORE ---")
    log(before["raw"].strip())
    check("before: no Chrome taken by WinGent", len(before["taken"]) == 0)
    check("before: the person's normal Chrome is running", len(user_pids) >= 1, user_pids)

    task = "Report the page title in one line."
    log("\nstarting live browser run:", PROVIDER, MODEL, "task=", task)
    status, started = api("POST", "/api/start-agent", {
        "provider": PROVIDER, "model": MODEL, "task": task,
        "session_id": "new", "mode": "browser", "os": "windows",
        "speed": "fast", "thinking": "off",
    })
    log("POST /api/start-agent ->", status, json.dumps(started)[:300])
    check("browser run started", status == 200 and started.get("status") == "started", started)

    chat_id = started.get("session_id") or ""
    seen_taken = None
    attach_only = False
    saw_llm = False
    deadline = time.time() + 90
    while time.time() < deadline:
        snap = chrome_snap()
        if snap["taken"] and seen_taken is None:
            seen_taken = snap
            log("\n--- DURING RUN (WinGent-taken dedicated fallback Chrome) ---")
            log(snap["raw"].strip())
        alive_now = [p for p in user_pids if pid_alive(p)]
        if alive_now != user_pids:
            break
        if not seen_taken and mock_calls:
            # Attach-only branch: the person's Chrome served the run, no switch.
            attach_only = True
            break
        if seen_taken and mock_calls:
            saw_llm = True
        time.sleep(1.5)

    # person's normal Chrome must still be alive, same pid, regardless of branch
    alive_now = [p for p in user_pids if pid_alive(p)]
    check("during run: the person's normal Chrome was NOT closed (same pid alive)",
          alive_now == user_pids, f"before={user_pids} alive={alive_now}")
    if seen_taken:
        tline = seen_taken["taken"][0]
        check("during run: fallback used dedicated WinGent profile with WinGentBridge switch",
              WINGENT_PROFILE.lower() in tline.lower() and "WinGentBridge" in tline, tline[:240])
        user_mains_now = [m for m in seen_taken["mains"] if m not in seen_taken["taken"]]
        check("during run: person's normal Chrome main still listed normally",
              any(pid_of(m) in user_pids for m in user_mains_now), [m[:140] for m in user_mains_now])
    else:
        log("no taken Chrome observed; attach-only outcome:", attach_only)

    # Wait for the run to finish (chat exchanges / last_done_message written).
    done, detail = False, {}
    deadline = time.time() + 180
    while time.time() < deadline:
        done, detail = chat_done(chat_id)
        if done and mock_calls:
            break
        time.sleep(2)
    log("\nmock LLM calls:", json.dumps(mock_calls)[:500])
    log("run chat done:", done, json.dumps({k: detail.get(k) for k in ("id", "name", "last_done_message")})[:600])
    check("run reached the LLM and saved a completed chat", bool(done) and len(mock_calls) >= 1,
          f"done={done} calls={len(mock_calls)}")

    # Wait for restore of the taken fallback profile.
    after = None
    deadline = time.time() + 90
    while time.time() < deadline:
        snap = chrome_snap()
        if not snap["taken"]:
            dedicated_normals = [m for m in snap["mains"]
                                 if WINGENT_PROFILE.lower() in m.lower() and "--disable-extensions-except=" not in m]
            if dedicated_normals or (not seen_taken and done):
                after = snap
                break
        time.sleep(2)
    if after is None:
        after = chrome_snap()
    log("\n--- AFTER RUN ---")
    log(after["raw"].strip())
    check("after run: WinGent-taken Chrome is gone", len(after["taken"]) == 0)
    alive_after = [p for p in user_pids if pid_alive(p)]
    check("after run: the person's normal Chrome is still alive (same pid)",
          alive_after == user_pids, f"before={user_pids} alive={alive_after}")
    if seen_taken:
        dedicated_normals = [m for m in after["mains"]
                             if WINGENT_PROFILE.lower() in m.lower() and "--disable-extensions-except=" not in m]
        log("dedicated normal mains:", [m[:220] for m in dedicated_normals])
        check("after run: dedicated WinGent profile Chrome restored normally (same profile, no switch)",
              len(dedicated_normals) >= 1 and all("--disable-extensions-except=" not in m for m in after["mains"]),
              dedicated_normals[0][:220] if dedicated_normals else "missing")
        check("after run: dedicated Chrome relaunched with --restore-last-session",
              any("--restore-last-session" in m for m in dedicated_normals))
    else:
        check("attach-only: no extension-hiding Chrome was ever started",
              len(after["mains"]) == len([m for m in after["mains"] if "--disable-extensions-except=" not in m]))

    # Capture the attach-decision lines from the live app log, scrubbed of secrets.
    try:
        raw_log = APP_LOG.read_text(encoding="utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001
        raw_log = ""
        log("could not read app log:", e)
    decision = [ln for ln in raw_log.splitlines()
                if "WinGentBridge did not attach" in ln or "Using the dedicated WinGent Chrome profile" in ln
                or "Quit the Chrome running without the WinGent extension" in ln]
    log("\n--- app log attach decision lines ---")
    for ln in decision[-8:]:
        log(" ", ln[:300])
    check("app log shows attach attempt and dedicated-profile fallback decision",
          any("WinGentBridge did not attach" in ln for ln in decision) and
          any("Using the dedicated WinGent Chrome profile" in ln for ln in decision),
          len(decision))
    safe = raw_log.replace(TOKEN, "<redacted>")
    (EVIDENCE / "live-full-app-7.log").write_text(safe, encoding="utf-8")

    if chat_id:
        try:
            api("DELETE", "/api/chats/" + chat_id)
            log("deleted test chat", chat_id)
        except Exception as e:  # noqa: BLE001
            log("could not delete chat:", e)
    if srv:
        srv.shutdown()
    failed = [c for c in checks if not c[1]]
    log("\nSUMMARY %d/%d passed" % (len(checks) - len(failed), len(checks)))
    log("LIVE_ATTACH_MODE_RUN:", "ALL_OK" if not failed else "FAILED")
    log("mode:", "dedicated-fallback" if seen_taken else "attach-normal")
    (EVIDENCE / "live_attach_mode_run.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    sys.exit(0 if not failed else 1)


if __name__ == "__main__":
    main()
