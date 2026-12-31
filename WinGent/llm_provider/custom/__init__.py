"""Custom ("Other API") providers: settings store, API key storage and model list.

A custom provider is what the Settings -> API Keys -> "Other API" form saves:
name, protocol (anthropic | openai | openai_responses), base URL, API key,
context window, max output and thinking effort. There is no image input
option: custom providers are text-only, so screenshots are never sent to them.

Config lives in WinGent_data/custom_providers.json (with the auto API
fallback switch); the API key lives in the one .env, like every other key
(CUSTOM_<ID>_API_KEY), so it is never written to the JSON file.
"""

import json
import os
import re
import threading
import time
import uuid

from WinGent import data_root, read_env, set_env

PROTOCOLS = ("anthropic", "openai", "openai_responses")
PROTOCOL_LABELS = {
    "anthropic": "anthropic",
    "openai": "openai (Chat Completions)",
    "openai_responses": "openai_responses (Responses)",
}
DEFAULT_CONTEXT_WINDOW = 200000
DEFAULT_MAX_OUTPUT = 32768
DEFAULT_THINKING_EFFORT = "low"
EFFORT_LEVELS = ("off", "low", "medium", "high", "max")
MODEL_LIST_TTL = 120.0

_LOCK = threading.RLock()
_models_cache = {}   # provider id -> (saved at, [{id, display_name}])
_builtin_meta = ()


def store_file():
    return data_root() / "custom_providers.json"


def key_env_name(provider_id):
    """The .env name holding this provider's API key (CUSTOM_<ID>_API_KEY)."""
    suffix = re.sub(r"[^A-Za-z0-9]", "_", str(provider_id)).upper()
    return f"{suffix}_API_KEY"


def _read_doc():
    path = store_file()
    if not path.exists():
        return {"providers": [], "auto_fallback": True}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"providers": [], "auto_fallback": True}
    if isinstance(data, list):
        data = {"providers": data}
    if not isinstance(data, dict):
        return {"providers": [], "auto_fallback": True}
    providers = [p for p in (data.get("providers") or []) if isinstance(p, dict) and p.get("id")]
    return {"providers": providers, "auto_fallback": bool(data.get("auto_fallback", True))}


def _write_doc(doc):
    path = store_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def load_providers():
    """Every saved custom provider, in the order they were added."""
    with _LOCK:
        return [dict(p) for p in _read_doc()["providers"]]


def get_provider(provider_id):
    """The saved custom provider for `provider_id`, or None for a built-in."""
    if not provider_id:
        return None
    with _LOCK:
        for p in _read_doc()["providers"]:
            if p.get("id") == provider_id:
                return dict(p)
    return None


def api_key_for(provider):
    """The API key of a custom provider (dict or id), from .env / environment."""
    cfg = provider if isinstance(provider, dict) else get_provider(provider)
    if not cfg:
        return ""
    env = cfg.get("key_env") or key_env_name(cfg.get("id"))
    return (read_env().get(env) or os.environ.get(env) or "").strip()


def has_key(provider):
    return bool(api_key_for(provider))


def auto_fallback_enabled():
    with _LOCK:
        return bool(_read_doc()["auto_fallback"])


def set_auto_fallback(enabled):
    with _LOCK:
        doc = _read_doc()
        doc["auto_fallback"] = bool(enabled)
        _write_doc(doc)
    return doc["auto_fallback"]


def _valid_base_url(url):
    """True for http(s)://host[:port][/path] with no malformed port."""
    try:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        _ = parsed.port          # raises ValueError on a malformed port
        return True
    except Exception:
        return False


def _number(value, default, low, high):
    if value in (None, ""):
        return default
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        raise ValueError("must be a number")
    if number < low or number > high:
        raise ValueError(f"must be between {low} and {high}")
    return number


def public_view(cfg):
    """A provider as the Settings UI and /api/providers read it (never the key)."""
    return {
        "id": cfg.get("id"),
        "name": cfg.get("name"),
        "protocol": cfg.get("protocol"),
        "protocol_label": PROTOCOL_LABELS.get(cfg.get("protocol"), cfg.get("protocol")),
        "base_url": cfg.get("base_url"),
        "context_window": cfg.get("context_window", DEFAULT_CONTEXT_WINDOW),
        "max_output": cfg.get("max_output", DEFAULT_MAX_OUTPUT),
        "thinking_effort": cfg.get("thinking_effort", DEFAULT_THINKING_EFFORT),
        "has_key": has_key(cfg),
    }


def save_provider(data):
    """Create or update a custom provider. Raises ValueError on bad input."""
    data = data or {}
    pid = str(data.get("id") or "").strip()
    name = str(data.get("name") or "").strip()
    protocol = str(data.get("protocol") or "openai").strip().lower()
    base_url = str(data.get("base_url") or "").strip().rstrip("/")
    if not name:
        raise ValueError("Name is required")
    if len(name) > 80:
        raise ValueError("Name is too long")
    if protocol not in PROTOCOLS:
        raise ValueError("Protocol must be one of: " + ", ".join(PROTOCOLS))
    if any(c.isspace() for c in base_url) or not _valid_base_url(base_url):
        raise ValueError("Base URL must be a valid http:// or https:// URL (with a host)")
    try:
        context_window = _number(data.get("context_window"), DEFAULT_CONTEXT_WINDOW, 1, 10000000)
        max_output = _number(data.get("max_output"), DEFAULT_MAX_OUTPUT, 1, 10000000)
    except ValueError as e:
        raise ValueError(f"Context window / Max output {e}")
    if max_output > context_window:
        raise ValueError("Max output cannot be larger than the context window")
    effort = str(data.get("thinking_effort") or DEFAULT_THINKING_EFFORT).strip().lower()
    if effort in ("default", "default (low)"):
        effort = DEFAULT_THINKING_EFFORT
    if effort not in EFFORT_LEVELS:
        raise ValueError("Thinking effort must be one of: " + ", ".join(("default",) + EFFORT_LEVELS))
    api_key = data.get("api_key")
    with _LOCK:
        doc = _read_doc()
        items = doc["providers"]
        existing = next((p for p in items if p.get("id") == pid), None) if pid else None
        if existing is None:
            pid = pid or ("custom_" + uuid.uuid4().hex[:8])
            existing = {"id": pid}
            items.append(existing)
        existing.update({
            "id": pid,
            "name": name,
            "protocol": protocol,
            "base_url": base_url,
            "key_env": key_env_name(pid),
            "context_window": context_window,
            "max_output": max_output,
            "thinking_effort": effort,
        })
        if isinstance(api_key, str) and api_key.strip():
            set_env({existing["key_env"]: api_key.strip()})
        _write_doc(doc)
    _models_cache.pop(pid, None)
    return public_view(existing)


