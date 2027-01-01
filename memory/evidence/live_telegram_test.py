"""Live Telegram proof against the real bot from .env (token never printed).

Checks:
1. Running WinGent app reports Telegram connected (bot username) and its log shows
   the polling loop is live.
2. Real Bot API getMe + getWebhookInfo succeed.
3. Real Telegram delivery through the real handler chain: an owner /start update is
   processed by the app's own Telegram Application handlers and the reply is sent
   by the Telegram Bot API (message_id returned). A non-owner update is ignored.
4. /reset owner command delivers a real reply.
5. /remote show delivers a real QR photo message (Remote Control config in a temp
   data dir; the user's real config is untouched).
"""
import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "memory" / "evidence"
os.chdir(str(ROOT))
sys.path.insert(0, str(ROOT))
logging.disable(logging.INFO)
for name in ("httpx", "httpcore", "telegram"):
    logging.getLogger(name).setLevel(logging.WARNING)

from WinGent.windows.remote_connection.telegram import service as tg  # noqa: E402
from telegram import Bot, Update  # noqa: E402
from telegram.request import HTTPXRequest  # noqa: E402

log_lines = []
checks = []


def log(*a):
    s = " ".join(str(x) for x in a)
    log_lines.append(s)
    print(s, flush=True)


def scrub(s):
    token = tg._resolve_token() or ""
    return str(s).replace(token, "<token>") if token else str(s)


def check(name, ok, detail=""):
    checks.append((name, bool(ok)))
    log(("PASS " if ok else "FAIL ") + name + ((" :: " + scrub(detail)) if detail else ""))


def make_update(bot, update_id, chat_id, text, first_name="Owner"):
    data = {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "date": int(time.time()),
            "chat": {"id": chat_id, "type": "private"},
            "from": {"id": chat_id, "is_bot": False, "first_name": first_name},
            "text": text,
        },
    }
    if text.startswith("/"):
        cmd = text.split()[0]
        data["message"]["entities"] = [{"type": "bot_command", "offset": 0, "length": len(cmd)}]
    return Update.de_json(data, bot)


