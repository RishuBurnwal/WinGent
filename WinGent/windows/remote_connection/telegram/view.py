"""Flask Blueprint for the Windows Telegram surface.

Mirror of the macOS view.py, adapted so app.py's single
`from ...view import telegram_bp, start_bot` works on Windows. Routes:

  GET  /api/telegram/status       → connection + truthful health fields
  POST /api/telegram/connect      → kicks off the guided walkthrough (Edge)
  POST /api/telegram/disconnect   → clears credentials, stops the bot, clears state
  POST /api/telegram/reconnect    → restarts the bot (token required, background)

All token lookups read ONLY the .env (WinGent.env_file), never env vars: the
bot treats that file as its single source of truth.
"""
import json
import logging
import threading
import time
import urllib.request

from flask import Blueprint, jsonify
from WinGent.utils.errors import error_text

# Re-export start_bot so app.py's
#   from WinGent.windows.remote_connection.telegram.view import telegram_bp, start_bot
# works from a single import line, matching app.py:921.
# _ENV_FILE comes from service.py too (WinGent.env_file): one source of truth.
from .service import (start_bot, stop_bot, restart_bot, clear_runtime_state,  # noqa: F401
                      get_health, set_restarting, _scrub,
                      _ENV_FILE, _set_keys_in_file, _resolve_token, _pair_code,
                      _resolve_owner_chat_id, _telegram_ssl_verify)

logger = logging.getLogger(__name__)

telegram_bp = Blueprint("telegram_windows", __name__)

# Cached getMe result for the configured token. Failures are never cached as
# a username: they only throttle the short-timeout fallback (BUG-050). The
# runtime health's captured username is preferred, so status polling does not
# make a network call once the bot is running.
_username_lock = threading.Lock()
_username_fetch_lock = threading.Lock()
_bot_username_cache: dict | None = None

_USERNAME_OK_TTL = 3600.0
_USERNAME_FAIL_TTL = 30.0


def clear_username_cache() -> None:
    """Forget the cached @bot username (token changed / disconnected / reset)."""
    global _bot_username_cache
    with _username_lock:
        _bot_username_cache = None


def _cache_username(token: str, username: str) -> None:
    global _bot_username_cache
    with _username_lock:
        _bot_username_cache = {
            "token": token, "username": username,
            "ok_at": time.monotonic(), "fail_at": 0.0,
        }


def _cached_username(token: str) -> tuple[str, bool]:
    """(username, allow_network_fetch) for `token`, without blocking."""
    global _bot_username_cache
    now = time.monotonic()
    with _username_lock:
        entry = _bot_username_cache
        if not entry or entry.get("token") != token:
            _bot_username_cache = None
            return "", True
        username = str(entry.get("username") or "")
        if username and now - float(entry.get("ok_at") or 0.0) < _USERNAME_OK_TTL:
            return username, False
        if now - float(entry.get("fail_at") or 0.0) < _USERNAME_FAIL_TTL:
            return username, False
        return username, True


def _fetch_bot_username(token: str) -> str | None:
    """One-shot call to Telegram's getMe using the verified TLS context."""
    try:
        verify = _telegram_ssl_verify()
        context = verify if hasattr(verify, "wrap_socket") else None
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/getMe",
            headers={"User-Agent": "WinGent"},
        )
        with urllib.request.urlopen(req, timeout=4, context=context) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if data.get("ok"):
            return str((data.get("result") or {}).get("username") or "") or None
    except Exception:
        pass
    return None


def _bot_username_for(token: str, health: dict) -> str:
    username = str((health or {}).get("bot_username") or "").strip()
    if username:
        _cache_username(token, username)
        return username
    cached, allow_fetch = _cached_username(token)
    if not allow_fetch:
        return cached
    # Throttled short-timeout fallback; skip if another status poll is already
    # fetching instead of queueing behind it.
    if not _username_fetch_lock.acquire(blocking=False):
        return cached
    try:
        fetched = _fetch_bot_username(token)
    finally:
        _username_fetch_lock.release()
    if fetched:
        _cache_username(token, fetched)
        return fetched
    global _bot_username_cache
    now = time.monotonic()
    with _username_lock:
        entry = _bot_username_cache
        if entry and entry.get("token") == token:
            entry["fail_at"] = now
            return str(entry.get("username") or "")
        _bot_username_cache = {
            "token": token, "username": "", "ok_at": 0.0, "fail_at": now,
        }
    return ""


# ── routes ──────────────────────────────────────────────────────────────────

