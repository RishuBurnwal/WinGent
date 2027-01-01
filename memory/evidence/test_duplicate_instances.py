import os, subprocess, sys, time, socket, json
from pathlib import Path
ROOT = Path(r"C:\Users\rishu\Desktop\AutoCua-main")
EVID = ROOT / "memory/evidence"
PY = str(ROOT / "venv/Scripts/python.exe")
env = os.environ.copy()
env.update({"WINGENT_UI": "webview", "PYTHONUNBUFFERED": "1"})
env.pop("WINGENT_APP_PORT", None)

def wait_port(port, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=0.3); s.close(); return True
        except OSError:
            time.sleep(0.3)
    return False

def kill_tree(pid):
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    time.sleep(0.4)

procs = []
try:
    l1 = open(EVID / "dup_primary.log", "w", encoding="utf-8")
    l1e = open(EVID / "dup_primary.err.log", "w", encoding="utf-8")
    p1 = subprocess.Popen([PY, str(ROOT / "wingent.py")], cwd=str(ROOT), env=env, stdout=l1, stderr=l1e)
    procs.append(p1)
    ok1 = wait_port(27321, 35)
    print("PRIMARY_PORT_27321", ok1)
    time.sleep(2.0)
    l2 = open(EVID / "dup_secondary.log", "w", encoding="utf-8")
    l2e = open(EVID / "dup_secondary.err.log", "w", encoding="utf-8")
    p2 = subprocess.Popen([PY, str(ROOT / "wingent.py")], cwd=str(ROOT), env=env, stdout=l2, stderr=l2e)
    procs.append(p2)
    time.sleep(10.0)
    for f in (l1, l1e, l2, l2e):
        try: f.flush(); f.close()
        except Exception: pass
    out2 = (EVID / "dup_secondary.log").read_text(encoding="utf-8", errors="replace") + "\n" + (EVID / "dup_secondary.err.log").read_text(encoding="utf-8", errors="replace")
    out1 = (EVID / "dup_primary.log").read_text(encoding="utf-8", errors="replace") + "\n" + (EVID / "dup_primary.err.log").read_text(encoding="utf-8", errors="replace")
    print("---SECONDARY_LOG---"); print(out2[:4000])
    print("---CHECKS---")
    print("secondary_mcp_bind_err", ("Errno 10048" in out2) or ("StreamableHTTP session manager shutting down" in out2))
    print("secondary_conflict_traceback", "Exception happened while polling" in out2 or "telegram.error.Conflict" in out2)
    print("secondary_waiting_lock", "already running the Telegram bot" in out2)
    print("secondary_fallback_port", "is held by another program" in out2)
    print("primary_has_mcp_error", "Errno 10048" in out1 or "Exception happened while polling" in out1)
finally:
    for p in procs:
        try: kill_tree(p.pid)
        except Exception: pass
    for p in procs:
        try: p.kill()
        except Exception: pass
print("CLEANUP_DONE")
