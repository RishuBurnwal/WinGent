"""Custom ("Other API") provider classes and the auto API fallback wrapper.

Protocols (the form's Protocol dropdown):
  anthropic         POST {base}/v1/messages  (x-api-key, anthropic-version)
  openai            POST {base}/v1/chat/completions (Chat Completions)
  openai_responses  POST {base}/v1/responses (Responses, reuses responses.rs)

There is no image input option: every request here is text-only and the
screenshot argument is ignored.

Auto API fallback: when the selected API fails, FallbackProvider tries the
other configured APIs (custom providers with a key first, then built-in
providers that have a key and a table model) and returns the first answer.
The switch lives in WinGent_data/custom_providers.json ("auto_fallback").
"""

import copy
import json
import threading

import requests

from . import (
    PROTOCOLS,
    DEFAULT_THINKING_EFFORT,
    EFFORT_LEVELS,
    api_key_for,
    auto_fallback_enabled,
    get_provider,
    load_providers,
    models_for,
)

_DIALECT_OF = {"anthropic": "anthropic", "google": "gemini", "perplexity": "perplexity"}


def dialect_of(provider_id):
    """The tool format build_provider receives for this provider."""
    return _DIALECT_OF.get(str(provider_id), "openai")


def _endpoint(base_url, tail):
    base = (base_url or "").strip().rstrip("/")
    if tail.startswith("/v1/"):
        if base.endswith("/v1"):
            return base + tail[3:]
        return base + tail
    return base + tail


# ---------------------------------------------------------------------------
# Tool dialect conversion (OpenAI chat / Anthropic / Gemini / Perplexity)
# ---------------------------------------------------------------------------

def _plain_schema(schema):
    """A copy of a JSON schema without keywords Anthropic structured output
    rejects (maxItems, minItems, strict), like AnthropicProvider strips."""
    if isinstance(schema, dict):
        return {k: _plain_schema(v) for k, v in schema.items() if k not in ("maxItems", "minItems", "strict")}
    if isinstance(schema, list):
        return [_plain_schema(v) for v in schema]
    return schema


def tools_to_canonical(tools):
    """Any dialect's tool list -> [{name, description, parameters}]."""
    out = []
    for t in tools or []:
        if not isinstance(t, dict):
            continue
        f = t.get("function") if isinstance(t.get("function"), dict) else t
        params = f.get("parameters")
        if not isinstance(params, dict):
            params = f.get("input_schema")
        if not isinstance(params, dict):
            params = {"type": "object", "properties": {}, "required": []}
        out.append({
            "name": str(f.get("name") or ""),
            "description": str(f.get("description") or ""),
            "parameters": copy.deepcopy(params),
        })
    return out


def tools_from_canonical(canonical, dialect):
    """[{name, description, parameters}] -> the provider's own tool format."""
    out = []
    for t in canonical:
        name, desc, params = t["name"], t.get("description") or "", copy.deepcopy(t["parameters"])
        if dialect == "anthropic":
            out.append({"name": name, "description": desc, "input_schema": _plain_schema(params)})
        elif dialect == "gemini":
            out.append({"name": name, "description": desc, "parameters": params})
        elif dialect == "perplexity":
            out.append({"type": "function", "name": name, "description": desc, "parameters": params})
        else:
            out.append({"type": "function", "function": {"name": name, "description": desc, "parameters": params}})
    return out


# ---------------------------------------------------------------------------
# Message and response conversion
# ---------------------------------------------------------------------------

def _text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for b in content:
            if isinstance(b, dict) and b.get("type") == "text":
                parts.append(str(b.get("text") or ""))
            elif isinstance(b, dict) and b.get("type") in ("image", "image_url", "input_image"):
                continue    # no image input option: images are never sent
            elif isinstance(b, str):
                parts.append(b)
        return "\n".join(parts)
    if content is None:
        return ""
    return str(content)


