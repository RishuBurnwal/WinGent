"""Persistent Remote Control config: WinGent_data/remote/config.json + trusted.json."""

import json
import os
import secrets
import threading
from pathlib import Path

from WinGent import data_root

_LOCK = threading.RLock()
DEFAULT_DIRECT_PORT = 7444
TAILSCALE_SERVE_PORT = 7443
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
LOCAL_HTTP_PORT = 27323  # loopback listener used as tailscale serve upstream


def remote_dir() -> Path:
    d = data_root() / "remote"
    d.mkdir(parents=True, exist_ok=True)
    return d


def config_file() -> Path:
    return remote_dir() / "config.json"


def trusted_file() -> Path:
    return remote_dir() / "trusted.json"


def uploads_dir() -> Path:
    d = remote_dir() / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _new_code() -> str:
    return "".join(secrets.choice(CROCKFORD) for _ in range(6))


def normalize_code(code: str) -> str:
    c = str(code or "").strip().upper().replace("-", "").replace(" ", "")
    # Crockford ambiguity: O -> 0, I/L -> 1
    return c.replace("O", "0").replace("I", "1").replace("L", "1")


def _defaults():
    return {
        "enabled": False,
        "direct_enabled": False,
        "direct_port": DEFAULT_DIRECT_PORT,
        "token": "",
        "tailscale_enabled": False,
        "device_id": secrets.token_hex(8),
    }


def _valid_port(value, fallback=DEFAULT_DIRECT_PORT):
    try:
        p = int(value)
    except (TypeError, ValueError):
        return fallback
    if p < 1024 or p > 65535 or p == TAILSCALE_SERVE_PORT or p == LOCAL_HTTP_PORT:
        return fallback
    return p


def _normalize(raw):
    data = _defaults()
    if isinstance(raw, dict):
        data.update(raw)
    data["enabled"] = bool(data.get("enabled"))
    data["direct_enabled"] = bool(data.get("direct_enabled"))
    data["tailscale_enabled"] = bool(data.get("tailscale_enabled"))
    data["direct_port"] = _valid_port(data.get("direct_port"))
    tok = normalize_code(data.get("token", ""))
    if len(tok) != 6 or any(ch not in CROCKFORD for ch in tok):
        tok = _new_code()
    data["token"] = tok
    if not data.get("device_id"):
        data["device_id"] = secrets.token_hex(8)
    return data


def load():
    with _LOCK:
        path = config_file()
        raw = None
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                raw = None
        existed = path.exists()
        data = _normalize(raw)
        if not existed:
            _write(data)
        return dict(data)


def _write(data):
    path = config_file()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.replace(tmp, path)
    except PermissionError:
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            tmp.unlink()
        except OSError:
            pass
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def update(*, rotate_code=False, **changes):
    with _LOCK:
        data = load()
        if rotate_code:
            data["token"] = _new_code()
        for key in ("enabled", "direct_enabled", "tailscale_enabled"):
            if changes.get(key) is not None:
                data[key] = bool(changes[key])
        if changes.get("direct_port") is not None:
            data["direct_port"] = int(changes["direct_port"])
            if data["direct_port"] < 1024 or data["direct_port"] > 65535:
                raise ValueError("Port must be between 1024 and 65535")
            if data["direct_port"] == TAILSCALE_SERVE_PORT:
                raise ValueError("Port 7443 is reserved for Tailscale serve")
        if changes.get("token"):
            tok = normalize_code(changes["token"])
            if len(tok) != 6:
                raise ValueError("Access code must be 6 Crockford Base32 characters")
            data["token"] = tok
        _write(data)
        return dict(data)


def load_trusted():
    with _LOCK:
        path = trusted_file()
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def save_trusted(items):
    with _LOCK:
        path = trusted_file()
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(items, indent=2), encoding="utf-8")
        try:
            os.replace(tmp, path)
        except PermissionError:
            path.write_text(json.dumps(items, indent=2), encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
