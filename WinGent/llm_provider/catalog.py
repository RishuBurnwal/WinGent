"""Fixed LLM providers + model selection.

The app supports a fixed set of built-in APIs beside the user's own
"Other API" custom providers:

    openai · anthropic · google (Gemini) · groq · nvidia

Model lists always come from each provider's live /models endpoint once a
key is saved (successful lists are cached for 120 s). There is no built-in or
placeholder fallback: with no key or a failed call the list is empty and the
error says why. The user picks which models are shown on the main page:
WinGent_data/selected_models.json maps provider id -> [model ids]. A provider
with no saved selection shows all of its available models.
"""

import json
import os
import threading
import time

import requests

from WinGent import data_root, read_env

FIXED_ORDER = ("openai", "anthropic", "google", "groq", "nvidia")

FIXED_PROVIDERS = {
    "openai": {
        "id": "openai", "name": "OpenAI", "key_env": "OPENAI_API_KEY",
        "key_hint": "sk-...", "key_url": "https://platform.openai.com/api-keys",
        "protocol": "openai", "base_url": "https://api.openai.com",
        "models_url": "https://api.openai.com/v1/models",
    },
    "anthropic": {
        "id": "anthropic", "name": "Anthropic", "key_env": "ANTHROPIC_API_KEY",
        "key_hint": "sk-ant-...", "key_url": "https://console.anthropic.com/settings/keys",
        "protocol": "anthropic", "base_url": "https://api.anthropic.com",
        "models_url": "https://api.anthropic.com/v1/models?limit=1000",
    },
    "google": {
        "id": "google", "name": "Gemini", "key_env": "GOOGLE_API_KEY",
        "key_hint": "AIza...", "key_url": "https://aistudio.google.com/apikey",
        "protocol": "google", "base_url": "https://generativelanguage.googleapis.com",
        "models_url": "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
    },
    "groq": {
        "id": "groq", "name": "Groq", "key_env": "GROQ_API_KEY",
        "key_hint": "gsk_...", "key_url": "https://console.groq.com/keys",
        "protocol": "openai", "base_url": "https://api.groq.com/openai",
        "models_url": "https://api.groq.com/openai/v1/models",
    },
    "nvidia": {
        "id": "nvidia", "name": "NVIDIA", "key_env": "NVIDIA_API_KEY",
        "key_hint": "nvapi-...", "key_url": "https://build.nvidia.com/",
        "protocol": "openai", "base_url": "https://integrate.api.nvidia.com",
        "models_url": "https://integrate.api.nvidia.com/v1/models",
    },
}

MODEL_LIST_TTL = 120.0
_lock = threading.RLock()
_cache = {}          # provider id -> (saved at, [models], source, error)
_OPENAI_SKIP = ("embed", "tts", "whisper", "dall-e", "moderation", "audio", "realtime",
                "transcribe", "image", "sora", "search", "davinci", "babbage", "instruct",
                "codex-mini", "computer-use", "deep-research", "o1-mini", "o1-preview")
_GROQ_SKIP = ("whisper", "tts", "guard", "moderation", "prompt-guard")
_GOOGLE_SKIP = ("embed", "aqa", "learnlm", "imagen", "veo", "lyria", "gemma-3n")


def fixed_provider(provider_id):
    """Metadata for a fixed provider, or None."""
    return FIXED_PROVIDERS.get(str(provider_id))


def nvidia_runtime_config():
    """The config CustomProvider needs to talk to NVIDIA NIM (OpenAI-compatible)."""
    meta = FIXED_PROVIDERS["nvidia"]
    return {
        "id": "nvidia",
        "name": meta["name"],
        "protocol": "openai",
        "base_url": meta["base_url"],
        "key_env": meta["key_env"],
        "context_window": 200000,
        "max_output": 32768,
        "thinking_effort": "off",   # NVIDIA NIM rejects reasoning_effort
    }


def fixed_api_key(provider_id):
    """The saved key for a fixed provider ('' when none)."""
    meta = FIXED_PROVIDERS.get(str(provider_id))
    if not meta:
        return ""
    try:
        env = read_env()
    except Exception:
        env = {}
    return (env.get(meta["key_env"]) or os.environ.get(meta["key_env"]) or "").strip()