def _args_dict(raw):
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw or "{}")
    except Exception:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _openai_messages(messages):
    out = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        msg = {"role": role, "content": _text_of(m.get("content"))}
        if role == "assistant" and m.get("tool_calls"):
            calls = []
            for tc in m.get("tool_calls") or []:
                tc = tc or {}
                fn = tc.get("function") or {}
                args = fn.get("arguments")
                if not isinstance(args, str):
                    args = json.dumps(args or {}, ensure_ascii=False)
                calls.append({"id": tc.get("id") or "", "type": "function",
                              "function": {"name": fn.get("name") or "", "arguments": args}})
            msg["tool_calls"] = calls
            if not msg["content"]:
                msg["content"] = None
        if role == "tool":
            msg["tool_call_id"] = m.get("tool_call_id") or ""
        out.append(msg)
    return out


def _parse_openai(data):
    choices = data.get("choices") if isinstance(data, dict) else None
    if not isinstance(choices, list) or not choices:
        raise Exception("Custom API request failed: empty response (no choices)")
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, list):
        content = _text_of(content)
    content = content or ""
    calls = []
    for i, tc in enumerate(message.get("tool_calls") or []):
        tc = tc or {}
        fn = tc.get("function") or {}
        calls.append({
            "id": str(tc.get("id") or f"call_{i}"),
            "name": fn.get("name") or "",
            "arguments": _args_dict(fn.get("arguments")),
        })
    out = {"content": content}
    if calls:
        out["tool_calls"] = calls
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    return {"choices": [{"message": out}], "usage": usage}


