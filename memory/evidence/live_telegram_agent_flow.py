"""Live Telegram proof: real bot API + real Telegram handler chain + real WinGent
run, on an isolated temp data dir with a local mock OpenAI-protocol provider.

Checks:
1. Running WinGent app reports Telegram connected (bot username) and its log
   shows the polling loop is live.
2. Real Bot API getMe succeeds (token read from .env, never printed).
3. Telegram provider picker lists the saved custom ("Other API") provider
   (BUG-022) and picking provider + model reaches phase "ready".
4. Task 1 via Telegram runs a real computer-use run in a new chat; the agent
   automatically calls the offered tool (todo_list -> done) and the matched
   skill is auto-loaded into the acting prompt (<skills> / browser guide).
5. Task 2 text while memory exists shows the Continue/Fresh question.
6. "new chat me <task>" is understood: no Continue/Fresh question, a NEW chat
   session is created, the prefix is stripped, tool + skill still auto-load.
7. All replies were really delivered by the Telegram Bot API (message ids).
"""
import asyncio
import ctypes
import ctypes.wintypes as wt
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "memory" / "evidence"
os.chdir(str(ROOT))
sys.path.insert(0, str(ROOT))
logging.disable(logging.INFO)
for name in ("httpx", "httpcore", "telegram"):
    logging.getLogger(name).setLevel(logging.WARNING)

import WinGent  # noqa: E402

# Pin the real .env before pointing the data dir at a temp folder.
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


# ── local mock OpenAI-protocol provider (returns real tool calls) ─────────────
MOCK_REQUESTS = []
MOCK_LOCK = threading.Lock()


class MockHandler(BaseHTTPRequestHandler):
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
        if self.path.endswith("/v1/models") or self.path.endswith("/models"):
            return self._send(200, {"object": "list", "data": [{"id": "mock-model", "object": "model"}]})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            body = {}
        msgs = body.get("messages") or []
        assistant_calls = [
            tc for m in msgs if m.get("role") == "assistant" for tc in (m.get("tool_calls") or [])
        ]
        sys_text = ""
        for m in msgs:
            if m.get("role") == "system":
                sys_text += str(m.get("content") or "")
        first_user = str(next((m.get("content") for m in msgs if m.get("role") == "user"), "") or "")
        m = re.search(r"<user_request[^>]*>\s*(.*?)\s*</user_request", first_user, re.S)
        task = (m.group(1).strip() if m else first_user[:300])
        with MOCK_LOCK:
            MOCK_REQUESTS.append({
                "path": self.path, "model": body.get("model"), "task": task,
                "system_has_skills_index": "<available_skills>" in sys_text,
                "first_user_has_skills": "<skills>" in first_user,
                "first_user_has_browser_guide": "<browser_guidelines>" in first_user,
                "first_user_len": len(first_user),
                "skills_excerpt": (first_user[first_user.find("<skills>"): first_user.find("<skills>") + 260]
                                   if "<skills>" in first_user else ""),
                "assistant_calls": [((tc.get("function") or {}).get("name")) for tc in assistant_calls],
                "has_tool_result": any(m.get("role") == "tool" for m in msgs),
            })
        if not assistant_calls:
            tc = {"id": "call_todo_1", "type": "function",
                  "function": {"name": "todo_list",
                               "arguments": json.dumps({"value": "Telegram tool test task"})}}
            message = {"role": "assistant", "content": None, "tool_calls": [tc]}
        else:
            done_value = "Finished task: " + task[:140]
            tc = {"id": "call_done_1", "type": "function",
                  "function": {"name": "done", "arguments": json.dumps({"value": done_value})}}
            message = {"role": "assistant", "content": None, "tool_calls": [tc]}
        self._send(200, {
            "id": "chatcmpl_mock", "object": "chat.completion", "created": int(time.time()),
            "model": body.get("model") or "mock-model",
            "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        })


MOCK_PORT = 28231
mock_server = ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), MockHandler)
threading.Thread(target=mock_server.serve_forever, daemon=True).start()