# ---------------------------------------------------------------------------
# Selected models: WinGent_data/selected_models.json
# ---------------------------------------------------------------------------

def selection_file():
    return data_root() / "selected_models.json"


def _read_selection():
    path = selection_file()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    for pid, ids in data.items():
        if isinstance(ids, list):
            out[str(pid)] = [str(i) for i in ids if isinstance(i, (str, int, float))]
    return out


def _write_selection(data):
    path = selection_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def get_selected(provider_id):
    """The saved model ids for a provider, or None when no selection is saved."""
    with _lock:
        data = _read_selection()
    return data.get(str(provider_id))


def set_selected(provider_id, model_ids):
    """Save the chosen model ids for a provider. None/empty list clears the
    selection (all available models are shown again)."""
    pid = str(provider_id or "").strip()
    if not pid:
        raise ValueError("provider is required")
    with _lock:
        data = _read_selection()
        if model_ids is None:
            data.pop(pid, None)
        else:
            seen, ids = set(), []
            for m in model_ids:
                s = str(m).strip()
                if s and s not in seen:
                    seen.add(s)
                    ids.append(s)
            if ids:
                data[pid] = ids
            else:
                data.pop(pid, None)
        _write_selection(data)
    return get_selected(pid)


def all_selected():
    """Every provider's saved selection ({pid: [ids]}) without live calls."""
    with _lock:
        return _read_selection()


# ---------------------------------------------------------------------------
# Custom (non-default) user models per provider: WinGent_data/custom_models.json
# { "<provider>": [{ "id": "api-model-id", "display_name": "shown name" }] }
# Fixed providers and live API-fetched models stay protected; only rows listed
# here get Edit / Rename / Delete in Settings.
# ---------------------------------------------------------------------------

def custom_models_file():
    return data_root() / "custom_models.json"


def _read_custom_models():
    path = custom_models_file()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    for pid, items in data.items():
        if not isinstance(items, list):
            continue
        rows = []
        for item in items:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip()
            if not mid:
                continue
            rows.append({"id": mid, "display_name": str(item.get("display_name") or mid)})
        if rows:
            out[str(pid)] = rows
    return out


def _write_custom_models(data):
    path = custom_models_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _require_provider(provider_id):
    pid = str(provider_id or "").strip()
    if not pid:
        raise ValueError("provider is required")
    if pid in FIXED_PROVIDERS:
        return pid
    from . import custom as custom_providers
    if custom_providers.get_provider(pid) is None:
        raise ValueError("Unknown provider")
    return pid


def get_custom_models(provider_id):
    """User-added non-default models saved for a provider."""
    with _lock:
        return [dict(m) for m in _read_custom_models().get(str(provider_id), [])]


def get_custom_model(provider_id, model_id):
    """One saved custom model row, or None."""
    mid = str(model_id or "").strip()
    if not mid:
        return None
    for m in get_custom_models(provider_id):
        if m["id"] == mid:
            return m
    return None


def save_custom_model(provider, model_id, display_name=None, old_id=None):
    """Add a custom model, or edit an existing custom model (old_id -> model_id).
    A newly added model is ticked automatically when the provider already has
    an explicit selection saved."""
    pid = _require_provider(provider)
    mid = str(model_id or "").strip()
    if not mid:
        raise ValueError("Model ID is required")
    if len(mid) > 200:
        raise ValueError("Model ID is too long")
    if any(c.isspace() for c in mid):
        raise ValueError("Model ID cannot contain spaces")
    name = str(display_name or "").strip() or mid
    if len(name) > 120:
        raise ValueError("Display name is too long")
    old = str(old_id or "").strip()
    added = False
    with _lock:
        data = _read_custom_models()
        rows = [dict(r) for r in data.get(pid, [])]
        if old and old != mid:
            if any(r["id"] == mid for r in rows):
                raise ValueError("Another custom model already uses this ID")
            hit = next((r for r in rows if r["id"] == old), None)
            if hit is None:
                raise ValueError("Custom model to edit was not found")
            hit["id"] = mid
            hit["display_name"] = name
            sel = _read_selection()
            if pid in sel and old in sel[pid]:
                sel[pid] = [mid if x == old else x for x in sel[pid]]
                _write_selection(sel)
        else:
            hit = next((r for r in rows if r["id"] == mid), None)
            if hit is not None:
                hit["display_name"] = name
            else:
                rows.append({"id": mid, "display_name": name})
                added = True
        data[pid] = rows
        _write_custom_models(data)
        if added:
            sel = _read_selection()
            if pid in sel and mid not in sel[pid]:
                sel[pid].append(mid)
                _write_selection(sel)
    with _lock:
        _cache.pop(pid, None)
    return {"id": mid, "display_name": name}