def _anthropic_messages(messages):
    system = ""
    out = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role == "system":
            system = _text_of(m.get("content"))
            continue
        if role == "tool":
            block = {"type": "tool_result", "tool_use_id": m.get("tool_call_id") or "",
                     "content": _text_of(m.get("content"))}
            if m.get("is_error"):
                block["is_error"] = True
            prev = out[-1] if out else None
            if (prev and prev.get("role") == "user" and isinstance(prev.get("content"), list)
                    and prev["content"] and isinstance(prev["content"][0], dict)
                    and prev["content"][0].get("type") == "tool_result"):
                prev["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
            continue
        if role == "assistant":
            meta = m.get("provider_meta") if isinstance(m.get("provider_meta"), dict) else {}
            replay = meta.get("anthropic_content")
            if isinstance(replay, list) and replay:
                out.append({"role": "assistant", "content": copy.deepcopy(replay)})
                continue
            if m.get("tool_calls"):
                blocks = []
                text = _text_of(m.get("content"))
                if text.strip():
                    blocks.append({"type": "text", "text": text})
                for tc in m.get("tool_calls") or []:
                    tc = tc or {}
                    fn = tc.get("function") or {}
                    blocks.append({"type": "tool_use", "id": tc.get("id") or "",
                                   "name": fn.get("name") or "",
                                   "input": _args_dict(fn.get("arguments"))})
                out.append({"role": "assistant", "content": blocks})
                continue
        out.append({"role": role, "content": _text_of(m.get("content"))})
    return system, out


def _parse_anthropic(data):
    if not isinstance(data, dict):
        raise Exception("Custom API request failed: response is not a JSON object")
    if data.get("stop_reason") == "refusal":
        raise Exception("Custom API refused the request (stop_reason=refusal)")
    text = ""
    calls = []
    blocks = data.get("content")
    for i, block in enumerate(blocks if isinstance(blocks, list) else []):
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            text += str(block.get("text") or "")
        elif block.get("type") == "tool_use":
            args = block.get("input") if isinstance(block.get("input"), dict) else {}
            calls.append({"id": str(block.get("id") or f"call_{i}"),
                          "name": block.get("name") or "", "arguments": args})
    message = {"content": text}
    if calls:
        message["tool_calls"] = calls
    message["provider_meta"] = {"anthropic_content": copy.deepcopy(blocks if isinstance(blocks, list) else [])}
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    return {"choices": [{"message": message}], "usage": usage}


# Runtime per-run reasoning effort picked from the chat Thinking menu:
# {(provider_id, model): level}. None/absent falls back to the provider config.
_RUNTIME_EFFORT = {}


def set_runtime_effort(provider_id, model, level):
    """Remember the Thinking-menu level for this run of a custom provider."""
    pid = str(provider_id or "").strip()
    if not pid:
        return
    target = get_provider(pid)
    if not target:
        return
    if level is None or str(level).strip() == "":
        _RUNTIME_EFFORT.pop((pid, str(model or "")), None)
        return
    lvl = str(level).strip().lower()
    if lvl not in EFFORT_LEVELS:
        return
    key = (pid, str(model or ""))
    if lvl == (target.get("thinking_effort") or DEFAULT_THINKING_EFFORT):
        _RUNTIME_EFFORT.pop(key, None)
    else:
        _RUNTIME_EFFORT[key] = lvl


# ---------------------------------------------------------------------------
# The custom provider
# ---------------------------------------------------------------------------

class CustomProvider:
    """Sends one request to a custom API in its configured protocol."""

    def __init__(self, api_key=None, cli_agent=False, tools=None, max_tokens=None,
                 model_info=None, config=None):
        self.api_key = api_key or ""
        self.cli_agent = cli_agent
        self.tools = tools
        self.max_tokens = max_tokens
        self.model_info = model_info or {}
        self.config = dict(config or {})
        self.session = requests.Session()

    def _effort(self, model=None):
        pid = (self.config or {}).get("id")
        key = (str(pid or ""), str(model or (self.model_info or {}).get("api_name") or ""))
        override = _RUNTIME_EFFORT.get(key)
        if override is None:
            override = _RUNTIME_EFFORT.get((str(pid or ""), ""))
        if override is not None:
            return override
        effort = (self.model_info or {}).get("thinking_effort") or self.config.get("thinking_effort") or "low"
        return str(effort).strip().lower()

    def _cap(self):
        info = self.model_info or {}
        return self.max_tokens or info.get("max_tokens") or self.config.get("max_output") or 32768

    def _post(self, url, body, headers):
        from .. import http_timeout
        try:
            return self.session.post(url, json=body, headers=headers, timeout=http_timeout(self.cli_agent))
        except requests.exceptions.RequestException as e:
            raise Exception(f"Custom API request failed: {e}")

    def send_request(self, messages, model, annotated_screenshot_base64=None):
        # annotated_screenshot_base64 is ignored on purpose: the Image input
        # option was removed, so custom APIs never receive images.
        protocol = self.config.get("protocol") or "openai"
        if protocol not in PROTOCOLS:
            protocol = "openai"
        if protocol == "anthropic":
            return self._send_anthropic(messages, model)
        if protocol == "openai_responses":
            return self._send_responses(messages, model)
        return self._send_openai(messages, model)

    def _send_openai(self, messages, model):
        url = _endpoint(self.config.get("base_url"), "/v1/chat/completions")
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        body = {"model": model, "messages": _openai_messages(messages), "max_tokens": self._cap()}
        if self.tools:
            body["tools"] = self.tools
            body["tool_choice"] = "auto"
        effort = self._effort(model)
        if effort and effort != "off":
            body["reasoning_effort"] = effort
        r = self._post(url, body, headers)
        if r.status_code >= 400:
            raise Exception(f"Custom API request failed: HTTP {r.status_code}: {r.text[:600]}")
        try:
            data = r.json()
        except Exception:
            raise Exception(f"Custom API request failed: response is not JSON: {r.text[:300]}")
        return _parse_openai(data)

    def _send_anthropic(self, messages, model):
        url = _endpoint(self.config.get("base_url"), "/v1/messages")
        system, api_messages = _anthropic_messages(messages)
        body = {"model": model, "messages": api_messages, "max_tokens": self._cap()}
        if system:
            body["system"] = system
        if self.tools:
            body["tools"] = tools_from_canonical(tools_to_canonical(self.tools), "anthropic")
            body["tool_choice"] = {"type": "auto"}
        effort = self._effort(model)
        if effort and effort != "off":
            body["thinking"] = {"type": "adaptive"}
            body["output_config"] = {"effort": effort}
        headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01",
                   "content-type": "application/json"}
        r = self._post(url, body, headers)
        if r.status_code >= 400:
            raise Exception(f"Custom API request failed: HTTP {r.status_code}: {r.text[:600]}")
        try:
            data = r.json()
        except Exception:
            raise Exception(f"Custom API request failed: response is not JSON: {r.text[:300]}")
        return _parse_anthropic(data)

    def _send_responses(self, messages, model):
        from ..responses import send as send_responses
        url = _endpoint(self.config.get("base_url"), "/v1/responses")
        effort = self._effort(model)
        reasoning = {"reasoning": {"effort": effort}} if effort and effort != "off" else {}
        info = dict(self.model_info or {})
        info.setdefault("max_tokens", self.config.get("max_output") or 32768)
        return send_responses(
            session=self.session,
            url=url,
            api_key=self.api_key,
            error_prefix="Custom API request failed",
            model=model,
            messages=messages,
            shot=None,          # no image input option: no screenshot is attached
            cli_agent=self.cli_agent,
            tools=self.tools,
            reasoning=reasoning,
            extra={},
            provider_tag=None,
            info=info,
        )


