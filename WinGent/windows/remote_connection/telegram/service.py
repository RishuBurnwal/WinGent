"""Telegram → AgentService bridge with full chat control.

Runs as a standalone process (not mounted into Flask). The bot offers the
providers that really have a key in the .env (catalog.FIXED_PROVIDERS:
OpenAI, Anthropic, Gemini, Groq, NVIDIA, then custom "Other API" providers
with a key), validates every provider/model pick against the live catalog,
and dispatches tasks to the agent. Commands: /start /help /info /models
/model /provider /status /stop /new /reset /video /last /remote.

The token is TELEGRAM_BOT_TOKEN in the .env (WinGent.env_file), and only
there: env vars are not read.

Setup:
  1. @BotFather → /newbot → copy token.
  2. Paste it into the .env as TELEGRAM_BOT_TOKEN=…
  3. Make sure at least one provider key (e.g. OPENAI_API_KEY=…) is set.
  4. python -m WinGent.windows.remote_connection.telegram.service
  5. Send your bot the pairing code main() prints (the app shows it in
     Settings > Remote Connection). Only that chat is obeyed.
"""
import asyncio
import datetime
import html as html_lib
import importlib
import io
import json
import logging
import os
import re
import secrets
import stat
import sys
import threading
import time
import traceback
from pathlib import Path

from telegram import (Update, InlineKeyboardButton, InlineKeyboardMarkup,
                      LinkPreviewOptions)
from telegram.constants import ChatType
from telegram.error import BadRequest, NetworkError, RetryAfter, InvalidToken
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    TypeHandler,
    filters,
)
from telegram.request import HTTPXRequest

logger = logging.getLogger(__name__)

# The Telegram surface reads ONE file, the .env (WinGent.env_file), and never
# env vars: the token and the providers it offers are what that file holds.
# It is the file the Settings panel writes and the agent's llm_provider
# reads; WinGent/__init__.py resolves it for the whole app, so they cannot
# drift onto different files.
from WinGent import data_root, env_file, api_key_lock, read_env, set_env
from WinGent.utils.tls import TLSError, verified_context

_ENV_FILE = env_file()

# Agent writes per-step "milestone" lines here. We tail this file during a
# task and forward each new line back to the user's Telegram chat so they
# see the agent's progress in real time.
SCRATCHPAD_PATH = (
    Path(__file__).resolve().parents[2] / "scratchpad" / "milestone" / "milestone.md"
)
SCRATCHPAD_POLL_SEC = 2.0
MAX_TG_MSG_LEN = 4000          # legacy constant; new sends use UTF-16 limits below
TG_CHUNK_UNITS = 3800          # max UTF-16 code units per markdown source chunk
TG_MAX_MSG_UNITS = 4096        # Telegram message cap (UTF-16 code units)
TG_CAPTION_UNITS = 1024        # Telegram caption cap (UTF-16 code units)
MAX_ANSWER_CHUNKS = 4          # more than this -> answer.md document
PAGE_SIZE = 8                  # picker items per page
MAX_VIDEO_BYTES = 50 * 1024 * 1024   # Bot API upload cap (50 MB)

# Providers are derived from the live catalog (catalog.FIXED_PROVIDERS) plus
# custom providers that have a key; the old stale map and the dead keyless
# Ollama path are gone (BUG-048/051). Kept as an empty dict only so any old
# import does not break.
PROVIDER_KEY_MAP = {}


# ── file helpers ─────────────────────────────────────────────────────────────

def _read_all_keys(path: Path) -> dict:
    """The .env's names that have a value (WinGent.read_env: quotes, export
    and comments read as load_dotenv reads them)."""
    try:
        return {k: v for k, v in read_env(path).items() if v}
    except Exception:
        return {}


def _resolve_token() -> str | None:
    """TELEGRAM_BOT_TOKEN from the .env only. Env vars are intentionally
    ignored, see the header comment."""
    return _read_all_keys(_ENV_FILE).get("TELEGRAM_BOT_TOKEN")


def _fixed_provider_specs() -> list:
    """(id, human name, key env name) for the app's fixed providers, in the
    catalog's fixed order. Derived live from catalog.FIXED_PROVIDERS."""
    try:
        from WinGent.llm_provider import catalog as provider_catalog
        fixed = provider_catalog.FIXED_PROVIDERS or {}
        order = getattr(provider_catalog, "FIXED_ORDER", tuple(fixed))
        seen = set()
        specs = []
        for pid in list(order) + list(fixed):
            if pid in seen:
                continue
            meta = fixed.get(pid)
            if not meta:
                continue
            seen.add(pid)
            specs.append((pid, str(meta.get("name") or pid),
                          str(meta.get("key_env") or f"{pid.upper()}_API_KEY")))
        return specs
    except Exception:
        logger.warning("could not read the provider catalog for Telegram", exc_info=False)
        return []


def _get_available_providers() -> list:
    """Providers that really have a non-empty key in the .env: fixed catalog
    providers in fixed order, then custom "Other API" providers with a key.
    Human display names come from the catalog / the custom provider's saved
    name; duplicate display names are disambiguated with the provider id
    (BUG-046/048). Returns [{id, name, key, key_env, custom}, …]."""
    keys = _read_all_keys(_ENV_FILE)
    providers = []
    for pid, name, key_env in _fixed_provider_specs():
        key = keys.get(key_env) or ""
        if key:
            providers.append({"id": pid, "name": name, "key_env": key_env,
                              "key": key, "custom": False})
    try:
        from WinGent.llm_provider import custom as custom_providers
        for p in custom_providers.load_providers():
            pid = p.get("id")
            if not pid:
                continue
            key = custom_providers.api_key_for(p)
            if key:
                providers.append({
                    "id": pid,
                    "name": str(p.get("name") or pid).strip() or pid,
                    "key_env": p.get("key_env") or custom_providers.key_env_name(pid),
                    "key": key,
                    "custom": True,
                })
    except Exception:
        logger.warning("could not list custom providers for Telegram", exc_info=False)
    counts = {}
    for p in providers:
        counts[p["name"].casefold()] = counts.get(p["name"].casefold(), 0) + 1
    for p in providers:
        if counts.get(p["name"].casefold(), 0) > 1:
            p["name"] = f"{p['name']} ({p['id']})"
    return providers


def _find_provider(providers: list, query):
    """Resolve a provider by id or human display name (case-insensitive).
    Returns (provider_or_None, error_message_or_None); duplicate display names
    require the id."""
    q = str(query or "").strip()
    if not q:
        return None, "No provider given."
    ql = q.casefold()
    by_id = [p for p in providers if p["id"].casefold() == ql]
    if len(by_id) == 1:
        return by_id[0], None
    by_name = [p for p in providers if p["name"].casefold() == ql]
    if len(by_name) == 1:
        return by_name[0], None
    if len(by_name) > 1:
        ids = ", ".join(p["id"] for p in by_name)
        return None, f"Provider name '{q}' is ambiguous — use an id: {ids}"
    base = [p for p in providers if p["name"].split(" (")[0].casefold() == ql]
    if len(base) == 1:
        return base[0], None
    if len(base) > 1:
        ids = ", ".join(p["id"] for p in base)
        return None, f"Provider name '{q}' is ambiguous — use an id: {ids}"
    return None, f"Unknown provider '{q}'."


def _provider_display_name(provider_id, providers=None) -> str:
    pid = str(provider_id or "").strip()
    if not pid:
        return "not set"
    provs = providers if providers is not None else _get_available_providers()
    for p in provs:
        if p["id"] == pid:
            return p["name"]
    try:
        from WinGent.llm_provider import custom as custom_providers
        cfg = custom_providers.get_provider(pid)
        if cfg:
            return str(cfg.get("name") or pid)
    except Exception:
        pass
    return pid


# One key-file write at a time: pairing, Connect, Disconnect and a new code
# each read the file, change it and write it back. The same lock as the
# Settings key routes (ui/service.py), so neither drops the other's change.
_key_lock = api_key_lock


def _set_keys_in_file(path: Path, updates: dict) -> None:
    """Set KEY=value for every item of `updates` in ONE rewrite of the .env,
    keeping every other line as it is (WinGent.set_env). The new file is
    written next to the old one and renamed over it, so a reader, a crash or
    a full disk meets the old file or the new one. A failure is logged; the
    callers read the file back to see what was saved."""
    with _key_lock:
        try:
            set_env(updates, path)
        except Exception:
            logger.warning("failed to write %s", path)


def _resolve_owner_chat_id() -> int | None:
    """Owner chat_id = the private chat that paired the bot with its code
    (_pairing_step). Stored in the .env as TELEGRAM_OWNER_CHAT_ID=…, so it
    survives restarts. Missing, unreadable or not a private chat (a group or
    channel id is negative) means no owner, and with no owner nobody is obeyed."""
    val = _read_all_keys(_ENV_FILE).get("TELEGRAM_OWNER_CHAT_ID")
    try:
        owner = int(val)
    except (TypeError, ValueError):
        return None
    return owner if owner > 0 else None


def _is_owner_chat(chat_id: int) -> bool:
    """Only the owner's chat is obeyed. Nothing here claims the bot: only the
    pairing code shown on the computer does (_pairing_step). Disconnect in the
    app clears the owner and the token."""
    if not _resolve_token():
        return False  # disconnected: the bot keeps polling until restart, obeying nobody
    owner = _resolve_owner_chat_id()
    if owner is None:
        return False  # not paired, or the owner line is lost: obey nobody
    if chat_id != owner:
        logger.info("ignored an update from a chat that is not the owner")
    return chat_id == owner


# ── pairing ──────────────────────────────────────────────────────────────────
# The bot obeys a chat only after that chat sends the one-time code that
# Connect (setup.py) and Settings > Remote Connection show on the computer.
# 12 characters from 30 (about 59 bits): guessing is hopeless even with no
# time limit, so a wrong try does not burn the code (a stranger cannot use
# it up). Pairing deletes it.
_PAIR_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"   # no 0 O 1 I L U: easy to read and type


def _new_pair_code() -> str:
    """XXXX-XXXX-XXXX: fits a t.me ?start= link (A-Z, 0-9 and '-', 64 at most)."""
    raw = "".join(secrets.choice(_PAIR_ALPHABET) for _ in range(12))
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:]}"


def _clean_code(s) -> str:
    return "".join(c for c in (s or "").upper() if c.isascii() and c.isalnum())


def _valid_pair_code(code) -> bool:
    """12 characters from _PAIR_ALPHABET, as _new_pair_code makes them. Anything
    else (a hand edit, a cut-off line) never pairs and is replaced."""
    c = _clean_code(code)
    return len(c) == 12 and all(ch in _PAIR_ALPHABET for ch in c)


def _codes_match(text, code) -> bool:
    """Constant time. Case, spaces and dashes do not count, so a typed code
    works as well as the link. A malformed saved code never matches."""
    return _valid_pair_code(code) and secrets.compare_digest(_clean_code(text), _clean_code(code))


def _pair_code() -> str | None:
    """The code that pairs the bot while it has no owner: the saved one, or a
    new one saved now (a key file from before pairing existed, or an owner
    line lost later). None when the bot is paired or no code could be saved."""
    with _key_lock:
        if not _resolve_token() or _resolve_owner_chat_id() is not None:
            return None
        code = _read_all_keys(_ENV_FILE).get("TELEGRAM_PAIR_CODE")
        if not _valid_pair_code(code):
            code = _new_pair_code()
            _set_keys_in_file(_ENV_FILE, {"TELEGRAM_PAIR_CODE": code})
            if _read_all_keys(_ENV_FILE).get("TELEGRAM_PAIR_CODE") != code:
                return None
        return code


def _start_pairing(token: str) -> str | None:
    """Connect: save the token, forget the old owner and make a new code, all
    in one write. Returns the code to show, or None if it could not be saved."""
    code = _new_pair_code()
    with _key_lock:
        _set_keys_in_file(_ENV_FILE, {"TELEGRAM_BOT_TOKEN": token,
                                          "TELEGRAM_OWNER_CHAT_ID": "",
                                          "TELEGRAM_PAIR_CODE": code})
        keys = _read_all_keys(_ENV_FILE)
    if keys.get("TELEGRAM_BOT_TOKEN") == token and keys.get("TELEGRAM_PAIR_CODE") == code:
        return code
    return None


def _pair_if_code(chat_id: int, text) -> bool | None:
    """chat_id becomes the owner if `text` is the saved code: the owner is
    saved and the code deleted in one write. True paired, False not the code
    (or no code), None the file could not be written."""
    with _key_lock:
        code = _read_all_keys(_ENV_FILE).get("TELEGRAM_PAIR_CODE")
        if not code or not _codes_match(text, code):
            return False
        _set_keys_in_file(_ENV_FILE, {"TELEGRAM_OWNER_CHAT_ID": str(chat_id),
                                          "TELEGRAM_PAIR_CODE": ""})
        if _resolve_owner_chat_id() != chat_id:
            return None
    return True


_TG_MODELS_TTL = 60.0
_tg_models_cache: dict = {}
_tg_models_lock = threading.Lock()


def _get_models_for_provider(provider_id: str) -> list:
    """The models a provider offers right now, using the Settings catalog:
    live /models list (fixed + Other API) merged with custom non-default
    models, filtered by the user's saved selection, falling back to the
    provider's shipped view table when no live list is available. Returns
    [{id, display_name}, …]. Successful non-empty results are cached briefly
    (catalog itself caches 120 s); callers run this off the event loop via
    asyncio.to_thread. Long model ids are fine now: pickers use opaque short
    callback tokens (legacy callbacks validate lengths themselves)."""
    pid = str(provider_id or "").strip()
    if not pid:
        return []
    now = time.time()
    with _tg_models_lock:
        hit = _tg_models_cache.get(pid)
    if hit and now - hit[0] < _TG_MODELS_TTL:
        return [dict(m) for m in hit[1]]
    try:
        from WinGent.llm_provider import catalog as provider_catalog
        models = []
        try:
            models = provider_catalog.fetch_models(pid).get("models") or []
        except Exception:
            models = []
        if not models:
            try:
                models = provider_catalog.table_models(pid)
            except Exception:
                models = []
        models = provider_catalog.filter_models(pid, models)
        out, seen = [], set()
        for m in models:
            mid = str(m.get("id"))
            if not mid or mid in seen:
                continue
            seen.add(mid)
            out.append({"id": mid, "display_name": str(m.get("display_name") or mid)})
        if out:
            with _tg_models_lock:
                _tg_models_cache[pid] = (now, [dict(m) for m in out])
        return out
    except Exception:
        return []


async def _models_for_provider_async(provider_id: str) -> list:
    """Off the bot event loop: model listing may hit the provider's HTTP API."""
    return await asyncio.to_thread(_get_models_for_provider, provider_id)


def _clear_models_cache() -> None:
    with _tg_models_lock:
        _tg_models_cache.clear()


def _find_model(models: list, query) -> dict | None:
    """Resolve a model by exact id or exact display name (case-insensitive)."""
    q = str(query or "").strip()
    if not q:
        return None
    ql = q.casefold()
    for m in models or []:
        if str(m.get("id") or "").casefold() == ql:
            return m
    matches = [m for m in (models or [])
               if str(m.get("display_name") or "").casefold() == ql]
    if len(matches) == 1:
        return matches[0]
    return None


# ── redaction ────────────────────────────────────────────────────────────────

_BOT_TOKEN_RE = re.compile(r"bot\d+:[A-Za-z0-9_-]+")
_SECRET_KEY_HINTS = ("KEY", "TOKEN", "SECRET", "PASSWORD")
_PAIR_SAFE_KEYS = {"TELEGRAM_PAIR_CODE", "TELEGRAM_OWNER_CHAT_ID"}


def _scrub(text) -> str:
    """Remove the current bot token, every non-empty .env secret value and any
    bot<digits>:<token> pattern from text (errors, health, stderr, tracebacks,
    user-facing messages). Pair-code display is never touched."""
    s = str(text if text is not None else "")
    if not s:
        return s
    try:
        keys = _read_all_keys(_ENV_FILE)
    except Exception:
        keys = {}
    token = str(keys.get("TELEGRAM_BOT_TOKEN") or "")
    if token:
        s = s.replace(token, "<token>")
    for name, value in keys.items():
        if name in _PAIR_SAFE_KEYS:
            continue
        val = str(value or "")
        if len(val) < 6:
            continue
        upper = str(name).upper()
        if any(hint in upper for hint in _SECRET_KEY_HINTS):
            s = s.replace(val, "<secret>")
    return _BOT_TOKEN_RE.sub("<token>", s)


# ── UTF-16 helpers ───────────────────────────────────────────────────────────

def _utf16_len(text: str) -> int:
    """Length in UTF-16 code units — what Telegram's 4096/1024 caps count."""
    return len(str(text or "").encode("utf-16-le")) // 2


def _take_utf16(text: str, limit: int) -> str:
    """Longest prefix of `text` whose UTF-16 length is <= limit, never
    splitting a surrogate pair (it walks code points)."""
    if limit <= 0:
        return ""
    used = 0
    end = 0
    for i, ch in enumerate(str(text or "")):
        units = 2 if ord(ch) > 0xFFFF else 1
        if used + units > limit:
            break
        used += units
        end = i + 1
    return str(text or "")[:end]


def _truncate_utf16(text: str, limit: int) -> str:
    return _take_utf16(str(text or ""), limit)


def _utf16_chunks(text: str, limit: int = TG_CHUNK_UNITS) -> list:
    """Split plain text into chunks each <= limit UTF-16 code units."""
    rest = str(text if text is not None else "")
    if not rest:
        return []
    limit = max(2, int(limit))
    out = []
    while rest:
        piece = _take_utf16(rest, limit)
        if not piece:
            piece = rest[0]
        out.append(piece)
        rest = rest[len(piece):]
    return out


# ── restricted Telegram-safe Markdown → HTML renderer ────────────────────────
# Never reuse the UI's md_render: only b/i/s/code/pre/blockquote/a(http/https)
# are produced, every piece of source text is HTML-escaped, and link hrefs are
# allowed only for http/https. Source chunks are split by UTF-16 units BEFORE
# rendering, with fenced code blocks repaired at chunk boundaries.

_FENCE_START_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*(.*)$")
_FENCE_CLOSE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*$")

_INLINE_TOKEN_RE = re.compile(
    r"`(?P<code>[^`\n]+)`"
    r"|\*\*(?P<bold1>.+?)\*\*"
    r"|__(?P<bold2>.+?)__"
    r"|~~(?P<strike>.+?)~~"
    r"|\[(?P<label>[^\]\n]+)\]\((?P<url>[^)\s]+)\)"
    r"|(?<!\*)\*(?P<italic>[^*\n]+?)\*(?!\*)"
)


