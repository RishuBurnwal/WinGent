"""Focused unit proofs for the Telegram professionalization/full-control build.

No real bot/token/network: temporary .env/data dirs, fake bots/updaters and
monkeypatched model fetches only.
"""
import asyncio
import datetime
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
TMP = Path(tempfile.mkdtemp(prefix="tg_prof_"))
ENV_PATH = TMP / ".env"
os.environ["WINGENT_DATA_DIR"] = str(TMP)
os.environ["WINGENT_ENV_FILE"] = str(ENV_PATH)
sys.path.insert(0, str(ROOT))

from telegram.error import BadRequest, InvalidToken  # noqa: E402

from WinGent.windows.remote_connection.telegram import service as tg  # noqa: E402

tg._ENV_FILE = ENV_PATH


def write_env(text):
    ENV_PATH.write_text(text, encoding="utf-8")


def reset_env():
    write_env(
        "TELEGRAM_BOT_TOKEN=123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp\n"
        "TELEGRAM_OWNER_CHAT_ID=4242\n"
        "OPENAI_API_KEY=sk-test-secret-123456\n"
        "TELEGRAM_PAIR_CODE=ABCD-EFGH-JKLM\n"
    )


reset_env()
results = []
lines = []


def log(*a):
    s = " ".join(str(x) for x in a)
    lines.append(s)
    print(s, flush=True)


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    log(("PASS " if ok else "FAIL ") + name + ((" :: " + str(detail)) if detail != "" else ""))


class FakeQuery:
    def __init__(self, data, message, from_user_id=None):
        self.data = data
        self.message = message
        self.from_user = SimpleNamespace(id=from_user_id if from_user_id is not None else message.chat.id)
        self.answers = []

    async def answer(self, text=None, show_alert=False):
        self.answers.append((text, show_alert))


class FakeBot:
    def __init__(self, token=None):
        self.token = token or "123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp"
        self.username = "wingent_test_bot"
        self.sent = []
        self.edits = []
        self.videos = []
        self.documents = []
        self.photos = []
        self.commands = None
        self.menu_button = None
        self.fail_html_once = False
        self.fail_video = False
        self.fail_document = False
        self.html_failures = 0

    def _maybe_fail_html(self, kw):
        if kw.get("parse_mode") and self.fail_html_once:
            self.fail_html_once = False
            self.html_failures += 1
            raise BadRequest("Can't parse entities: unexpected end tag")

    async def send_message(self, **kw):
        self._maybe_fail_html(kw)
        self.sent.append(kw)
        return SimpleNamespace(message_id=100 + len(self.sent))

    async def edit_message_text(self, **kw):
        self._maybe_fail_html(kw)
        self.edits.append(kw)
        return SimpleNamespace(message_id=kw.get("message_id") or 1)

    async def send_video(self, **kw):
        if self.fail_video:
            raise BadRequest("wrong file identifier")
        self.videos.append(kw)
        return SimpleNamespace(message_id=300)

    async def send_document(self, **kw):
        if self.fail_document:
            raise RuntimeError("upload failed")
        self.documents.append(kw)
        return SimpleNamespace(message_id=301)

    async def send_photo(self, **kw):
        self.photos.append(kw)
        return SimpleNamespace(message_id=302, photo=[object()])

    async def set_my_commands(self, commands):
        self.commands = list(commands)

    async def set_chat_menu_button(self, menu_button=None):
        self.menu_button = menu_button

    async def get_me(self):
        return SimpleNamespace(username=self.username, id=1, is_bot=True)


def make_message(chat_id, text="", bot=None, message_id=7, date=None):
    bot = bot or FakeBot()
    return SimpleNamespace(
        chat=SimpleNamespace(id=chat_id, type="private"),
        message_id=message_id,
        text=text,
        date=date or datetime.datetime.now(datetime.timezone.utc),
        get_bot=lambda: bot,
    )


def make_update(chat_id, text="", bot=None, user_id=None, message=None, date=None):
    bot = bot or FakeBot()
    msg = message or make_message(chat_id, text, bot, date=date)
    uid = chat_id if user_id is None else user_id
    return SimpleNamespace(
        effective_chat=SimpleNamespace(id=chat_id, type="private"),
        effective_user=SimpleNamespace(id=uid),
        message=msg,
        get_bot=lambda: bot,
    )


def make_callback_update(chat_id, data, message_id=7, bot=None, user_id=None,
                         message=True):
    bot = bot or FakeBot()
    msg = make_message(chat_id, "", bot, message_id=message_id) if message else None
    query = FakeQuery(data, msg, from_user_id=user_id) if msg is not None else SimpleNamespace(
        data=data, message=None, from_user=SimpleNamespace(id=chat_id), answers=[], answer=None)
    if msg is None:
        async def _ans(*a, **kw):
            return None
        query.answer = _ans
    return SimpleNamespace(
        callback_query=query,
        effective_chat=SimpleNamespace(id=chat_id, type="private"),
        effective_user=SimpleNamespace(id=chat_id if user_id is None else user_id),
        message=msg,
        get_bot=lambda: bot,
    ), query


def fake_ctx(bot=None, args=None):
    return SimpleNamespace(bot=bot or FakeBot(), args=list(args or []))


def run(coro):
    return asyncio.run(coro)


def test_utf16():
    log("\n--- UTF-16 chunking ---")
    check("UTF-16 len counts astral chars as 2", tg._utf16_len("a😀b") == 4, tg._utf16_len("a😀b"))
    s = "😀" * 10
    chunks = tg._utf16_chunks(s, 5)
    check("emoji chunker never splits a surrogate pair; units <= limit",
          all(tg._utf16_len(c) <= 5 for c in chunks) and "".join(chunks) == s,
          [tg._utf16_len(c) for c in chunks])
    mixed = "ab😀cd😀ef"
    pieces = tg._utf16_chunks(mixed, 4)
    check("mixed text chunker reassembles exactly with units <= limit",
          "".join(pieces) == mixed and all(tg._utf16_len(p) <= 4 for p in pieces), pieces)