def custom_model_info(cfg, short_name):
    """The resolved model entry for a custom provider (what resolve_model_info
    returns). vision is False: no image input option on custom APIs."""
    return {
        "api_name": short_name,
        "display_name": short_name,
        "vision": False,
        "json_mode": True,
        "max_tokens": cfg.get("max_output") or 32768,
        "context_window": cfg.get("context_window") or 200000,
        "thinking_effort": cfg.get("thinking_effort") or "low",
        "tool_choice": "auto",
    }


# ---------------------------------------------------------------------------
# Auto API fallback
# ---------------------------------------------------------------------------

class FallbackProvider:
    """The provider the manager talks to. Tries the primary API first; when it
    raises, tries the other configured APIs in order and returns the first
    answer. Raises the primary error when every fallback also fails."""

    def __init__(self, primary, provider_id, model, tools, dialect):
        self._primary = primary
        self._provider_id = str(provider_id)
        self._model = model
        self._tools = tools
        self._dialect = dialect
        self._lock = threading.Lock()
        self._chain = None

    @property
    def tools(self):
        return self._primary.tools

    @tools.setter
    def tools(self, value):
        self._primary.tools = value
        self._tools = value
        self._chain = None

    @property
    def model_info(self):
        return getattr(self._primary, "model_info", None)

    @model_info.setter
    def model_info(self, value):
        self._primary.model_info = value

    def __getattr__(self, name):
        return getattr(self._primary, name)

    def _tools_for(self, dialect):
        if not self._tools:
            return None
        if dialect == self._dialect:
            return self._tools
        return tools_from_canonical(tools_to_canonical(self._tools), dialect)

    def _build_chain(self):
        from .. import llm_manager as lm
        chain = []
        if not auto_fallback_enabled():
            return chain
        # 1) other custom providers that have a key
        for cfg in load_providers():
            if cfg.get("id") == self._provider_id or not api_key_for(cfg):
                continue
            try:
                models = models_for(cfg)
                if not models:
                    continue
                fb_model = models[0]["id"]
                info = custom_model_info(cfg, fb_model)
                inst = CustomProvider(api_key=api_key_for(cfg), cli_agent=False,
                                      tools=self._tools_for("openai"), max_tokens=None,
                                      model_info=info, config=cfg)
                chain.append((cfg.get("name") or cfg.get("id"), fb_model, inst))
            except Exception:
                continue
        # 2) the fixed built-in providers (openai, anthropic, google, groq,
        #    nvidia) when they have a key. Other built-in providers were
        #    removed from the app, so they are never tried here.
        from .. import catalog as provider_catalog
        orig_build = getattr(lm, "_orig_build_provider", None)
        orig_resolve = getattr(lm, "_orig_resolve_model_info", None)
        for pid in provider_catalog.FIXED_ORDER:
            if pid == self._provider_id:
                continue
            try:
                key = provider_catalog.fixed_api_key(pid)
                if not key:
                    continue
                if pid == "nvidia":
                    cfg = provider_catalog.nvidia_runtime_config()
                    models = provider_catalog.available_models("nvidia")
                    if not models:
                        continue
                    fb_model = models[0]["id"]
                    inst = CustomProvider(api_key=key, cli_agent=False,
                                          tools=self._tools_for("openai"), max_tokens=None,
                                          model_info=custom_model_info(cfg, fb_model), config=cfg)
                    chain.append(("nvidia", fb_model, inst))
                    continue
                if orig_build is None or orig_resolve is None:
                    continue
                mapping = _first_table_model(pid)
                if not mapping:
                    continue
                info = orig_resolve(pid, mapping)
                if not isinstance(info, dict):
                    continue
                fb_model = info.get("api_name") or mapping
                tools = self._tools_for(dialect_of(pid))
                inst = orig_build(pid, fb_model, info, tools, False, None, None)
                chain.append((pid, fb_model, inst))
            except Exception:
                continue
        return chain

    def _candidates(self):
        with self._lock:
            if self._chain is None:
                self._chain = self._build_chain()
            return self._chain

    def send_request(self, messages, model, annotated_screenshot_base64=None):
        try:
            return self._primary.send_request(messages, model, annotated_screenshot_base64)
        except Exception as primary_error:
            chain = self._candidates()
            if not chain:
                raise
            print(f"[fallback] {self._provider_id} failed ({primary_error}); trying the next configured API")
            last = primary_error
            for name, fb_model, inst in chain:
                try:
                    print(f"[fallback] trying {name} ({fb_model})...")
                    result = inst.send_request(copy.deepcopy(messages), fb_model, annotated_screenshot_base64)
                    print(f"[fallback] {name} answered.")
                    return result
                except Exception as e:
                    last = e
                    print(f"[fallback] {name} failed: {e}")
            print("[fallback] every configured API failed; reporting the original error")
            raise primary_error