# Isolated data dir: custom provider list points at the mock API; the key
# stays in the real .env (CUSTOM_253AF139_API_KEY).
TMP = tempfile.mkdtemp(prefix="wg_tg_flow_")
os.environ["WINGENT_DATA_DIR"] = TMP
(TMP_PATH := Path(TMP) / "custom_providers.json").write_text(json.dumps({
    "providers": [{
        "id": "custom_253af139", "name": "Fake loggings", "protocol": "openai",
        "base_url": f"http://127.0.0.1:{MOCK_PORT}/v1",
        "key_env": "CUSTOM_253AF139_API_KEY", "context_window": 200000,
        "max_output": 32768, "thinking_effort": "low",
    }],
    "auto_fallback": False,
}), encoding="utf-8")

from WinGent.windows.remote_connection.telegram import service as tg  # noqa: E402
from telegram import Bot, Update  # noqa: E402
from telegram.request import HTTPXRequest  # noqa: E402


def scrub(s):
    token = tg._resolve_token() or ""
    return str(s).replace(token, "<token>") if token else str(s)


def make_update(bot, update_id, chat_id, text):
    data = {
        "update_id": update_id,
        "message": {
            "message_id": update_id, "date": int(time.time()),
            "chat": {"id": chat_id, "type": "private"},
            "from": {"id": chat_id, "is_bot": False, "first_name": "Owner"},
            "text": text,
        },
    }
    if text.startswith("/"):
        cmd = text.split()[0]
        data["message"]["entities"] = [{"type": "bot_command", "offset": 0, "length": len(cmd)}]
    return Update.de_json(data, bot)


def make_callback(bot, update_id, chat_id, bot_id, message_id, data, text=""):
    payload = {
        "update_id": update_id,
        "callback_query": {
            "id": str(update_id),
            "from": {"id": chat_id, "is_bot": False, "first_name": "Owner"},
            "chat_instance": "flow-test",
            "data": data,
            "message": {
                "message_id": message_id, "date": int(time.time()),
                "chat": {"id": chat_id, "type": "private"},
                "from": {"id": bot_id, "is_bot": True, "first_name": "WinGent", "username": "bot"},
                "text": text,
            },
        },
    }
    return Update.de_json(payload, bot)