def test_html_and_chunks():
    log("\n--- restricted HTML renderer + markdown chunker ---")
    src = ('hello **bold** <script>alert(1)</script> [bad](javascript:alert(1)) '
           '[ok](https://example.com/?a=1&b=2) `<code>`\n\n```python\nprint("<hi>")\n```\n')
    html = tg._render_telegram_html(src)
    allowed = ["<b>", "</b>", "<code>", "</code>", "<pre>", "</pre>", "<a href=", "</a>"]
    check("HTML escapes source tags and disallows javascript: href",
          "<script>" not in html and "&lt;script&gt;" in html
          and 'href="javascript' not in html and "<a " not in html.split("javascript")[0],
          html)
    check("HTML allows safe b/code/pre and http(s) href",
          "<b>bold</b>" in html and "<code>&lt;code&gt;</code>" in html
          and "<pre><code" in html and 'href="https://example.com/?a=1&amp;b=2"' in html,
          html)
    check("rendered HTML does not contain disallowed tags",
          all(tag not in html for tag in ("<i>", "<u>", "<div", "<script", "<img")), html)
    # code fence repair across chunk boundaries
    big = "intro\n```python\n" + ("print('line')\n" * 60) + "```\nend"
    chunks = tg.split_markdown_chunks(big, 200)
    ok_sizes = all(tg._utf16_len(c) <= 200 for c in chunks)
    interior = chunks[1:-1] if len(chunks) > 2 else chunks
    ok_fences = all(c.lstrip().startswith("```") and c.rstrip().endswith("```")
                    for c in chunks[1:-1])
    # remove added fences and compare content lines
    def strip_added(c):
        lines_ = c.splitlines()
        if lines_ and lines_[0].startswith("```"):
            lines_ = lines_[1:]
        if lines_ and lines_[-1].strip() == "```":
            lines_ = lines_[:-1]
        return "\n".join(lines_)
    rejoined = "\n".join(strip_added(c) for c in chunks)
    check("markdown source chunks <= limit and fenced code blocks repaired",
          len(chunks) > 1 and ok_sizes and ok_fences
          and "print('line')" in rejoined and "intro" in chunks[0] and "end" in chunks[-1],
          (len(chunks), [tg._utf16_len(c) for c in chunks[:3]], ok_fences))
    # long answer > 4 chunks -> answer.md document with capped escaped caption
    bot = FakeBot()
    long_md = "\n".join(f"Line {i}: " + ("x" * 70) for i in range(400))
    header_html = "✅ <b>Task completed</b>\n<b>Task:</b> test\n<b>Model:</b> OpenAI · gpt-4o\n<b>Duration:</b> 3s"
    header_plain = "✅ Task completed\nTask: test\nModel: OpenAI · gpt-4o\nDuration: 3s"

    async def send_long():
        return await tg._send_answer_async(bot, 4242, long_md, header_html, header_plain)
    ok = run(send_long())
    check("answer >4 chunks is sent as answer.md document",
          ok and len(bot.documents) == 1 and bot.documents[0].get("filename") == "answer.md"
          and len(bot.sent) == 1 and "Task completed" in bot.sent[0]["text"],
          (len(bot.documents), len(bot.sent)))
    caption_html = bot.documents[0].get("caption", "")
    caption_plain = tg._html_plain(caption_html)
    check("answer.md caption <=1024 UTF-16, escaped, no absolute paths",
          tg._utf16_len(caption_html) <= 1024 and "&" not in caption_html.replace("&amp;", "")
          and "C:\\" not in caption_plain and "/Users/" not in caption_plain,
          tg._utf16_len(caption_html))
    # _fit_caption path stripping + length
    cap_html, cap_plain = tg._fit_caption("Task C:\\Users\\me\\secret\\screen.mp4 " + ("😀" * 800))
    check("_fit_caption caps at 1024 UTF-16 and strips path-looking text",
          tg._utf16_len(cap_html) <= 1024 and "C:\\" not in cap_plain) 
    # plain fallback on HTML parse error
    bot2 = FakeBot()
    bot2.fail_html_once = True

    async def send_fallback():
        return await tg._send_answer_async(bot2, 4242, "Hello **world** & <x>",
                                           "<b>Card</b>", "Card")

    run(send_fallback())
    check("BadRequest parse/entities error retries as plain text",
          bot2.html_failures == 1 and len(bot2.sent) == 1
          and "parse_mode" not in bot2.sent[0]
          and "Card" in bot2.sent[0]["text"] and "Hello **world** & <x>" in bot2.sent[0]["text"],
          (bot2.html_failures, [(s.get("parse_mode"), s["text"][:60]) for s in bot2.sent]))
    check("all sends disable link previews",
          all(s.get("link_preview_options") is not None and s["link_preview_options"].is_disabled
              for s in bot2.sent))
    # full answer not truncated at 400 chars
    bot3 = FakeBot()
    full = "START " + ("A" * 700) + " END_MARKER"

    async def send_full():
        return await tg._send_answer_async(bot3, 4242, full, header_html, header_plain)

    run(send_full())
    joined = "\n".join(s["text"] for s in bot3.sent)
    check("full final answer delivered (no 400-char truncation)",
          "START" in joined and "END_MARKER" in joined and "A" * 500 in joined,
          len(joined))
    # scratchpad monitor UTF-16 chunks (no dedupe)
    scratch = TMP / "milestone_test.md"
    scratch.write_text(("😀" * 1500) + "\nrepeat\nrepeat\n", encoding="utf-8")
    old_scratch = tg.SCRATCHPAD_PATH
    old_send = tg._send_chat
    sent_chunks = []
    tg.SCRATCHPAD_PATH = scratch
    tg._send_chat = lambda bot, cid, text, loop, wait=False, timeout=5.0: sent_chunks.append(text)
    try:
        ev = threading.Event()
        mon = threading.Thread(target=tg._monitor_scratchpad,
                               args=(4242, None, None, ev, 0), daemon=True)
        mon.start()
        # first poll reads the file; give it a moment then stop for the final sweep
        time.sleep(0.4)
        ev.set()
        mon.join(3.0)
    finally:
        tg.SCRATCHPAD_PATH = old_scratch
        tg._send_chat = old_send
    check("scratchpad uses UTF-16 chunks and keeps duplicate lines (no dedupe)",
          all(tg._utf16_len(c) <= tg.TG_CHUNK_UNITS for c in sent_chunks)
          and sent_chunks.count("repeat") == 2 and sum(len(c) for c in sent_chunks if "😀" in c) >= 1500,
          (len(sent_chunks), [tg._utf16_len(c) for c in sent_chunks]))


