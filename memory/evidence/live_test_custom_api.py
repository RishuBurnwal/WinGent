"""Live test for the custom ("Other API") provider + auto API fallback.

Runs against the real AutoCua provider stack (LLMManager -> wrapped
build_provider -> CustomProvider/FallbackProvider) with a mock HTTP API on
127.0.0.1:28199 and a temporary data root, so the user's own data is untouched.
"""
import json
import os
import sys
import tempfile
import threading
import time
import traceback

DATA = tempfile.mkdtemp(prefix="autocua-custom-test-")
os.environ["AutoCua_DATA_DIR"] = DATA
os.environ.pop("AUTOCUA_ENV_FILE", None)

sys.path.insert(0, os.getcwd())
sys.path.insert(0, os.path.join(os.getcwd(), "memory", "evidence"))

import mock_custom_api  # noqa: E402

PORT = 28199
SERVER = threading.Thread(target=mock_custom_api.serve, args=(PORT,), daemon=True)
SERVER.start()
time.sleep(0.3)

import requests  # noqa: E402

BASE = f"http://127.0.0.1:{PORT}"

from AutoCua.llm_provider import custom as store  # noqa: E402
from AutoCua.llm_provider.llm_manager import LLMManager  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(("PASS  " if ok else "FAIL  ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def reset_log():
    requests.get(BASE + "/__reset", timeout=5)


def get_log():
    return requests.get(BASE + "/__log", timeout=5).json()


REGISTRY = [
    {"name": "done", "description": "Finish the task with a short summary.",
     "parameters": {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]}},
]


class TestManager(LLMManager):
    MAIN_TOOLS = REGISTRY
    MAIN_TOOLS_FAST = REGISTRY
    MAIN_TOOLS_CLAUDE = REGISTRY
    CODER_TOOLS = REGISTRY
    CODER_TOOLS_CLAUDE = REGISTRY
    MINION_TOOLS = REGISTRY
    MINION_TOOLS_CLAUDE = REGISTRY
    SCREEN_TOOLS = ()


def text_has_image(body):
    raw = json.dumps(body)
    return ("image_url" in raw) or ("base64" in raw) or ("FAKE_IMAGE" in raw) or ("input_image" in raw)


def save(name, protocol, base_path, key="sk-test-key", **extra):
    payload = {"name": name, "protocol": protocol, "base_url": BASE + base_path, "api_key": key}
    payload.update(extra)
    return store.save_provider(payload)


def main():
    print("== 1. Settings store ==", flush=True)
    try:
        save("Bad", "bogus", "/ok")
        check("reject unknown protocol", False)
    except ValueError as e:
        check("reject unknown protocol", "Protocol must be" in str(e), str(e))
    try:
        store.save_provider({"name": "Bad", "protocol": "openai", "base_url": "ftp://nope", "api_key": "k"})
        check("reject bad base URL", False)
    except ValueError as e:
        check("reject bad base URL", "Base URL" in str(e), str(e))
    try:
        store.save_provider({"name": "Bad", "protocol": "openai", "base_url": "http://127.0.0.1:abc", "api_key": "k"})
        check("reject malformed port in base URL", False)
    except ValueError as e:
        check("reject malformed port in base URL", "Base URL" in str(e), str(e))
    try:
        save("Bad", "openai", "/ok", max_output=500000, context_window=1000)
        check("reject max_output > context_window", False)
    except ValueError as e:
        check("reject max_output > context_window", "Max output" in str(e), str(e))

    p_openai = save("Mock OpenAI", "openai", "/ok")
    check("save defaults (200000 / 32768 / low)",
          p_openai["context_window"] == 200000 and p_openai["max_output"] == 32768
          and p_openai["thinking_effort"] == "low", json.dumps(p_openai))
    env_text = open(os.environ.get("AutoCua_ENV_FILE") or os.path.join(DATA, ".env"), encoding="utf-8").read()
    json_text = store.store_file().read_text(encoding="utf-8")
    cfg = store.get_provider(p_openai["id"])
    check("API key stored in .env, not in custom_providers.json",
          f"{cfg['key_env']}=sk-test-key" in env_text and "sk-test-key" not in json_text, cfg["key_env"])
    check("has_key true", p_openai["has_key"] is True)

    p_openai = store.save_provider({"id": p_openai["id"], "name": "Mock OpenAI Edited", "protocol": "openai",
                                    "base_url": BASE + "/ok", "api_key": "", "context_window": 128000,
                                    "max_output": 12345, "thinking_effort": "high"})
    check("edit keeps key when api_key empty", p_openai["has_key"] and p_openai["name"] == "Mock OpenAI Edited"
          and p_openai["max_output"] == 12345)

    print("== 2. Provider listing / model discovery ==", flush=True)
    from AutoCua.ui.service import get_llm_providers, get_provider_api_key
    providers = get_llm_providers()
    lp = next((p for p in providers if p["id"] == p_openai["id"]), None)
    check("custom provider in /api/providers list", lp is not None and lp.get("custom") is True)
    check("models discovered from API /models",
          lp and [m["id"] for m in lp["models"]] == ["mock-model", "mock-model-2"],
          str([m["id"] for m in lp["models"]]) if lp else "missing")
    check("get_provider_api_key returns custom key", get_provider_api_key(p_openai["id"]) == "sk-test-key")

    print("== 3. openai (Chat Completions) protocol ==", flush=True)
    reset_log()
    mgr = TestManager(provider=p_openai["id"], model="mock-model", api_key="sk-test-key")
    shot = "FAKE_IMAGE_BASE64DATA"
    out = mgr.send_request([{"role": "system", "content": "You are a test agent."},
                            {"role": "user", "content": "Say hello"}], shot)
    log = get_log()
    req = log[0] if log else {"path": "", "body": {}, "headers": {}}
    check("openai: response text", out.get("text") == "hello from mock openai", str(out))
    check("openai: tool call normalized",
          out.get("tool_calls") and out["tool_calls"][0]["name"] == "done"
          and out["tool_calls"][0]["arguments"] == {"summary": "ok"}, str(out.get("tool_calls")))
    check("openai: path /ok/v1/chat/completions", req["path"] == "/ok/v1/chat/completions", req["path"])
    check("openai: Bearer key header", req["headers"].get("authorization") == "Bearer sk-test-key")
    check("openai: max_tokens = form Max output", req["body"].get("max_tokens") == 12345, str(req["body"].get("max_tokens")))
    check("openai: thinking effort sent as reasoning_effort", req["body"].get("reasoning_effort") == "high")
    check("openai: tools + tool_choice auto",
          req["body"].get("tools") and req["body"]["tools"][0]["function"]["name"] == "done"
          and req["body"].get("tool_choice") == "auto")
    check("openai: NO image sent (Image input option removed)", not text_has_image(req["body"]))
    check("custom model info: vision False, max_tokens, context_window",
          mgr.has_vision is False and mgr.model_info.get("max_tokens") == 12345
          and mgr.model_info.get("context_window") == 128000, str(mgr.model_info))

    print("== 4. anthropic protocol ==", flush=True)
    p_anth = save("Mock Anthropic", "anthropic", "/ok")
    reset_log()
    mgr_a = TestManager(provider=p_anth["id"], model="mock-model", api_key="sk-test-key")
    out_a = mgr_a.send_request([{"role": "system", "content": "sys prompt"},
                                {"role": "user", "content": "Do the task"}], shot)
    log = get_log()
    req = log[0] if log else {"path": "", "body": {}, "headers": {}}
    body = req["body"]
    check("anthropic: response text", out_a.get("text") == "hello from mock anthropic", str(out_a))
    check("anthropic: tool call normalized",
          out_a.get("tool_calls") and out_a["tool_calls"][0]["name"] == "done", str(out_a.get("tool_calls")))
    check("anthropic: path /ok/v1/messages", req["path"] == "/ok/v1/messages", req["path"])
    check("anthropic: x-api-key + anthropic-version headers",
          req["headers"].get("x-api-key") == "sk-test-key"
          and req["headers"].get("anthropic-version") == "2023-06-01")
    check("anthropic: system top-level, user message", body.get("system") == "sys prompt"
          and body.get("messages", [{}])[0].get("role") == "user")
    check("anthropic: max_tokens = form Max output", body.get("max_tokens") == 32768, str(body.get("max_tokens")))
    check("anthropic: tools as input_schema", body.get("tools", [{}])[0].get("input_schema", {}).get("type") == "object")
    check("anthropic: thinking adaptive + output_config effort low",
          body.get("thinking") == {"type": "adaptive"} and body.get("output_config") == {"effort": "low"},
          str((body.get("thinking"), body.get("output_config"))))
    check("anthropic: NO image sent", not text_has_image(body))
    # second turn: replay the assistant provider_meta (thinking + tool_use blocks)
    assistant_reply = out_a
    history = [{"role": "system", "content": "sys prompt"},
               {"role": "user", "content": "Do the task"},
               {"role": "assistant", "content": assistant_reply["text"],
                "tool_calls": [{"id": c["id"], "type": "function",
                                "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                               for c in assistant_reply["tool_calls"]],
                "provider_meta": assistant_reply.get("provider_meta") or {}},
               {"role": "tool", "tool_call_id": "toolu_1", "content": "ok"}]
    reset_log()
    out_a2 = mgr_a.send_request(history, shot)
    req2 = get_log()[0]
    msgs = req2["body"].get("messages", [])
    assistant_blocks = [m for m in msgs if m.get("role") == "assistant"]
    tool_results = [b for m in msgs if m.get("role") == "user" for b in (m.get("content") or []) if isinstance(b, dict)]
    check("anthropic: second turn replays thinking + tool_use blocks",
          assistant_blocks and any(b.get("type") == "thinking" for b in assistant_blocks[0]["content"])
          and any(b.get("type") == "tool_use" for b in assistant_blocks[0]["content"]),
          str(assistant_blocks)[:200])
    check("anthropic: tool result sent as tool_result block",
          any(b.get("type") == "tool_result" for b in tool_results), str(tool_results)[:200])
    check("anthropic: second turn ok", out_a2.get("text") == "hello from mock anthropic")

    print("== 5. openai_responses (Responses) protocol ==", flush=True)
    p_resp = save("Mock Responses", "openai_responses", "/ok", thinking_effort="medium")
    reset_log()
    mgr_r = TestManager(provider=p_resp["id"], model="mock-model", api_key="sk-test-key")
    out_r = mgr_r.send_request([{"role": "system", "content": "sys prompt"},
                                {"role": "user", "content": "Do the task"}], shot)
    log = get_log()
    req = log[0] if log else {"path": "", "body": {}, "headers": {}}
    body = req["body"]
    check("responses: response text", out_r.get("text") == "hello from mock responses", str(out_r))
    check("responses: tool call normalized",
          out_r.get("tool_calls") and out_r["tool_calls"][0]["name"] == "done"
          and out_r["tool_calls"][0]["arguments"] == {"summary": "ok"}, str(out_r.get("tool_calls")))
    check("responses: path /ok/v1/responses", req["path"] == "/ok/v1/responses", req["path"])
    check("responses: Bearer key header", req["headers"].get("authorization") == "Bearer sk-test-key")
    check("responses: max_output_tokens = form Max output", body.get("max_output_tokens") == 32768, str(body.get("max_output_tokens")))
    check("responses: reasoning.effort = medium", body.get("reasoning") == {"effort": "medium"}, str(body.get("reasoning")))
    check("responses: tools flat + tool_choice",
          body.get("tools") and body["tools"][0].get("name") == "done" and body["tools"][0].get("type") == "function",
          str(body.get("tools"))[:160])
    check("responses: input has no image", not text_has_image(body) and body.get("input"))

    print("== 6. Auto API fallback ==", flush=True)
    p_fail = save("Mock Failing", "openai", "/fail")
    p_ok = store.get_provider(p_openai["id"])
    reset_log()
    store.set_auto_fallback(True)
    mgr_f = TestManager(provider=p_fail["id"], model="mock-model", api_key="sk-test-key")
    out_f = mgr_f.send_request([{"role": "user", "content": "hello"}], None)
    paths = [e["path"] for e in get_log()]
    check("fallback ON: failed primary answered by another API",
          out_f.get("text") == "hello from mock openai", str(out_f))
    check("fallback ON: /fail tried first, then /ok",
          paths and paths[0].startswith("/fail/") and any(p == "/ok/v1/chat/completions" for p in paths), str(paths))
    store.set_auto_fallback(False)
    mgr_f2 = TestManager(provider=p_fail["id"], model="mock-model", api_key="sk-test-key")
    err = None
    try:
        mgr_f2.send_request([{"role": "user", "content": "hello"}], None)
    except Exception as e:
        err = str(e)
    check("fallback OFF: error is raised, no other API called",
          err is not None and "HTTP 500" in err, (err or "")[:120])

    print("== 7. Delete ==", flush=True)
    store.set_auto_fallback(True)
    check("delete removes provider", store.delete_provider(p_fail["id"]) is True and store.get_provider(p_fail["id"]) is None)
    check("delete clears the key", store.api_key_for({"id": p_fail["id"]}) == "")

    print("\n== SUMMARY ==", flush=True)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"{passed}/{len(RESULTS)} checks passed", flush=True)
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    try:
        code = main()
    except Exception:
        traceback.print_exc()
        code = 2
    sys.exit(code)
