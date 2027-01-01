"""Persistent activity log for WinGent runs, tool calls and actions.

Every event is one JSON line in <data_root>/logs/activity.jsonl, so the
sidebar Logs panel can show what the agent did and when, even after a restart.
Writes are thread-safe and best-effort: logging never breaks a run.
"""

import datetime
import json
import threading
import time

from WinGent import data_root

_LOCK = threading.RLock()
_COUNTER = 0
_MAX_TEXT = 2000
_MAX_FILE_BYTES = 4 * 1024 * 1024
_SECRET_VALUES = None


def _log_dir():
    path = data_root() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def log_file():
    return _log_dir() / "activity.jsonl"


def _secret_values():
    global _SECRET_VALUES
    if _SECRET_VALUES is not None:
        return _SECRET_VALUES
    values = []
    try:
        from WinGent import env_file, read_env
        for key, value in read_env(env_file()).items():
            if not value or len(str(value)) < 8:
                continue
            upper = str(key).upper()
            if any(word in upper for word in ("TOKEN", "SECRET", "PASSWORD", "API_KEY", "PAIR_CODE")):
                values.append(str(value))
    except Exception:
        values = []
    _SECRET_VALUES = sorted(set(values), key=len, reverse=True)
    return _SECRET_VALUES


def _jsonable(value, depth=0):
    if depth > 4:
        return str(value)[:_MAX_TEXT]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        text = value
        for secret in _secret_values():
            if secret in text:
                text = text.replace(secret, "***")
        return text if len(text) <= _MAX_TEXT else text[:_MAX_TEXT] + "…"
    if isinstance(value, dict):
        return {str(k): _jsonable(v, depth + 1) for k, v in list(value.items())[:60]}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v, depth + 1) for v in list(value)[:60]]
    return _jsonable(str(value), depth + 1)


def log_event(kind, action="", message="", **fields):
    """Append one event. Returns the event dict (never raises)."""
    global _COUNTER
    try:
        now = time.time()
        with _LOCK:
            _COUNTER += 1
            event = {
                "id": "%d-%d" % (time.time_ns(), _COUNTER),
                "ts": now,
                "iso": datetime.datetime.fromtimestamp(now).isoformat(timespec="milliseconds"),
                "kind": str(kind or "event"),
                "action": str(action or ""),
                "message": _jsonable(str(message or "")),
            }
            for key, value in fields.items():
                if value is not None:
                    event[key] = _jsonable(value)
            path = log_file()
            if path.exists() and path.stat().st_size > _MAX_FILE_BYTES:
                old = path.with_name(path.name + ".1")
                try:
                    if old.exists():
                        old.unlink()
                    path.replace(old)
                except OSError:
                    pass
            with open(path, "a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
            return event
    except Exception:
        return None


def read_events(limit=300, kind=None):
    """Newest `limit` events, chronological (oldest first)."""
    try:
        limit = max(1, min(int(limit or 300), 2000))
    except (TypeError, ValueError):
        limit = 300
    path = log_file()
    if not path.exists():
        return []
    rows = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    if kind and row.get("kind") != kind:
                        continue
                    rows.append(row)
    except OSError:
        return []
    return rows[-limit:]


def clear_events():
    """Delete all stored events. Returns True when the log is empty."""
    try:
        with _LOCK:
            path = log_file()
            if path.exists():
                path.write_text("", encoding="utf-8")
        return True
    except Exception:
        return False