def rename_custom_model(provider, model_id, display_name):
    """Change a custom model's display name (its API id stays the same)."""
    pid = _require_provider(provider)
    mid = str(model_id or "").strip()
    name = str(display_name or "").strip()
    if not mid:
        raise ValueError("Model ID is required")
    if not name:
        raise ValueError("Display name is required")
    if len(name) > 120:
        raise ValueError("Display name is too long")
    with _lock:
        data = _read_custom_models()
        rows = [dict(r) for r in data.get(pid, [])]
        hit = next((r for r in rows if r["id"] == mid), None)
        if hit is None:
            raise ValueError("Custom model not found")
        hit["display_name"] = name
        data[pid] = rows
        _write_custom_models(data)
    with _lock:
        _cache.pop(pid, None)
    return {"id": mid, "display_name": name}


def delete_custom_model(provider, model_id):
    """Remove a custom model and its entry from the saved selection."""
    pid = _require_provider(provider)
    mid = str(model_id or "").strip()
    if not mid:
        raise ValueError("Model ID is required")
    with _lock:
        data = _read_custom_models()
        rows = [r for r in data.get(pid, []) if r.get("id") != mid]
        if rows:
            data[pid] = rows
        else:
            data.pop(pid, None)
        _write_custom_models(data)
        sel = _read_selection()
        if pid in sel:
            remaining = [x for x in sel[pid] if x != mid]
            if remaining:
                sel[pid] = remaining
            else:
                sel.pop(pid, None)
            _write_selection(sel)
    with _lock:
        _cache.pop(pid, None)
    return True


def clear_provider_state(provider_id):
    """Drop a deleted custom provider's selection and custom models."""
    pid = str(provider_id or "").strip()
    if not pid:
        return
    with _lock:
        sel = _read_selection()
        if pid in sel:
            sel.pop(pid, None)
            _write_selection(sel)
        data = _read_custom_models()
        if pid in data:
            data.pop(pid, None)
            _write_custom_models(data)
        _cache.pop(pid, None)


def _with_custom_models(provider_id, models):
    """Live models marked default (custom=False) + user-added custom models.
    A custom row sharing a live model id overrides its display name and is
    marked custom so it gets Edit/Rename/Delete."""
    live = []
    for m in models or []:
        if not isinstance(m, dict):
            continue
        entry = dict(m)
        entry["custom"] = False
        live.append(entry)
    by_id = {str(m.get("id")): m for m in live}
    for c in get_custom_models(provider_id):
        mid = c["id"]
        if mid in by_id:
            by_id[mid]["custom"] = True
            by_id[mid]["display_name"] = c["display_name"]
        else:
            entry = {"id": mid, "display_name": c["display_name"], "custom": True}
            live.append(entry)
            by_id[mid] = entry
    return live


def filter_models(provider_id, models):
    """Only the selected models for this provider (all when none are saved)."""
    sel = get_selected(provider_id)
    if sel is None:
        return _with_custom_models(provider_id, list(models or []))
    by_id = {str(m.get("id")): m for m in (models or []) if isinstance(m, dict)}
    custom_by_id = {m["id"]: m for m in get_custom_models(provider_id)}
    out = []
    for mid in sel:
        m = by_id.get(mid)
        if m is not None:
            entry = dict(m)
        elif mid in custom_by_id:
            entry = {"id": mid, "display_name": custom_by_id[mid]["display_name"]}
        else:
            entry = {"id": mid, "display_name": mid}
        if mid in custom_by_id:
            entry["custom"] = True
            entry["display_name"] = custom_by_id[mid]["display_name"] or entry.get("display_name") or mid
        out.append(entry)
    return out


# ---------------------------------------------------------------------------
# Model list fetch
# ---------------------------------------------------------------------------

