"""Proof that MCP can control Remote Control, read/clear logs, use Telegram QR,
and manage souls, skills and chats. Uses an isolated temporary data folder.
"""
import json
import os
import queue
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.chdir(str(ROOT))
sys.path.insert(0, str(ROOT))
PY = str(ROOT / "venv" / "Scripts" / "python.exe")

results = []


def check(name, cond, extra=""):
    results.append((name, bool(cond), extra))
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(extra)) if extra and not cond else ""), flush=True)
    if not cond:
        raise AssertionError(name + " :: " + str(extra))


def free_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def direct_tests():
    print("== direct MCP tool functions ==", flush=True)
    from WinGent.mcp import tools
    from WinGent.utils import activity_log

    status = tools.wingent_status()
    remote = status.get("remote") or {}
    check("wingent_status remote fixed", remote.get("ok") is True and "detail" not in remote, remote)
    check("wingent_status remote has direct", "direct" in remote and "tailscale" in remote, remote)

    port = free_port()
    started = tools.remote_start(direct=True, tailscale=False, port=port)
    print("REMOTE_START", json.dumps({k: started.get(k) for k in ("ok", "enabled", "running", "error")}),
          json.dumps(started.get("direct")), flush=True)
    check("remote_start ok", started.get("ok") and started["enabled"], started)
    check("direct listener running", started["direct"]["running"], started["direct"])
    check("share URL present", str(started["direct"]["share_url"]).startswith("http"), started["direct"])
    code1 = started["direct"]["passcode"]
    check("access code present", len(code1) >= 6, code1)
    check("host key present", len(started["direct"]["host_key"]) == 43, started["direct"].get("host_key"))

    qr_meta, qr_png = tools.remote_qr(scale=4, border=2)
    check("remote_qr metadata ok", qr_meta.get("ok") and qr_meta.get("share_url") == started["direct"]["share_url"], qr_meta)
    check("remote_qr PNG returned", bool(qr_png) and qr_png[:8] == b"\x89PNG\r\n\x1a\n", len(qr_png or b""))
    if qr_png:
        out = Path(tempfile.gettempdir()) / "wingent-mcp-remote-qr.png"
        out.write_bytes(qr_png)
        print("QR_PNG", out, len(qr_png), flush=True)

    rotated = tools.remote_direct(enabled=True, rotate_code=True)
    check("remote_direct rotate ok", rotated.get("ok") and rotated["direct"]["passcode"] != code1, rotated.get("error"))
    code2 = rotated["direct"]["passcode"]

    state = tools.remote_status()
    check("remote_status agrees", state.get("ok") and state["direct"]["passcode"] == code2, state.get("direct"))
    check("remote_session list", tools.remote_session(action="list").get("ok") is True)
    pairing = tools.remote_pairing(action="pending")
    check("remote_pairing pending", pairing.get("ok") and pairing.get("requests") == [], pairing)
    bad_pairing = tools.remote_pairing(action="approve_once", request_id="nope")
    check("remote_pairing bad id handled", bad_pairing.get("ok") is False, bad_pairing)

    logs = tools.read_logs(limit=30)
    check("read_logs includes remote start", logs.get("ok") and any(
        e.get("kind") == "remote" and e.get("action") == "start" for e in logs.get("events", [])), logs.get("error"))
    check("read_logs remote filter", all(e.get("kind") == "remote" for e in
                                         tools.read_logs(limit=20, kind="remote").get("events", [])))
    cleared = tools.clear_logs()
    after = tools.read_logs(limit=10)
    check("clear_logs works", cleared.get("ok") and after.get("count") == 1
          and after["events"][0].get("action") == "clear_logs", after.get("events"))

    stopped = tools.remote_stop()
    check("remote_stop ok", stopped.get("ok") and not stopped["enabled"] and not stopped["direct"]["running"], stopped)

    tg = tools.telegram_status()
    print("TELEGRAM_STATUS", json.dumps(tg), flush=True)
    check("telegram_status ok", tg.get("ok") and "token" not in json.dumps(tg).lower(), tg)
    check("telegram connected or clear error", tg.get("connected") is True or tg.get("error"), tg)

    tg_sent = tools.telegram_remote_qr(mode="show")
    print("TELEGRAM_REMOTE_QR", json.dumps({k: tg_sent.get(k) for k in
                                            ("ok", "error", "message_id", "photo_message", "rotated", "qr_bytes")}), flush=True)
    check("telegram_remote_qr sent photo", tg_sent.get("ok") and tg_sent.get("photo_message")
          and tg_sent.get("message_id"), tg_sent)
    check("telegram_remote_qr logged", any(e.get("kind") == "telegram" and e.get("action") == "remote_qr"
                                           for e in tools.read_logs(limit=20).get("events", [])))
    tools.remote_stop()

    # Souls in the temporary data folder only.
    saved = tools.save_soul("", "MCP Test Soul", "Answer in one short sentence.")
    check("save_soul ok", saved.get("ok") and saved["soul"].get("id"), saved)
    sid = saved["soul"]["id"]
    check("get_soul ok", tools.get_soul(sid).get("soul", {}).get("id") == sid)
    check("set_soul ok", tools.set_soul(sid).get("active") == sid)
    check("list_souls sees active", any(s.get("id") == sid and s.get("active")
                                        for s in tools.wingent_list_souls().get("souls", [])))
    check("delete_soul ok", tools.delete_soul(sid).get("ok") is True)
    check("active resets after delete", tools.wingent_list_souls().get("active") == "default")

    # Skills in the temporary data folder only.
    saved_skill = tools.save_skill("mcp_test_skill.md", "# MCP test skill\n\nUse this only for tests.\n")
    check("save_skill ok", saved_skill.get("ok"), saved_skill)
    got_skill = tools.get_skill("mcp_test_skill.md")
    check("get_skill ok", got_skill.get("ok") and "MCP test skill" in got_skill.get("content", ""), got_skill)
    check("bad skill name rejected", tools.get_skill("../evil.md").get("ok") is False)
    check("delete_skill ok", tools.delete_skill("mcp_test_skill.md").get("deleted") is True)
    check("deleted skill gone", tools.get_skill("mcp_test_skill.md").get("ok") is False)

    # Chats are read-only checked against real data; no deletion.
    chats = tools.list_chats(limit=5)
    check("list_chats ok", chats.get("ok") is True, chats)
    if chats.get("chats"):
        cid = chats["chats"][0].get("id")
        got_chat = tools.get_chat(cid)
        check("get_chat ok", got_chat.get("ok") and got_chat["chat"].get("id") == cid, got_chat.get("error"))
    else:
        print("CHATS none to read (ok)", flush=True)
    check("get_chat missing handled", tools.get_chat("missing-chat-id").get("ok") is False)


