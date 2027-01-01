"""Live Telegram /remote proof: real bot sends QR photo to owner chat, then rotates the code.

Uses real TELEGRAM_BOT_TOKEN / TELEGRAM_OWNER_CHAT_ID from .env without printing
them. Remote Control runs in an isolated temp WINGENT_DATA_DIR so the user's
real Remote Control config is untouched.
"""
import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
os.chdir(str(ROOT))
sys.path.insert(0, str(ROOT))

# Import Telegram service BEFORE switching data dir: its _ENV_FILE must point at repo .env.
from WinGent.windows.remote_connection.telegram import service as tg
from telegram import Bot
from telegram.request import HTTPXRequest


class SpyBot:
    def __init__(self):
        self.sent = []

    async def send_photo(self, chat_id, photo, caption=None, reply_markup=None, **kw):
        self.sent.append({"chat_id": chat_id, "photo_bytes": len(photo), "caption": caption,
                          "buttons": [[b.text + "|" + b.callback_data for b in row] for row in (reply_markup.inline_keyboard if reply_markup else [])]})
        return SimpleNamespace(message_id=999, photo=[object()])

    async def send_message(self, chat_id, text, **kw):
        self.sent.append({"chat_id": chat_id, "text": text})
        return SimpleNamespace(message_id=1000)


async def main():
    token = tg._resolve_token()
    owner = tg._resolve_owner_chat_id()
    print("TELEGRAM_CONFIG_PRESENT", bool(token), bool(owner), flush=True)
    assert token and owner, "TELEGRAM_BOT_TOKEN / TELEGRAM_OWNER_CHAT_ID missing"

    tmp = tempfile.mkdtemp(prefix="wg_tg_remote_")
    os.environ["WINGENT_DATA_DIR"] = tmp
    from WinGent.remote import config as remote_config
    from WinGent.remote.server import get_service
    svc = get_service()
    bot = Bot(token=token, request=HTTPXRequest(httpx_kwargs={"verify": tg._telegram_ssl_verify()}))
    try:
        # 1) Real Telegram delivery of the /remote QR message
        await bot.initialize()
        res_show = await tg._send_remote_access(bot, owner, "show")
        print("LIVE_SEND_SHOW", {k: res_show.get(k) for k in ("ok", "rotated", "qr_bytes", "message_id", "photo_message", "share_url")}, flush=True)
        assert res_show.get("ok") and res_show.get("photo_message") and res_show.get("qr_bytes", 0) > 500, res_show
        assert res_show.get("passcode"), res_show
        res_rotate = await tg._send_remote_access(bot, owner, "rotate")
        print("LIVE_SEND_ROTATE", {k: res_rotate.get(k) for k in ("ok", "rotated", "qr_bytes", "message_id", "photo_message", "share_url")}, flush=True)
        assert res_rotate.get("ok") and res_rotate.get("photo_message") and res_rotate.get("qr_bytes", 0) > 500, res_rotate
        assert res_rotate.get("passcode") != res_show.get("passcode"), "code did not change"
        assert res_rotate.get("share_url") != res_show.get("share_url"), "QR URL did not change with code"
        await bot.shutdown()
        print("TELEGRAM_LIVE_QR_OK", flush=True)

        # 2) /remote command + callback route through the same helper with a spy bot
        spy = SpyBot()
        upd = SimpleNamespace(effective_chat=SimpleNamespace(id=owner), message=None)
        ctx = SimpleNamespace(bot=spy, args=["show"])
        await tg.remote_cmd(upd, ctx)
        assert spy.sent and spy.sent[0].get("photo_bytes", 0) > 500, spy.sent
        buttons = spy.sent[0].get("buttons") or []
        assert any("remote:refresh" in b for row in buttons for b in row), buttons
        assert any("remote:rotate" in b for row in buttons for b in row), buttons
        print("REMOTE_CMD_SPY", json_safe(spy.sent[0]), flush=True)

        # Foreign chat must be ignored
        spy2 = SpyBot()
        bad = SimpleNamespace(effective_chat=SimpleNamespace(id=owner + 1), message=None)
        await tg.remote_cmd(bad, SimpleNamespace(bot=spy2, args=[]))
        assert not spy2.sent, "non-owner should be ignored"
        print("REMOTE_CMD_OWNER_GUARD_OK", flush=True)

        # 3) Handler registration includes /remote
        app = tg._build_telegram_app(token)
        cmds = []
        for handler in app.handlers.get(0, []):
            commands = getattr(handler, "commands", None)
            if commands:
                cmds.extend(list(commands))
        print("REGISTERED_COMMANDS", sorted(cmds), flush=True)
        assert "remote" in cmds, cmds
        print("TELEGRAM_REMOTE_ALL_OK", flush=True)
    finally:
        try:
            await bot.shutdown()
        except Exception:
            pass
        try:
            svc.set_host(False)
            svc.shutdown()
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


def json_safe(obj):
    import json
    return json.dumps(obj, ensure_ascii=False)


if __name__ == "__main__":
    asyncio.run(main())