def test_callbacks_and_views():
    log("\n--- callback tokens / pagination / legacy validation ---")
    data = tg._callback_data(4242, {"action": "model", "provider": "custom_" + "p" * 120,
                                    "model": "m" * 200})
    check("callback_data <= 64 UTF-8 bytes even for long ids",
          len(data.encode("utf-8")) <= 64 and data.startswith("pick:"), len(data.encode("utf-8")))
    snap = tg._take_callback(data, 4242)
    check("snapshot restores payload bound to chat",
          snap and snap["provider"].startswith("custom_") and snap["chat_id"] == 4242, snap)
    check("snapshot rejects another chat", tg._take_callback(data, 9999) is None)
    # appending/deleting malformed
    check("missing/stale token returns None", tg._take_callback("pick:nope", 4242) is None)
    # TTL expiry
    tok = tg._store_callback(4242, {"action": "provider_page", "page": 0})
    with tg._callback_lock:
        tg._callback_snapshots[tok]["created"] = time.time() - tg._CALLBACK_TTL - 5
    check("expired snapshot is rejected and pruned", tg._take_callback("pick:" + tok, 4242) is None
          and tok not in tg._callback_snapshots)
    # pagination 8/page
    models = [{"id": f"m{i}", "display_name": f"Model {i}"} for i in range(20)]
    markup0, p0, total0 = tg._paged_markup(
        4242, models, 0, {"action": "model_page", "provider": "p"},
        lambda m: {"action": "model", "provider": "p", "model": m["id"]},
        lambda m: m["display_name"])
    rows0 = markup0.inline_keyboard
    item_rows0 = [r for r in rows0 if len(r) == 1 and r[0].text.startswith("Model")]
    nav0 = rows0[-1]
    check("picker paginates 8 per page with prev/next nav",
          len(item_rows0) == 8 and total0 == 3 and len(nav0) == 1 and "Next" in nav0[0].text
          and all(len(b.callback_data.encode("utf-8")) <= 64 for r in rows0 for b in r),
          (len(item_rows0), total0, [b.text for b in nav0]))
    markup2, p2, _ = tg._paged_markup(
        4242, models, 2, {"action": "model_page", "provider": "p"},
        lambda m: {"action": "model", "provider": "p", "model": m["id"]},
        lambda m: m["display_name"])
    item_rows2 = [r for r in markup2.inline_keyboard if r[0].text.startswith("Model")]
    check("last page has remaining 4 items with Prev only",
          len(item_rows2) == 4 and "Prev" in markup2.inline_keyboard[-1][0].text
          and len(markup2.inline_keyboard[-1]) == 1, len(item_rows2))

    # callback owner check before answer; missing message silent; forged user silent
    bot = FakeBot()
    upd, query = make_callback_update(9999, "q+:1", bot=bot)
    run(tg.callback_handler(upd, fake_ctx(bot)))
    check("non-owner callback ignored without answer/edit",
          query.answers == [] and bot.edits == [], (query.answers, bot.edits))
    bot2 = FakeBot()
    upd2, query2 = make_callback_update(4242, "q+:1", bot=bot2, user_id=1111)
    run(tg.callback_handler(upd2, fake_ctx(bot2)))
    check("forged from_user mismatch ignored without answer",
          query2.answers == [] and bot2.edits == [])
    bot3 = FakeBot()
    upd3, query3 = make_callback_update(4242, "q+:1", bot=bot3, message=False)
    run(tg.callback_handler(upd3, fake_ctx(bot3)))
    check("missing callback message stays silent", bot3.edits == [] and bot3.sent == [])
    # stale token alert
    bot4 = FakeBot()
    upd4, query4 = make_callback_update(4242, "pick:stale-token", bot=bot4)
    run(tg.callback_handler(upd4, fake_ctx(bot4)))
    check("stale callback token gets alert answer",
          len(query4.answers) == 1 and query4.answers[0][1] is True and "expired" in (query4.answers[0][0] or "").lower(),
          query4.answers)
    # legacy provider callback with unknown provider validated
    tg._chat_state[4242] = {"phase": "ready", "provider": "openai", "model": "m1"}
    bot5 = FakeBot()
    upd5, query5 = make_callback_update(4242, "provider:not_a_provider", bot=bot5)
    old_prov = tg._get_available_providers
    tg._get_available_providers = lambda: [{"id": "openai", "name": "OpenAI", "key": "k"}]
    try:
        run(tg.callback_handler(upd5, fake_ctx(bot5)))
    finally:
        tg._get_available_providers = old_prov
    check("legacy provider callback validates against live list and does not mutate state",
          tg._chat_state[4242].get("provider") == "openai"
          and len(query5.answers) == 1 and query5.answers[0][1] is True,
          (tg._chat_state[4242], query5.answers))