def rpc(proc, out_q, req, timeout=45):
    proc.stdin.write(json.dumps(req) + "\n")
    proc.stdin.flush()
    deadline = time.time() + timeout
    while time.time() < deadline:
        item = out_q.get(timeout=max(0.1, deadline - time.time()))
        if item is None:
            raise RuntimeError("stdio closed")
        msg = json.loads(item)
        if msg.get("id") == req.get("id"):
            return msg


def stdio_tests(env):
    print("== real MCP stdio protocol ==", flush=True)
    proc = subprocess.Popen(
        [PY, "wingent.py", "--mcp", "--force"], cwd=str(ROOT), env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", bufsize=1)
    out_q = queue.Queue()
    err_lines = []
    threading.Thread(target=lambda: [out_q.put(line) for line in proc.stdout], daemon=True).start()
    threading.Thread(target=lambda: [err_lines.append(line) for line in proc.stderr], daemon=True).start()
    try:
        init = rpc(proc, out_q, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                 "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                                            "clientInfo": {"name": "wingent-feature-test", "version": "1.0"}}})
        check("stdio initialize", init.get("result", {}).get("serverInfo", {}).get("name") == "wingent", init)
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.flush()
        listed = rpc(proc, out_q, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [t["name"] for t in listed["result"]["tools"]]
        print("TOOL_COUNT", len(names), flush=True)
        required = ["wingent_remote_start", "wingent_remote_status", "wingent_remote_stop",
                    "wingent_remote_qr", "wingent_read_logs", "wingent_clear_logs",
                    "wingent_telegram_status", "wingent_telegram_remote_qr",
                    "wingent_save_soul", "wingent_set_soul", "wingent_save_skill",
                    "wingent_list_chats", "wingent_get_chat", "wingent_delete_chat"]
        check("all new MCP tools listed", all(n in names for n in required),
              [n for n in required if n not in names])
        check("tool count at least 37", len(names) >= 37, len(names))

        port = free_port()
        call_id = [10]

        def call(name, arguments=None):
            call_id[0] += 1
            return rpc(proc, out_q, {"jsonrpc": "2.0", "id": call_id[0], "method": "tools/call",
                                     "params": {"name": name, "arguments": arguments or {}}}, timeout=60)

        started = call("wingent_remote_start", {"direct": True, "tailscale": False, "port": port})
        text = started["result"]["content"][0]["text"]
        data = json.loads(text)
        check("stdio remote_start", data.get("ok") and data["direct"]["running"], data.get("error"))
        check("stdio share_url", str(data["direct"].get("share_url", "")).startswith("http"), data["direct"])

        qr = call("wingent_remote_qr", {"scale": 4, "border": 2})
        content = qr["result"]["content"]
        check("stdio remote_qr returns text+image", len(content) == 2 and content[1].get("type") == "image"
              and content[1].get("mimeType") == "image/png", [c.get("type") for c in content])

        rstatus = json.loads(call("wingent_remote_status")["result"]["content"][0]["text"])
        check("stdio remote_status", rstatus.get("ok") and rstatus["direct"]["running"], rstatus.get("error"))

        logs = json.loads(call("wingent_read_logs", {"limit": 20})["result"]["content"][0]["text"])
        check("stdio read_logs sees remote start", logs.get("ok") and any(
            e.get("kind") == "remote" and e.get("action") == "start" for e in logs.get("events", [])), logs.get("error"))

        stopped = json.loads(call("wingent_remote_stop")["result"]["content"][0]["text"])
        check("stdio remote_stop", stopped.get("ok") and not stopped["enabled"], stopped.get("error"))

        skill_save = json.loads(call("wingent_save_skill", {"name": "mcp_stdio_test.md", "content": "# stdio test\n"})["result"]["content"][0]["text"])
        check("stdio save_skill", skill_save.get("ok"), skill_save)
        skill_get = json.loads(call("wingent_get_skill", {"name": "mcp_stdio_test.md"})["result"]["content"][0]["text"])
        check("stdio get_skill", skill_get.get("ok") and "stdio test" in skill_get.get("content", ""), skill_get)
        skill_del = json.loads(call("wingent_delete_skill", {"name": "mcp_stdio_test.md"})["result"]["content"][0]["text"])
        check("stdio delete_skill", skill_del.get("deleted") is True, skill_del)
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()
    if err_lines:
        print("STDERR_TAIL", "".join(err_lines[-5:]).strip()[-500:], flush=True)


def main():
    global tempdir
    tempfile_root = tempfile.mkdtemp(prefix="wingent-mcp-features-")
    os.environ["WINGENT_DATA_DIR"] = tempfile_root
    # Keep the real .env for the Telegram check; all remote/profile data stays in the temp folder.
    real_env = ROOT / ".env"
    if real_env.is_file():
        os.environ["WINGENT_ENV_FILE"] = str(real_env)
    try:
        direct_tests()
        env = os.environ.copy()
        env["WINGENT_DATA_DIR"] = tempfile_root
        if real_env.is_file():
            env["WINGENT_ENV_FILE"] = str(real_env)
        stdio_tests(env)
        print("MCP_FEATURES_ALL_OK", flush=True)
        return 0
    finally:
        shutil.rmtree(tempfile_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