def _first_table_model(provider_id):
    """The first non-hidden model in a built-in provider's MODEL_MAPPINGS."""
    import importlib
    try:
        view = importlib.import_module(f"WinGent.llm_provider.{provider_id}.view")
        mappings = getattr(view, "MODEL_MAPPINGS", None) or {}
        for model_id, info in mappings.items():
            if not (info or {}).get("hidden", False):
                return model_id
    except Exception:
        return None
    return None


# ---------------------------------------------------------------------------
# Install: wrap llm_manager.build_provider / resolve_model_info
# ---------------------------------------------------------------------------

def install():
    """Called once by WinGent/llm_provider/__init__.py after llm_manager is
    bound. The Rust managers read build_provider, resolve_model_info and
    _META_PROVIDERS from the module at call time, so replacing them on the
    module is enough for every agent (computer, browser, coder, phones)."""
    from .. import llm_manager as lm
    if getattr(lm, "_custom_providers_installed", False):
        return
    lm._custom_providers_installed = True
    orig_resolve = lm.resolve_model_info
    orig_build = lm.build_provider
    lm._orig_resolve_model_info = orig_resolve
    lm._orig_build_provider = orig_build

    def resolve_model_info(provider, short_name):
        pid = str(provider)
        cfg = get_provider(pid)
        if not cfg and pid == "nvidia":
            from .. import catalog as provider_catalog
            cfg = provider_catalog.nvidia_runtime_config()
        if cfg:
            return custom_model_info(cfg, short_name)
        info = orig_resolve(provider, short_name)
        if isinstance(info, dict):
            info = dict(info)
            info["api_name"] = str(short_name)
        return info

    def build_provider(provider, model_short_name, model_info, tools=None,
                       cli_agent=False, max_tokens=None, api_key=None):
        from .. import catalog as provider_catalog
        pid = str(provider)
        cfg = get_provider(pid)
        if not cfg and pid == "nvidia":
            cfg = provider_catalog.nvidia_runtime_config()
            api_key = api_key or provider_catalog.fixed_api_key("nvidia")
        if cfg:
            key = api_key or (provider_catalog.fixed_api_key(pid) if pid == "nvidia" else api_key_for(cfg))
            if not key:
                raise ValueError(
                    f"{cfg.get('name') or pid} API key not provided, not in .env, and not saved in the app's Settings")
            inst = CustomProvider(api_key=key, cli_agent=cli_agent, tools=tools,
                                  max_tokens=max_tokens, model_info=model_info, config=cfg)
        else:
            inst = orig_build(provider, model_short_name, model_info, tools,
                              cli_agent, max_tokens, api_key)
        if auto_fallback_enabled():
            return FallbackProvider(inst, pid, model_short_name, tools, dialect_of(pid))
        return inst

    lm.resolve_model_info = resolve_model_info
    lm.build_provider = build_provider
    try:
        from . import MetaProviders
        lm._META_PROVIDERS = MetaProviders(getattr(lm, "_META_PROVIDERS", ()))
    except Exception:
        pass