def test_commands_and_state():
    log("\n--- commands / providers / state / persistence ---")
    # provider display names from custom saved name + duplicate disambiguation
    (TMP / "custom_providers.json").write_text(json.dumps({"providers": [
        {"id": "custom_a", "name": "Token Harbor", "protocol": "openai",
         "base_url": "http://localhost:1/v1", "key_env": "CUSTOM_A_API_KEY"},
        {"id": "custom_b", "name": "Token Harbor", "protocol": "openai",
         "base_url": "http://localhost:2/v1", "key_env": "CUSTOM_B_API_KEY"},
    ]}), encoding="utf-8")
    write_env("TELEGRAM_BOT_TOKEN=123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp\n"
              "TELEGRAM_OWNER_CHAT_ID=4242\nOPENAI_API_KEY=sk-test-secret-123456\n"
              "NVIDIA_API_KEY=nvapi-secret-abcdef\n"
              "CUSTOM_A_API_KEY=ca-secret-123456\nCUSTOM_B_API_KEY=cb-secret-123456\n")
    provs = tg._get_available_providers()
    ids = [p["id"] for p in provs]
    names = {p["id"]: p["name"] for p in provs}
    check("providers derived from catalog (openai,nvidia) + custom with keys; no stale/ollama",
          set(ids) == {"openai", "nvidia", "custom_a", "custom_b"}
          and all(x not in ids for x in ("openrouter", "perplexity", "ollama", "hcompany")), ids)
    check("custom saved name shown and duplicate names disambiguated with ids",
          names["custom_a"] == "Token Harbor (custom_a)" and names["custom_b"] == "Token Harbor (custom_b)",
          names)
    p, err = tg._find_provider(provs, "openai")
    check("find provider by id", p and p["id"] == "openai" and err is None)
    p, err = tg._find_provider(provs, "Token Harbor")
    check("ambiguous display name requires id", p is None and "ambiguous" in (err or ""), err)
    p, err = tg._find_provider(provs, "custom_a")
    check("id resolves duplicate display-name provider", p and p["id"] == "custom_a")
    p, err = tg._find_provider(provs, "OpenAI")
    check("provider lookup is case-insensitive", p and p["id"] == "openai")

    # Model command parsing ambiguity + live validation (patched model fetch)
    fake_models = {
        "openai": [{"id": "gpt-4o", "display_name": "GPT-4o"},
                   {"id": "gpt-4o-mini", "display_name": "GPT-4o mini"}],
        "nvidia": [{"id": "gpt-4o", "display_name": "GPT-4o"}],
        "custom_a": [{"id": "mock-model", "display_name": "mock-model"}],
    }
    old_async_models = tg._models_for_provider_async
    old_avail = tg._get_available_providers
    old_app_sel = tg._read_app_last_selection

    async def fake_models_async(pid):
        return list(fake_models.get(pid, []))
    tg._models_for_provider_async = fake_models_async
    tg._get_available_providers = lambda: [
        {"id": "openai", "name": "OpenAI", "key": "k"},
        {"id": "nvidia", "name": "NVIDIA", "key": "k"},
        {"id": "custom_a", "name": "Token Harbor", "key": "k"},
    ]
    try:
        bot = FakeBot()
        # /model without provider: ambiguous across providers
        tg._chat_state[4242] = {"phase": "idle"}
        run(tg.model_cmd(make_update(4242, "/model gpt-4o", bot=bot), fake_ctx(bot, ["gpt-4o"])))
        check("/model ambiguous model reports both providers and asks provider+model",
              bot.sent and "several providers" in bot.sent[-1]["text"], bot.sent[-1]["text"] if bot.sent else "")
        # /model <provider> <model> explicit
        write_env("TELEGRAM_BOT_TOKEN=123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp\n"
                  "TELEGRAM_OWNER_CHAT_ID=4242\nOPENAI_API_KEY=sk-test-secret-123456\n")
        tg._clear_persisted_selection(4242)
        bot = FakeBot()
        run(tg.model_cmd(make_update(4242, "/model openai gpt-4o-mini", bot=bot),
                         fake_ctx(bot, ["openai", "gpt-4o-mini"])))
        check("/model provider model validates and saves selection + persists",
              tg._chat_state[4242].get("provider") == "openai"
              and tg._chat_state[4242].get("model") == "gpt-4o-mini"
              and tg._chat_state[4242].get("phase") == "ready"
              and tg._persisted_selection(4242).get("model") == "gpt-4o-mini"
              and "Selection saved" in (bot.sent[-1]["text"] if bot.sent else ""),
              (tg._chat_state.get(4242), bot.sent[-1]["text"][:80] if bot.sent else ""))
        # unknown model rejected
        bot = FakeBot()
        run(tg.model_cmd(make_update(4242, "/model openai nope", bot=bot),
                         fake_ctx(bot, ["openai", "nope"])))
        check("/model unknown model rejected with actionable error",
              "not available" in bot.sent[-1]["text"] and tg._chat_state[4242].get("model") == "gpt-4o-mini",
              bot.sent[-1]["text"])
        # /model while running updates selection, keeps phase running
        tg._chat_state[4242]["phase"] = "running"
        bot = FakeBot()
        run(tg.model_cmd(make_update(4242, "/model openai gpt-4o", bot=bot),
                         fake_ctx(bot, ["openai", "gpt-4o"])))
        check("/model while running switches model for next task without changing phase",
              tg._chat_state[4242].get("phase") == "running"
              and tg._chat_state[4242].get("model") == "gpt-4o"
              and "next task" in bot.sent[-1]["text"], bot.sent[-1]["text"])
        # /provider while running rejected
        bot = FakeBot()
        run(tg.provider_cmd(make_update(4242, "/provider nvidia", bot=bot),
                            fake_ctx(bot, ["nvidia"])))
        check("/provider while running rejected safely",
              tg._chat_state[4242].get("provider") == "openai"
              and "can't change mid-task" in bot.sent[-1]["text"], bot.sent[-1]["text"])
        # /provider <name> switches provider and shows model picker
        tg._chat_state[4242]["phase"] = "ready"
        bot = FakeBot()
        run(tg.provider_cmd(make_update(4242, "/provider Token Harbor", bot=bot),
                            fake_ctx(bot, ["Token", "Harbor"])))
        check("/provider resolves display name, sets pick_model with model buttons",
              tg._chat_state[4242].get("provider") == "custom_a"
              and tg._chat_state[4242].get("phase") == "pick_model"
              and bot.sent and bot.sent[-1].get("reply_markup") is not None
              and "mock-model" in [b.text for row in bot.sent[-1]["reply_markup"].inline_keyboard for b in row],
              (tg._chat_state.get(4242), bot.sent[-1].get("text") if bot.sent else ""))
        # /new while running replaces state dict preserving selection; old worker cannot resurrect
        old_state = {"phase": "running", "provider": "custom_a", "model": "mock-model",
                     "model_display": "mock-model", "history": {"session_id": "old"},
                     "queue": [], "pending": {}, "pending_continue": {}}
        tg._chat_state[4242] = old_state
        bot = FakeBot()
        run(tg.new_cmd(make_update(4242, "/new", bot=bot), fake_ctx(bot)))
        new_state = tg._chat_state[4242]
        old_state["history"] = {"session_id": "resurrected"}
        check("/new while running replaces state dict, preserves selection, old worker can't mutate it",
              new_state is not old_state and new_state.get("provider") == "custom_a"
              and new_state.get("model") == "mock-model" and new_state.get("history") is None
              and new_state.get("phase") == "ready", new_state)
        # /reset clears history/pending/queue/persisted and stops active run (single message)
        tg._persist_selection(4242, "custom_a", "mock-model", "mock-model")
        tg._chat_state[4242] = {"phase": "running", "provider": "custom_a", "model": "mock-model",
                                "history": {"session_id": "x"}, "queue": ["q"], "pending": {"1": "t"}}
        called = []
        old_stop = tg._stop_app_run
        tg._stop_app_run = lambda: (called.append(1) or {"status": "stopped"})
        try:
            bot = FakeBot()
            run(tg.reset_cmd(make_update(4242, "/reset", bot=bot), fake_ctx(bot)))
        finally:
            tg._stop_app_run = old_stop
        check("/reset clears state/persisted and stops active run in a single message",
              len(bot.sent) == 1 and called and tg._chat_state[4242] == {"phase": "idle"}
              and not tg._persisted_selection(4242) and "Stopped the active task" in bot.sent[0]["text"],
              (len(bot.sent), called, tg._chat_state[4242]))
        # /stop clears queue/pending, reports no_agent_running correctly
        old_stop = tg._stop_app_run
        tg._stop_app_run = lambda: {"status": "no_agent_running"}
        try:
            tg._chat_state[4242] = {"phase": "running", "provider": "custom_a", "model": "mock-model",
                                    "queue": ["q"], "pending": {"1": "x"}, "pending_continue": {}}
            bot = FakeBot()
            run(tg.stop_cmd(make_update(4242, "/stop", bot=bot), fake_ctx(bot)))
        finally:
            tg._stop_app_run = old_stop
        check("/stop clears queue/pending and reports no task running truthfully",
              tg._chat_state[4242].get("queue") == [] and tg._chat_state[4242].get("pending") == {}
              and "No task is running" in bot.sent[-1]["text"], bot.sent[-1]["text"])
        # /stop when stopped
        old_stop = tg._stop_app_run
        tg._stop_app_run = lambda: {"status": "stopped"}
        try:
            tg._chat_state[4242] = {"phase": "running", "provider": "custom_a", "model": "mock-model"}
            bot = FakeBot()
            run(tg.stop_cmd(make_update(4242, "/stop", bot=bot), fake_ctx(bot)))
        finally:
            tg._stop_app_run = old_stop
        check("/stop calls stop_active_run and reports stopping",
              "Stopping the active task" in bot.sent[-1]["text"], bot.sent[-1]["text"])
        # /help lists commands, no /menu
        bot = FakeBot()
        run(tg.help_cmd(make_update(4242, "/help", bot=bot), fake_ctx(bot)))
        help_text = " ".join(s["text"] for s in bot.sent)
        for cmd in ("/help", "/info", "/models", "/model", "/provider", "/status",
                    "/stop", "/new", "/reset", "/video", "/last", "/remote"):
            check("help lists " + cmd, cmd in help_text)
        check("no /menu alias is registered or advertised", "/menu" not in help_text)
        # /info shows Telegram selection vs app last selection, provider counts, health
        tg._chat_state[4242] = {"phase": "ready", "provider": "custom_a", "model": "mock-model",
                                "model_display": "mock-model", "queue": ["q"], "pending": {}}
        tg._read_app_last_selection = lambda: {"provider": "openai", "model": "gpt-4o-mini"}
        bot = FakeBot()
        run(tg.info_cmd(make_update(4242, "/info", bot=bot), fake_ctx(bot)))
        info = bot.sent[-1]["text"] if bot.sent else ""
        check("/info shows health, both selections, provider counts, task/queue/recording",
              "Connection" in info and "Telegram selection" in info and "App last selection" in info
              and "Token Harbor" in info and "gpt-4o-mini" in info and "OpenAI" in info
              and "Queue: 1" in info and "Last Telegram recording" in info, info[:500])
        # /models [provider] validation
        bot = FakeBot()
        run(tg.models_cmd(make_update(4242, "/models openai", bot=bot), fake_ctx(bot, ["openai"])))
        body = " ".join(s["text"] for s in bot.sent)
        check("/models <provider> lists validated models with human header",
              "OpenAI" in body and "gpt-4o-mini" in body, body[:300])
        # command /models unknown provider
        bot = FakeBot()
        run(tg.models_cmd(make_update(4242, "/models nope", bot=bot), fake_ctx(bot, ["nope"])))
        check("/models unknown provider rejected", "Unknown provider" in bot.sent[-1]["text"])
    finally:
        tg._models_for_provider_async = old_async_models
        tg._get_available_providers = old_avail
        tg._read_app_last_selection = old_app_sel

    # persistence: corrupt tolerant + atomic tmp cleanup + clear
    tg._state_file().write_text("{not json", encoding="utf-8")
    check("corrupt telegram_state.json tolerated as empty",
          tg._persisted_selection(4242) == {} and tg._read_persisted_chats() == {})
    tg._persist_selection(4242, "openai", "gpt-4o", "GPT-4o")
    leftovers = [p.name for p in TMP.glob("telegram_state.json.*.tmp")]
    doc = json.loads(tg._state_file().read_text(encoding="utf-8"))
    check("persistence writes versioned schema atomically (no .tmp leftovers)",
          doc.get("version") == 1 and doc["chats"]["4242"]["provider"] == "openai"
          and not leftovers, (doc, leftovers))
    tg._clear_persisted_state()
    check("clear persisted removes telegram_state.json",
          not tg._state_file().exists() and tg._persisted_selection(4242) == {})
    # hydration validates persisted selection
    tg._persist_selection(4242, "openai", "gpt-4o-mini", "GPT-4o mini")
    tg._chat_state.pop(4242, None)
    old_avail2 = tg._get_available_providers
    old_async2 = tg._models_for_provider_async
    tg._get_available_providers = lambda: [{"id": "openai", "name": "OpenAI", "key": "k"}]
    async def fake_models_async2(pid):
        return [{"id": "gpt-4o-mini", "display_name": "GPT-4o mini"}]
    tg._models_for_provider_async = fake_models_async2
    try:
        ok = run(tg._hydrate_chat_selection(4242))
    finally:
        tg._get_available_providers = old_avail2
        tg._models_for_provider_async = old_async2
    check("valid persisted selection hydrates to ready (preserved)",
          ok and tg._chat_state[4242].get("phase") == "ready"
          and tg._chat_state[4242].get("model") == "gpt-4o-mini", tg._chat_state.get(4242))
    tg._chat_state.pop(4242, None)
    tg._persist_selection(4242, "openai", "gone-model", "Gone")
    old_avail2 = tg._get_available_providers
    old_async2 = tg._models_for_provider_async
    tg._get_available_providers = lambda: [{"id": "openai", "name": "OpenAI", "key": "k"}]
    tg._models_for_provider_async = fake_models_async2
    try:
        ok = run(tg._hydrate_chat_selection(4242))
    finally:
        tg._get_available_providers = old_avail2
        tg._models_for_provider_async = old_async2
    check("invalid persisted model cleared on hydration",
          not ok and not tg._persisted_selection(4242))
    tg._clear_persisted_state()