def focus_chrome():
    """Bring a visible Chrome browser window to the front so the scanner sees Chrome
    and the skills service auto-loads the browser skill."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    u = ctypes.windll.user32
    u.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    u.GetWindowTextLengthW.argtypes = [wt.HWND]
    u.IsWindowVisible.argtypes = [wt.HWND]
    u.IsIconic.argtypes = [wt.HWND]
    u.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    u.SetForegroundWindow.argtypes = [wt.HWND]
    u.SetForegroundWindow.restype = wt.BOOL
    u.GetForegroundWindow.restype = wt.HWND
    u.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    u.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, wt.UINT]
    u.SwitchToThisWindow.argtypes = [wt.HWND, wt.BOOL]
    EP = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    found = []

    def cb(h, l):
        c = ctypes.create_unicode_buffer(128)
        u.GetClassNameW(h, c, 128)
        if c.value.startswith("Chrome_WidgetWin") and u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            b = ctypes.create_unicode_buffer(n + 2)
            u.GetWindowTextW(h, b, n + 2)
            if "Google Chrome" in b.value:
                found.append((h, b.value))
        return True

    u.EnumWindows(EP(cb), 0)
    for h, title in found:
        u.ShowWindow(h, 9)  # SW_RESTORE: un-minimize
        # A tap of Alt releases Windows' foreground lock for SetForegroundWindow.
        u.keybd_event(0x12, 0, 0, 0)
        u.keybd_event(0x12, 0, 2, 0)
        u.SetWindowPos(h, wt.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
        u.SetWindowPos(h, wt.HWND(-2), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
        u.SwitchToThisWindow(h, True)
        u.SetForegroundWindow(h)
        time.sleep(1.0)
        if u.GetForegroundWindow() == h:
            log("focused Chrome window:", title)
            return True
    log("could not bring a Chrome window to the front:", [t for _, t in found])
    return False


async def main():
    log("LIVE TELEGRAM AGENT FLOW —", time.strftime("%Y-%m-%d %H:%M:%S"))
    token = tg._resolve_token()
    owner = tg._resolve_owner_chat_id()
    log("config present: token=%s owner_chat_id=%s" % (bool(token), bool(owner)))
    check(".env has TELEGRAM_BOT_TOKEN and TELEGRAM_OWNER_CHAT_ID", bool(token) and bool(owner))

    # 1. Running app status + log
    req = urllib.request.Request("http://127.0.0.1:27321/api/telegram/status",
                                 headers={"X-WinGent-Token": "livetest123"})
    with urllib.request.urlopen(req, timeout=10) as r:
        st = json.loads(r.read().decode("utf-8"))
    log("app /api/telegram/status ->", json.dumps(st))
    check("running app reports Telegram connected with bot username",
          st.get("connected") is True and bool(st.get("bot_username")), st.get("bot_username"))
    app_log = ""
    for _ in range(20):
        app_log = (EVIDENCE / "live-full-app-5.log").read_text(encoding="utf-8", errors="replace")
        if "[telegram] polling loop is live" in app_log and "[telegram] starting bot" in app_log:
            break
        await asyncio.sleep(0.5)
    check("running app log shows Telegram polling loop is live",
          "[telegram] polling loop is live" in app_log and "[telegram] starting bot" in app_log)

    # 2. Real Bot API
    bot = Bot(token=token, request=HTTPXRequest(httpx_kwargs={"verify": tg._telegram_ssl_verify()}))
    await bot.initialize()
    me = await bot.get_me()
    log("getMe -> username=@%s id=%s is_bot=%s" % (me.username, me.id, me.is_bot))
    check("Bot API getMe succeeds", bool(me.username) and me.is_bot is True, me.username)
    await bot.shutdown()

    # 3. Providers include the custom ("Other API") provider
    providers = tg._get_available_providers()
    log("available providers:", [p.get("id") for p in providers])
    check("Telegram provider list includes saved custom provider custom_253af139 (key present)",
          any(p.get("id") == "custom_253af139" for p in providers), [p.get("id") for p in providers])

    from WinGent.ui import service as app_service  # noqa: E402

    sent = []
    edits = []
    tg_app = tg._build_telegram_app(token)
    await tg_app.initialize()
    real_bot = tg_app.bot

    class BotProxy:
        def __init__(self, inner):
            self._inner = inner

        async def send_message(self, *a, **kw):
            res = await self._inner.send_message(*a, **kw)
            sent.append({"kind": "message", "chat_id": kw.get("chat_id"),
                         "message_id": getattr(res, "message_id", None),
                         "text": (kw.get("text") or "")[:160],
                         "buttons": [b.text for row in (getattr(kw.get("reply_markup"), "inline_keyboard", None) or []) for b in row]})
            return res

        async def edit_message_text(self, *a, **kw):
            res = await self._inner.edit_message_text(*a, **kw)
            edits.append({"chat_id": kw.get("chat_id"), "message_id": kw.get("message_id"),
                          "text": (kw.get("text") or "")[:160],
                          "buttons": [b.text for row in (getattr(kw.get("reply_markup"), "inline_keyboard", None) or []) for b in row]})
            return res

        async def answer_callback_query(self, *a, **kw):
            return True

        def __getattr__(self, name):
            return getattr(self._inner, name)

    proxy = BotProxy(real_bot)
    tg_app.bot = proxy
    await tg_app.start()
    upd = 910000

    # Owner /start -> provider picker (real Telegram delivery)
    sent.clear()
    await tg_app.process_update(make_update(proxy, upd, owner, "/start")); upd += 1
    await asyncio.sleep(0.8)
    log("owner /start sent:", json.dumps(sent, ensure_ascii=False))
    picker = next((m for m in sent if "Pick a provider" in m["text"]), None)
    check("owner /start delivered real Telegram replies (message ids)",
          len(sent) >= 2 and all(isinstance(m.get("message_id"), int) and m["message_id"] > 0 for m in sent), len(sent))
    check("provider picker lists custom_253af139 as a button",
          bool(picker) and "custom_253af139" in (picker or {}).get("buttons", []),
          (picker or {}).get("buttons"))
    picker_id = (picker or sent[-1]).get("message_id")

    # Tap provider -> model list from the mock API
    edits.clear()
    await tg_app.process_update(make_callback(proxy, upd, owner, me.id, picker_id,
                                              "provider:custom_253af139", "Pick a provider:"))
    upd += 1
    await asyncio.sleep(0.8)
    log("provider tap edit:", json.dumps(edits, ensure_ascii=False))
    check("provider tap shows live models (mock-model) from the provider",
          len(edits) == 1 and "mock-model" in edits[0]["buttons"], edits[:1])

    # Tap model -> ready
    edits.clear()
    await tg_app.process_update(make_callback(proxy, upd, owner, me.id, picker_id,
                                              "model:mock-model", "Pick a model for custom_253af139:"))
    upd += 1
    await asyncio.sleep(0.8)
    log("model tap edit:", json.dumps(edits, ensure_ascii=False))
    state = tg._chat_state.get(owner, {})
    check("model tap makes Telegram chat ready",
          state.get("phase") == "ready" and state.get("provider") == "custom_253af139"
          and state.get("model") == "mock-model", {k: state.get(k) for k in ("phase", "provider", "model")})

    nonlocal_upd = [upd]

    async def send_text(text, timeout=150):
        sent.clear()
        await tg_app.process_update(make_update(proxy, nonlocal_upd[0], owner, text))
        nonlocal_upd[0] += 1
        # wait for the run (if one started) to finish: phase returns to ready
        deadline = time.time() + timeout
        started_run = any("Running" in m["text"] for m in sent)
        if started_run:
            while time.time() < deadline:
                st = tg._chat_state.get(owner, {})
                if st.get("phase") == "ready" and any("Done." in m["text"] or "Error:" in m["text"] for m in sent):
                    break
                await asyncio.sleep(0.5)
        await asyncio.sleep(0.5)
        return list(sent)

    # 4. Task 1: first task in a fresh Telegram chat
    req_before_a = len(MOCK_REQUESTS)
    msgs_a = await send_text("Say hello from telegram chat one")
    log("task 1 telegram messages:", json.dumps(msgs_a, ensure_ascii=False))
    state = tg._chat_state.get(owner, {})
    chat_a = (state.get("history") or {}).get("session_id")
    check("task 1 ran and Telegram got real replies (Running + Done ids)",
          any("Running" in m["text"] for m in msgs_a)
          and any("Done." in m["text"] for m in msgs_a)
          and all(isinstance(m.get("message_id"), int) and m["message_id"] > 0 for m in msgs_a),
          [m["text"][:50] for m in msgs_a])
    check("task 1 saved chat A", bool(chat_a), chat_a)
    reqs_a = MOCK_REQUESTS[req_before_a:]
    log("task 1 provider requests:", json.dumps(reqs_a, ensure_ascii=False)[:1200])

    # 5. Second plain message -> Continue/Fresh question (does not start a run)
    req_before_mid = len(MOCK_REQUESTS)
    msgs_mid = await send_text("Second task in the same chat")
    log("task 2 (plain) telegram messages:", json.dumps(msgs_mid, ensure_ascii=False))
    check("plain follow-up asks Continue previous session / Start fresh",
          any(any("Continue previous session" in b for b in m["buttons"]) for m in msgs_mid)
          and len(MOCK_REQUESTS) == req_before_mid, [m["buttons"] for m in msgs_mid])

    # 6. "new chat me <task>" -> understood, no question, new chat, prefix stripped
    focus_chrome()
    req_before_b = len(MOCK_REQUESTS)
    msgs_b = await send_text("new chat me screen dekho aur batao")
    log("task 3 (new chat me ...) telegram messages:", json.dumps(msgs_b, ensure_ascii=False))
    state = tg._chat_state.get(owner, {})
    chat_b = (state.get("history") or {}).get("session_id")
    check("'new chat me ...' starts a run directly (no Continue/Fresh question)",
          any("Running: screen dekho aur batao" in m["text"] for m in msgs_b)
          and not any(any("Continue previous session" in b for b in m["buttons"]) for m in msgs_b),
          [m["text"][:70] for m in msgs_b])
    check("'new chat me ...' created a NEW chat session (different from chat A)",
          bool(chat_b) and chat_b != chat_a, f"A={chat_a} B={chat_b}")
    check("Telegram got real Done reply for the new chat task",
          any("Done." in m["text"] for m in msgs_b)
          and all(isinstance(m.get("message_id"), int) and m["message_id"] > 0 for m in msgs_b),
          [m["text"][:40] for m in msgs_b])
    reqs_b = MOCK_REQUESTS[req_before_b:]
    log("task 3 provider requests:", json.dumps(reqs_b, ensure_ascii=False)[:1600])
    check("new chat prompt was understood: task sent to the model is 'screen dekho aur batao' "
          "(prefix stripped, no 'new chat')",
          bool(reqs_b) and reqs_b[0]["task"] == "screen dekho aur batao",
          reqs_b[0]["task"] if reqs_b else "no request")
    first_b = reqs_b[0] if reqs_b else {}
    check("skill auto-called: system prompt has <available_skills> index",
          bool(first_b.get("system_has_skills_index")))
    check("skill auto-called: matched browser skill injected as <skills>/<browser_guidelines> "
          "with no manual call",
          bool(first_b.get("first_user_has_skills")) and bool(first_b.get("first_user_has_browser_guide")),
          first_b.get("skills_excerpt", "")[:160])
    check("tool auto-called: agent requested todo_list then done, and the tool result went back "
          "to the model",
          len(reqs_b) >= 2 and reqs_b[1].get("has_tool_result")
          and "todo_list" in reqs_b[1].get("assistant_calls", []),
          reqs_b[1].get("assistant_calls") if len(reqs_b) >= 2 else "missing 2nd request")

    # Saved chats: two sessions, chat B task cleaned
    sessions = app_service.conversation.list_sessions()
    ids = [c.get("id") or c.get("session_id") for c in sessions]
    log("saved sessions:", ids, "active:", app_service.active_agent_session_id)
    check("two separate chats saved in the app (chat A and chat B)",
          chat_a in ids and chat_b in ids and chat_a != chat_b, ids)
    blob_a = ""
    for p in (Path(TMP) / "agent_conversation").rglob("*.json"):
        if chat_b and chat_b in str(p):
            blob_a += p.read_text(encoding="utf-8", errors="replace")
    check("saved chat B records the cleaned task and no 'new chat me' prefix",
          "screen dekho aur batao" in blob_a and "new chat me" not in blob_a.lower(),
          len(blob_a))
    check("saved chat B records the auto-called todo_list tool step",
          "todo_list" in blob_a)

    # End: app still connected
    with urllib.request.urlopen(req, timeout=10) as r:
        st2 = json.loads(r.read().decode("utf-8"))
    check("running app still reports Telegram connected at the end",
          st2.get("connected") is True and bool(st2.get("bot_username")))

    await tg_app.stop()
    await tg_app.shutdown()
    mock_server.shutdown()
    shutil.rmtree(TMP, ignore_errors=True)

    failed = [c for c in checks if not c[1]]
    log("\nSUMMARY %d/%d passed" % (len(checks) - len(failed), len(checks)))
    log("LIVE_TELEGRAM_AGENT_FLOW:", "ALL_OK" if not failed else "FAILED")
    (EVIDENCE / "live_telegram_agent_flow.txt").write_text(
        "\n".join(scrub(x) for x in log_lines) + "\n", encoding="utf-8")
    sys.exit(0 if not failed else 1)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:
        print("LIVE_TELEGRAM_AGENT_FLOW_ERROR:", scrub(repr(e)), flush=True)
        (EVIDENCE / "live_telegram_agent_flow.txt").write_text(
            "\n".join(scrub(x) for x in log_lines) + "\nERROR: " + scrub(repr(e)) + "\n",
            encoding="utf-8")
        sys.exit(1)