def _esc(text) -> str:
    return (str(text if text is not None else "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _esc_attr(text) -> str:
    return _esc(text).replace('"', "&quot;")


def _safe_href(url) -> bool:
    return bool(re.match(r"^https?://", str(url or "").strip(), re.IGNORECASE))


def _render_inline(text: str, depth: int = 0) -> str:
    text = str(text if text is not None else "")
    if depth > 3:
        return _esc(text)
    out = []
    pos = 0
    for m in _INLINE_TOKEN_RE.finditer(text):
        if m.start() > pos:
            out.append(_esc(text[pos:m.start()]))
        if m.group("code") is not None:
            out.append(f"<code>{_esc(m.group('code'))}</code>")
        elif m.group("bold1") is not None or m.group("bold2") is not None:
            inner = m.group("bold1") if m.group("bold1") is not None else m.group("bold2")
            out.append(f"<b>{_render_inline(inner, depth + 1)}</b>")
        elif m.group("strike") is not None:
            out.append(f"<s>{_render_inline(m.group('strike'), depth + 1)}</s>")
        elif m.group("italic") is not None:
            out.append(f"<i>{_render_inline(m.group('italic'), depth + 1)}</i>")
        elif m.group("label") is not None:
            label = m.group("label")
            url = m.group("url")
            if _safe_href(url):
                out.append(f'<a href="{_esc_attr(url.strip())}">'
                           f'{_render_inline(label, depth + 1)}</a>')
            else:
                out.append(_esc(label) + " (" + _esc(url) + ")")
        pos = m.end()
    if pos < len(text):
        out.append(_esc(text[pos:]))
    return "".join(out)


def _render_telegram_html(md: str) -> str:
    """Render markdown source to restricted Telegram HTML. All source text is
    escaped; only <b>, <i>, <s>, <code>, <pre>, <blockquote> and <a href>
    (http/https) are emitted."""
    text = str(md if md is not None else "")
    lines = text.split("\n")
    out = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()
        fm = _FENCE_START_RE.match(stripped)
        if fm and fm.group(1)[0] in "`~" and stripped.startswith(fm.group(1)):
            marker = fm.group(1)
            lang = (fm.group(2) or "").strip().split()[0] if (fm.group(2) or "").strip() else ""
            i += 1
            code_lines = []
            while i < n:
                cm = _FENCE_CLOSE_RE.match(lines[i].strip())
                if cm and cm.group(1)[0] == marker[0] and len(cm.group(1)) >= len(marker):
                    i += 1
                    break
                code_lines.append(lines[i])
                i += 1
            code = "\n".join(code_lines)
            cls = (f' class="language-{_esc_attr(lang)}"'
                   if lang and re.fullmatch(r"[A-Za-z0-9_+-]+", lang) else "")
            out.append(f"<pre><code{cls}>{_esc(code)}</code></pre>")
            continue
        if stripped.startswith(">"):
            quote = []
            while i < n and lines[i].strip().startswith(">"):
                q = lines[i].strip()[1:]
                if q.startswith(" "):
                    q = q[1:]
                quote.append(q)
                i += 1
            out.append("<blockquote>" + _render_inline("\n".join(quote)) + "</blockquote>")
            continue
        hm = re.match(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$", line)
        if hm:
            out.append(f"<b>{_render_inline(hm.group(1))}</b>")
            i += 1
            continue
        lm = re.match(r"^\s*([-*+]|\d+[.)])\s+(.*)$", line)
        if lm:
            marker = lm.group(1)
            bullet = "•" if marker in "-*+" else marker
            out.append(f"{_esc(bullet)} {_render_inline(lm.group(2))}")
            i += 1
            continue
        if re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", line):
            out.append("──────────")
            i += 1
            continue
        out.append(_render_inline(line))
        i += 1
    return "\n".join(out)


def _render_markdown_or_plain(chunk: str) -> str | None:
    """Rendered HTML if it fits Telegram's message cap, else None (caller sends
    the source chunk as plain text, which is <= TG_CHUNK_UNITS already)."""
    html = _render_telegram_html(chunk)
    if _utf16_len(html) > TG_MAX_MSG_UNITS:
        return None
    return html


def _html_plain(text: str) -> str:
    """Plain fallback for an HTML card: strip tags and unescape entities."""
    return html_lib.unescape(re.sub(r"<[^>]+>", "", str(text or "")))


def split_markdown_chunks(md: str, limit: int = TG_CHUNK_UNITS) -> list:
    """Split markdown SOURCE into chunks whose UTF-16 length is <= limit,
    repairing fenced code blocks across boundaries (close at end of chunk,
    reopen with language at start of next)."""
    text = str(md if md is not None else "")
    if not text:
        return [""]
    limit = max(64, int(limit))
    chunks = []
    cur = ""
    in_fence = False
    fence_marker = ""
    fence_info = ""

    def fence_open_prefix():
        return f"{fence_marker}{fence_info}\n" if in_fence else ""

    def fence_close_suffix():
        return f"\n{fence_marker}" if in_fence else ""

    def room_for_append():
        prefix = fence_open_prefix() if (in_fence and cur == "") else ""
        suffix = fence_close_suffix()
        return limit - _utf16_len(prefix) - _utf16_len(suffix) - _utf16_len(cur)

    def flush():
        nonlocal cur
        if cur != "":
            if in_fence:
                body = cur.rstrip("\n")
                cur = body + ("\n" if body else "") + fence_marker
            chunks.append(cur)
            cur = ""

    def append_content(piece):
        nonlocal cur
        while piece:
            if in_fence and cur == "":
                prefix = fence_open_prefix()
                if _utf16_len(prefix) >= limit:
                    prefix = ""
                cur = prefix
            room = room_for_append()
            if room <= 0:
                flush()
                continue
            take = _take_utf16(piece, room)
            if not take:
                flush()
                continue
            if len(take) < len(piece):
                nl = take.rfind("\n")
                if nl >= len(take) // 2:
                    take = take[: nl + 1]
                else:
                    sp = take.rfind(" ")
                    if sp >= len(take) // 2:
                        take = take[: sp + 1]
            cur += take
            piece = piece[len(take):]
            if piece:
                flush()

    for line in text.splitlines(keepends=True):
        if not in_fence:
            fm = _FENCE_START_RE.match(line.rstrip("\r\n"))
            if fm and fm.group(1)[0] in "`~":
                append_content(line)
                in_fence = True
                fence_marker = fm.group(1)
                info = (fm.group(2) or "").strip().split()
                fence_info = (" " + info[0]) if info else ""
                continue
            append_content(line)
        else:
            cm = _FENCE_CLOSE_RE.match(line.rstrip("\r\n"))
            if cm and cm.group(1)[0] == fence_marker[0] and len(cm.group(1)) >= len(fence_marker):
                if _utf16_len(line) > room_for_append():
                    flush()
                    saved = in_fence
                    in_fence = False
                    append_content(line)
                    in_fence = saved
                else:
                    cur += line
                in_fence = False
                fence_marker = ""
                fence_info = ""
            else:
                append_content(line)
    if cur != "":
        flush()
    return chunks or [""]


# ── persisted Telegram selection ─────────────────────────────────────────────
# WinGent_data/telegram_state.json (computed at call time), atomic write,
# {version, chats: {chat_id: {provider, model, model_display}}}. This never
# touches the desktop's selected_models.json / settings.json.

_STATE_VERSION = 1
_persist_lock = threading.RLock()


def _state_file() -> Path:
    return data_root() / "telegram_state.json"


def _read_persisted_chats() -> dict:
    try:
        raw = json.loads(_state_file().read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(raw, dict) or not isinstance(raw.get("chats"), dict):
        return {}
    out = {}
    for cid, rec in raw["chats"].items():
        if not isinstance(rec, dict):
            continue
        try:
            chat_id = int(cid)
        except (TypeError, ValueError):
            continue
        provider = str(rec.get("provider") or "").strip()
        model = str(rec.get("model") or "").strip()
        if provider and model:
            out[chat_id] = {
                "provider": provider,
                "model": model,
                "model_display": str(rec.get("model_display") or model),
            }
    return out


def _write_persisted_chats(chats: dict) -> None:
    path = _state_file()
    doc = {
        "version": _STATE_VERSION,
        "chats": {
            str(cid): {
                "provider": str(rec.get("provider") or ""),
                "model": str(rec.get("model") or ""),
                "model_display": str(rec.get("model_display") or rec.get("model") or ""),
            }
            for cid, rec in (chats or {}).items()
            if isinstance(rec, dict) and rec.get("provider") and rec.get("model")
        },
    }
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        logger.warning("could not save Telegram state")
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:
            pass


def _delete_state_file() -> None:
    try:
        path = _state_file()
        if path.exists():
            path.unlink()
    except Exception:
        pass


def _persisted_selection(chat_id: int) -> dict:
    with _persist_lock:
        return dict(_read_persisted_chats().get(int(chat_id)) or {})


def _persist_selection(chat_id: int, provider: str, model: str,
                       model_display: str = "") -> None:
    if not provider or not model:
        return
    with _persist_lock:
        chats = _read_persisted_chats()
        chats[int(chat_id)] = {
            "provider": str(provider),
            "model": str(model),
            "model_display": str(model_display or model),
        }
        _write_persisted_chats(chats)


def _clear_persisted_selection(chat_id: int) -> None:
    with _persist_lock:
        chats = _read_persisted_chats()
        if int(chat_id) in chats:
            chats.pop(int(chat_id), None)
            if chats:
                _write_persisted_chats(chats)
            else:
                _delete_state_file()


def _clear_persisted_state() -> None:
    with _persist_lock:
        _delete_state_file()


# ── opaque callback tokens (bounded TTL snapshot map) ────────────────────────

_CALLBACK_TTL = 600.0
_CALLBACK_MAX = 256
_CALLBACK_DATA_PREFIX = "pick:"
_callback_lock = threading.RLock()
_callback_snapshots: dict = {}


def _prune_callbacks(now=None) -> None:
    now = time.time() if now is None else now
    expired = [t for t, s in _callback_snapshots.items()
               if now - float(s.get("created", 0.0)) > _CALLBACK_TTL]
    for token in expired:
        _callback_snapshots.pop(token, None)
    while len(_callback_snapshots) > _CALLBACK_MAX:
        oldest = min(_callback_snapshots,
                     key=lambda t: float(_callback_snapshots[t].get("created", 0.0)))
        _callback_snapshots.pop(oldest, None)


def _store_callback(chat_id: int, payload: dict) -> str:
    payload = dict(payload)
    payload["chat_id"] = int(chat_id)
    payload["created"] = time.time()
    with _callback_lock:
        _prune_callbacks()
        token = secrets.token_urlsafe(9)
        while token in _callback_snapshots:
            token = secrets.token_urlsafe(9)
        _callback_snapshots[token] = payload
        return token


def _callback_data(chat_id: int, payload: dict) -> str:
    """Opaque callback_data (<= 64 UTF-8 bytes) for a snapshotted action."""
    data = _CALLBACK_DATA_PREFIX + _store_callback(chat_id, payload)
    return data.encode("utf-8")[:64].decode("utf-8", "ignore")


def _take_callback(data: str, chat_id: int, consume: bool = False) -> dict | None:
    data = str(data or "")
    if not data.startswith(_CALLBACK_DATA_PREFIX):
        return None
    token = data[len(_CALLBACK_DATA_PREFIX):]
    now = time.time()
    with _callback_lock:
        _prune_callbacks(now)
        snap = _callback_snapshots.get(token)
        if not snap:
            return None
        if int(snap.get("chat_id", -1)) != int(chat_id):
            return None
        if now - float(snap.get("created", 0.0)) > _CALLBACK_TTL:
            _callback_snapshots.pop(token, None)
            return None
        if consume:
            _callback_snapshots.pop(token, None)
        return dict(snap)


def _clear_callback_snapshots() -> None:
    with _callback_lock:
        _callback_snapshots.clear()


def _paged_markup(chat_id: int, items: list, page: int, page_payload: dict,
                  item_payload_fn, label_fn) -> tuple:
    """Inline keyboard with PAGE_SIZE items and prev/next navigation using
    opaque callback tokens. Returns (InlineKeyboardMarkup, page, total_pages)."""
    items = list(items or [])
    total = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
    try:
        page = max(0, min(int(page), total - 1))
    except (TypeError, ValueError):
        page = 0
    start = page * PAGE_SIZE
    rows = []
    for item in items[start:start + PAGE_SIZE]:
        rows.append([InlineKeyboardButton(
            label_fn(item),
            callback_data=_callback_data(chat_id, item_payload_fn(item)))])
    nav = []
    if page > 0:
        payload = dict(page_payload)
        payload["page"] = page - 1
        nav.append(InlineKeyboardButton(
            "◀ Prev", callback_data=_callback_data(chat_id, payload)))
    if page < total - 1:
        payload = dict(page_payload)
        payload["page"] = page + 1
        nav.append(InlineKeyboardButton(
            "Next ▶", callback_data=_callback_data(chat_id, payload)))
    if nav:
        rows.append(nav)
    return InlineKeyboardMarkup(rows), page, total


# ── runtime health + bot lifecycle state ─────────────────────────────────────

_health_lock = threading.RLock()
_lifecycle_lock = threading.RLock()
_operation_lock = threading.RLock()
_runtime: dict | None = None
_BOT_EPOCH = 0
_restarting_flag = False
_last_recordings: dict = {}     # chat_id -> safe recording ref {folder, file}


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _new_runtime(token: str, epoch: int) -> dict:
    return {
        "token": token,
        "epoch": epoch,
        "generation": epoch,
        "stop_event": threading.Event(),
        "loop": None,
        "async_stop": None,
        "app": None,
        "thread": None,
        "state": "starting",
        "initialized": False,
        "polling": False,
        "stopping": False,
        "bot_username": "",
        "started_at": _now_iso(),
        "last_ok": None,
        "last_error": "",
        "last_error_at": None,
        "last_update_at": None,
    }


def _health_set(runtime=None, **fields) -> None:
    rt = runtime if runtime is not None else _runtime
    if rt is None:
        return
    if "last_error" in fields:
        fields["last_error"] = _scrub(fields.get("last_error") or "")
    with _health_lock:
        rt.update(fields)


def _health_error(runtime, message, state=None) -> None:
    fields = {"last_error": _scrub(message or ""), "last_error_at": _now_iso()}
    if state:
        fields["state"] = state
        if state != "polling":
            fields["polling"] = False
    _health_set(runtime, **fields)


def _touch_ok() -> None:
    """TypeHandler: an update arrived from Telegram."""
    rt = _runtime
    if rt is None:
        return
    now = _now_iso()
    with _health_lock:
        rt["last_update_at"] = now
        rt["last_ok"] = now


def set_restarting(flag: bool) -> None:
    global _restarting_flag
    with _health_lock:
        _restarting_flag = bool(flag)


def get_health() -> dict:
    """Truthful connection health snapshot (token never included)."""
    with _health_lock:
        rt = _runtime
        restarting = _restarting_flag
        if rt is None:
            return {
                "state": "starting" if restarting else "stopped",
                "initialized": False,
                "polling": False,
                "stopping": False,
                "bot_username": "",
                "started_at": None,
                "last_ok": None,
                "last_error": "",
                "last_error_at": None,
                "last_update_at": None,
            }
        state = str(rt.get("state") or "stopped")
        if restarting and state not in ("stopping",):
            state = "starting"
        return {
            "state": state,
            "initialized": bool(rt.get("initialized")),
            "polling": bool(rt.get("polling")),
            "stopping": bool(rt.get("stopping")),
            "bot_username": str(rt.get("bot_username") or ""),
            "started_at": rt.get("started_at"),
            "last_ok": rt.get("last_ok"),
            "last_error": _scrub(rt.get("last_error") or ""),
            "last_error_at": rt.get("last_error_at"),
            "last_update_at": rt.get("last_update_at"),
        }


def _runtime_for_loop(loop=None):
    try:
        loop = loop or asyncio.get_running_loop()
    except RuntimeError:
        return None
    rt = _runtime
    if rt is not None and rt.get("loop") is loop:
        return rt
    return None


def _guard_config_ok(runtime=None) -> bool:
    """A send is allowed only while the configured token still exists and (when
    a runtime is known) matches the runtime's token, generation and stop state."""
    configured = _resolve_token()
    if not configured:
        return False
    if runtime is not None:
        if runtime.get("token") != configured:
            return False
        if runtime.get("epoch") != _BOT_EPOCH:
            return False
        stop_event = runtime.get("stop_event")
        if stop_event is not None and stop_event.is_set():
            return False
    return True


def _send_guard_ok(chat_id, runtime=None, require_owner: bool = True) -> bool:
    if not _guard_config_ok(runtime):
        return False
    if require_owner and not _is_owner_chat(int(chat_id)):
        return False
    return True


# ── outbound send helpers (central guard + per-chat serialization) ───────────

_send_locks: dict = {}
_send_locks_guard = threading.Lock()


def _chat_send_lock(loop, chat_id):
    key = (id(loop), int(chat_id))
    with _send_locks_guard:
        lock = _send_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        with _send_locks_guard:
            lock = _send_locks.setdefault(key, lock)
    return lock


async def _raw_send_text_async(bot, chat_id, text, *, parse_mode=None, fallback_text=None,
                               reply_markup=None, runtime=None, require_owner=True):
    """Send one message (no lock acquisition; callers hold the chat lock).
    Link previews are always disabled, HTML failures retry as plain text, and
    over-long text is chunked by UTF-16 units."""
    if not _send_guard_ok(chat_id, runtime, require_owner):
        return None
    text = str(text if text is not None else "")
    if _utf16_len(text) > TG_MAX_MSG_UNITS:
        plain = fallback_text if fallback_text is not None else _html_plain(text)
        for piece in _utf16_chunks(plain, TG_CHUNK_UNITS):
            await _raw_send_text_async(bot, chat_id, piece, parse_mode=None,
                                       fallback_text=None, reply_markup=None,
                                       runtime=runtime, require_owner=require_owner)
        return None
    kwargs = {
        "chat_id": chat_id,
        "text": text,
        "link_preview_options": LinkPreviewOptions(is_disabled=True),
    }
    if parse_mode:
        kwargs["parse_mode"] = parse_mode
    if reply_markup is not None:
        kwargs["reply_markup"] = reply_markup
    try:
        return await bot.send_message(**kwargs)
    except BadRequest as e:
        msg = _scrub(str(e)).lower()
        if parse_mode and ("parse" in msg or "entit" in msg or "can't find end" in msg):
            plain = fallback_text if fallback_text is not None else _html_plain(text)
            kwargs.pop("parse_mode", None)
            kwargs["text"] = plain
            try:
                return await bot.send_message(**kwargs)
            except Exception as e2:
                logger.warning("send_message plain fallback failed: %s", _scrub(e2))
                return None
        logger.warning("send_message failed: %s", _scrub(e))
        return None
    except Exception as e:
        logger.warning("send_message failed: %s", _scrub(e))
        return None


async def _send_text_async(bot, chat_id, text, *, parse_mode=None, fallback_text=None,
                           reply_markup=None, runtime=None, require_owner=True,
                           loop=None):
    if loop is None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return None
    if runtime is None:
        runtime = _runtime_for_loop(loop)
    lock = _chat_send_lock(loop, chat_id)
    async with lock:
        return await _raw_send_text_async(
            bot, chat_id, text, parse_mode=parse_mode, fallback_text=fallback_text,
            reply_markup=reply_markup, runtime=runtime, require_owner=require_owner)


def _send_chat(bot, chat_id, text, loop, wait=False, timeout=5.0, *, parse_mode=None,
               fallback_text=None, reply_markup=None, runtime=None):
    """Schedule a bot.send_message on the asyncio loop from a worker thread.
    Central guard (owner/token/epoch), LinkPreviewOptions disabled, HTML parse
    fallback and UTF-16 chunking all live in _raw_send_text_async. When
    wait=True the calling thread waits up to `timeout` seconds."""
    try:
        if loop is None:
            logger.warning("send_message to chat %s skipped: no event loop", chat_id)
            return
        rt = runtime if runtime is not None else _runtime_for_loop(loop)
        fut = asyncio.run_coroutine_threadsafe(
            _send_text_async(bot, chat_id, text, parse_mode=parse_mode,
                             fallback_text=fallback_text, reply_markup=reply_markup,
                             runtime=rt, loop=loop),
            loop,
        )
        if wait:
            try:
                fut.result(timeout=timeout)
            except Exception:
                try:
                    fut.cancel()
                except Exception:
                    pass
                logger.warning("send_message to chat %s did not confirm within %ss",
                               chat_id, timeout)
    except Exception:
        logger.warning("Failed to schedule send_message to chat %s", chat_id)


async def _edit_text_async(bot, chat_id, message_id, text, *, parse_mode=None,
                           fallback_text=None, reply_markup=None, runtime=None,
                           require_owner=True):
    loop = asyncio.get_running_loop()
    if runtime is None:
        runtime = _runtime_for_loop(loop)
    if not _send_guard_ok(chat_id, runtime, require_owner):
        return None
    lock = _chat_send_lock(loop, chat_id)
    async with lock:
        kwargs = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": str(text if text is not None else ""),
            "link_preview_options": LinkPreviewOptions(is_disabled=True),
        }
        if parse_mode:
            kwargs["parse_mode"] = parse_mode
        if reply_markup is not None:
            kwargs["reply_markup"] = reply_markup
        try:
            return await bot.edit_message_text(**kwargs)
        except BadRequest as e:
            msg = _scrub(str(e)).lower()
            if "message is not modified" in msg:
                return None
            if parse_mode and ("parse" in msg or "entit" in msg or "can't find end" in msg):
                plain = fallback_text if fallback_text is not None else _html_plain(text)
                kwargs.pop("parse_mode", None)
                kwargs["text"] = plain
                try:
                    return await bot.edit_message_text(**kwargs)
                except Exception as e2:
                    if "message is not modified" in _scrub(str(e2)).lower():
                        return None
                    logger.warning("edit_message_text fallback failed: %s", _scrub(e2))
                    return None
            logger.warning("edit_message_text failed: %s", _scrub(e))
            return None
        except Exception as e:
            logger.warning("edit_message_text failed: %s", _scrub(e))
            return None


def _fit_caption(text: str) -> tuple:
    """(escaped HTML caption, plain caption) <= TG_CAPTION_UNITS UTF-16 units,
    with path-looking fragments stripped (captions never carry local paths)."""
    plain = str(text if text is not None else "").strip() or "Task recording"
    plain = re.sub(r"(?:[A-Za-z]:\\[^\s]+|\\\\[^\s]+|/(?:[^\s/]+/)+[^\s]*)", "", plain)
    plain = re.sub(r"\s{2,}", " ", plain).strip() or "Task recording"
    while plain:
        html = _esc(plain)
        if _utf16_len(html) <= TG_CAPTION_UNITS:
            return html, plain
        plain = _take_utf16(plain, max(1, _utf16_len(plain) - 4)).rstrip()
    return "", ""


async def _send_chunk_locked(bot, chat_id, source, runtime):
    html_body = _render_markdown_or_plain(source)
    if html_body is not None:
        await _raw_send_text_async(bot, chat_id, html_body, parse_mode="HTML",
                                   fallback_text=source, runtime=runtime)
    else:
        await _raw_send_text_async(bot, chat_id, source, parse_mode=None,
                                   runtime=runtime)


async def _send_answer_async(bot, chat_id, md_text, header_html="", header_plain="",
                             runtime=None, loop=None):
    """Deliver a task's final answer (or error/waiting text): structured header
    card plus the FULL markdown body, UTF-16-chunked source rendered through the
    restricted HTML renderer with plain fallback. More than MAX_ANSWER_CHUNKS
    chunks are attached as answer.md (caption <= 1024 UTF-16, escaped, no
    paths). All outbound messages hold the per-chat lock for the whole answer so
    scratchpad/video messages cannot interleave between its chunks."""
    if loop is None:
        loop = asyncio.get_running_loop()
    if runtime is None:
        runtime = _runtime_for_loop(loop)
    md_text = str(md_text if md_text is not None else "")
    header_html = str(header_html or "")
    header_plain = str(header_plain or "")
    lock = _chat_send_lock(loop, chat_id)
    async with lock:
        if not _send_guard_ok(chat_id, runtime):
            return False
        chunks = split_markdown_chunks(md_text, TG_CHUNK_UNITS) if md_text.strip() else []
        if len(chunks) > MAX_ANSWER_CHUNKS:
            if header_html:
                await _raw_send_text_async(bot, chat_id, header_html, parse_mode="HTML",
                                           fallback_text=header_plain, runtime=runtime)
            caption_plain = (header_plain + "\n\nFull answer attached as answer.md.").strip()
            caption_html, caption_plain = _fit_caption(caption_plain)
            doc_bytes = md_text.encode("utf-8", errors="replace")
            sent = False
            try:
                await bot.send_document(
                    chat_id=chat_id, document=io.BytesIO(doc_bytes),
                    filename="answer.md", caption=caption_html, parse_mode="HTML")
                sent = True
            except BadRequest as e:
                if "parse" in _scrub(str(e)).lower() or "entit" in _scrub(str(e)).lower():
                    try:
                        await bot.send_document(
                            chat_id=chat_id, document=io.BytesIO(doc_bytes),
                            filename="answer.md", caption=caption_plain)
                        sent = True
                    except Exception as e2:
                        logger.warning("answer.md document fallback failed: %s", _scrub(e2))
                else:
                    logger.warning("answer.md document send failed: %s", _scrub(e))
            except Exception as e:
                logger.warning("answer.md document send failed: %s", _scrub(e))
            if not sent:
                # Last resort: deliver every chunk as plain messages.
                for source in chunks:
                    await _send_chunk_locked(bot, chat_id, source, runtime)
            return True
        if not chunks:
            if header_html:
                await _raw_send_text_async(bot, chat_id, header_html, parse_mode="HTML",
                                           fallback_text=header_plain, runtime=runtime)
            return True
        for i, source in enumerate(chunks):
            html_body = _render_markdown_or_plain(source)
            if i == 0 and header_html:
                if html_body is not None and _utf16_len(header_html + "\n\n" + html_body) <= TG_MAX_MSG_UNITS:
                    plain = ((header_plain + "\n\n") if header_plain else "") + source
                    await _raw_send_text_async(
                        bot, chat_id, header_html + "\n\n" + html_body,
                        parse_mode="HTML", fallback_text=plain, runtime=runtime)
                else:
                    await _raw_send_text_async(
                        bot, chat_id, header_html, parse_mode="HTML",
                        fallback_text=header_plain, runtime=runtime)
                    await _send_chunk_locked(bot, chat_id, source, runtime)
            else:
                await _send_chunk_locked(bot, chat_id, source, runtime)
        return True


def _send_answer_sync(bot, chat_id, loop, md_text, header_html="", header_plain="",
                      runtime=None, timeout=90.0):
    try:
        if loop is None:
            return False
        rt = runtime if runtime is not None else _runtime_for_loop(loop)
        fut = asyncio.run_coroutine_threadsafe(
            _send_answer_async(bot, chat_id, md_text, header_html, header_plain,
                               runtime=rt, loop=loop),
            loop,
        )
        try:
            return bool(fut.result(timeout=timeout))
        except Exception:
            try:
                fut.cancel()
            except Exception:
                pass
            logger.warning("answer delivery to chat %s did not finish within %ss",
                           chat_id, timeout)
            return False
    except Exception:
        logger.warning("Failed to schedule answer delivery to chat %s", chat_id)
        return False


# ── recording path validation + video delivery ───────────────────────────────

_RECORDINGS_ROOT_NAME = "recordings"
_RECORDING_NAMES = ("screen_1080p.mp4", "screen.mp4")
_SAFE_FOLDER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _is_link_like(path) -> bool:
    """True for a symlink / Windows reparse point (or when lstat fails)."""
    try:
        p = str(path)
        if os.path.islink(p):
            return True
        st = os.lstat(p)
        attrs = getattr(st, "st_file_attributes", 0)
        reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        if attrs & reparse:
            return True
    except OSError:
        return True
    return False


def _validate_recording(folder=None, video_path=None):
    """Validate a recorder output and return (safe_ref, reason).

    safe_ref = {"folder": name, "file": name}; reason is None, "invalid" or
    "too_large". Accepts only paths resolving under data_root()/recordings with
    a safe folder name, screen.mp4 / screen_1080p.mp4, a regular non-empty
    non-symlink file, and <= 50 MB (Telegram Bot API cap)."""
    try:
        root = data_root() / _RECORDINGS_ROOT_NAME
        if not root.is_dir() or _is_link_like(root):
            return None, "invalid"
        root = root.resolve()
        folder_name = None
        file_name = None
        folder_path = None
        if folder is not None:
            fp = Path(folder)
            if ".." in fp.parts:
                return None, "invalid"
            folder_name = fp.name
            if not folder_name:
                return None, "invalid"
            if fp.is_absolute():
                try:
                    if fp.resolve().parent != root and fp.resolve() != root:
                        return None, "invalid"
                except Exception:
                    return None, "invalid"
            folder_path = fp
        if video_path is not None:
            vp = Path(video_path)
            if ".." in vp.parts:
                return None, "invalid"
            if file_name is None:
                file_name = vp.name
            if file_name not in _RECORDING_NAMES:
                return None, "invalid"
            if folder_name is None:
                folder_name = vp.parent.name
                if not folder_name:
                    return None, "invalid"
            if folder_path is None:
                folder_path = vp.parent
            if vp.is_absolute():
                try:
                    if vp.resolve().parent != (root / folder_name):
                        return None, "invalid"
                except Exception:
                    return None, "invalid"
        if not folder_name or not _SAFE_FOLDER_RE.match(folder_name):
            return None, "invalid"
        folder_dir = root / folder_name
        if _is_link_like(folder_dir) or not folder_dir.is_dir():
            return None, "invalid"
        candidates = [file_name] if file_name else list(_RECORDING_NAMES)
        chosen = None
        chosen_size = 0
        for name in candidates:
            if name not in _RECORDING_NAMES:
                continue
            p = folder_dir / name
            if _is_link_like(p):
                return None, "invalid"
            try:
                if not p.is_file():
                    continue
                st = p.stat()
            except OSError:
                continue
            if st.st_size <= 0:
                continue
            chosen, chosen_size = p, int(st.st_size)
            break
        if chosen is None:
            return None, "invalid"
        resolved = chosen.resolve()
        if resolved.parent != folder_dir.resolve() or resolved.parent.parent != root:
            return None, "invalid"
        if _is_link_like(chosen):
            return None, "invalid"
        if chosen_size > MAX_VIDEO_BYTES:
            return None, "too_large"
        return {"folder": folder_name, "file": chosen.name}, None
    except Exception:
        return None, "invalid"


def _resolve_recording_ref(ref) -> tuple:
    """Re-validate a stored safe ref under data_root()/recordings. Returns
    (Path, reason): reason None, "invalid", "too_large" or "not_found"."""
    try:
        if not isinstance(ref, dict):
            return None, "invalid"
        folder_name = str(ref.get("folder") or "")
        file_name = str(ref.get("file") or "")
        if not _SAFE_FOLDER_RE.match(folder_name) or file_name not in _RECORDING_NAMES:
            return None, "invalid"
        root = data_root() / _RECORDINGS_ROOT_NAME
        if not root.is_dir() or _is_link_like(root):
            return None, "not_found"
        root = root.resolve()
        folder_dir = root / folder_name
        if _is_link_like(folder_dir) or not folder_dir.is_dir():
            return None, "not_found"
        path = folder_dir / file_name
        if _is_link_like(path) or not path.is_file():
            return None, "not_found"
        st = path.stat()
        if st.st_size <= 0:
            return None, "not_found"
        if st.st_size > MAX_VIDEO_BYTES:
            return None, "too_large"
        resolved = path.resolve()
        if resolved.parent != folder_dir.resolve() or resolved.parent.parent != root:
            return None, "invalid"
        return path, None
    except Exception:
        return None, "invalid"


async def _deliver_recording_async(chat_id, ref, bot, runtime=None, caption_hint="",
                                   loop=None):
    """Send a recording as a video (fallback document, then friendly notice).
    Never raises. Guarded by owner/token/epoch and serialized per chat so it
    cannot interleave with answer chunks."""
    try:
        if loop is None:
            loop = asyncio.get_running_loop()
        if runtime is None:
            runtime = _runtime_for_loop(loop)
        path, reason = _resolve_recording_ref(ref)
        if path is None:
            if reason == "too_large":
                await _send_text_async(
                    bot, chat_id,
                    "⚠️ This task recording is larger than Telegram's 50 MB limit, "
                    "so it can't be sent here.", runtime=runtime, loop=loop)
            return False
        lock = _chat_send_lock(loop, chat_id)
        async with lock:
            if not _send_guard_ok(chat_id, runtime):
                return False
            caption_html, caption_plain = _fit_caption(caption_hint or "🎥 Task recording")
            try:
                await bot.send_video(chat_id=chat_id, video=Path(path),
                                     caption=caption_html, parse_mode="HTML",
                                     supports_streaming=True)
                return True
            except BadRequest as e:
                msg = _scrub(str(e)).lower()
                if "parse" in msg or "entit" in msg:
                    try:
                        await bot.send_video(chat_id=chat_id, video=Path(path),
                                             caption=caption_plain, supports_streaming=True)
                        return True
                    except Exception as e2:
                        logger.warning("send_video plain fallback failed: %s", _scrub(e2))
                else:
                    logger.warning("send_video failed, trying document: %s", _scrub(e))
            except Exception as e:
                logger.warning("send_video failed, trying document: %s", _scrub(e))
            try:
                await bot.send_document(chat_id=chat_id, document=Path(path),
                                        caption=caption_html, parse_mode="HTML")
                return True
            except BadRequest as e:
                if "parse" in _scrub(str(e)).lower() or "entit" in _scrub(str(e)).lower():
                    try:
                        await bot.send_document(chat_id=chat_id, document=Path(path),
                                                caption=caption_plain)
                        return True
                    except Exception as e2:
                        logger.warning("send_document fallback failed: %s", _scrub(e2))
                else:
                    logger.warning("send_document fallback failed: %s", _scrub(e))
            except Exception as e:
                logger.warning("send_document fallback failed: %s", _scrub(e))
            await _raw_send_text_async(
                bot, chat_id,
                "⚠️ Could not send the task recording to Telegram. "
                "It is saved on the computer.", runtime=runtime)
            return False
    except Exception as e:
        logger.warning("recording delivery failed: %s", _scrub(e))
        return False


def _enqueue_recording_delivery(chat_id, ref, bot, loop, runtime, caption_hint=""):
    """Spawn delivery on the bot loop without blocking the recorder thread."""
    try:
        if loop is None or loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(
            _deliver_recording_async(chat_id, ref, bot, runtime=runtime,
                                     caption_hint=caption_hint, loop=loop),
            loop)
    except Exception:
        logger.warning("could not schedule recording delivery", exc_info=False)


def _enqueue_notice(chat_id, text, bot, loop, runtime):
    try:
        if loop is None or loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(
            _send_text_async(bot, chat_id, text, runtime=runtime, loop=loop), loop)
    except Exception:
        pass


# ── per-chat state ───────────────────────────────────────────────────────────

# chat_id → {
#   "phase":            "idle" | "pick_provider" | "pick_model" | "ready" | "running",
#   "provider":         str | None,
#   "model":            str | None,
#   "model_display":    str | None,
#   "queue":            list[str],  # tasks waiting to run, FIFO
#   "pending":          dict[str, str],  # pending_id → task awaiting Yes/No
#   "pending_counter":  int,         # monotonic id source for pending + pending_continue
#   "history":          dict | None,  # the app chat to go on with: {"session_id",
#                                     # "task", "done_message"}; the memory itself
#                                     # is that saved chat
#   "pending_continue": dict[str, str],  # pending_id → task awaiting Continue/Fresh
# }
_chat_state: dict = {}

# Guards mutations that read+modify state across threads (queue drain races
# between _run_agent's finally and the callback handler tapping "Yes").
_state_lock = threading.Lock()

# When the bot came online. A message older than this waited on Telegram's
# servers while the app was closed: it can still pair, but it is never
# answered with the "not paired" line.
_online_since = None
# Chats already told that the bot is not paired, so a flood gets one reply.
_told_not_paired: set = set()
_told_lock = threading.Lock()


def _state(chat_id: int) -> dict:
    return _chat_state.setdefault(chat_id, {"phase": "idle"})


def clear_runtime_state(clear_persisted: bool = True) -> None:
    """Wipe in-memory chats, last recordings, callback snapshots, model cache,
    bot greeting flags and (by default) the persisted selection file. Used by
    Disconnect, /api/reset and a fresh pairing."""
    global _online_since
    with _state_lock:
        _chat_state.clear()
        _last_recordings.clear()
    with _told_lock:
        _told_not_paired.clear()
    _online_since = None
    _clear_callback_snapshots()
    _clear_models_cache()
    if clear_persisted:
        _clear_persisted_state()


def _update_bot(update):
    try:
        bot = update.get_bot()
        if bot is not None:
            return bot
    except Exception:
        pass
    msg = getattr(update, "message", None)
    if msg is not None:
        try:
            return msg.get_bot()
        except Exception:
            pass
    return None


def _owner_chat(update) -> int | None:
    """Owner-gated chat id for commands (None for non-owners/missing chat)."""
    chat = getattr(update, "effective_chat", None)
    if chat is None:
        msg = getattr(update, "message", None)
        chat = getattr(msg, "chat", None) if msg is not None else None
    if chat is None:
        return None
    try:
        chat_id = int(chat.id)
    except Exception:
        return None
    if not _is_owner_chat(chat_id):
        return None
    return chat_id


def _runtime_for_app(application):
    rt = _runtime
    if rt is not None and rt.get("app") is application:
        return rt
    return _runtime_for_loop()


def _stop_app_run() -> dict:
    """Call ui/service.stop_active_run in a worker thread; never raises."""
    try:
        from WinGent.ui import service as app_service
        res = app_service.stop_active_run()
        if isinstance(res, dict):
            return res
    except Exception:
        logger.warning("stop_active_run failed", exc_info=False)
    return {"status": "no_agent_running"}


def _read_app_last_selection() -> dict:
    """The desktop app's last-used provider/model (read_settings), if loaded."""
    try:
        from WinGent.ui import service as app_service
        data = app_service.read_settings() or {}
        if isinstance(data, dict) and (data.get("provider") or data.get("model")):
            return {"provider": str(data.get("provider") or ""),
                    "model": str(data.get("model") or "")}
    except Exception:
        pass
    return {}


def _maybe_run_next_queued(chat_id: int, bot, loop) -> None:
    """If this chat is ready and has a queued task, pop the next one and
    start it. Threadsafe — called from both _run_agent's finally (worker
    thread) and the q+ callback (asyncio loop)."""
    if not _is_owner_chat(chat_id):
        return  # disconnected since the task was queued: nobody is obeyed
    with _state_lock:
        state = _chat_state.get(chat_id)
        if not state:
            return
        if state.get("phase") != "ready":
            return
        queue = state.get("queue") or []
        if not queue:
            return
        provider = state.get("provider")
        model = state.get("model")
        if not provider or not model:
            return
        next_task = queue.pop(0)
        display = state.get("model_display") or model
        # Tasks queued mid-run are follow-ups: auto-continue the session that
        # just finished (its memory was captured before this drain ran).
        history = state.get("history")
        state["phase"] = "running"

    provider_name = _provider_display_name(provider)
    runtime = _runtime_for_loop(loop)
    _send_chat(
        bot,
        chat_id,
        f"📝 Running queued task: {next_task[:200]}  ({provider_name} · {display})",
        loop,
    )
    threading.Thread(
        target=_run_agent,
        args=(next_task, provider, model, chat_id, bot, loop, history, state, runtime),
        daemon=True,
        name=f"telegram-agent-{chat_id}-queued",
    ).start()


# ── Telegram handlers ────────────────────────────────────────────────────────

_NEW_CHAT_PREFIX = re.compile(
    r"^\s*(?:please\s+)?(?:(?:start|open|create|make)\s+)?(?:(?:a|an|ek)\s+)?"
    r"(?:new|fresh|naya|naye|nayi|नया|नए|नई)\s*(?:chat|conversation|session|चैट)"
    r"(?:\s*(?:me|mein|mai)\b|\s*में)?\s*[:,:\-]?\s*",
    re.IGNORECASE,
)


def _parse_new_chat_task(text):
    """(wants_new_chat, task): 'new chat me open notepad' / 'naya chat: ...' /
    'fresh conversation, ...' asks for a new chat and runs the remaining text
    as its task. Plain text is returned unchanged."""
    raw = str(text or "").strip()
    m = _NEW_CHAT_PREFIX.match(raw)
    if not m:
        return False, raw
    rest = raw[m.end():].strip()
    rest = re.sub(r"^(?:and|aur|then|phir)\s+", "", rest, flags=re.IGNORECASE).strip()
    return True, rest


def _build_online_text(providers: list) -> str:
    now_str = datetime.datetime.now().strftime("%H:%M:%S")
    if providers:
        provider_line = ", ".join(str(p.get("name") or p.get("id")) for p in providers)
        return f"🟢 WinGent online at {now_str}\nProviders: {provider_line}"
    return f"🟢 WinGent online at {now_str}\nProviders: (none configured)"


def _selection_summary(providers: list, provider_id, model_display) -> tuple:
    """(html, plain) for the current Telegram selection (human provider name)."""
    pid = str(provider_id or "").strip()
    display = str(model_display or "").strip()
    if pid and display:
        name = _provider_display_name(pid, providers)
        return (f"<b>Provider:</b> {_esc(name)}\n<b>Model:</b> {_esc(display)}",
                f"Provider: {name}\nModel: {display}")
    if pid:
        name = _provider_display_name(pid, providers)
        return (f"<b>Provider:</b> {_esc(name)}\n<b>Model:</b> not set",
                f"Provider: {name}\nModel: not set")
    return "<b>Selection:</b> not set", "Selection: not set"


def _provider_picker_view(chat_id: int, providers: list, page: int = 0) -> tuple:
    """(html, plain, markup, page, total_pages) for the provider picker."""
    online_html = _esc(_build_online_text(providers))
    plain_preview = _build_online_text(providers)
    if not providers:
        html = (f"{online_html}\n\n⚠️ <b>No provider API keys found.</b>\n"
                "Add a provider key in WinGent Settings (or .env) and try again.")
        plain = (f"{plain_preview}\n\n⚠️ No provider API keys found. "
                 "Add a provider key in WinGent Settings (or .env) and try again.")
        return html, plain, None, 0, 1
    markup, page, total = _paged_markup(
        chat_id, providers, page,
        {"action": "provider_page"},
        lambda p: {"action": "provider", "provider": p["id"], "page": page},
        lambda p: str(p.get("name") or p["id"]),
    )
    page_note = f" (page {page + 1}/{total})" if total > 1 else ""
    html = (f"{online_html}\n\n<b>Pick a provider</b>{_esc(page_note)}\n"
            "Tap a provider below to choose one of its live models.")
    plain = (f"{plain_preview}\n\nPick a provider{page_note}\n"
             "Tap a provider below to choose one of its live models.")
    return html, plain, markup, page, total


def _model_picker_view(chat_id: int, provider_id: str, provider_name: str,
                       models: list, page: int = 0) -> tuple:
    """(html, plain, markup, page, total_pages) for the model picker."""
    page = int(page or 0)
    total = max(1, (len(models) + PAGE_SIZE - 1) // PAGE_SIZE)
    if page < 0 or page >= total:
        page = max(0, min(page, total - 1))
    markup, page, total = _paged_markup(
        chat_id, models, page,
        {"action": "model_page", "provider": provider_id},
        lambda m: {"action": "model", "provider": provider_id,
                   "model": m["id"], "page": page},
        lambda m: str(m.get("display_name") or m["id"]),
    )
    page_note = f" — page {page + 1}/{total}" if total > 1 else ""
    html = (f"🧠 <b>{_esc(provider_name)}</b>{_esc(page_note)}\n"
            f"Pick a model ({len(models)} available):")
    plain = f"🧠 {provider_name}{page_note}\nPick a model ({len(models)} available):"
    return html, plain, markup, page, total


async def _show_provider_picker(bot, chat_id: int, page: int = 0,
                                providers: list | None = None, runtime=None) -> bool:
    providers = providers if providers is not None else await asyncio.to_thread(_get_available_providers)
    html, plain, markup, _, _ = _provider_picker_view(chat_id, providers, page)
    if not providers:
        await _send_text_async(bot, chat_id, html, parse_mode="HTML",
                               fallback_text=plain, runtime=runtime,
                               require_owner=False)
        return False
    # Online status line first (plain, same greeting as before), then the
    # professional picker card with human provider names.
    await _send_text_async(bot, chat_id, _build_online_text(providers),
                           runtime=runtime, require_owner=False)
    await _send_text_async(bot, chat_id, html, parse_mode="HTML",
                           fallback_text=plain, reply_markup=markup,
                           runtime=runtime, require_owner=False)
    return True


def _help_html_plain() -> tuple:
    lines = [
        ("/start", "Pair this chat / show onboarding"),
        ("/help", "Show this command list"),
        ("/info", "Bot health, provider/model, task and recording status"),
        ("/models [provider]", "List available providers and models"),
        ("/model [model_id | provider model_id]", "Show or change the model"),
        ("/provider [name|id]", "Show or change the provider"),
        ("/status", "Current task, queue and last recording"),
        ("/stop", "Stop the running task"),
        ("/new", "Start a new conversation (keeps your model)"),
        ("/reset", "Clear history, queue and saved selection"),
        ("/video", "Resend the last Telegram task recording"),
        ("/last", "Same as /video"),
        ("/remote [refresh|rotate]", "Remote access link and QR code"),
    ]
    html_lines = ["<b>WinGent commands</b>", ""]
    plain_lines = ["WinGent commands", ""]
    for cmd, desc in lines:
        html_lines.append(f"<code>{_esc(cmd)}</code> — {_esc(desc)}")
        plain_lines.append(f"{cmd} — {desc}")
    html_lines += ["", "Send plain text to run a task on this computer.",
                   "A task with memory asks Continue or Fresh first."]
    plain_lines += ["", "Send plain text to run a task on this computer.",
                    "A task with memory asks Continue or Fresh first."]
    return "\n".join(html_lines), "\n".join(plain_lines)


BOT_COMMANDS = [
    ("start", "Start / pair this chat"),
    ("help", "Show all commands"),
    ("info", "Connection, model and task status"),
    ("models", "List providers and models"),
    ("model", "Show or change the model"),
    ("provider", "Show or change the provider"),
    ("status", "Current task and queue"),
    ("stop", "Stop the running task"),
    ("new", "Start a new conversation"),
    ("reset", "Clear chat history and selection"),
    ("video", "Resend the last task recording"),
    ("last", "Resend the last task recording"),
    ("remote", "Remote access link and QR"),
]


async def _register_bot_menu(bot) -> None:
    """Register the BotCommand menu and MenuButtonCommands best-effort, even
    when the bot has no owner yet."""
    try:
        from telegram import BotCommand, MenuButtonCommands
        await bot.set_my_commands([BotCommand(c, d) for c, d in BOT_COMMANDS])
        try:
            await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
        except Exception:
            pass
    except Exception:
        logger.warning("could not register the Telegram command menu", exc_info=False)


async def _pairing_step(update, text) -> bool:
    """While the bot has no owner: pair it to the private chat that sends the
    code, and obey nobody else (a stranger, a group, a channel, an edited
    message). True when the bot has no owner, so the update ends here; False
    when it is paired and the handler goes on as before."""
    if _resolve_owner_chat_id() is not None:
        return False
    msg, chat = getattr(update, "message", None), getattr(update, "effective_chat", None)
    bot = _update_bot(update)
    token = getattr(bot, "token", None) if bot is not None else None
    # The saved token must be the one this bot polls with: after Disconnect and
    # Connect with another bot, the old polling thread pairs nobody.
    if (_resolve_token() != token or msg is None or chat is None
            or getattr(chat, "type", None) != ChatType.PRIVATE):
        return True
    runtime = _runtime_for_loop()
    paired = _pair_if_code(chat.id, text)
    if paired:
        with _told_lock:
            _told_not_paired.clear()
        logger.info("paired with the chat that sent the code")
        with _state_lock:
            # New pairing: forget every old chat's state and saved recording.
            _chat_state.clear()
            _last_recordings.clear()
            _chat_state[chat.id] = {"phase": "pick_provider"}
        await _send_text_async(
            bot, chat.id,
            "✅ <b>Paired.</b> You can now control WinGent from this Telegram account.",
            parse_mode="HTML",
            fallback_text="✅ Paired. You can now control WinGent from this Telegram account.",
            runtime=runtime, require_owner=False)
        if not await _show_provider_picker(bot, chat.id, runtime=runtime):
            with _state_lock:
                st = _chat_state.get(chat.id)
                if st is not None and st.get("phase") == "pick_provider":
                    st["phase"] = "idle"
    elif paired is None:
        await _send_text_async(
            bot, chat.id,
            "❌ Could not save the pairing on the computer. Please try again.",
            runtime=runtime, require_owner=False)
    else:
        with _told_lock:
            already = chat.id in _told_not_paired
        if not already and (_online_since is None or msg.date >= _online_since):
            with _told_lock:
                _told_not_paired.add(chat.id)
            await _send_text_async(
                bot, chat.id,
                "This bot is not paired yet. On your computer, open WinGent, go to "
                "Settings > Remote Connection, and send me the code shown there.",
                runtime=runtime, require_owner=False)
    return True


async def _hydrate_chat_selection(chat_id: int, providers: list | None = None) -> bool:
    """Restore and validate a persisted provider/model selection for this chat
    against the live available list. Invalid selections are cleared."""
    saved = await asyncio.to_thread(_persisted_selection, chat_id)
    if not saved:
        return False
    provider_id = str(saved.get("provider") or "")
    model_id = str(saved.get("model") or "")
    provs = providers if providers is not None else await asyncio.to_thread(_get_available_providers)
    prov = next((p for p in provs if p["id"] == provider_id), None)
    if not prov:
        _clear_persisted_selection(chat_id)
        return False
    models = await _models_for_provider_async(provider_id)
    match = _find_model(models, model_id)
    if not match:
        _clear_persisted_selection(chat_id)
        return False
    display = str(match.get("display_name") or match["id"])
    with _state_lock:
        st = _chat_state.get(chat_id)
        if st is not None and st.get("phase") == "running":
            return False
        if st is None or st.get("phase") in ("idle", "pick_provider", "pick_model"):
            new_state = {
                "phase": "ready",
                "provider": provider_id,
                "model": match["id"],
                "model_display": display,
                "queue": list((st or {}).get("queue") or []),
                "pending": {},
                "pending_continue": {},
            }
            _chat_state[chat_id] = new_state
        else:
            st["provider"] = provider_id
            st["model"] = match["id"]
            st["model_display"] = display
            st["phase"] = "ready"
    if display != str(saved.get("model_display") or ""):
        await asyncio.to_thread(_persist_selection, chat_id, provider_id, match["id"], display)
    return True


async def _post_init(application) -> None:
    """Fires once after the bot finishes initialising (before polling starts).
    Registers the command menu best-effort, captures the bot username into
    health, and greets the saved owner professionally. A valid persisted
    provider/model selection is preserved instead of being clobbered with the
    provider picker. With no owner nobody is greeted."""
    global _online_since
    # Whole seconds, like a message's date.
    _online_since = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    bot = getattr(application, "bot", None)
    runtime = _runtime_for_app(application)
    if bot is not None:
        await _register_bot_menu(bot)
        try:
            username = str(getattr(bot, "username", "") or "").strip()
            if username and runtime is not None:
                _health_set(runtime, bot_username=username)
        except Exception:
            pass
    owner_id = _resolve_owner_chat_id()
    if not owner_id:
        _stderr("not paired yet: send your bot the code shown in "
                "Settings > Remote Connection")
        return
    if bot is None:
        return
    providers = await asyncio.to_thread(_get_available_providers)
    if await _hydrate_chat_selection(owner_id, providers):
        with _state_lock:
            st = dict(_chat_state.get(owner_id) or {})
        sel_html, sel_plain = _selection_summary(
            providers, st.get("provider"), st.get("model_display") or st.get("model"))
        html = (f"{_esc(_build_online_text(providers))}\n\n"
                f"<b>WinGent is ready</b>\n{sel_html}\n\n"
                "Send a task in plain text, or use /help for all commands.")
        plain = (f"{_build_online_text(providers)}\n\nWinGent is ready\n{sel_plain}\n\n"
                 "Send a task in plain text, or use /help for all commands.")
        await _send_text_async(bot, owner_id, html, parse_mode="HTML",
                               fallback_text=plain, runtime=runtime)
        return
    try:
        await _send_text_async(bot, owner_id, _build_online_text(providers),
                               runtime=runtime)
    except Exception:
        logger.warning("startup announcement: failed to send hello", exc_info=False)
        return
    if not providers:
        try:
            await _send_text_async(
                bot, owner_id,
                "⚠️ No provider API keys found. Add at least one in WinGent Settings, then send /provider.",
                runtime=runtime)
        except Exception:
            pass
        return
    html, plain, markup, _, _ = _provider_picker_view(owner_id, providers, 0)
    try:
        await _send_text_async(bot, owner_id, html, parse_mode="HTML",
                               fallback_text=plain, reply_markup=markup, runtime=runtime)
        with _state_lock:
            st = _chat_state.get(owner_id)
            if st is None or st.get("phase") in ("idle", "pick_provider"):
                _chat_state[owner_id] = {"phase": "pick_provider"}
    except Exception:
        logger.warning("startup announcement: failed to send provider picker", exc_info=False)


async def _on_any_update(update, ctx) -> None:
    """TypeHandler: records that the bot is really receiving updates."""
    _touch_ok()


async def start_cmd(update, ctx):
    chat_id = getattr(getattr(update, "effective_chat", None), "id", None)
    if chat_id is None:
        return
    chat_id = int(chat_id)
    # No owner yet: only the code pairs the bot ("/start CODE" is what a
    # t.me/<bot>?start=CODE link sends). Then only the owner's chat is obeyed.
    if await _pairing_step(update, " ".join(getattr(ctx, "args", None) or [])):
        return
    if not _is_owner_chat(chat_id):
        return
    bot = _update_bot(update) or getattr(ctx, "bot", None)
    runtime = _runtime_for_loop()
    providers = await asyncio.to_thread(_get_available_providers)
    with _state_lock:
        st = dict(_chat_state.get(chat_id) or {})
    if st.get("provider") and st.get("model"):
        sel_html, sel_plain = _selection_summary(
            providers, st.get("provider"), st.get("model_display") or st.get("model"))
        html = (f"<b>WinGent is ready</b>\n{sel_html}\n\n"
                "Send a task in plain text, or use /help for all commands.")
        plain = f"WinGent is ready\n{sel_plain}\n\nSend a task in plain text, or use /help for all commands."
        with _state_lock:
            live = _chat_state.get(chat_id)
            if live is not None and live.get("phase") in ("idle", "pick_provider", "pick_model"):
                live["phase"] = "ready"
        await _send_text_async(bot, chat_id, html, parse_mode="HTML",
                               fallback_text=plain, runtime=runtime)
        return
    if await _hydrate_chat_selection(chat_id, providers):
        with _state_lock:
            st = dict(_chat_state.get(chat_id) or {})
        sel_html, sel_plain = _selection_summary(
            providers, st.get("provider"), st.get("model_display") or st.get("model"))
        html = (f"<b>WinGent is ready</b>\n{sel_html}\n\n"
                "Send a task in plain text, or use /help for all commands.")
        plain = f"WinGent is ready\n{sel_plain}\n\nSend a task in plain text, or use /help for all commands."
        await _send_text_async(bot, chat_id, html, parse_mode="HTML",
                               fallback_text=plain, runtime=runtime)
        return
    with _state_lock:
        _chat_state[chat_id] = {"phase": "pick_provider"}
    ok = await _show_provider_picker(bot, chat_id, providers=providers, runtime=runtime)
    if not ok:
        with _state_lock:
            live = _chat_state.get(chat_id)
            if live is not None and live.get("phase") == "pick_provider":
                live["phase"] = "idle"


async def help_cmd(update, ctx):
    chat_id = _owner_chat(update)
    if chat_id is None:
        return
    bot = _update_bot(update) or getattr(ctx, "bot", None)
    html, plain = _help_html_plain()
    await _send_text_async(bot, chat_id, html, parse_mode="HTML",
                           fallback_text=plain, runtime=_runtime_for_loop())


async def _model_counts(providers: list) -> list:
    async def one(p):
        try:
            return len(await _models_for_provider_async(p["id"]))
        except Exception:
            return 0
    return list(await asyncio.gather(*[one(p) for p in providers]))


def _recording_state_text(chat_id: int) -> str:
    with _state_lock:
        ref = dict(_last_recordings.get(chat_id) or {})
    if not ref:
        return "none"
    path, reason = _resolve_recording_ref(ref)
    if path is not None:
        return f"available ({ref.get('file')})"
    if reason == "too_large":
        return "saved on the computer (over Telegram's 50 MB limit)"
    return "none"


async def info_cmd(update, ctx):
    chat_id = _owner_chat(update)
    if chat_id is None:
        return
    bot = _update_bot(update) or getattr(ctx, "bot", None)
    runtime = _runtime_for_loop()
    health = get_health()
    providers = await asyncio.to_thread(_get_available_providers)
    counts = await _model_counts(providers)
    with _state_lock:
        st = dict(_chat_state.get(chat_id) or {})
        rec_text = _recording_state_text(chat_id)
    app_sel = await asyncio.to_thread(_read_app_last_selection)
    paired = _resolve_owner_chat_id() is not None
    username = str(health.get("bot_username") or "").strip()
    tg_provider = st.get("provider")
    tg_display = st.get("model_display") or st.get("model")
    tg_name = _provider_display_name(tg_provider, providers) if tg_provider else ""
    app_provider = app_sel.get("provider") or ""
    app_model = app_sel.get("model") or ""
    app_name = _provider_display_name(app_provider, providers) if app_provider else ""
    phase = str(st.get("phase") or "idle")
    active = "yes — running" if phase == "running" else "no"
    queue_len = len(st.get("queue") or [])
    pending_len = len(st.get("pending") or {}) + len(st.get("pending_continue") or {})

    prov_lines_html = []
    prov_lines_plain = []
    for p, n in zip(providers, counts):
        name = str(p.get("name") or p["id"])
        prov_lines_html.append(f"• {_esc(name)} — {n} model(s)")
        prov_lines_plain.append(f"• {name} — {n} model(s)")
    if not prov_lines_html:
        prov_lines_html = ["(none configured)"]
        prov_lines_plain = ["(none configured)"]

    tg_sel_html, tg_sel_plain = _selection_summary(providers, tg_provider, tg_display)
    if app_provider or app_model:
        app_html = (f"<b>Provider:</b> {_esc(app_name or app_provider or 'not set')}\n"
                    f"<b>Model:</b> {_esc(app_model or 'not set')}")
        app_plain = (f"Provider: {app_name or app_provider or 'not set'}\n"
                     f"Model: {app_model or 'not set'}")
    else:
        app_html = "<b>App last selection:</b> none saved"
        app_plain = "App last selection: none saved"

    health_html = (
        f"<b>State:</b> {_esc(health.get('state'))}\n"
        f"<b>Polling:</b> {'yes' if health.get('polling') else 'no'}\n"
        f"<b>Paired:</b> {'yes' if paired else 'no'}\n"
        f"<b>Bot:</b> @{_esc(username) if username else 'unknown'}\n"
        f"<b>Last update:</b> {_esc(health.get('last_update_at') or '—')}\n"
        f"<b>Last error:</b> {_esc(health.get('last_error') or 'none')}"
    )
    health_plain = (
        f"State: {health.get('state')}\n"
        f"Polling: {'yes' if health.get('polling') else 'no'}\n"
        f"Paired: {'yes' if paired else 'no'}\n"
        f"Bot: @{username if username else 'unknown'}\n"
        f"Last update: {health.get('last_update_at') or '—'}\n"
        f"Last error: {health.get('last_error') or 'none'}"
    )

    html = (
        "<b>WinGent — Telegram info</b>\n\n"
        f"<b>Connection</b>\n{health_html}\n\n"
        f"<b>Telegram selection</b>\n{tg_sel_html}\n\n"
        f"<b>App last selection</b>\n{app_html}\n\n"
        f"<b>Providers available</b> ({len(providers)})\n" + "\n".join(prov_lines_html) + "\n\n"
        f"<b>Task</b>\nPhase: {_esc(phase)}\nActive task: {_esc(active)}\n"
        f"Queue: {queue_len} waiting · Pending prompts: {pending_len}\n\n"
        f"<b>Last Telegram recording</b>\n{_esc(rec_text)}"
    )
    plain = (
        "WinGent — Telegram info\n\n"
        f"Connection\n{health_plain}\n\n"
        f"Telegram selection\n{tg_sel_plain}\n\n"
        f"App last selection\n{app_plain}\n\n"
        f"Providers available ({len(providers)})\n" + "\n".join(prov_lines_plain) + "\n\n"
        f"Task\nPhase: {phase}\nActive task: {active}\n"
        f"Queue: {queue_len} waiting · Pending prompts: {pending_len}\n\n"
        f"Last Telegram recording\n{rec_text}"
    )
    await _send_text_async(bot, chat_id, html, parse_mode="HTML",
                           fallback_text=plain, runtime=runtime)


def _md_label(text) -> str:
    """Text safe to place inside markdown bold (no formatting characters)."""
    return (str(text or "").replace("*", "∗").replace("_", "＿")
            .replace("`", "'").replace("~", "∼").replace("[", "(")
            .replace("]", ")"))


def _md_code(text) -> str:
    return str(text or "").replace("`", "'").replace("\n", " ")


async def models_cmd(update, ctx):
    chat_id = _owner_chat(update)
    if chat_id is None:
        return
    bot = _update_bot(update) or getattr(ctx, "bot", None)
    runtime = _runtime_for_loop()
    args = [str(a).strip() for a in (getattr(ctx, "args", None) or []) if str(a).strip()]
    providers = await asyncio.to_thread(_get_available_providers)
    if not providers:
        await _send_text_async(
            bot, chat_id,
            "⚠️ No provider API keys found. Add a provider key in WinGent Settings, then try again.",
            runtime=runtime)
        return
    if args:
        prov, err = _find_provider(providers, " ".join(args))
        if err:
            await _send_text_async(bot, chat_id, f"⚠️ {err} Use /models to see available providers.",
                                   runtime=runtime)
            return
        models = await _models_for_provider_async(prov["id"])
        if not models:
            await _send_text_async(
                bot, chat_id,
                f"⚠️ No models available for {prov['name']} right now. "
                "Check its API key or try again.", runtime=runtime)
            return
        body_lines = [f"**{_md_label(prov['name'])}** — {len(models)} model(s)", ""]
        for m in models:
            mid = str(m["id"])
            dn = str(m.get("display_name") or mid)
            body_lines.append(f"- `{_md_code(mid)}`" + (f" — {_md_label(dn)}" if dn and dn != mid else ""))
        header_html = f"🧠 <b>Models for {_esc(prov['name'])}</b>"
        header_plain = f"🧠 Models for {prov['name']}"
        await _send_answer_async(bot, chat_id, "\n".join(body_lines),
                                 header_html, header_plain, runtime=runtime)
        return

    async def one(p):
        try:
            return await _models_for_provider_async(p["id"])
        except Exception:
            return []
    results = list(await asyncio.gather(*[one(p) for p in providers]))
    lines = []
    for p, models in zip(providers, results):
        name = str(p.get("name") or p["id"])
        lines.append(f"**{_md_label(name)}** — {len(models)} model(s)")
        for m in models[:8]:
            mid = str(m["id"])
            dn = str(m.get("display_name") or mid)
            lines.append(f"- `{_md_code(mid)}`" + (f" — {_md_label(dn)}" if dn and dn != mid else ""))
        if len(models) > 8:
            lines.append(f"- … and {len(models) - 8} more — use `/models {_md_code(p['id'])}`")
        if not models:
            lines.append("- (no models available right now)")
        lines.append("")
    header_html = "🧠 <b>Available providers and models</b>"
    header_plain = "🧠 Available providers and models"
    await _send_answer_async(bot, chat_id, "\n".join(lines).strip(),
                             header_html, header_plain, runtime=runtime)


async def _save_model_selection(chat_id: int, bot, provider_id: str, match: dict,
                                providers: list, running: bool, runtime):
    display = str(match.get("display_name") or match["id"])
    _persist_selection(chat_id, provider_id, match["id"], display)
    sel_html, sel_plain = _selection_summary(providers, provider_id, display)
    if running:
        note_html = "A task is running; the new model is used for the next task."
        note_plain = note_html
    else:
        note_html = "Send a task whenever you're ready, or /help for all commands."
        note_plain = note_html
    html = f"✅ <b>Selection saved</b>\n{sel_html}\n\n{_esc(note_html)}"
    plain = f"✅ Selection saved\n{sel_plain}\n\n{note_plain}"
    await _send_text_async(bot, chat_id, html, parse_mode="HTML",
                           fallback_text=plain, runtime=runtime)


async def model_cmd(update, ctx):
    chat_id = _owner_chat(update)
    if chat_id is None:
        return
    bot = _update_bot(update) or getattr(ctx, "bot", None)
    runtime = _runtime_for_loop()
    args = [str(a).strip() for a in (getattr(ctx, "args", None) or []) if str(a).strip()]
    providers = await asyncio.to_thread(_get_available_providers)
    with _state_lock:
        st = dict(_chat_state.get(chat_id) or {})
    cur_provider = st.get("provider")
    if not args:
        if not cur_provider:
            saved = await asyncio.to_thread(_persisted_selection, chat_id)
            if saved:
                cur_provider = saved.get("provider")
                st["model_display"] = saved.get("model_display") or saved.get("model")
        sel_html, sel_plain = _selection_summary(
            providers, cur_provider, st.get("model_display") or st.get("model"))
        html = (f"🧠 <b>Model</b>\n{sel_html}\n\n"
                "Usage: <code>/model &lt;model_id&gt;</code> or "
                "<code>/model &lt;provider&gt; &lt;model_id&gt;</code>\n"
                "Use /models to list available models.")
        plain = (f"🧠 Model\n{sel_plain}\n\n"
                 "Usage: /model <model_id> or /model <provider> <model_id>\n"
                 "Use /models to list available models.")
        await _send_text_async(bot, chat_id, html, parse_mode="HTML",
                               fallback_text=plain, runtime=runtime)
        return
    if not providers:
        await _send_text_async(
            bot, chat_id,
            "⚠️ No provider API keys found. Add a provider key in WinGent Settings first.",
            runtime=runtime)
        return

    prov = None
    model_query = None
    if len(args) == 1:
        model_query = args[0]
        if cur_provider:
            prov = next((p for p in providers if p["id"] == cur_provider), None)
        if prov is None:
            # No current provider (or it disappeared): accept a unique model
            # match across providers; ambiguous requires provider + model.
            matches = []
            for p in providers:
                ms = await _models_for_provider_async(p["id"])
                m = _find_model(ms, model_query)
                if m:
                    matches.append((p, m))
            if len(matches) == 1:
                prov, _ = matches[0]
            elif len(matches) > 1:
                names = ", ".join(p["name"] for p, _ in matches)
                await _send_text_async(
                    bot, chat_id,
                    f"⚠️ Model '{model_query}' is available on several providers ({names}). "
                    f"Use /model <provider> {model_query} to choose one.",
                    runtime=runtime)
                return
            else:
                await _send_text_async(
                    bot, chat_id,
                    f"⚠️ Model '{model_query}' was not found. Use /models to list available models.",
                    runtime=runtime)
                return
    else:
        for split in range(len(args) - 1, 0, -1):
            cand, _err = _find_provider(providers, " ".join(args[:split]))
            if cand:
                prov = cand
                model_query = " ".join(args[split:])
                break
        if prov is None:
            await _send_text_async(
                bot, chat_id,
                "⚠️ Could not match a provider in that command. "
                "Use /model <provider> <model_id> or /models to list providers.",
                runtime=runtime)
            return
    if prov is None:
        await _send_text_async(
            bot, chat_id,
            "⚠️ Pick a provider first with /provider, then use /model <model_id>.",
            runtime=runtime)
        return
    models = await _models_for_provider_async(prov["id"])
    if not models:
        await _send_text_async(
            bot, chat_id,
            f"⚠️ No models are available for {prov['name']} right now. Check its API key or try again.",
            runtime=runtime)
        return
    match = _find_model(models, model_query)
    if not match:
        await _send_text_async(
            bot, chat_id,
            f"⚠️ Model '{model_query}' is not available for {prov['name']}. "
            f"Use /models {prov['id']} to see its models.",
            runtime=runtime)
        return
    with _state_lock:
        live = _state(chat_id)
        running = live.get("phase") == "running"
        if running and live.get("provider") and live.get("provider") != prov["id"]:
            reject = True
        else:
            reject = False
            if not reject:
                live["provider"] = prov["id"]
                live["model"] = match["id"]
                live["model_display"] = str(match.get("display_name") or match["id"])
                if not running:
                    live["phase"] = "ready"
    if reject:
        await _send_text_async(
            bot, chat_id,
            "⚠️ A task is running — the provider can't change mid-task. "
            "Wait for it to finish or use /stop first.", runtime=runtime)
        return
    await _save_model_selection(chat_id, bot, prov["id"], match, providers, running, runtime)


async def provider_cmd(update, ctx):
    chat_id = _owner_chat(update)
    if chat_id is None:
        return
    bot = _update_bot(update) or getattr(ctx, "bot", None)
    runtime = _runtime_for_loop()
    args = [str(a).strip() for a in (getattr(ctx, "args", None) or []) if str(a).strip()]
    providers = await asyncio.to_thread(_get_available_providers)
    if not providers:
        await _send_text_async(
            bot, chat_id,
            "⚠️ No provider API keys found. Add a provider key in WinGent Settings first.",
            runtime=runtime)
        return
    if not args:
        html, plain, markup, _, _ = _provider_picker_view(chat_id, providers, 0)
        await _send_text_async(bot, chat_id, html, parse_mode="HTML",
                               fallback_text=plain, reply_markup=markup, runtime=runtime)
        return
    prov, err = _find_provider(providers, " ".join(args))
    if err:
        await _send_text_async(bot, chat_id, f"⚠️ {err} Use /provider to see available providers.",
                               runtime=runtime)
        return
    with _state_lock:
        st = _chat_state.get(chat_id) or {}
        if st.get("phase") == "running":
            reject = True
        else:
            reject = False
    if reject:
        await _send_text_async(
            bot, chat_id,
            "⚠️ A task is running — the provider can't change mid-task. "
            "Wait for it to finish or use /stop first.", runtime=runtime)
        return
    models = await _models_for_provider_async(prov["id"])
    if not models:
        await _send_text_async(
            bot, chat_id,
            f"⚠️ No models are available for {prov['name']} right now. "
            "Check its API key or try again.", runtime=runtime)
        return
    with _state_lock:
        live = _state(chat_id)
        live["provider"] = prov["id"]
        live["model"] = None
        live["model_display"] = None
        live["phase"] = "pick_model"
    _clear_persisted_selection(chat_id)
    html, plain, markup, _, _ = _model_picker_view(chat_id, prov["id"], prov["name"], models, 0)
    await _send_text_async(bot, chat_id, html, parse_mode="HTML",
                           fallback_text=plain, reply_markup=markup, runtime=runtime)


async def status_cmd(update, ctx):
    chat_id = _owner_chat(update)
    if chat_id is None:
        return
    bot = _update_bot(update) or getattr(ctx, "bot", None)
    runtime = _runtime_for_loop()
    health = get_health()
    providers = await asyncio.to_thread(_get_available_providers)
    with _state_lock:
        st = dict(_chat_state.get(chat_id) or {})
        rec_text = _recording_state_text(chat_id)
    phase = str(st.get("phase") or "idle")
    sel_html, sel_plain = _selection_summary(
        providers, st.get("provider"), st.get("model_display") or st.get("model"))
    queue_len = len(st.get("queue") or [])
    pending_len = len(st.get("pending") or {}) + len(st.get("pending_continue") or {})
    active_html = "yes — running" if phase == "running" else "no"
    html = (
        "<b>WinGent — status</b>\n\n"
        f"<b>Bot:</b> {_esc(health.get('state'))} · polling {'yes' if health.get('polling') else 'no'}\n"
        f"{sel_html}\n"
        f"<b>Phase:</b> {_esc(phase)}\n"
        f"<b>Active task:</b> {_esc(active_html)}\n"
        f"<b>Queue:</b> {queue_len} waiting · Pending prompts: {pending_len}\n"
        f"<b>Last Telegram recording:</b> {_esc(rec_text)}"
    )
    plain = (
        "WinGent — status\n\n"
        f"Bot: {health.get('state')} · polling {'yes' if health.get('polling') else 'no'}\n"
        f"{sel_plain}\n"
        f"Phase: {phase}\n"
        f"Active task: {active_html}\n"
        f"Queue: {queue_len} waiting · Pending prompts: {pending_len}\n"
        f"Last Telegram recording: {rec_text}"
    )
    await _send_text_async(bot, chat_id, html, parse_mode="HTML",
                           fallback_text=plain, runtime=runtime)


async def stop_cmd(update, ctx):
    chat_id = _owner_chat(update)
    if chat_id is None:
        return
    bot = _update_bot(update) or getattr(ctx, "bot", None)
    runtime = _runtime_for_loop()
    res = await asyncio.to_thread(_stop_app_run)
    stopped = bool(isinstance(res, dict) and res.get("status") == "stopped")
    with _state_lock:
        st = _chat_state.get(chat_id)
        if st is not None:
            st["queue"] = []
            st["pending"] = {}
            st["pending_continue"] = {}
            if st.get("phase") == "running" and not stopped:
                st["phase"] = "ready" if (st.get("provider") and st.get("model")) else "idle"
    if stopped:
        text = "⏹ Stopping the active task. I'll keep this chat ready for your next message."
    else:
        text = "ℹ️ No task is running right now."
    await _send_text_async(bot, chat_id, text, runtime=runtime)


async def new_cmd(update, ctx):
    chat_id = _owner_chat(update)
    if chat_id is None:
        return
    bot = _update_bot(update) or getattr(ctx, "bot", None)
    runtime = _runtime_for_loop()
    with _state_lock:
        old = _chat_state.get(chat_id) or {}
        was_running = old.get("phase") == "running"
        keep = {k: old.get(k) for k in ("provider", "model", "model_display") if old.get(k)}
        queue = list(old.get("queue") or [])
        # Replace the whole state dict so a still-unwinding old worker (whose
        # identity check fails) can never resurrect old history into it.
        if keep.get("provider") and keep.get("model"):
            _chat_state[chat_id] = {
                "phase": "ready", **keep, "queue": queue,
                "pending": {}, "pending_continue": {},
            }
        else:
            _chat_state[chat_id] = {
                "phase": "idle", "queue": queue,
                "pending": {}, "pending_continue": {},
            }
    lines = ["🆕 New conversation started."]
    if keep.get("provider") and keep.get("model"):
        providers = await asyncio.to_thread(_get_available_providers)
        sel_html, sel_plain = _selection_summary(
            providers, keep.get("provider"), keep.get("model_display") or keep.get("model"))
        lines_html = ["🆕 <b>New conversation started.</b>", sel_html]
        if was_running:
            lines_html.append("The previous task is still finishing — send your next task once it stops, or use /stop.")
        else:
            lines_html.append("Send me the work to do.")
        html = "\n".join(lines_html)
        plain = "🆕 New conversation started.\n" + sel_plain + "\n" + lines_html[-1]
        await _send_text_async(bot, chat_id, html, parse_mode="HTML",
                               fallback_text=plain, runtime=runtime)
        return
    if was_running:
        lines.append("The previous task is still finishing — send your next task once it stops, or use /stop.")
    else:
        lines.append("Send me the work to do.")
    await _send_text_async(bot, chat_id, "\n".join(lines), runtime=runtime)


async def reset_cmd(update, ctx):
    chat_id = _owner_chat(update)
    if chat_id is None:
        return
    bot = _update_bot(update) or getattr(ctx, "bot", None)
    runtime = _runtime_for_loop()
    # Wipe state for this chat — including any queued tasks, pending prompts,
    # the retained agent memory ("history") and the persisted selection. We do
    # NOT clear the persisted owner chat_id; /reset is "start over the
    # conversation", not "forget I exist".
    with _state_lock:
        st = _chat_state.get(chat_id) or {}
        was_running = st.get("phase") == "running"
        _chat_state[chat_id] = {"phase": "idle"}
        _last_recordings.pop(chat_id, None)
    _clear_persisted_selection(chat_id)
    stopped = None
    if was_running:
        stopped = await asyncio.to_thread(_stop_app_run)
    lines = ["🔄 Reset. Previous session memory cleared."]
    if was_running:
        if isinstance(stopped, dict) and stopped.get("status") == "stopped":
            lines.append("Stopped the active task.")
        else:
            lines.append("No live task was left to stop.")
    lines.append("Send any message to pick a provider again.")
    # Single-message contract preserved.
    await _send_text_async(bot, chat_id, "\n".join(lines), runtime=runtime)


async def video_cmd(update, ctx):
    """/video and /last: resend ONLY this chat's last Telegram recording
    (in-memory ref, or its saved session's recording folder when strict
    validation passes). Never picks an arbitrary newest disk recording."""
    chat_id = _owner_chat(update)
    if chat_id is None:
        return
    bot = _update_bot(update) or getattr(ctx, "bot", None)
    runtime = _runtime_for_loop()
    with _state_lock:
        ref = dict(_last_recordings.get(chat_id) or {})
        st = dict(_chat_state.get(chat_id) or {})
    if not ref:
        session_id = (st.get("history") or {}).get("session_id")
        if session_id:
            try:
                from WinGent.agent_conversation.service import conversation
                sess = await asyncio.to_thread(conversation.get_session, session_id)
                rec_name = str((sess or {}).get("recording") or "").strip()
                if rec_name and _SAFE_FOLDER_RE.match(rec_name):
                    for fname in ("screen_1080p.mp4", "screen.mp4"):
                        cand = {"folder": rec_name, "file": fname}
                        p, reason = _resolve_recording_ref(cand)
                        if p is not None:
                            ref = cand
                            break
                        if reason == "too_large":
                            ref = cand
                            break
            except Exception:
                pass
    if not ref:
        await _send_text_async(bot, chat_id,
                               "ℹ️ No recording from a Telegram task yet.",
                               runtime=runtime)
        return
    path, reason = _resolve_recording_ref(ref)
    if path is None:
        if reason == "too_large":
            await _send_text_async(
                bot, chat_id,
                "⚠️ This task recording is larger than Telegram's 50 MB limit, so it can't be sent here.",
                runtime=runtime)
        else:
            await _send_text_async(bot, chat_id,
                                   "ℹ️ That recording is no longer available on the computer.",
                                   runtime=runtime)
        return
    await _deliver_recording_async(chat_id, ref, bot, runtime=runtime,
                                   caption_hint="🎥 Last task recording",
                                   loop=asyncio.get_running_loop())


def _remote_access_payload(rotate=False):
    """Enable Remote Host + Direct Network and build the QR message payload."""
    try:
        from WinGent.remote import config as remote_config, native
        from WinGent.remote.server import get_service
        svc = get_service()
        cfg = remote_config.load()
        if not cfg.get("enabled"):
            svc.set_host(True)
        status = svc.status()
        direct = status.get("direct") or {}
        if rotate or not direct.get("enabled") or not direct.get("running"):
            res = svc.set_direct(enabled=True, rotate_code=bool(rotate))
            if not res.get("ok"):
                return {"ok": False, "error": res.get("error") or "Could not start Direct Network."}
            status = res.get("status") or svc.status()
        direct = status.get("direct") or {}
        share_url = str(direct.get("share_url") or "")
        passcode = str(direct.get("passcode") or "")
        host_key = str(direct.get("host_key") or "")
        if not share_url:
            return {"ok": False, "error": "Remote URL is not available yet. Enable Direct Network in Settings > Remote Control."}
        png = native.qr_png(share_url)
        if not png:
            return {"ok": False, "error": "Could not generate the QR image."}
        lines = [
            "🌐 WinGent Remote Access",
            "",
            "Open this link or scan the QR code:",
            share_url,
            "",
            "Access code: " + passcode,
        ]
        if host_key:
            lines.append("Host key: " + host_key)
        tail = status.get("tailscale") or {}
        if tail.get("serve_enabled") and tail.get("serve_url"):
            lines.append("Tailscale: " + str(tail.get("serve_url")))
        else:
            lines.append("Tailscale: off (Direct Network is active on LAN/Tailscale IPs)")
        lines += [
            "",
            "Use Refresh QR to resend this code, or Change code to make a new one.",
        ]
        return {"ok": True, "share_url": share_url, "passcode": passcode,
                "host_key": host_key, "png": png, "caption": "\n".join(lines),
                "rotated": bool(rotate)}
    except Exception as error:
        logger.warning("telegram remote access failed: %s", _scrub(error))
        return {"ok": False, "error": _scrub(error)}


def _remote_markup():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🔄 Refresh QR", callback_data="remote:refresh"),
        InlineKeyboardButton("🔑 Change code", callback_data="remote:rotate"),
    ]])


async def _send_remote_access(bot, chat_id, mode="show"):
    """Send (or resend) the remote-access QR message with current URL/code."""
    payload = await asyncio.to_thread(_remote_access_payload, mode == "rotate")
    if not payload.get("ok"):
        text = "❌ Remote access is not ready: " + str(payload.get("error") or "unknown error")
        await _send_text_async(bot, chat_id, text, runtime=_runtime_for_loop())
        return {"ok": False, "error": payload.get("error")}
    markup = _remote_markup()
    photo = payload.pop("png")
    caption = payload["caption"]
    msg = None
    try:
        msg = await bot.send_photo(chat_id=chat_id, photo=photo, caption=caption, reply_markup=markup)
    except Exception as error:
        logger.warning("send_photo failed, sending text only: %s", _scrub(error))
        try:
            msg = await _send_text_async(bot, chat_id,
                                         caption + "\n\n" + payload["share_url"],
                                         reply_markup=markup,
                                         runtime=_runtime_for_loop())
        except Exception as send_error:
            return {"ok": False, "error": _scrub(send_error)}
    return {"ok": True, "share_url": payload["share_url"], "passcode": payload["passcode"],
            "host_key": payload["host_key"], "rotated": payload.get("rotated", False),
            "qr_bytes": len(photo), "message_id": getattr(msg, "message_id", None),
            "photo_message": bool(getattr(msg, "photo", None))}


async def remote_cmd(update, ctx):
    """Telegram /remote: send the remote-access URL + QR code; /remote rotate for a new code."""
    chat_id = _owner_chat(update)
    if chat_id is None:
        return
    args = getattr(ctx, "args", None) or []
    arg = (str(args[0]).strip().lower() if args else "")
    mode = "rotate" if arg in ("rotate", "change", "new") else "refresh" if arg in ("refresh", "qr") else "show"
    bot = _update_bot(update) or getattr(ctx, "bot", None)
    await _send_remote_access(bot, chat_id, mode)


async def text_handler(update, ctx):
    chat = getattr(update, "effective_chat", None)
    msg = getattr(update, "message", None)
    if chat is None or msg is None:
        return
    chat_id = int(chat.id)
    text = str(getattr(msg, "text", None) or "")
    if await _pairing_step(update, text):
        return
    if not _is_owner_chat(chat_id):
        return
    bot = _update_bot(update) or getattr(ctx, "bot", None)
    runtime = _runtime_for_loop()
    with _state_lock:
        state = _state(chat_id)
        phase = state.get("phase", "idle")

    if phase in ("idle", "pick_provider"):
        with _state_lock:
            st = _state(chat_id)
            if st.get("phase") in ("idle", "pick_provider"):
                st["phase"] = "pick_provider"
        ok = await _show_provider_picker(bot, chat_id, runtime=runtime)
        if not ok:
            with _state_lock:
                st = _chat_state.get(chat_id)
                if st is not None and st.get("phase") == "pick_provider":
                    st["phase"] = "idle"
        return

    if phase == "pick_model":
        await _send_text_async(bot, chat_id,
                               "Pick a model from the buttons above first, or use /provider.",
                               runtime=runtime)
        return

    if phase == "running":
        # Busy — offer to queue this task. Each pending prompt gets a unique
        # id so multiple "queue this?" prompts can coexist if the user spams.
        task = text.strip()
        if not task:
            return
        pending_id = None
        with _state_lock:
            st = _state(chat_id)
            if st.get("phase") == "running":
                st.setdefault("pending", {})
                st["pending_counter"] = st.get("pending_counter", 0) + 1
                pending_id = str(st["pending_counter"])
                st["pending"][pending_id] = task
            else:
                phase = str(st.get("phase") or "idle")
        if pending_id is not None:
            buttons = [[
                InlineKeyboardButton("✅ Yes, queue it", callback_data=f"q+:{pending_id}"),
                InlineKeyboardButton("❌ No",            callback_data=f"q-:{pending_id}"),
            ]]
            await _send_text_async(
                bot, chat_id,
                f"⏳ Currently busy performing a task.\n"
                f"Do you want to queue: \"{task[:200]}\" ?",
                reply_markup=InlineKeyboardMarkup(buttons), runtime=runtime)
            return
        if phase != "ready":
            return

    # phase == "ready"
    task = text.strip()
    if not task:
        return
    want_new, task = _parse_new_chat_task(task)
    with _state_lock:
        state = _state(chat_id)
        if want_new:
            state["history"] = None
            if not task:
                if state.get("phase") in ("ready", "running"):
                    state["phase"] = "ready"
                history = None
                ready_bare = True
            else:
                ready_bare = False
        else:
            ready_bare = False
    if want_new and not task:
        with _state_lock:
            live = _chat_state.get(chat_id)
            if live is not None and live.get("phase") != "running":
                live["phase"] = "ready"
        await _send_text_async(bot, chat_id, "🆕 New chat started. Send me the work to do.",
                               runtime=runtime)
        return
    # The chat to go on with is the app's; deleted there, there is nothing
    # to continue, so the task starts fresh and the question is not asked.
    history = state.get("history")
    if history:
        try:
            from WinGent.agent_conversation.service import conversation
            if not await asyncio.to_thread(conversation.get_session, history.get("session_id")):
                with _state_lock:
                    live = _chat_state.get(chat_id)
                    if live is not None:
                        live["history"] = None
                history = None
        except Exception:
            pass
    if history:
        done_hint = (history.get("done_message") or "")[:120]
        with _state_lock:
            live = _state(chat_id)
            live.setdefault("pending_continue", {})
            live["pending_counter"] = live.get("pending_counter", 0) + 1
            pending_id = str(live["pending_counter"])
            live["pending_continue"][pending_id] = task
            provider = live.get("provider")
            model = live.get("model")
        buttons = [
            [InlineKeyboardButton("🧠 Continue previous session", callback_data=f"c+:{pending_id}")],
            [InlineKeyboardButton("🆕 Start fresh",               callback_data=f"c-:{pending_id}")],
        ]
        await _send_text_async(
            bot, chat_id,
            f"I still remember the previous session ({done_hint}).\n"
            f"Run \"{task[:200]}\" as a continuation, or start fresh?",
            reply_markup=InlineKeyboardMarkup(buttons), runtime=runtime)
        return
    with _state_lock:
        live = _state(chat_id)
        provider = live.get("provider")
        model = live.get("model")
        display = live.get("model_display") or model
        if not provider or not model:
            live["phase"] = "idle"
            provider = model = None
        else:
            live["phase"] = "running"
            run_state = live
    if not provider or not model:
        await _send_text_async(
            bot, chat_id,
            "Please pick a provider and model first — send /provider to choose.",
            runtime=runtime)
        return
    provider_name = _provider_display_name(provider)
    await _send_text_async(
        bot, chat_id,
        f"📝 Running: {task}  ({provider_name} · {display})", runtime=runtime)
    loop = asyncio.get_running_loop()
    threading.Thread(
        target=_run_agent,
        args=(task, provider, model, chat_id, bot, loop, None, run_state, runtime),
        daemon=True,
    ).start()


async def callback_handler(update, ctx):
    query = getattr(update, "callback_query", None)
    if query is None:
        return
    message = getattr(query, "message", None)
    if message is None:
        return  # missing message: stay silent
    user = getattr(update, "effective_user", None) or getattr(query, "from_user", None)
    chat = getattr(update, "effective_chat", None) or getattr(message, "chat", None)
    if chat is None:
        return
    try:
        chat_id = int(chat.id)
    except Exception:
        return
    # Owner check BEFORE answering (BUG-054). A forged/different user id in a
    # private chat is ignored too. Non-owners get silence, not an answer.
    if user is not None:
        try:
            if int(getattr(user, "id", -1)) != chat_id:
                return
        except Exception:
            return
    if not _is_owner_chat(chat_id):
        return

    async def answer(text=None, alert=False):
        try:
            await query.answer(text=text, show_alert=bool(alert))
        except Exception:
            pass

    bot = _update_bot(update) or getattr(ctx, "bot", None) or getattr(message, "get_bot", lambda: None)()
    runtime = _runtime_for_loop()
    data = str(getattr(query, "data", "") or "")
    message_id = getattr(message, "message_id", None)

    if data.startswith("remote:"):
        action = data.split(":", 1)[1]
        if action in ("refresh", "rotate"):
            await answer()
            await _send_remote_access(bot, chat_id, "rotate" if action == "rotate" else "refresh")
        else:
            await answer()
        return

    if data.startswith(_CALLBACK_DATA_PREFIX):
        snap = _take_callback(data, chat_id, consume=False)
        if not snap:
            await answer("This menu has expired. Send /provider or /model again.", alert=True)
            return
        action = str(snap.get("action") or "")
        if action == "provider_page":
            await answer()
            providers = await asyncio.to_thread(_get_available_providers)
            page = int(snap.get("page") or 0)
            html, plain, markup, page, _ = _provider_picker_view(chat_id, providers, page)
            await _edit_text_async(bot, chat_id, message_id, html, parse_mode="HTML",
                                   fallback_text=plain, reply_markup=markup, runtime=runtime)
            return
        if action == "provider":
            provider_id = str(snap.get("provider") or "")
            providers = await asyncio.to_thread(_get_available_providers)
            prov = next((p for p in providers if p["id"] == provider_id), None)
            if not prov:
                await answer("That provider is no longer available.", alert=True)
                await _edit_text_async(
                    bot, chat_id, message_id,
                    "⚠️ That provider is no longer available. Send /provider to pick again.",
                    runtime=runtime)
                return
            with _state_lock:
                busy = (_chat_state.get(chat_id) or {}).get("phase") == "running"
            if busy:
                await answer("A task is running — wait or /stop before changing provider.", alert=True)
                return
            models = await _models_for_provider_async(provider_id)
            if not models:
                await answer("No models available for this provider right now.", alert=True)
                await _edit_text_async(
                    bot, chat_id, message_id,
                    f"⚠️ No models available for {prov['name']} right now. Check its API key or try again.",
                    runtime=runtime)
                return
            with _state_lock:
                st = _state(chat_id)
                st["provider"] = provider_id
                st["model"] = None
                st["model_display"] = None
                st["phase"] = "pick_model"
            _clear_persisted_selection(chat_id)
            await answer()
            page = int(snap.get("page") or 0)
            html, plain, markup, _, _ = _model_picker_view(chat_id, provider_id, prov["name"], models, page)
            await _edit_text_async(bot, chat_id, message_id, html, parse_mode="HTML",
                                   fallback_text=plain, reply_markup=markup, runtime=runtime)
            return
        if action == "model_page":
            provider_id = str(snap.get("provider") or "")
            page = int(snap.get("page") or 0)
            providers = await asyncio.to_thread(_get_available_providers)
            prov = next((p for p in providers if p["id"] == provider_id), None)
            if not prov:
                await answer("That provider is no longer available.", alert=True)
                return
            models = await _models_for_provider_async(provider_id)
            if not models:
                await answer("No models available for this provider right now.", alert=True)
                return
            total = max(1, (len(models) + PAGE_SIZE - 1) // PAGE_SIZE)
            if page < 0 or page >= total:
                await answer("That page is no longer available.", alert=True)
                page = max(0, min(page, total - 1))
            else:
                await answer()
            html, plain, markup, _, _ = _model_picker_view(chat_id, provider_id, prov["name"], models, page)
            await _edit_text_async(bot, chat_id, message_id, html, parse_mode="HTML",
                                   fallback_text=plain, reply_markup=markup, runtime=runtime)
            return
        if action == "model":
            provider_id = str(snap.get("provider") or "")
            model_id = str(snap.get("model") or "")
            providers = await asyncio.to_thread(_get_available_providers)
            prov = next((p for p in providers if p["id"] == provider_id), None)
            if not prov:
                await answer("That provider is no longer available.", alert=True)
                return
            models = await _models_for_provider_async(provider_id)
            match = next((m for m in models if m["id"] == model_id), None)
            if not match:
                await answer("That model is no longer available. Pick again.", alert=True)
                page = int(snap.get("page") or 0)
                html, plain, markup, _, _ = _model_picker_view(chat_id, provider_id, prov["name"], models, page)
                await _edit_text_async(bot, chat_id, message_id, html, parse_mode="HTML",
                                       fallback_text=plain, reply_markup=markup, runtime=runtime)
                return
            display = str(match.get("display_name") or match["id"])
            with _state_lock:
                st = _state(chat_id)
                running = st.get("phase") == "running"
                if running and st.get("provider") and st.get("provider") != provider_id:
                    reject = True
                else:
                    reject = False
                    st["provider"] = provider_id
                    st["model"] = match["id"]
                    st["model_display"] = display
                    if not running:
                        st["phase"] = "ready"
            if reject:
                await answer("A task is running — wait or /stop before changing provider.", alert=True)
                return
            _persist_selection(chat_id, provider_id, match["id"], display)
            await answer()
            sel_html, sel_plain = _selection_summary(providers, provider_id, display)
            note = ("A task is running; the new model is used for the next task." if running
                    else "Send a task whenever you're ready, or /help for all commands.")
            html = f"✅ <b>Selection saved</b>\n{sel_html}\n\n{_esc(note)}"
            plain = f"✅ Selection saved\n{sel_plain}\n\n{note}"
            await _edit_text_async(bot, chat_id, message_id, html, parse_mode="HTML",
                                   fallback_text=plain, runtime=runtime)
            return
        await answer("That menu is no longer valid. Send /provider or /model again.", alert=True)
        return

    # Legacy callbacks: provider:<id> / model:<id> kept working, but validated
    # against the live catalog and owner-gated above.
    if data.startswith("provider:"):
        provider_id = data.split(":", 1)[1]
        providers = await asyncio.to_thread(_get_available_providers)
        prov = next((p for p in providers if p["id"] == provider_id), None)
        if not prov:
            await answer("That provider is no longer available.", alert=True)
            await _edit_text_async(
                bot, chat_id, message_id,
                "⚠️ That provider is no longer available. Send /provider to pick again.",
                runtime=runtime)
            return
        with _state_lock:
            busy = (_chat_state.get(chat_id) or {}).get("phase") == "running"
        if busy:
            await answer("A task is running — wait or /stop before changing provider.", alert=True)
            return
        models = await _models_for_provider_async(provider_id)
        if not models:
            await answer("No models available for this provider right now.", alert=True)
            await _edit_text_async(
                bot, chat_id, message_id,
                f"⚠️ No models available for {prov['name']} right now. Check its API key or try again.",
                runtime=runtime)
            return
        with _state_lock:
            st = _state(chat_id)
            st["provider"] = provider_id
            st["model"] = None
            st["model_display"] = None
            st["phase"] = "pick_model"
        _clear_persisted_selection(chat_id)
        await answer()
        html, plain, markup, _, _ = _model_picker_view(chat_id, provider_id, prov["name"], models, 0)
        await _edit_text_async(bot, chat_id, message_id, html, parse_mode="HTML",
                               fallback_text=plain, reply_markup=markup, runtime=runtime)
        return

    if data.startswith("model:"):
        model_id = data.split(":", 1)[1]
        if len(f"model:{model_id}".encode("utf-8")) > 64:
            await answer("This model button is too old. Use /model instead.", alert=True)
            return
        with _state_lock:
            st = _state(chat_id)
            provider_id = st.get("provider")
            busy = st.get("phase") == "running"
        if not provider_id:
            with _state_lock:
                _state(chat_id)["phase"] = "idle"
            await answer("Session expired. Send /provider to start over.", alert=True)
            await _edit_text_async(
                bot, chat_id, message_id,
                "Session expired. Send /provider to start over.", runtime=runtime)
            return
        providers = await asyncio.to_thread(_get_available_providers)
        prov = next((p for p in providers if p["id"] == provider_id), None)
        if not prov:
            await answer("That provider is no longer available.", alert=True)
            return
        models = await _models_for_provider_async(provider_id)
        match = next((m for m in models if m["id"] == model_id), None)
        if not match:
            await answer("That model is not available for this provider. Pick again.", alert=True)
            return
        if busy:
            await answer("A task is running — wait or /stop before changing models.", alert=True)
            return
        display = str(match.get("display_name") or match["id"])
        with _state_lock:
            st = _state(chat_id)
            st["model"] = match["id"]
            st["model_display"] = display
            st["phase"] = "ready"
        _persist_selection(chat_id, provider_id, match["id"], display)
        await answer()
        sel_html, sel_plain = _selection_summary(providers, provider_id, display)
        html = (f"✅ <b>Selection saved</b>\n{sel_html}\n\n"
                "Send a task whenever you're ready, or /help for all commands.")
        plain = (f"✅ Selection saved\n{sel_plain}\n\n"
                 "Send a task whenever you're ready, or /help for all commands.")
        await _edit_text_async(bot, chat_id, message_id, html, parse_mode="HTML",
                               fallback_text=plain, runtime=runtime)
        return

    if data.startswith("q+:"):
        pending_id = data.split(":", 1)[1]
        with _state_lock:
            st = _state(chat_id)
            task = (st.get("pending") or {}).pop(pending_id, None)
            if task:
                st.setdefault("queue", []).append(task)
                qlen = len(st["queue"])
            else:
                qlen = 0
        if not task:
            await answer()
            await _edit_text_async(bot, chat_id, message_id,
                                   "(That prompt has already been handled.)", runtime=runtime)
            return
        await answer()
        await _edit_text_async(
            bot, chat_id, message_id,
            f"📥 Queued (position {qlen}): \"{task[:200]}\"\n"
            "Will run when the current task finishes.", runtime=runtime)
        # Edge case: agent finished in the milliseconds between the prompt
        # being sent and the user tapping Yes. Drain the queue now so the
        # queued task isn't stranded.
        _maybe_run_next_queued(chat_id, bot, asyncio.get_running_loop())
        return

    if data.startswith("q-:"):
        pending_id = data.split(":", 1)[1]
        with _state_lock:
            ( _state(chat_id).get("pending") or {}).pop(pending_id, None)
        await answer()
        await _edit_text_async(
            bot, chat_id, message_id,
            "👍 OK, won't queue it. I'll let you know once the current task is done.",
            runtime=runtime)
        return

    if data.startswith("c+:") or data.startswith("c-:"):
        pending_id = data.split(":", 1)[1]
        continue_prev = data.startswith("c+:")
        with _state_lock:
            st = _state(chat_id)
            task = (st.get("pending_continue") or {}).pop(pending_id, None)
            if task:
                if not continue_prev:
                    st["history"] = None  # Start fresh → destroy old context
                provider = st.get("provider")
                model = st.get("model")
                history = st.get("history")  # None on fresh
                expired = not provider or not model
                queued = False
                if not expired:
                    if st.get("phase") == "ready":
                        st["phase"] = "running"
                    else:
                        st.setdefault("queue", []).append(task)
                        queued = True
                display = st.get("model_display") or model
                run_state = st
            else:
                provider = model = history = None
                expired = queued = False
                display = ""
                run_state = None
        if not task:
            await answer()
            await _edit_text_async(bot, chat_id, message_id,
                                   "(That prompt has already been handled.)", runtime=runtime)
            return
        if expired:
            with _state_lock:
                _state(chat_id)["phase"] = "idle"
            await answer()
            await _edit_text_async(bot, chat_id, message_id,
                                   "Session expired. Send /provider to start over.",
                                   runtime=runtime)
            return
        await answer()
        if queued:
            try:
                await _edit_text_async(
                    bot, chat_id, message_id,
                    f"⏳ Another task started in the meantime — queued: \"{task[:200]}\"",
                    runtime=runtime)
            except Exception:
                logger.warning("could not edit continue/fresh prompt", exc_info=False)
            _maybe_run_next_queued(chat_id, bot, asyncio.get_running_loop())
            return
        provider_name = _provider_display_name(provider)
        label = "continuing previous session" if continue_prev else "fresh session"
        try:
            await _edit_text_async(
                bot, chat_id, message_id,
                f"📝 Running ({label}): {task[:200]}  ({provider_name} · {display})",
                runtime=runtime)
        except Exception:
            logger.warning("could not edit continue/fresh prompt", exc_info=False)
        threading.Thread(
            target=_run_agent,
            args=(task, provider, model, chat_id, bot,
                  asyncio.get_running_loop(), history, run_state, runtime),
            daemon=True,
        ).start()
        return
    await answer()


# ── scratchpad streaming ─────────────────────────────────────────────────────

def _monitor_scratchpad(chat_id, bot, loop, stop_event, start_pos):
    """Tail SCRATCHPAD_PATH and forward each new non-empty line to the chat.

    Polls every SCRATCHPAD_POLL_SEC seconds. start_pos is the byte offset
    the file was at when the task began — we only forward content written
    AFTER that, so old milestones from previous tasks aren't replayed.
    Exits when stop_event is set, after one final sweep to flush any tail.
    Lines are split by UTF-16 code units (BUG-055) and every send goes through
    the central guard (no dedupe — repeated progress lines are kept)."""
    last_pos = start_pos

    def _read_and_forward():
        nonlocal last_pos
        if not SCRATCHPAD_PATH.exists():
            # File was deleted (e.g. AgentService.__init__ wiping the
            # scratchpad). Reset so the next poll re-reads the whole new
            # file from the top instead of seeking past its end.
            last_pos = 0
            return
        try:
            # Defensive: if the file shrank below last_pos it was truncated
            # or rotated; restart from byte 0 so we don't slice into the
            # middle of fresh content and stream a fragment.
            try:
                current_size = SCRATCHPAD_PATH.stat().st_size
                if current_size < last_pos:
                    last_pos = 0
            except Exception:
                pass
            with open(SCRATCHPAD_PATH, "r", encoding="utf-8", errors="replace") as f:
                f.seek(last_pos)
                new_content = f.read()
                if not new_content:
                    return
                last_pos = f.tell()
        except Exception as exc:
            logger.warning("Scratchpad read error: %s", _scrub(exc))
            return
        for raw in new_content.splitlines():
            line = raw.strip()
            if not line:
                continue
            for piece in _utf16_chunks(line, TG_CHUNK_UNITS):
                _send_chat(bot, chat_id, piece, loop)

    while not stop_event.is_set():
        _read_and_forward()
        stop_event.wait(SCRATCHPAD_POLL_SEC)

    # Final sweep — catches any line written between the last poll and the
    # stop_event being set (e.g. the agent's very last milestone).
    _read_and_forward()


# ── agent runner (worker thread) ─────────────────────────────────────────────

def _format_duration(seconds) -> str:
    try:
        secs = max(0, int(round(float(seconds))))
    except Exception:
        secs = 0
    if secs < 60:
        return f"{secs}s"
    mins, rem = divmod(secs, 60)
    if mins < 60:
        return f"{mins}m {rem}s"
    hours, mins = divmod(mins, 60)
    return f"{hours}h {mins}m {rem}s"


def _task_preview(task, limit: int = 160) -> str:
    text = " ".join(str(task or "").split())
    if len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def _task_header_html(icon: str, title: str, task: str, provider_name: str,
                      display: str, duration: str) -> tuple:
    preview = _task_preview(task)
    html = (
        f"{icon} <b>{_esc(title)}</b>\n"
        f"<b>Task:</b> {_esc(preview) if preview else '(empty)'}\n"
        f"<b>Model:</b> {_esc(provider_name)} · {_esc(display)}\n"
        f"<b>Duration:</b> {_esc(duration)}"
    )
    plain = (
        f"{icon} {title}\n"
        f"Task: {preview if preview else '(empty)'}\n"
        f"Model: {provider_name} · {display}\n"
        f"Duration: {duration}"
    )
    return html, plain


def _run_agent(task, provider, model, chat_id, bot, loop, prior_history=None,
               run_state=None, runtime=None):
    """Run the agent and send the FULL final answer (or error/waiting card)
    back to the chat. Streams scratchpad milestones live while the agent
    works. Pops a compact pill for the Windows user, and the app shows the
    task as a message sent from its chat box, "sent via: Telegram" over it,
    and runs it like one (ui/service.py start_run_from_telegram). Restores
    phase to 'ready'. prior_history names the chat to go on with; the finished
    run's chat and done line are kept in _chat_state["history"] for the next
    task. run_state is the chat's state dict at spawn time — the finally block
    only writes back if it is still the live dict (identity check), so a
    /reset or /new mid-run can't be undone by this run finishing later."""
    # A queued/follow-up message can also say "new chat me ...": start a
    # fresh chat for it (no prior session) and run the remaining text.
    want_new, parsed_task = _parse_new_chat_task(task)
    if want_new and not parsed_task:
        # Bare "new chat": handle it like the ready phase — clear the old
        # memory, run nothing, and tell the person to send the work.
        with _state_lock:
            st = _chat_state.get(chat_id)
            if st is not None and st is run_state and st.get("phase") == "running":
                st["history"] = None
                st["phase"] = "ready"
        _send_chat(bot, chat_id, "🆕 New chat started. Send me the work to do.", loop, wait=True)
        _maybe_run_next_queued(chat_id, bot, loop)
        return
    if want_new and parsed_task:
        task = parsed_task
        prior_history = None
    # Compact "Telegram task in progress" indicator. Best-effort — never let
    # UI fluff block the actual task.
    from WinGent.windows.remote_connection.banner import StatusBanner, CoderBannerManager
    task_banner = StatusBanner(compact=True)
    try:
        task_banner.show()
    except Exception:
        logger.warning("could not show task banner", exc_info=False)
    # Expands the orb pill into an embedded terminal panel (streamed lines +
    # todo checklist + minion spinner rows) while the main agent is halted in
    # cli_await, then collapses back. Drives the same task_banner. Best-effort.
    coder_mgr = CoderBannerManager(task_banner)

    # Reset the milestone scratchpad to empty before starting the monitor.
    # AgentService.__init__ wipes the entire scratchpad/ directory in
    # _cleanup_scratchpad() — so if we snapshotted the file's current size
    # here and the agent then deleted + rewrote it, the monitor's last_pos
    # would point mid-way into the fresh content and we'd stream a
    # fragment (e.g. "ome." instead of "Verified: …Edge.") to the chat.
    # Deleting the file ourselves up front and starting from byte 0 keeps
    # the monitor aligned with whatever the agent writes next. Best-effort
    # — a failure here just degrades us back to the old (buggy) behavior.
    try:
        if SCRATCHPAD_PATH.exists():
            SCRATCHPAD_PATH.unlink()
    except Exception:
        logger.warning("could not reset milestone scratchpad", exc_info=False)
    start_pos = 0
    outcome = {}            # the app's ending: status, message, the chat's session_id
    run_status = "error"
    run_message = ""
    stop_event = threading.Event()
    monitor = threading.Thread(
        target=_monitor_scratchpad,
        args=(chat_id, bot, loop, stop_event, start_pos),
        daemon=True,
        name=f"telegram-scratchpad-{chat_id}",
    )
    monitor.start()

    runtime_for_run = runtime if runtime is not None else _runtime_for_loop(loop)
    provider_name = _provider_display_name(provider)
    display = str(model_display_for(provider, model, run_state))
    started_at = time.monotonic()

    def _on_recording(folder, video_path):
        """Recorder completion hook (recorder thread): validate/capture the
        safe recording reference then spawn delivery on the bot loop. Never
        blocks the recorder and never raises into it (BUG-044)."""
        try:
            ref, reason = _validate_recording(folder, video_path)
            if ref:
                with _state_lock:
                    _last_recordings[chat_id] = dict(ref)
                _enqueue_recording_delivery(
                    chat_id, ref, bot, loop, runtime_for_run,
                    caption_hint=f"🎥 Task recording — {_task_preview(task, 160)}")
            elif reason == "too_large":
                _enqueue_notice(
                    chat_id,
                    "⚠️ This task recording is larger than Telegram's 50 MB limit, "
                    "so it can't be sent here.",
                    bot, loop, runtime_for_run)
        except Exception:
            logger.warning("telegram recording callback failed", exc_info=False)

    try:
        # Pipe each step's formatted response (thinking + next_goal +
        # memory, with action stripped) into the compact banner.
        def _banner_update(text: str) -> None:
            try:
                task_banner.update(text)
            except Exception:
                logger.warning("banner.update failed", exc_info=False)

        from WinGent.ui import service as app_service
        finished = threading.Event()

        def _done(run_outcome, session_id):
            outcome.update(run_outcome or {})
            outcome["session_id"] = session_id
            finished.set()

        code, started = app_service.start_run_from_telegram(
            task, provider, model,
            session_id=(prior_history or {}).get("session_id"),
            text_callback=_banner_update,
            cli_callback=coder_mgr.handle_event,
            on_done=_done,
            on_recording=_on_recording,
        )
        if code != 200 or started.get("status") != "started":
            raise RuntimeError(started.get("error") or f"the app did not start the run ({code})")
        # Bounded liveness guard: wait until the app's done hook runs, but if
        # the app's run thread is dead and the done hook never arrived (BUG-056)
        # stop waiting instead of hanging the chat in "running" forever.
        while True:
            if finished.wait(0.5):
                break
            try:
                run_thread = getattr(app_service, "_run_thread", None)
                alive = bool(run_thread is not None and run_thread.is_alive())
            except Exception:
                alive = True
            if not alive:
                if finished.wait(1.0):
                    break
                break
        if not outcome:
            outcome = {"status": "error",
                       "message": "The run ended unexpectedly before reporting a result."}
        result = {"status": outcome.get("status") or "error",
                  "message": outcome.get("message") or ""}
        # Stop the monitor BEFORE the done message so the final scratchpad
        # sweep happens first — keeps the chat in correct chronological order.
        stop_event.set()
        monitor.join(timeout=SCRATCHPAD_POLL_SEC + 2)

        run_status = result.get("status") if isinstance(result, dict) else "success"
        run_message = (result.get("message") if isinstance(result, dict) else "") or ""
        duration = _format_duration(time.monotonic() - started_at)
        if run_status == "success":
            header_html, header_plain = _task_header_html(
                "✅", "Task completed", task, provider_name, display, duration)
            _send_answer_sync(bot, chat_id, loop, run_message,
                              header_html, header_plain,
                              runtime=runtime_for_run, timeout=90.0)
        elif run_status == "error":
            header_html, header_plain = _task_header_html(
                "❌", "Task failed", task, provider_name, display, duration)
            body = run_message or "The run failed without an error message."
            _send_answer_sync(bot, chat_id, loop, body,
                              header_html, header_plain,
                              runtime=runtime_for_run, timeout=90.0)
        else:  # incomplete / waiting
            header_html, header_plain = _task_header_html(
                "⚠️", "Task stopped without completing", task, provider_name, display, duration)
            body = run_message or "The task did not finish."
            _send_answer_sync(bot, chat_id, loop, body,
                              header_html, header_plain,
                              runtime=runtime_for_run, timeout=90.0)
    except Exception as e:
        logger.warning("agent error: %s", _scrub(e))
        run_status = "error"
        run_message = _scrub(str(e))
        stop_event.set()
        monitor.join(timeout=SCRATCHPAD_POLL_SEC + 2)
        duration = _format_duration(time.monotonic() - started_at)
        header_html, header_plain = _task_header_html(
            "❌", "Task failed", task, provider_name, display, duration)
        body = run_message or "The run could not be started."
        _send_answer_sync(bot, chat_id, loop, body,
                          header_html, header_plain,
                          runtime=runtime_for_run, timeout=90.0)
    finally:
        if not stop_event.is_set():
            stop_event.set()
        try:
            task_banner.close()
        except Exception:
            pass
        try:
            coder_mgr.close_all()
        except Exception:
            pass
        # What the next task needs of this run: the app keeps the memory (the
        # saved chat); the bot keeps which chat to go on with, and how the run
        # ended for the continue / start fresh question. None when the run
        # never started: the previous chat stays.
        new_history = None
        if outcome.get("session_id"):
            if run_status == "success":
                done_message = f"Task completed: {run_message}"
            elif run_status == "error":
                done_message = f"Agent terminated (error / provider): {run_message}"
            else:
                done_message = f"Agent stopped before completing: {run_message}"
            new_history = {"session_id": outcome["session_id"], "task": task,
                           "done_message": done_message.strip().rstrip(":")}
        with _state_lock:
            state = _chat_state.get(chat_id)
            # "state is run_state" gates on THIS run still owning the chat:
            # /reset, /new and /start replace the whole dict, and the user may
            # have already started a NEW run on the fresh dict while this
            # zombie was finishing — its phase=="running" belongs to that run,
            # so writing here would resurrect wiped memory into the new session
            # and prematurely flip the new run's phase. new_history is None
            # when the run produced no steps (ctor failure, crash before
            # step 1) — keep the previous memory instead of wiping it.
            if state is not None and state is run_state and state.get("phase") == "running":
                if new_history is not None:
                    state["history"] = new_history
                state["phase"] = "ready"
        # Drain one queued task if any — keeps phase='running' if it spawns.
        _maybe_run_next_queued(chat_id, bot, loop)


def model_display_for(provider, model, run_state):
    """The model display label for the run (the selected state's label when it
    still matches this provider/model, else the id)."""
    try:
        if isinstance(run_state, dict) and run_state.get("model") == model:
            if run_state.get("provider") == provider and run_state.get("model_display"):
                return run_state.get("model_display")
    except Exception:
        pass
    return model


# ── entry points ─────────────────────────────────────────────────────────────

async def _on_error(update, context):
    err = context.error
    # Benign: user tapped the same inline button twice, so the edit produces
    # identical content. Telegram rejects it; swallow quietly.
    if isinstance(err, BadRequest) and "Message is not modified" in str(err):
        return
    try:
        tb = "".join(traceback.format_exception(type(err), err, err.__traceback__))
    except Exception:
        tb = str(err)
    logger.error("Unhandled exception in telegram handler: %s\n%s",
                 _scrub(err), _scrub(tb))


# ── TLS verification for the Telegram connection ──────────────────────────
# Some machines run HTTPS interception (antivirus / corporate proxy) whose
# root cert isn't in certifi. There the bot died with "CERTIFICATE_VERIFY_FAILED:
# unable to get local issuer certificate". We probe once at startup
# (utils/tls.py): certifi's bundle, then the Windows certificate store, which
# holds the interceptor's root. Verification is never turned off: when even
# Windows rejects the certificate, the bot does not start, and the message
# says what to do. A certificate error is exactly what an attacker in the
# middle of the connection produces, so it must never weaken the connection.
_SSL_VERIFY_UNSET = object()
_SSL_VERIFY = _SSL_VERIFY_UNSET


def _telegram_ssl_verify():
    """Return the httpx `verify` setting for talking to api.telegram.org.

    Probes (cached): certifi bundle → Windows certificate store. Raises
    TLSError when neither verifies the host."""
    global _SSL_VERIFY
    if _SSL_VERIFY is not _SSL_VERIFY_UNSET:
        return _SSL_VERIFY
    try:
        verify = verified_context("https://api.telegram.org")
    except TLSError:
        raise
    except Exception:
        # No certificate problem seen, just no network right now (offline,
        # a VPN reconnecting). Keep verification on and do not cache, so
        # the bot's next start attempt probes again.
        return True
    _SSL_VERIFY = verify
    return verify


def _build_telegram_app(token: str):
    """Build a python-telegram-bot Application with all handlers wired.

    `post_init` is the hook python-telegram-bot calls once after the bot
    finishes initialising but before polling starts — perfect spot to send
    the "WinGent online" announcement + provider picker to the saved owner.
    """
    # Resolve TLS verification once (handles antivirus / proxy TLS
    # interception). The bot and the long-poll updater each need their OWN
    # request object; the updater's read_timeout must exceed the poll timeout
    # (default 10 s) so long polling doesn't time out mid-wait. Media uploads
    # (task recordings) get a generous 120 s write timeout.
    verify = _telegram_ssl_verify()
    app = (
        Application.builder()
        .token(token)
        .request(HTTPXRequest(media_write_timeout=120,
                              httpx_kwargs={"verify": verify}))
        .get_updates_request(
            HTTPXRequest(read_timeout=20, httpx_kwargs={"verify": verify})
        )
        .post_init(_post_init)
        .build()
    )
    app.add_error_handler(_on_error)
    app.add_handler(TypeHandler(Update, _on_any_update), group=-1)
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("info", info_cmd))
    app.add_handler(CommandHandler("models", models_cmd))
    app.add_handler(CommandHandler("model", model_cmd))
    app.add_handler(CommandHandler("provider", provider_cmd))
    app.add_handler(CommandHandler("status", status_cmd))
    app.add_handler(CommandHandler("stop", stop_cmd))
    app.add_handler(CommandHandler("new", new_cmd))
    app.add_handler(CommandHandler("reset", reset_cmd))
    app.add_handler(CommandHandler("video", video_cmd))
    app.add_handler(CommandHandler("last", video_cmd))
    app.add_handler(CommandHandler("remote", remote_cmd))
    app.add_handler(CallbackQueryHandler(callback_handler))
    # New messages only: an edit, a channel post, or a business or guest
    # message (whose chat id can equal the owner's) never reaches text_handler.
    app.add_handler(MessageHandler(filters.UpdateType.MESSAGE & filters.TEXT & ~filters.COMMAND,
                                   text_handler))
    return app


_BOT_THREAD: threading.Thread | None = None


def _try_acquire_bot_lock():
    """Per-user cross-process lock so only one WinGent window polls Telegram.

    Returns the open fd when held, None when another process holds it, or -1
    when this filesystem cannot lock (poll anyway, as before). The OS drops
    the lock when its holding process exits, however it exits.
    """
    try:
        root = data_root()
        root.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(root / ".telegram_bot.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return -1
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        if os.name == "nt":
            import errno
            import msvcrt
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            except OSError as e:
                os.close(fd)
                return None if e.errno in (errno.EACCES, errno.EDEADLK) else -1
        else:
            import fcntl
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                return None
            except OSError:
                os.close(fd)
                return -1
    except OSError:
        try:
            os.close(fd)
        except OSError:
            pass
        return -1
    return fd


def _stderr(msg: str) -> None:
    """Loud print to the terminal where python app.py is running — bypasses
    whatever logging config is in effect so the user actually sees it. The
    text is always scrubbed of tokens/secrets."""
    print(f"[telegram] {_scrub(msg)}", file=sys.stderr, flush=True)


def _wake_runtime(runtime) -> None:
    try:
        ev = runtime.get("async_stop")
        if ev is not None:
            ev.set()
    except Exception:
        pass


async def _stop_aware_sleep(runtime, seconds: float) -> None:
    stop_event = runtime["stop_event"]
    deadline = time.monotonic() + max(0.0, float(seconds))
    ev = runtime.get("async_stop")
    while not stop_event.is_set() and time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        step = min(0.25, max(0.0, remaining))
        if ev is not None:
            try:
                await asyncio.wait_for(ev.wait(), timeout=step)
                return
            except asyncio.TimeoutError:
                pass
        else:
            await asyncio.sleep(step)


async def _start_polling_stop_aware(tg_app, runtime) -> None:
    """Start the updater's polling with bootstrap_retries=0 and our own
    stop-aware NetworkError/RetryAfter retry loop. health gets scrubbed
    last_error; Conflict warnings stay quiet (one line)."""
    from telegram.error import Conflict
    stop_event = runtime["stop_event"]
    updater = tg_app.updater
    conflict_warned = {"value": False}
    last_err_log = {"at": 0.0}

    def _on_polling_error(exc):
        if isinstance(exc, Conflict):
            if not conflict_warned["value"]:
                conflict_warned["value"] = True
                _stderr("another Telegram poller is using this bot — waiting for it to stop")
            return
        now = time.monotonic()
        if now - last_err_log["at"] >= 15.0:
            last_err_log["at"] = now
            _stderr(f"Telegram polling error ({type(exc).__name__}) — retrying")
        _health_error(runtime, f"polling error ({type(exc).__name__})")

    delay = 2.0
    while not stop_event.is_set() and runtime.get("epoch") == _BOT_EPOCH:
        try:
            await updater.start_polling(allowed_updates=Update.ALL_TYPES,
                                        bootstrap_retries=0,
                                        error_callback=_on_polling_error)
            return
        except (NetworkError, RetryAfter) as e:
            if stop_event.is_set():
                return
            wait = delay
            if isinstance(e, RetryAfter):
                ra = getattr(e, "retry_after", None)
                try:
                    val = ra.total_seconds() if hasattr(ra, "total_seconds") else float(ra)
                    wait = max(1.0, min(float(val), 60.0))
                except Exception:
                    wait = delay
            _health_error(runtime, f"Telegram unreachable ({type(e).__name__})")
            _stderr(f"Telegram unreachable ({type(e).__name__}: "
                    f"{_scrub(str(e))[:160]}) — retrying in {int(wait)}s")
            await _stop_aware_sleep(runtime, wait)
            delay = min(delay * 2, 30)


async def _cleanup_application(tg_app) -> None:
    """Cleanup in the exact order: updater.stop() only if running, then
    app.stop() only if running, then app.shutdown(). Never calls a stop twice
    and never raises."""
    updater = getattr(tg_app, "updater", None)
    if updater is not None:
        try:
            if bool(getattr(updater, "running", False)):
                await updater.stop()
        except Exception as e:
            logger.warning("updater.stop failed: %s", _scrub(e))
    try:
        if bool(getattr(tg_app, "running", False)):
            await tg_app.stop()
    except Exception as e:
        logger.warning("application.stop failed: %s", _scrub(e))
    try:
        shutdown = getattr(tg_app, "shutdown", None)
        if shutdown is not None:
            await shutdown()
    except Exception as e:
        logger.warning("application.shutdown failed: %s", _scrub(e))


async def _run_bot_until_stopped(tg_app, runtime=None):
    """Manual lifecycle replacement for Application.run_polling().

    run_polling() messes with signals and assumes it owns the main thread;
    we want to drive it from a worker thread so we do it step by step.

    Order: initialize → start → post_init → start_polling(bootstrap_retries=0
    + stop-aware retries). This function alone owns PTB cleanup in `finally`:
    updater.stop (if running) → app.stop (if running) → app.shutdown.

    `runtime` carries {stop_event, loop, async_stop, app, epoch, ...}; stop_bot
    sets stop_event and wakes async_stop via call_soon_threadsafe.
    """
    if runtime is None:
        runtime = _new_runtime("", _BOT_EPOCH)
    stop_event = runtime["stop_event"]
    loop = asyncio.get_running_loop()
    runtime["loop"] = loop
    runtime["app"] = tg_app
    async_stop = runtime.get("async_stop")
    if async_stop is None:
        async_stop = asyncio.Event()
        runtime["async_stop"] = async_stop
    if stop_event.is_set():
        async_stop.set()
    _health_set(runtime, state="starting", polling=False, initialized=False,
                stopping=False)
    try:
        if stop_event.is_set():
            return
        await tg_app.initialize()
        runtime["initialized"] = True
        _health_set(runtime, initialized=True)
        if stop_event.is_set():
            return
        await tg_app.start()
        if stop_event.is_set():
            return
        # Application.post_init() is only invoked by run_polling(), not by the
        # manual initialize+start path above. Call our startup announcement
        # explicitly so the saved owner gets the "WinGent online" message.
        try:
            await _post_init(tg_app)
        except Exception as e:
            logger.error("post_init failed: %s", _scrub(e))
        username = ""
        try:
            bot = getattr(tg_app, "bot", None)
            username = str(getattr(bot, "username", "") or "").strip()
            if not username and bot is not None and hasattr(bot, "get_me"):
                try:
                    me = await bot.get_me()
                    username = str(getattr(me, "username", "") or "").strip()
                except Exception:
                    username = ""
        except Exception:
            username = ""
        if username:
            _health_set(runtime, bot_username=username)
        if stop_event.is_set():
            return
        await _start_polling_stop_aware(tg_app, runtime)
        if stop_event.is_set():
            return
        _health_set(runtime, state="polling", polling=True, stopping=False,
                    last_ok=_now_iso(), last_error="")
        _stderr("polling loop is live")
        # Park here until stop_bot wakes async_stop (or a cancel tears down).
        if stop_event.is_set():
            async_stop.set()
        await async_stop.wait()
    except asyncio.CancelledError:
        raise
    finally:
        _health_set(runtime, state="stopping", stopping=True, polling=False)
        try:
            await _cleanup_application(tg_app)
        finally:
            _health_set(runtime, state="stopped", stopping=False, polling=False,
                        initialized=False)


def _runner(runtime):
    """Bot worker thread body: acquires the single-instance lock with
    stop-aware waits, then runs the loop with stop-aware network retries and
    scrubbed tracebacks. Closes its own lock fd only in this thread's finally."""
    token = runtime["token"]
    stop_event = runtime["stop_event"]
    lock_fd = None
    waiting = False
    try:
        while not stop_event.is_set() and runtime.get("epoch") == _BOT_EPOCH:
            lock_fd = _try_acquire_bot_lock()
            if lock_fd is not None:
                break
            if not waiting:
                _stderr("another WinGent instance is already running the Telegram bot — waiting for it to close")
                waiting = True
            stop_event.wait(2.0)
        if lock_fd is None:
            return
        _stderr("starting bot")
        delay = 5
        while not stop_event.is_set() and runtime.get("epoch") == _BOT_EPOCH:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            runtime["loop"] = loop
            runtime["async_stop"] = None
            try:
                tg_app = _build_telegram_app(token)
                runtime["app"] = tg_app
                loop.run_until_complete(_run_bot_until_stopped(tg_app, runtime))
                return
            except InvalidToken:
                _health_error(runtime,
                              "Invalid bot token — reconnect with a fresh token from @BotFather.",
                              state="error")
                _health_set(runtime, last_error_at=_now_iso(), initialized=False,
                            polling=False, stopping=False)
                _stderr("BOT NOT STARTED: Invalid bot token — reconnect with a fresh token from @BotFather.")
                return
            except TLSError as e:
                _health_error(runtime, str(e), state="error")
                _stderr(f"BOT NOT STARTED: {_scrub(e)}")
                return
            except (NetworkError, RetryAfter) as e:
                if stop_event.is_set():
                    return
                msg = _scrub(f"Telegram unreachable ({type(e).__name__}: {str(e)[:160]})")
                _health_error(runtime, msg)
                _stderr(f"{msg} — retrying in {delay}s")
                if stop_event.wait(delay):
                    return
                delay = min(delay * 2, 60)
            except Exception as e:
                if stop_event.is_set():
                    return
                tb = _scrub(traceback.format_exc())
                _health_error(runtime, f"{type(e).__name__}: {e}"[:300], state="error")
                _stderr("BOT CRASHED: " + _scrub(repr(e)))
                try:
                    print(tb, file=sys.stderr, flush=True)
                except Exception:
                    pass
                return
            finally:
                try:
                    if not loop.is_closed():
                        pending = list(asyncio.all_tasks(loop))
                        for t in pending:
                            t.cancel()
                        if pending:
                            loop.run_until_complete(
                                asyncio.gather(*pending, return_exceptions=True))
                except Exception:
                    pass
                try:
                    if not loop.is_closed():
                        loop.close()
                except Exception:
                    pass
                runtime["loop"] = None
                runtime["async_stop"] = None
    finally:
        if lock_fd not in (None, -1):
            try:
                os.close(lock_fd)
            except OSError:
                pass
        with _health_lock:
            if runtime.get("state") != "error":
                runtime["state"] = "stopped"
            runtime["polling"] = False
            runtime["initialized"] = False
            runtime["stopping"] = False
            runtime["loop"] = None
            runtime["app"] = None
            runtime["thread_stopped"] = True


def start_bot() -> bool:
    """Start the Telegram bot polling on a daemon thread.

    Rejects an old runtime whose thread is still alive. Prints loud messages
    to stderr at each milestone (always scrubbed). Returns True when a bot
    thread is running, False when no token is configured."""
    global _BOT_THREAD, _runtime, _BOT_EPOCH
    # httpx logs every request URL at INFO, and Telegram's API URL contains the
    # bot token — keep that logger quiet so the token never lands in app logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    with _lifecycle_lock:
        rt = _runtime
        if rt is not None and rt.get("thread") is not None and rt["thread"].is_alive():
            _stderr("start_bot() called but the bot is already running — skipping.")
            return True
        token = _resolve_token()
        if not token:
            _stderr(
                f"BOT NOT STARTED: TELEGRAM_BOT_TOKEN not found in {_ENV_FILE}. "
                "Connect the bot in Settings, or paste your @BotFather token there."
            )
            return False
        # Never include any part of the token in user-facing output.
        _BOT_EPOCH += 1
        runtime = _new_runtime(token, _BOT_EPOCH)
        thread = threading.Thread(target=_runner, args=(runtime,),
                                  daemon=True, name="telegram-bot")
        runtime["thread"] = thread
        _runtime = runtime
        _BOT_THREAD = thread
        thread.start()
        return True


def stop_bot(timeout: float = 35.0) -> bool:
    """Stop the current bot runtime cleanly and bounded.

    Sets the runtime stop_event, wakes its asyncio stop event with
    loop.call_soon_threadsafe, then joins the worker thread outside the
    lifecycle lock (never self-joining). The worker alone cleans up PTB
    (updater.stop → app.stop → app.shutdown) and closes its lock fd. Returns
    True when no bot thread is left alive, False when it is still stopping
    (health shows stopping=True). Safe when the bot never started."""
    global _BOT_EPOCH
    with _lifecycle_lock:
        rt = _runtime
        if rt is None:
            return True
        stop_event = rt.get("stop_event")
        if stop_event is not None:
            stop_event.set()
        thread = rt.get("thread")
        loop = rt.get("loop")
        rt["stopping"] = True
        if str(rt.get("state") or "") != "error":
            rt["state"] = "stopping"
        rt["polling"] = False
    if loop is not None:
        try:
            if not loop.is_closed():
                loop.call_soon_threadsafe(_wake_runtime, rt)
        except Exception:
            pass
    if thread is not None and thread is threading.current_thread():
        return False   # never self-join
    if thread is not None:
        thread.join(timeout=timeout)
    alive = bool(thread is not None and thread.is_alive())
    with _lifecycle_lock:
        rt = _runtime
        if rt is not None and rt.get("thread") is thread:
            if not alive:
                _BOT_EPOCH += 1
                rt["stopping"] = False
                rt["polling"] = False
                rt["initialized"] = False
                if str(rt.get("state") or "") != "error":
                    rt["state"] = "stopped"
            else:
                rt["stopping"] = True
                if str(rt.get("state") or "") != "error":
                    rt["state"] = "stopping"
    return not alive


def restart_bot(timeout: float = 35.0) -> bool:
    """Serialized stop → start under the operation lock. Returns True when
    the bot thread was started, False when the old one didn't stop in time or
    no token is configured."""
    with _operation_lock:
        if not stop_bot(timeout=timeout):
            _stderr("Telegram bot did not stop in time — reconnect aborted")
            with _health_lock:
                rt = _runtime
                if rt is not None:
                    rt["state"] = "stopping"
                    rt["stopping"] = True
            return False
        return bool(start_bot())


def main():
    """Standalone entry — for testing without launching the full WinGent app."""
    token = _resolve_token()
    if not token:
        raise SystemExit(
            f"TELEGRAM_BOT_TOKEN not found in {_ENV_FILE}\n"
            "(create the bot via @BotFather first, then add the token to that file)."
        )
    tg_app = _build_telegram_app(token)
    code = _pair_code()
    if code:
        print(f"Not paired yet. Send this code to your bot in Telegram: {code}", flush=True)
    logger.info("Telegram bot polling started (main thread)")
    tg_app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    main()