def test_redaction():
    log("\n--- redaction ---")
    write_env("TELEGRAM_BOT_TOKEN=123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp\n"
              "TELEGRAM_PAIR_CODE=ABCD-EFGH-JKLM\n"
              "OPENAI_API_KEY=sk-test-secret-123456\n"
              "CUSTOM_A_API_KEY=ca-secret-123456\n")
    s = tg._scrub("token=123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp key=sk-test-secret-123456 "
                  "other=https://api.telegram.org/bot999999:XYZ_abc-def/getMe")
    check("redacts current token, env secret values and bot<id>:token patterns",
          "AAbbCCddEEffGGhhIIjjKKllMMnnOOpp" not in s
          and "sk-test-secret-123456" not in s and "ca-secret-123456" not in s
          and "bot999999:XYZ_abc-def" not in s, s)
    # pair-code display not scrubbed
    check("pair code is not redacted from display text",
          tg._scrub("Send this code: ABCD-EFGH-JKLM") == "Send this code: ABCD-EFGH-JKLM")
    # health last_error scrubbed
    rt = tg._new_runtime("123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp", tg._BOT_EPOCH)
    tg._health_error(rt, "failed at https://api.telegram.org/bot123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp/getMe "
                         "with key sk-test-secret-123456")
    err = tg.get_health()["last_error"] if tg._runtime is rt else tg._scrub(rt.get("last_error") or "")
    check("health last_error is scrubbed", "AAbbCCddEEffGGhhIIjjKKllMMnnOOpp" not in err
          and "sk-test-secret-123456" not in err, err)


def _make_recording(name="2027-01-01_17-00-37_computer", file_name="screen_1080p.mp4",
                    data=b"fake-mp4-bytes"):
    folder = tg.data_root() / "recordings" / name
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / file_name
    f.write_bytes(data)
    return folder, f