@telegram_bp.route("/api/telegram/status", methods=["GET"])
def telegram_status():
    """Connection status and truthful health for the Settings panel.

    `connected` keeps its historical meaning (a token is configured), and
    `healthy`/`state`/`polling`/`last_error` say whether the bot is actually
    polling. Existing `bot_username` and `pair_code` keys are preserved.
    """
    token = _resolve_token()
    health = get_health()
    if not token:
        clear_username_cache()
        return jsonify({
            "connected": False,
            "configured": False,
            "paired": False,
            "healthy": False,
            "bot_username": "",
            "pair_code": None,
            "state": "stopped",
            "initialized": False,
            "polling": False,
            "stopping": False,
            "started_at": None,
            "last_ok": None,
            "last_error": "",
            "last_error_at": None,
            "last_update_at": None,
        })
    paired = bool(_resolve_owner_chat_id() is not None)
    state = str(health.get("state") or "stopped")
    polling = bool(health.get("polling"))
    healthy = bool(polling and state == "polling")
    return jsonify({
        "connected": True,
        "configured": True,
        "paired": paired,
        "healthy": healthy,
        "bot_username": _bot_username_for(token, health),
        "pair_code": _pair_code(),   # None once paired
        "state": state,
        "initialized": bool(health.get("initialized")),
        "polling": polling,
        "stopping": bool(health.get("stopping")),
        "started_at": health.get("started_at"),
        "last_ok": health.get("last_ok"),
        "last_error": _scrub(health.get("last_error") or ""),
        "last_error_at": health.get("last_error_at"),
        "last_update_at": health.get("last_update_at"),
    })


@telegram_bp.route("/api/telegram/connect", methods=["POST"])
def telegram_connect():
    """Kick off the guided walkthrough (Edge → web.telegram.org → user logs
    in manually, paced by the floating banner). Returns immediately; the real
    work runs on a daemon thread since it blocks on user clicks."""
    try:
        from WinGent.windows.remote_connection.telegram.setup import (
            run as run_telegram_setup,
        )
        threading.Thread(target=run_telegram_setup, daemon=True).start()
        return jsonify({"status": "started"})
    except Exception as e:
        logger.error("telegram_connect failed: %s", _scrub(error_text(e)))
        return jsonify({"status": "error", "message": _scrub(error_text(e))}), 500


@telegram_bp.route("/api/telegram/disconnect", methods=["POST"])
def telegram_disconnect():
    """Clear the credentials first, then stop the bot (bounded join) and wipe
    in-memory/persisted state, caches, last recordings and the @bot cache.
    Returns cleanly even when the bot was never started."""
    try:
        _set_keys_in_file(_ENV_FILE, {"TELEGRAM_BOT_TOKEN": "",
                                      "TELEGRAM_OWNER_CHAT_ID": "",
                                      "TELEGRAM_PAIR_CODE": ""})
    except Exception:
        logger.warning("telegram_disconnect: could not clear credentials")
    clear_username_cache()
    try:
        stop_bot()
    except Exception:
        logger.warning("telegram_disconnect: stop_bot failed")
    try:
        clear_runtime_state()
    except Exception:
        logger.warning("telegram_disconnect: clear state failed")
    clear_username_cache()
    return jsonify({"status": "disconnected"})


_reconnect_lock = threading.Lock()


def _run_reconnect(timeout: float = 35.0) -> None:
    try:
        restart_bot(timeout=timeout)
    except Exception:
        logger.warning("telegram reconnect failed", exc_info=False)
    finally:
        try:
            set_restarting(False)
        except Exception:
            pass
        try:
            _reconnect_lock.release()
        except RuntimeError:
            pass


@telegram_bp.route("/api/telegram/reconnect", methods=["POST"])
def telegram_reconnect():
    """Restart the Telegram bot without restarting WinGent. Token-gated by
    the app's /api/* guard. Rejects a missing token clearly; a duplicate
    request while one is already running does not start another restart."""
    token = _resolve_token()
    if not token:
        return jsonify({
            "status": "error",
            "error": "Telegram is not configured. Connect your bot first.",
        }), 400
    if not _reconnect_lock.acquire(blocking=False):
        return jsonify({
            "status": "starting",
            "message": "A reconnect is already in progress.",
        })
    try:
        set_restarting(True)
        threading.Thread(target=_run_reconnect, daemon=True,
                         name="telegram-reconnect").start()
    except Exception as e:
        set_restarting(False)
        try:
            _reconnect_lock.release()
        except RuntimeError:
            pass
        logger.error("telegram_reconnect failed to start: %s", _scrub(error_text(e)))
        return jsonify({
            "status": "error",
            "error": "Could not start the Telegram reconnect.",
        }), 500
    return jsonify({"status": "starting", "message": "Reconnecting Telegram bot…"})