def table_models(provider_id):
    """The provider's built-in model table, [{id, display_name}]."""
    import importlib
    try:
        view = importlib.import_module(f"WinGent.llm_provider.{provider_id}.view")
        mappings = getattr(view, "MODEL_MAPPINGS", None) or {}
    except Exception:
        return []
    out = []
    for mid, info in mappings.items():
        info = info or {}
        if info.get("hidden", False):
            continue
        out.append({"id": str(mid), "display_name": str(info.get("display_name") or mid)})
    return out


def _clean_ids(provider_id, ids):
    out, seen = [], set()
    for raw in ids:
        if isinstance(raw, dict):
            mid = raw.get("id") or raw.get("name") or raw.get("model")
        else:
            mid = raw
        if not mid:
            continue
        mid = str(mid).strip()
        if provider_id == "google" and mid.startswith("models/"):
            mid = mid[len("models/"):]
        low = mid.lower()
        if provider_id == "openai" and any(s in low for s in _OPENAI_SKIP):
            continue
        if provider_id == "groq" and any(s in low for s in _GROQ_SKIP):
            continue
        if provider_id == "google" and (not ("gemini" in low or "gemma" in low) or any(s in low for s in _GOOGLE_SKIP)):
            continue
        if mid not in seen:
            seen.add(mid)
            out.append({"id": mid, "display_name": mid})
    return out


def _extract_ids(provider_id, data):
    if provider_id == "google":
        items = data.get("models") if isinstance(data, dict) else data
        ids = []
        for m in items if isinstance(items, list) else []:
            if not isinstance(m, dict):
                continue
            methods = m.get("supportedGenerationMethods") or []
            if methods and "generateContent" not in methods:
                continue
            ids.append(m.get("name") or m.get("id"))
        return _clean_ids(provider_id, ids)
    if isinstance(data, dict):
        items = data.get("data")
        if not isinstance(items, list):
            items = data.get("models")
    else:
        items = data
    return _clean_ids(provider_id, items if isinstance(items, list) else [])


def _http_list(provider_id, key, timeout):
    meta = FIXED_PROVIDERS[provider_id]
    url = meta["models_url"]
    headers = {"Accept": "application/json"}
    params = None
    if provider_id == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
    elif provider_id == "google":
        params = {"key": key}
    else:
        headers["Authorization"] = f"Bearer {key}"
    r = requests.get(url, headers=headers, params=params, timeout=(5, timeout))
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:160]}")
    return _extract_ids(provider_id, r.json())


def fetch_models(provider_id, force=False, timeout=8.0):
    """Fetch (or read the cached) live model list for a fixed or custom provider,
    merged with the user's saved custom models.

    Never fakes a list: the default models come from the provider's own /models
    endpoint. Returns {provider, models, source, error}: source is 'api' (just
    fetched live), 'cache' (a live list fetched in the last 120 s), 'custom'
    (the live list was unavailable, but saved custom models exist) or 'none'
    (empty list — error says why: no key, HTTP error, ...). Failed calls are not
    cached, so the next try asks the API again.
    """
    pid = str(provider_id or "").strip()
    now = time.time()
    if not force:
        with _lock:
            hit = _cache.get(pid)
        if hit and now - hit[0] < MODEL_LIST_TTL:
            return {**hit[1], "models": _with_custom_models(pid, hit[1].get("models")),
                    "source": "cache"}

    if pid not in FIXED_PROVIDERS:
        try:
            from . import custom as custom_providers
            cfg = custom_providers.get_provider(pid)
            if not cfg:
                return {"provider": pid, "models": [], "source": "none", "error": "Unknown provider"}
            key = custom_providers.api_key_for(cfg)
            saved_custom = _with_custom_models(pid, [])
            if not key:
                if saved_custom:
                    return {"provider": pid, "models": saved_custom, "source": "custom", "error": ""}
                return {"provider": pid, "models": [], "source": "none", "error": "Add the API key first"}
            try:
                models = custom_providers.discover_models(cfg, timeout=timeout)
            except Exception as e:
                if saved_custom:
                    return {"provider": pid, "models": saved_custom, "source": "custom", "error": ""}
                return {"provider": pid, "models": [], "source": "none", "error": str(e)}
            if not models and not saved_custom:
                return {"provider": pid, "models": [], "source": "none", "error": "The API did not list any models"}
            result = {"provider": pid, "models": models, "source": "api", "error": ""}
            custom_providers._models_cache[pid] = (now, list(models))
            with _lock:
                _cache[pid] = (now, result)
            return {**result, "models": _with_custom_models(pid, models)}
        except Exception as e:
            return {"provider": pid, "models": _with_custom_models(pid, []), "source": "none", "error": str(e)}

    key = fixed_api_key(pid)
    if not key:
        saved_custom = _with_custom_models(pid, [])
        if saved_custom:
            return {"provider": pid, "models": saved_custom, "source": "custom", "error": ""}
        return {"provider": pid, "models": [], "source": "none", "error": "Add the API key first"}
    try:
        models = _http_list(pid, key, timeout)
    except Exception as e:
        saved_custom = _with_custom_models(pid, [])
        if saved_custom:
            return {"provider": pid, "models": saved_custom, "source": "custom", "error": str(e)}
        return {"provider": pid, "models": [], "source": "none", "error": str(e)}
    if not models and not get_custom_models(pid):
        return {"provider": pid, "models": [], "source": "none", "error": "The API did not list any models"}
    result = {"provider": pid, "models": models, "source": "api", "error": ""}
    with _lock:
        _cache[pid] = (now, result)
    return {**result, "models": _with_custom_models(pid, models)}