def test_recordings():
    log("\n--- recording validation + delivery ---")
    root_rec = tg.data_root() / "recordings"
    if root_rec.exists():
        shutil.rmtree(root_rec)
    folder, video = _make_recording()
    ref, reason = tg._validate_recording(folder, video)
    check("valid recording under data_root/recordings accepted",
          ref == {"folder": folder.name, "file": "screen_1080p.mp4"} and reason is None, (ref, reason))
    ok, r = tg._validate_recording(folder, folder / "screen.mp4")
    check("missing regular recording rejected", ok is None)
    bad, r = tg._validate_recording(folder, folder / "other.mp4")
    check("unexpected recording file name rejected (only screen*.mp4)", bad is None, r)
    bad, r = tg._validate_recording(folder.parent.parent / "..", video)
    check("traversal folder rejected", bad is None, r)
    outside = TMP / "outside_rec"
    outside.mkdir(exist_ok=True)
    (outside / "screen.mp4").write_bytes(b"xxxx")
    bad, r = tg._validate_recording(outside, outside / "screen.mp4")
    check("absolute folder outside recordings rejected", bad is None, r)
    empty_folder = root_rec / "2027-01-01_00-00-00_computer"
    empty_folder.mkdir(exist_ok=True)
    (empty_folder / "screen.mp4").write_bytes(b"")
    bad, r = tg._validate_recording(empty_folder, empty_folder / "screen.mp4")
    check("zero-byte recording rejected", bad is None, r)
    # symlink / reparse rejection: real symlink if allowed, else simulated
    link_folder = root_rec / "2027-01-01_11-11-11_computer"
    link_folder.mkdir(exist_ok=True)
    target = TMP / "outside.mp4"
    target.write_bytes(b"outside")
    link_path = link_folder / "screen.mp4"
    symlink_made = False
    try:
        os.symlink(str(target), str(link_path))
        symlink_made = True
    except Exception:
        pass
    if symlink_made:
        bad, r = tg._validate_recording(link_folder, link_path)
        check("symlink recording rejected", bad is None, r)
    else:
        old_link_like = tg._is_link_like
        tg._is_link_like = lambda p: str(p).endswith("screen.mp4")
        try:
            bad, r = tg._validate_recording(link_folder, link_path)
        finally:
            tg._is_link_like = old_link_like
        check("reparse/symlink-like recording rejected (simulated)", bad is None, r)
    # 50 MB cap (temporary tiny cap to keep the test fast)
    old_cap = tg.MAX_VIDEO_BYTES
    tg.MAX_VIDEO_BYTES = 10
    try:
        big_folder, big_video = _make_recording("2027-01-01_12-00-00_computer", "screen.mp4", b"x" * 11)
        bad, r = tg._validate_recording(big_folder, big_video)
        check("recording over Bot API cap rejected as too_large",
              bad is None and r == "too_large", r)
    finally:
        tg.MAX_VIDEO_BYTES = old_cap
    # delivery: send_video with Path, caption no path; fallback document; friendly notice
    bot = FakeBot()
    ok = run(tg._deliver_recording_async(4242, ref, bot, runtime=None,
                                         caption_hint=f"🎥 Task recording — C:\\Users\\me\\x\\screen.mp4 task"))
    check("video delivery sends Path with escaped caption and no absolute path",
          ok and len(bot.videos) == 1 and isinstance(bot.videos[0]["video"], Path)
          and "C:\\" not in tg._html_plain(bot.videos[0].get("caption", "")),
          bot.videos[0].get("caption") if bot.videos else None)
    bot2 = FakeBot()
    bot2.fail_video = True
    ok = run(tg._deliver_recording_async(4242, ref, bot2, runtime=None, caption_hint="Recording"))
    check("video failure falls back to send_document",
          ok and len(bot2.documents) == 1 and isinstance(bot2.documents[0]["document"], Path)
          and not bot2.sent, (len(bot2.documents), len(bot2.sent)))
    bot3 = FakeBot()
    bot3.fail_video = True
    bot3.fail_document = True
    ok = run(tg._deliver_recording_async(4242, ref, bot3, runtime=None, caption_hint="Recording"))
    check("video+document failure sends friendly notice and never raises",
          not ok and len(bot3.sent) == 1 and "Could not send the task recording" in bot3.sent[0]["text"],
          bot3.sent)
    # /video only resends this chat's last ref, never arbitrary newest disk
    tg._chat_state[4242] = {"phase": "ready", "provider": "openai", "model": "gpt-4o"}
    tg._last_recordings.clear()
    _make_recording("2099-01-01_00-00-00_computer", "screen.mp4", b"newer-unrelated")
    bot4 = FakeBot()
    run(tg.video_cmd(make_update(4242, "/video", bot=bot4), fake_ctx(bot4)))
    check("/video with no Telegram recording does not pick arbitrary newest disk recording",
          not bot4.videos and not bot4.documents and "No recording from a Telegram task yet" in bot4.sent[-1]["text"],
          bot4.sent[-1]["text"])
    tg._last_recordings[4242] = {"folder": folder.name, "file": "screen_1080p.mp4"}
    bot5 = FakeBot()
    run(tg.video_cmd(make_update(4242, "/last", bot=bot5), fake_ctx(bot5)))
    check("/last resends this chat's last Telegram recording",
          len(bot5.videos) == 1 and str(bot5.videos[0]["video"]).endswith("screen_1080p.mp4"),
          bot5.videos)
    tg._last_recordings.clear()


def test_view_and_routes():
    log("\n--- view status backward compatibility + connect/disconnect/reconnect ---")
    from flask import Flask
    from WinGent.windows.remote_connection.telegram import view as vw
    app = Flask(__name__)
    app.register_blueprint(vw.telegram_bp)
    client = app.test_client()
    write_env("")
    r = client.get("/api/telegram/status").get_json()
    check("status with no token returns connected False + health keys",
          r.get("connected") is False and r.get("paired") is False
          and r.get("healthy") is False and r.get("state") == "stopped"
          and "last_error" in r and "polling" in r, r)
    write_env("TELEGRAM_BOT_TOKEN=123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp\n"
              "TELEGRAM_OWNER_CHAT_ID=4242\n")
    old_fetch = vw._fetch_bot_username
    vw.clear_username_cache()
    vw._fetch_bot_username = lambda token: (_ for _ in ()).throw(AssertionError("should use health username"))
    old_runtime = tg._runtime
    rt = tg._new_runtime("123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp", tg._BOT_EPOCH)
    rt["state"] = "polling"; rt["polling"] = True; rt["initialized"] = True
    rt["bot_username"] = "wingent_live_bot"; rt["last_ok"] = "2027-01-01T00:00:00+00:00"
    rt["last_error"] = "secret 123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp"
    tg._runtime = rt
    try:
        r = client.get("/api/telegram/status").get_json()
    finally:
        tg._runtime = old_runtime
        vw._fetch_bot_username = old_fetch
        vw.clear_username_cache()
    check("status keeps connected/bot_username/pair_code and adds truthful health",
          r.get("connected") is True and r.get("paired") is True
          and r.get("bot_username") == "wingent_live_bot" and r.get("pair_code") is None
          and r.get("healthy") is True and r.get("state") == "polling"
          and r.get("polling") is True and r.get("initialized") is True
          and r.get("started_at") and r.get("last_ok")
          and "AAbbCCddEEffGGhhIIjjKKllMMnnOOpp" not in (r.get("last_error") or "")
          and "AAbbCCddEEffGGhhIIjjKKllMMnnOOpp" not in json.dumps(r),
          r)
    # username fallback: failed fetch not cached forever, TLS context used
    calls = []
    old_urlopen = vw.urllib.request.urlopen
    old_tls = vw._telegram_ssl_verify

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"ok": true, "result": {"username": "from_getme"}}'

    def fake_urlopen(req, timeout=4, context=None):
        calls.append(context)
        return Resp()
    vw.urllib.request.urlopen = fake_urlopen
    vw._telegram_ssl_verify = lambda: "TLS_CONTEXT_SENTINEL"
    vw.clear_username_cache()
    name = vw._fetch_bot_username("123456:token")
    vw.urllib.request.urlopen = old_urlopen
    vw._telegram_ssl_verify = old_tls
    check("_fetch_bot_username uses verified TLS context and accepts getMe result",
          name == "from_getme" and calls == ["TLS_CONTEXT_SENTINEL"], (name, calls))
    # reconnect missing token rejected
    write_env("")
    rv = client.post("/api/telegram/reconnect")
    body = rv.get_json()
    check("reconnect without token rejected clearly (400, no token)",
          rv.status_code == 400 and body.get("status") == "error" and "not configured" in body.get("error", ""),
          (rv.status_code, body))
    # reconnect duplicate prevention + background start (fake restart_bot)
    write_env("TELEGRAM_BOT_TOKEN=123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp\n"
              "TELEGRAM_OWNER_CHAT_ID=4242\n")
    gate = threading.Event()
    restarts = []
    old_restart = vw.restart_bot
    old_set_restarting = vw.set_restarting
    vw.restart_bot = lambda timeout=35.0: (restarts.append(1), gate.wait(2.0), True)[2]
    vw.set_restarting = lambda flag: None
    try:
        if vw._reconnect_lock.locked():
            vw._reconnect_lock.release()
        rv1 = client.post("/api/telegram/reconnect")
        time.sleep(0.05)
        rv2 = client.post("/api/telegram/reconnect")
        b1, b2 = rv1.get_json(), rv2.get_json()
        gate.set()
        time.sleep(0.15)
    finally:
        vw.restart_bot = old_restart
        vw.set_restarting = old_set_restarting
        if vw._reconnect_lock.locked():
            try: vw._reconnect_lock.release()
            except Exception: pass
    check("reconnect starts once in background, duplicate does not restart again, no token in response",
          rv1.status_code == 200 and b1.get("status") == "starting"
          and b2.get("status") == "starting" and len(restarts) == 1
          and "AAbbCCddEEffGGhhIIjjKKllMMnnOOpp" not in json.dumps([b1, b2]),
          (b1, b2, len(restarts)))
    # disconnect clears credentials + state even without a running bot
    tg._chat_state[4242] = {"phase": "ready"}
    tg._last_recordings[4242] = {"folder": "x", "file": "screen.mp4"}
    tg._persist_selection(4242, "openai", "gpt-4o", "GPT-4o")
    rv = client.post("/api/telegram/disconnect")
    after_env = ENV_PATH.read_text(encoding="utf-8")
    check("disconnect clears credentials, state, recordings and persisted selection",
          rv.get_json().get("status") == "disconnected"
          and "TELEGRAM_BOT_TOKEN=123456" not in after_env
          and tg._resolve_token() is None
          and not tg._chat_state and not tg._last_recordings
          and not tg._persisted_selection(4242), after_env[:120])


