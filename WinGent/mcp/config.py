"""WinGent MCP config store: WinGent_data/mcp_config.json.

Fields:
  enabled            bool (default False)  — master switch (sidebar / Settings)
  port               int  (default 27322)  — Streamable HTTP port on 127.0.0.1
  bind               str  (fixed loopback 127.0.0.1)
  token              str  (auto-generated 32-byte urlsafe Bearer token)
  allow_full_control bool (default False)  — lets MCP act on the user's desktop
  allow_shell        bool (default True)   — lets MCP run shell commands
"""

import json
import os
import secrets
import threading

from WinGent import APP_PORT, data_root

DEFAULT_PORT = APP_PORT + 1   # 27322, right beside the app
RESERVED_PORTS = {APP_PORT, APP_PORT + 1}

_LOCK = threading.RLock()
_DEFAULTS = {
    "enabled": False,
    "port": DEFAULT_PORT,
    "bind": "127.0.0.1",
    "token": "",
    "allow_full_control": False,
    "allow_shell": True,
    "expose_remote_status": True,
}


def config_file():
    return data_root() / "mcp_config.json"


def _valid_port(value):
    try:
        port = int(value)
    except (TypeError, ValueError):
        return None
    if port < 1024 or port > 65535:
        return None
    if port == APP_PORT:
        return None
    return port


def _normalize(raw):
    data = dict(_DEFAULTS)
    if isinstance(raw, dict):
        data.update(raw)
    data["enabled"] = bool(data.get("enabled", False))
    port = _valid_port(data.get("port", DEFAULT_PORT))
    data["port"] = port if port is not None else DEFAULT_PORT
    data["bind"] = "127.0.0.1"
    data["allow_full_control"] = bool(data.get("allow_full_control", False))
    data["allow_shell"] = bool(data.get("allow_shell", True))
    data["expose_remote_status"] = bool(data.get("expose_remote_status", True))
    token = str(data.get("token") or "").strip()
    if len(token) < 16:
        token = secrets.token_urlsafe(32)
    data["token"] = token
    return data


def _read():
    path = config_file()
    raw = None
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            raw = None
    return _normalize(raw)


def _write(data):
    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        os.replace(tmp, path)
    except PermissionError:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        try:
            tmp.unlink()
        except OSError:
            pass
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load():
    """The full saved config (generates + persists a token on first load)."""
    with _LOCK:
        data = _read()
        path = config_file()
        if not path.exists():
            _write(data)
        return dict(data)


def update(**changes):
    """Apply changes atomically and return the new config. Raises ValueError."""
    with _LOCK:
        data = load()
        if changes.get("rotate_token"):
            data["token"] = secrets.token_urlsafe(32)
        if changes.get("enabled") is not None:
            data["enabled"] = bool(changes["enabled"])
        if changes.get("port") is not None:
            port = _valid_port(changes["port"])
            if port is None:
                raise ValueError("Port must be between 1024 and 65535 and not the app port")
            data["port"] = port
        for key in ("allow_full_control", "allow_shell", "expose_remote_status"):
            if changes.get(key) is not None:
                data[key] = bool(changes[key])
        _write(data)
        return dict(data)


def masked_token(token):
    token = str(token or "")
    if len(token) <= 8:
        return "••••"
    return token[:4] + "…" + token[-4:]
