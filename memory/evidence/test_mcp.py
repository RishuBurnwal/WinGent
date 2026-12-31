"""Step 4 proof: MCP stdio (python wingent.py --mcp --force) + managed HTTP on :27322."""
import json
import os
import queue
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
PY = os.path.join(ROOT, "venv", "Scripts", "python.exe")


def rpc(proc, out_q, req):
    proc.stdin.write(json.dumps(req) + "\n")
    proc.stdin.flush()
    deadline = time.time() + (90 if req.get("id") == 3 else 30)
    while time.time() < deadline:
        item = out_q.get(timeout=max(0.1, deadline - time.time()))
        if item is None:
            raise RuntimeError("stdio closed")
        try:
            msg = json.loads(item)
        except Exception:
            raise AssertionError("NON-JSON ON STDOUT: " + item[:200])
        if msg.get("id") == req.get("id"):
            return msg


def test_stdio():
    print("== stdio test ==", flush=True)
    proc = subprocess.Popen(
        [PY, "wingent.py", "--mcp", "--force"], cwd=ROOT,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", bufsize=1)
    out_q = queue.Queue()
    stderr_lines = []

    def _out():
        for line in proc.stdout:
            out_q.put(line)

    def _err():
        for line in proc.stderr:
            stderr_lines.append(line)

    threading.Thread(target=_out, daemon=True).start()
    threading.Thread(target=_err, daemon=True).start()
    init = rpc(proc, out_q, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                             "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                                        "clientInfo": {"name": "wingent-test", "version": "1.0"}}})
    print("initialize:", init.get("result", {}).get("serverInfo"), flush=True)
    assert "result" in init and init["result"]["serverInfo"]["name"] == "wingent"
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
    proc.stdin.flush()
    tools = rpc(proc, out_q, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = [t["name"] for t in tools["result"]["tools"]]
    print("tools:", names, flush=True)
    assert "wingent_status" in names and "wingent_screenshot" in names and len(names) >= 11
    status = rpc(proc, out_q, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                               "params": {"name": "wingent_status", "arguments": {}}})
    content = status.get("result", {}).get("content", [])
    assert content and content[0].get("type") == "text", status
    payload = json.loads(content[0]["text"])
    print("wingent_status keys:", sorted(payload.keys()), flush=True)
    assert payload.get("app") == "WinGent" or payload.get("version"), payload
    try:
        proc.stdin.close()
    except Exception:
        pass
    try:
        proc.wait(timeout=8)
    except Exception:
        proc.kill()
    err_tail = "".join(stderr_lines[-6:])
    print("stderr tail:", err_tail.strip()[-500:], flush=True)
    print("STDIO_OK", flush=True)


def test_http():
    print("== http test ==", flush=True)
    from WinGent.mcp import config as mcp_config
    from WinGent.mcp.server import MCPServerManager
    import requests
    cfg = mcp_config.update(enabled=True, port=27322, rotate_token=False)
    mgr = MCPServerManager()
    st = mgr.start(cfg)
    print("manager status:", st, flush=True)
    assert st["running"], st
    base = "http://127.0.0.1:27322/mcp"
    headers = {
        "Authorization": "Bearer " + cfg["token"],
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    try:
        r = requests.post(base, headers={"Authorization": "Bearer wrong", "Content-Type": "application/json",
                                         "Accept": "application/json, text/event-stream"},
                          json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, timeout=5)
        print("bad token ->", r.status_code, flush=True)
        assert r.status_code == 401
        r = requests.post(base, headers=headers, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "wingent-http-test", "version": "1.0"}}}, timeout=10)
        print("init:", r.status_code, r.headers.get("mcp-session-id"), r.text[:160], flush=True)
        assert r.status_code == 200
        sid = r.headers.get("mcp-session-id")
        if sid:
            headers["Mcp-Session-Id"] = sid
        headers["MCP-Protocol-Version"] = "2025-03-26"
        requests.post(base, headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"}, timeout=10)
        r = requests.post(base, headers=headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, timeout=10)
        data = r.json()
        names = [t["name"] for t in data["result"]["tools"]]
        print("http tools:", len(names), names[:4], flush=True)
        assert "wingent_status" in names
        r = requests.post(base, headers=headers, json={
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "wingent_list_skills", "arguments": {}}}, timeout=60)
        data = r.json()
        print("http call:", r.status_code, data.get("result", {}).get("content", [{}])[0].get("text", "")[:100], flush=True)
        assert "result" in data
        print("HTTP_OK", flush=True)
    finally:
        mgr.stop()
        mcp_config.update(enabled=False)
        print("manager stopped:", mgr.status(), flush=True)


if __name__ == "__main__":
    test_stdio()
    test_http()
    print("MCP_ALL_OK", flush=True)