def test_lifecycle():
    log("\n--- lifecycle start/stop/restart with fake app/updater ---")

    class FakeUpdater:
        def __init__(self):
            self.running = False
            self.stop_calls = 0
            self.cb = None

        async def start_polling(self, **kw):
            self.cb = kw.get("error_callback")
            self.running = True

        async def stop(self):
            self.stop_calls += 1
            self.running = False

    class FakeApp:
        def __init__(self, fail_invalid=False):
            self.updater = FakeUpdater()
            self.running = False
            self.initialized = False
            self.stop_calls = 0
            self.shutdown_calls = 0
            self.fail_invalid = fail_invalid

        async def initialize(self):
            if self.fail_invalid:
                raise InvalidToken("bad token")
            self.initialized = True

        async def start(self):
            self.running = True

        async def stop(self):
            self.stop_calls += 1
            self.running = False

        async def shutdown(self):
            self.shutdown_calls += 1

    write_env("TELEGRAM_BOT_TOKEN=123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp\n"
              "TELEGRAM_OWNER_CHAT_ID=\n")
    old_build = tg._build_telegram_app
    old_post = tg._post_init
    old_lock = tg._try_acquire_bot_lock
    apps = []

    def fake_build(token):
        app = FakeApp()
        apps.append(app)
        return app

    async def noop_post(app):
        return None

    tg._build_telegram_app = fake_build
    tg._post_init = noop_post
    tg._try_acquire_bot_lock = lambda: -1
    try:
        # clean any previous runtime
        if tg._runtime is not None:
            tg.stop_bot(timeout=2.0)
        ok = tg.start_bot()
        deadline = time.time() + 5
        while time.time() < deadline and tg.get_health().get("state") != "polling":
            time.sleep(0.05)
        h1 = tg.get_health()
        rt1 = tg._runtime
        check("start_bot reaches polling state with captured bot username",
              ok and h1.get("state") == "polling" and h1.get("polling") is True
              and h1.get("bot_username") == "", h1)
        # start_bot called again rejects old alive runtime (no new app)
        n_apps = len(apps)
        again = tg.start_bot()
        check("start_bot rejects old alive runtime (no duplicate thread)",
              again is True and len(apps) == n_apps and tg._runtime is rt1, (len(apps), n_apps))
        # stop_bot clean cleanup, order and counts
        stopped = tg.stop_bot(timeout=5.0)
        app1 = apps[0]
        h2 = tg.get_health()
        check("stop_bot joins thread and cleans updater.stop -> app.stop -> app.shutdown once",
              stopped and tg._runtime is not None and not (tg._runtime.get("thread") or threading.current_thread()).is_alive()
              and app1.updater.stop_calls == 1 and app1.stop_calls == 1
              and app1.shutdown_calls == 1 and h2.get("state") == "stopped"
              and h2.get("polling") is False and h2.get("stopping") is False,
              (stopped, app1.updater.stop_calls, app1.stop_calls, app1.shutdown_calls, h2))
        # restart_bot serialized stop->start
        restarted = tg.restart_bot(timeout=5.0)
        deadline = time.time() + 5
        while time.time() < deadline and tg.get_health().get("state") != "polling":
            time.sleep(0.05)
        check("restart_bot stops old runtime and starts a new polling runtime",
              restarted and len(apps) == 2 and tg.get_health().get("state") == "polling"
              and tg.get_health().get("polling") is True, (len(apps), tg.get_health()))
        tg.stop_bot(timeout=5.0)
        # invalid token -> clear error health, app survives (thread exits cleanly)
        apps.clear()
        tg._build_telegram_app = lambda token: (apps.append(FakeApp(fail_invalid=True)) or apps[-1])
        tg.start_bot()
        deadline = time.time() + 5
        while time.time() < deadline:
            h = tg.get_health()
            if h.get("state") == "error":
                break
            time.sleep(0.05)
        h_err = tg.get_health()
        check("InvalidToken produces clear error health (scrubbed), app thread exits",
              h_err.get("state") == "error" and "Invalid bot token" in (h_err.get("last_error") or "")
              and "AAbbCCddEEffGGhhIIjjKKllMMnnOOpp" not in (h_err.get("last_error") or "")
              and apps and apps[0].shutdown_calls == 1,
              (h_err, apps[0].shutdown_calls if apps else None))
        tg.stop_bot(timeout=2.0)
    finally:
        tg._build_telegram_app = old_build
        tg._post_init = old_post
        tg._try_acquire_bot_lock = old_lock
        try:
            tg.stop_bot(timeout=2.0)
        except Exception:
            pass