async def main():
    log("LIVE TELEGRAM TEST —", time.strftime("%Y-%m-%d %H:%M:%S"))
    token = tg._resolve_token()
    owner = tg._resolve_owner_chat_id()
    log("config present: token=%s owner_chat_id=%s" % (bool(token), bool(owner)))
    check(".env has TELEGRAM_BOT_TOKEN and TELEGRAM_OWNER_CHAT_ID", bool(token) and bool(owner))

    # 1. Running app status
    req = urllib.request.Request("http://127.0.0.1:27321/api/telegram/status",
                                 headers={"X-WinGent-Token": "livetest123"})
    with urllib.request.urlopen(req, timeout=10) as r:
        st = json.loads(r.read().decode("utf-8"))
    log("app /api/telegram/status ->", json.dumps(st))
    check("running app reports Telegram connected with bot username",
          st.get("connected") is True and bool(st.get("bot_username")), st.get("bot_username"))
    app_log = (EVIDENCE / "live-full-app-2.log").read_text(encoding="utf-8", errors="replace")
    check("running app log shows Telegram polling loop is live",
          "[telegram] polling loop is live" in app_log and "[telegram] starting bot" in app_log)

    # 2. Real Bot API
    bot = Bot(token=token, request=HTTPXRequest(httpx_kwargs={"verify": tg._telegram_ssl_verify()}))
    await bot.initialize()
    me = await bot.get_me()
    log("getMe -> username=@%s id=%s is_bot=%s" % (me.username, me.id, me.is_bot))
    check("Bot API getMe succeeds", bool(me.username) and me.is_bot is True, me.username)
    wh = await bot.get_webhook_info()
    log("getWebhookInfo -> url_set=%s pending_update_count=%s" % (bool(wh.url), wh.pending_update_count))
    check("no webhook set (polling mode usable)", not wh.url)
    await bot.shutdown()

    # 3-5. Real handler chain with real outgoing Telegram API calls
    tmp = tempfile.mkdtemp(prefix="wg_tg_live_")
    os.environ["WINGENT_DATA_DIR"] = tmp
    sent = []
    tg_app = tg._build_telegram_app(token)
    await tg_app.initialize()
    real_bot = tg_app.bot

    class BotProxy:
        """Forwards every call to the real Bot; records real Telegram send results."""
        def __init__(self, inner):
            self._inner = inner

        async def send_message(self, *a, **kw):
            res = await self._inner.send_message(*a, **kw)
            sent.append({"kind": "message", "chat_id": kw.get("chat_id"), "message_id": getattr(res, "message_id", None),
                         "text_preview": (kw.get("text") or "")[:80]})
            return res

        async def send_photo(self, *a, **kw):
            res = await self._inner.send_photo(*a, **kw)
            sent.append({"kind": "photo", "chat_id": kw.get("chat_id"), "message_id": getattr(res, "message_id", None),
                         "photo": bool(getattr(res, "photo", None)), "caption_preview": (kw.get("caption") or "")[:60]})
            return res

        def __getattr__(self, name):
            return getattr(self._inner, name)

    proxy = BotProxy(real_bot)
    tg_app.bot = proxy
    await tg_app.start()

    # Owner /start -> provider picker reply delivered by real API
    sent.clear()
    await tg_app.process_update(make_update(proxy, 900001, owner, "/start"))
    await asyncio.sleep(0.5)
    log("owner /start sent:", json.dumps([{k: v for k, v in s.items() if k != "caption_preview"} for s in sent]))
    check("owner /start delivered a real Telegram reply (message_id)",
          len(sent) >= 1 and all(isinstance(s.get("message_id"), int) and s["message_id"] > 0 for s in sent), sent[:2])

    # Non-owner /start must be ignored (no outgoing message)
    sent.clear()
    await tg_app.process_update(make_update(proxy, 900002, owner + 1, "/start", first_name="Stranger"))
    await asyncio.sleep(0.5)
    check("non-owner update is ignored (no Telegram send)", len(sent) == 0, sent)

    # Owner /reset -> real reply
    sent.clear()
    await tg_app.process_update(make_update(proxy, 900003, owner, "/reset"))
    await asyncio.sleep(0.5)
    log("owner /reset sent:", json.dumps(sent))
    check("owner /reset delivered a real Telegram reply (message_id)",
          len(sent) == 1 and isinstance(sent[0].get("message_id"), int), sent)

    # Owner /remote show -> real QR photo message
    sent.clear()
    await tg_app.process_update(make_update(proxy, 900004, owner, "/remote show"))
    await asyncio.sleep(1.0)
    log("owner /remote show sent:", json.dumps([{k: (v if k != "chat_id" else bool(v)) for k, v in s.items()} for s in sent]))
    remote_ok = len(sent) == 1 and sent[0].get("kind") == "photo" and sent[0].get("photo") and isinstance(sent[0].get("message_id"), int)
    check("owner /remote show delivered a real QR photo message", remote_ok, sent[:1])

    # registered handlers include the commands the bot obeys
    cmds = []
    for handler in tg_app.handlers.get(0, []):
        commands = getattr(handler, "commands", None)
        if commands:
            cmds.extend(list(commands))
    log("registered commands:", sorted(cmds))
    check("handlers registered: start, reset, remote, callback, text",
          {"start", "reset", "remote"}.issubset(set(cmds)) and len(tg_app.handlers.get(0, [])) >= 5,
          f"{sorted(cmds)} handlers={len(tg_app.handlers.get(0, []))}")

    await tg_app.stop()
    await tg_app.shutdown()
    try:
        from WinGent.remote.server import get_service
        svc = get_service()
        svc.set_host(False)
        svc.shutdown()
    except Exception:
        pass
    shutil.rmtree(tmp, ignore_errors=True)

    failed = [c for c in checks if not c[1]]
    log("\nSUMMARY %d/%d passed" % (len(checks) - len(failed), len(checks)))
    log("LIVE_TELEGRAM:", "ALL_OK" if not failed else "FAILED")
    (EVIDENCE / "live_telegram_test.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    sys.exit(0 if not failed else 1)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:
        print("LIVE_TELEGRAM_ERROR:", scrub(repr(e)), flush=True)
        (EVIDENCE / "live_telegram_test.txt").write_text(
            "\n".join(log_lines) + "\nLIVE_TELEGRAM_ERROR: " + scrub(repr(e)) + "\n", encoding="utf-8")
        sys.exit(1)