def rename_provider(provider_id, new_name):
    """Rename a custom ("Other API") provider without changing its id, key,
    URL or saved models. Built-in providers are not in the store and fail."""
    pid = str(provider_id or "").strip()
    name = str(new_name or "").strip()
    if not pid:
        raise ValueError("Unknown provider")
    if not name:
        raise ValueError("Name is required")
    if len(name) > 80:
        raise ValueError("Name is too long")
    with _LOCK:
        doc = _read_doc()
        hit = next((p for p in doc["providers"] if p.get("id") == pid), None)
        if hit is None:
            raise ValueError("Only custom (Other API) providers can be renamed")
        hit["name"] = name
        _write_doc(doc)
        saved = public_view(hit)
    _models_cache.pop(pid, None)
    return saved


def delete_provider(provider_id):
    """Remove a custom provider, its key and any selected/custom models."""
    pid = str(provider_id or "").strip()
    with _LOCK:
        doc = _read_doc()
        gone = [p for p in doc["providers"] if p.get("id") == pid]
        doc["providers"] = [p for p in doc["providers"] if p.get("id") != pid]
        _write_doc(doc)
        for p in gone:
            try:
                set_env({p.get("key_env") or key_env_name(pid): ""})
            except Exception:
                pass
    _models_cache.pop(pid, None)
    try:
        from .. import catalog as provider_catalog
        provider_catalog.clear_provider_state(pid)
    except Exception:
        pass
    return bool(gone)


# ---------------------------------------------------------------------------
# Model list: the API's own /models endpoint
# ---------------------------------------------------------------------------

def _endpoint(base_url, tail):
    """base_url + tail, not doubling /v1 when the user already typed it."""
    base = (base_url or "").strip().rstrip("/")
    if tail.startswith("/v1/"):
        if base.endswith("/v1"):
            return base + tail[3:]
        return base + tail
    return base + tail


def _model_urls(cfg):
    base = (cfg.get("base_url") or "").rstrip("/")
    urls = [_endpoint(base, "/v1/models")]
    if not base.endswith("/v1"):
        urls.append(base + "/models")
    return urls


def _extract_models(data):
    if isinstance(data, dict):
        items = data.get("data")
        if not isinstance(items, list):
            items = data.get("models")
    else:
        items = data
    models = []
    seen = set()
    for m in items if isinstance(items, list) else []:
        if isinstance(m, dict):
            mid = m.get("id") or m.get("name") or m.get("model")
        elif isinstance(m, str):
            mid = m
        else:
            mid = None
        if mid and str(mid) not in seen:
            seen.add(str(mid))
            models.append({"id": str(mid), "display_name": str(mid)})
    return models


def discover_models(cfg, timeout=6.0, api_key=None):
    """Models the custom provider's API lists, [] when it lists none.
    `api_key` overrides the saved key (used while adding a new Other API)."""
    key = (api_key or "").strip() or api_key_for(cfg)
    if not key:
        return []
    import requests
    if cfg.get("protocol") == "anthropic":
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    else:
        headers = {"Authorization": f"Bearer {key}"}
    for url in _model_urls(cfg):
        try:
            r = requests.get(url, headers=headers, timeout=(4, timeout))
            if r.status_code != 200:
                continue
            models = _extract_models(r.json())
            if models:
                return models
        except Exception:
            continue
    return []


def models_for(cfg):
    """The provider's models, with a 120 s cache. If the API lists no models,
    the provider's Name is used as the model id (the form has no model field)."""
    pid = cfg.get("id")
    hit = _models_cache.get(pid)
    if hit and time.time() - hit[0] < MODEL_LIST_TTL:
        return list(hit[1])
    models = discover_models(cfg) if api_key_for(cfg) else []
    if not models:
        models = [{"id": str(cfg.get("name") or "default"), "display_name": str(cfg.get("name") or "default")}]
    _models_cache[pid] = (time.time(), models)
    return list(models)


def clear_model_cache():
    _models_cache.clear()


# ---------------------------------------------------------------------------
# provider_meta keep-alive for custom providers (anthropic thinking replay)
# ---------------------------------------------------------------------------

class MetaProviders:
    """What llm_manager's `provider in _META_PROVIDERS` check reads: the
    built-in providers that keep provider_meta, plus every custom provider
    (its anthropic protocol replays thinking blocks from provider_meta)."""

    def __init__(self, builtin=()):
        object.__setattr__(self, "builtin", tuple(builtin or ()))

    def __contains__(self, item):
        if item in self.builtin:
            return True
        try:
            return get_provider(item) is not None
        except Exception:
            return False

    def __iter__(self):
        return iter(self.builtin)