def available_models(provider_id, force=False):
    """All models a provider offers right now (live fetch, cached when ok)."""
    return fetch_models(provider_id, force=force).get("models") or []


def models_overview(force=False, timeout=8.0):
    """Every provider (fixed in fixed order, then Other API) with its live model
    list and saved selection, for the categorized Model Selection view.

    Returns [{id, name, custom, has_key, models, selected, source, error}].
    Fetches run in parallel; successful lists are cached for 120 s.
    """
    from concurrent.futures import ThreadPoolExecutor
    entries = []
    for pid in FIXED_ORDER:
        entries.append((pid, FIXED_PROVIDERS[pid]["name"], False, bool(fixed_api_key(pid))))
    try:
        from . import custom as custom_providers
        for cfg in custom_providers.load_providers():
            entries.append((cfg["id"], cfg.get("name") or cfg["id"], True,
                            bool(custom_providers.api_key_for(cfg))))
    except Exception:
        pass
    ids = [e[0] for e in entries]
    results = {}
    if ids:
        with ThreadPoolExecutor(max_workers=min(8, len(ids))) as pool:
            for pid, res in zip(ids, pool.map(lambda p: fetch_models(p, force=force, timeout=timeout), ids)):
                results[pid] = res
    out = []
    for pid, name, is_custom, has_key in entries:
        res = results.get(pid) or {}
        out.append({
            "id": pid, "name": name, "custom": is_custom, "has_key": has_key,
            "models": res.get("models") or [], "selected": get_selected(pid),
            "source": res.get("source") or "none", "error": res.get("error") or "",
        })
    return out


def clear_cache():
    with _lock:
        _cache.clear()


def fetch_custom_config_models(data, timeout=8.0):
    """Discover models for an Other API config that may not be saved yet
    (fields straight from the form: base_url, protocol, api_key, name, id)."""
    from . import custom as custom_providers
    data = data or {}
    pid = str(data.get("id") or "").strip()
    cfg = custom_providers.get_provider(pid) if pid else None
    base_url = str(data.get("base_url") or (cfg or {}).get("base_url") or "").strip().rstrip("/")
    protocol = str(data.get("protocol") or (cfg or {}).get("protocol") or "openai").strip().lower()
    if protocol not in custom_providers.PROTOCOLS:
        protocol = "openai"
    key = str(data.get("api_key") or "").strip()
    if not key and cfg:
        key = custom_providers.api_key_for(cfg)
    name = str(data.get("name") or (cfg or {}).get("name") or "default").strip()
    if not base_url or not custom_providers._valid_base_url(base_url):
        return {"models": [], "error": "Enter a valid Base URL first"}
    if not key:
        return {"models": [], "error": "Enter the API key first"}
    try:
        found = custom_providers.discover_models(
            {"id": pid or "temp", "name": name, "protocol": protocol, "base_url": base_url},
            timeout=timeout, api_key=key)
    except Exception as e:
        return {"models": [], "error": str(e)}
    if not found:
        return {"models": [], "error": "The API did not list any models"}
    return {"models": found, "error": ""}