def test_ui_service_hooks_and_stop():
    log("\n--- ui/service.py hooks + stop liveness ---")
    from WinGent.ui import service as ui

    # recording callback fires outside webview/latest-run gate and never blocks/raises
    rec_root = tg.data_root() / "recordings"
    rec_root.mkdir(parents=True, exist_ok=True)
    run_id = "run-1"
    chat_id = "chat-1"
    folder = rec_root / "2027-01-01_10-00-00_computer"
    folder.mkdir(exist_ok=True)
    video = folder / "screen.mp4"
    video.write_bytes(b"video-bytes")
    old_window = ui.webview_window
    old_latest = ui._latest_run_id
    old_compress = ui.video_compress.compress
    old_which = ui.shutil.which
    old_find_spec = ui.importlib.util.find_spec
    ui.webview_window = None            # headless: UI push gate is closed
    ui._latest_run_id = "newer-run"     # superseded run
    ui.video_compress.compress = lambda *a, **k: None
    ui.shutil.which = lambda name: None
    ui.importlib.util.find_spec = lambda name: None
    calls = []

    def on_ready(f, v):
        calls.append((f, v))
    try:
        cb = ui._recording_done(run_id, chat_id, on_ready=on_ready)
        cb(folder)
        check("_recording_done on_ready fires outside webview/latest-run gate with fallback video",
              len(calls) == 1 and calls[0][0] == folder and calls[0][1] == video,
              calls)
        # folder None still invokes callback with (None, None)
        calls.clear()
        cb(None)
        check("_recording_done on_ready fires with (None, None) when no recording",
              calls == [(None, None)], calls)
        # raising callback never escapes into recorder
        calls.clear()

        def bad_cb(f, v):
            calls.append("called")
            raise RuntimeError("boom")
        cb2 = ui._recording_done(run_id, chat_id, on_ready=bad_cb)
        raised = False
        try:
            cb2(folder)
        except Exception:
            raised = True
        check("on_ready exception is guarded (never raises into recorder)",
              not raised and calls == ["called"], (raised, calls))
    finally:
        ui.webview_window = old_window
        ui._latest_run_id = old_latest
        ui.video_compress.compress = old_compress
        ui.shutil.which = old_which
        ui.importlib.util.find_spec = old_find_spec
    # start_run_from_telegram passes on_recording hook
    captured = {}
    old_start = ui._start_agent_run

    def fake_start(data, via=None, hooks=None):
        captured["data"] = data
        captured["via"] = via
        captured["hooks"] = hooks or {}
        return SimpleNamespace(get_json=lambda: {"status": "started"})
    ui._start_agent_run = fake_start
    try:
        with ui.app.app_context():
            code, body = ui.start_run_from_telegram(
                "task", "openai", "gpt-4o", on_recording=lambda f, v: None)
    finally:
        ui._start_agent_run = old_start
    check("start_run_from_telegram passes optional on_recording into hooks",
          code == 200 and "recording" in captured.get("hooks", {})
          and callable(captured["hooks"]["recording"])
          and captured.get("via") == "telegram", captured.get("hooks"))

    # stop_active_run liveness: stale stopped event must not claim 'stopped'
    old = (ui._run_thread, ui.active_agent_stop_event, ui.active_agent_session_id,
           dict(ui._run_recorders), set(ui._active_coder_pids))
    try:
        dead = threading.Thread(target=lambda: None)
        dead.start()
        dead.join()
        ui._run_thread = dead
        ui.active_agent_stop_event = threading.Event()
        ui.active_agent_stop_event.set()
        ui.active_agent_session_id = "old-run"
        res = ui.stop_active_run()
        check("stop_active_run returns no_agent_running after a finished run and clears stale state",
              res == {"status": "no_agent_running"}
              and ui.active_agent_stop_event is None and ui.active_agent_session_id is None,
              (res, ui.active_agent_stop_event, ui.active_agent_session_id))

        gate = threading.Event()
        live_thread = threading.Thread(target=lambda: gate.wait(2.0), daemon=True)
        live_thread.start()
        ui._run_thread = live_thread
        ui.active_agent_stop_event = threading.Event()
        ui.active_agent_session_id = "live-run"
        res1 = ui.stop_active_run()
        stopped_event = ui.active_agent_stop_event
        check("stop_active_run stops a live run (sets event, retires run id)",
              res1 == {"status": "stopped"} and stopped_event is not None and stopped_event.is_set()
              and ui.active_agent_session_id is None, (res1, ui.active_agent_session_id))
        res2 = ui.stop_active_run()
        check("stop_active_run second call while thread unwinds reports no_agent_running",
              res2 == {"status": "no_agent_running"}, res2)
        gate.set()
        live_thread.join(2.0)
    finally:
        (ui._run_thread, ui.active_agent_stop_event, ui.active_agent_session_id,
         recs, pids) = old
        ui._run_recorders.update(recs)
        ui._active_coder_pids.clear(); ui._active_coder_pids.update(pids)


def test_app_builder_handlers():
    log("\n--- registered commands / menu ---")
    old_tls = tg._telegram_ssl_verify
    tg._telegram_ssl_verify = lambda: True
    try:
        app = tg._build_telegram_app("123456:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp")
    finally:
        tg._telegram_ssl_verify = old_tls
    cmds = []
    for handler in app.handlers.get(0, []):
        commands = getattr(handler, "commands", None)
        if commands:
            cmds.extend(list(commands))
    expected = {"start", "help", "info", "models", "model", "provider", "status",
                "stop", "new", "reset", "video", "last", "remote"}
    check("all commands registered, /menu not registered",
          expected.issubset(set(cmds)) and "menu" not in cmds, sorted(cmds))

    async def menu():
        bot = FakeBot()
        await tg._register_bot_menu(bot)
        return bot
    bot = run(menu())
    check("post_init-style menu registration registers BotCommand menu + MenuButtonCommands best-effort",
          bot.commands and any(c.command == "info" for c in bot.commands) and bot.menu_button is not None,
          (len(bot.commands or []), bot.menu_button))


def main():
    log("TELEGRAM PROFESSIONAL TEST —", time.strftime("%Y-%m-%d %H:%M:%S"))
    err = None
    try:
        test_utf16()
        test_html_and_chunks()
        test_callbacks_and_views()
        test_commands_and_state()
        test_redaction()
        test_recordings()
        test_view_and_routes()
        test_lifecycle()
        test_ui_service_hooks_and_stop()
        test_app_builder_handlers()
    except Exception:
        err = traceback.format_exc()
        log("ERROR:\n" + err)
    passed = sum(1 for _, ok in results if ok)
    log("\nSUMMARY %d/%d passed%s" % (passed, len(results), " error" if err else ""))
    log("TELEGRAM_PROFESSIONAL_TEST:", "ALL_OK" if results and passed == len(results) and not err else "FAILED")
    Path(__file__).with_name("test_telegram_professional.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    sys.exit(0 if results and passed == len(results) and not err else 1)


if __name__ == "__main__":
    main()
