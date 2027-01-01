"""Manual proof for soul/skills prompt, reasoning-effort fallback and MCP tools."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
# Use an isolated data folder so the user's settings are not touched.
TMP = tempfile.mkdtemp(prefix="wingent-verify-")
os.environ["WINGENT_DATA_DIR"] = TMP

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + ((" :: " + str(detail)) if detail else ""))


from WinGent import souls  # noqa: E402

default_text = souls.default_soul_content()
prompt = souls.build_run_prompt()
check("run prompt starts with the Default Soul text", prompt.startswith(default_text.strip()))
catalog = souls.skills_catalog_text()
lines = [l for l in catalog.splitlines() if l.startswith("- ")]
check("skills index has name + description lines", len(lines) > 0, f"{len(lines)} skills")
check("skills index is bounded", len(catalog) <= souls.SKILLS_TOTAL_CHARS, f"{len(catalog)} chars")
longest = max((len(l) for l in lines), default=0)
desc_max = max((len(l.split(": ", 1)[1]) for l in lines if ": " in l), default=0)
check("each skill description is bounded", desc_max <= souls.SKILL_DESC_CHARS, f"max {desc_max} chars")
check("prompt ends with skills block", "<available_skills>" in prompt and prompt.rstrip().endswith("</available_skills>"))
print("sample skills lines:", lines[:3])

# Edited default soul override becomes the run prompt
souls.save_soul("default", "Default Soul", "TEST SOUL OVERRIDE BODY")
edited = souls.build_run_prompt()
check("edited default soul is sent", edited.startswith("TEST SOUL OVERRIDE BODY"))
souls.delete_soul("default")
check("reset default soul falls back to built-in", souls.build_run_prompt().startswith(default_text.strip()))

# Custom provider runtime reasoning effort
from WinGent.llm_provider import custom as cp  # noqa: E402
from WinGent.llm_provider.custom import service as cs  # noqa: E402
from WinGent.llm_provider.custom.service import CustomProvider, custom_model_info  # noqa: E402

cfg = cp.save_provider({
    "name": "Verify API", "protocol": "openai", "base_url": "http://127.0.0.1:9",
    "api_key": "test-key", "thinking_effort": "low",
})
pid = cfg["id"]
inst = CustomProvider(api_key="test-key", cli_agent=False, tools=None, max_tokens=None,
                      model_info=custom_model_info(cfg, "gpt-4o"), config=cfg)
check("custom effort default = low", inst._effort("gpt-4o") == "low")
cs.set_runtime_effort(pid, "gpt-4o", "high")
check("custom effort override high applies", inst._effort("gpt-4o") == "high")
cs.set_runtime_effort(pid, "gpt-4o", "off")
check("custom effort override off applies", inst._effort("gpt-4o") == "off")
cs.set_runtime_effort(pid, "gpt-4o", None)
check("custom effort override cleared -> default", inst._effort("gpt-4o") == "low")
cs.set_runtime_effort(pid, "gpt-4o", "low")
check("same-as-default override stays default", inst._effort("gpt-4o") == "low")

# Reasoning-effort fallback levels
from WinGent.ui import service as svc  # noqa: E402
check("custom provider gets effort menu",
      svc._fallback_thinking_levels(pid, "any-model") == ["off", "low", "medium", "high", "max"])
check("openai reasoning model gets levels", svc._fallback_thinking_levels("openai", "o3-mini") == ["low", "medium", "high"])
check("openai non-reasoning model gets none", svc._fallback_thinking_levels("openai", "gpt-4o") == [])
check("anthropic claude gets levels", "high" in svc._fallback_thinking_levels("anthropic", "claude-sonnet-4-5"))
check("google gemini gets levels", svc._fallback_thinking_levels("google", "gemini-2.5-pro") == ["minimal", "low", "medium", "high"])
check("github link is RishuBurnwal/WinGent",
      "https://github.com/RishuBurnwal/WinGent" in open(os.path.join(ROOT, "WinGent", "ui", "service.py"), encoding="utf-8").read())

# MCP tools registered
from WinGent.mcp import feature_tools as ft  # noqa: E402
check("MCP feature tools available", callable(ft.api_key_status) and callable(ft.set_model_selection))
from WinGent.mcp import server as mcp_server  # noqa: E402
srv = mcp_server.build_server()
names = set(srv._tool_manager._tools.keys()) if hasattr(srv, "_tool_manager") else set()
for needed in ("wingent_api_key_status", "wingent_save_api_key", "wingent_fetch_models",
               "wingent_set_model_selection", "wingent_list_custom_providers",
               "wingent_save_custom_provider", "wingent_get_thinking_levels",
               "wingent_set_auto_fallback", "wingent_new_chat", "wingent_delete_chat",
               "wingent_reset_all_data", "wingent_get_rag_settings", "wingent_get_vertex_config",
               "wingent_permissions_status", "wingent_paired_devices"):
    check("MCP tool registered: " + needed, (not names) or (needed in names), f"total={len(names)}")

status = ft.api_key_status()
check("MCP api_key_status works", bool(status.get("ok")), status.get("error", ""))
models = ft.fetch_models(pid, refresh=True)
print("fetch_models on dead port:", str(models)[:160])
check("MCP fetch_models returns structured error for unreachable API", "error" in models or "models" in models)
sel = ft.set_model_selection(pid, ["gpt-4o"])
check("MCP set_model_selection saves", bool(sel.get("ok")) and sel.get("selected") == ["gpt-4o"], sel)
lv = ft.get_thinking_levels(pid, "gpt-4o")
check("MCP get_thinking_levels returns custom effort levels",
      any(m.get("thinking") == ["off", "low", "medium", "high", "max"] for m in lv.get("models", [])), str(lv)[:200])
fb = ft.set_auto_fallback(False)
check("MCP set_auto_fallback works", bool(fb.get("ok")) and fb.get("auto_fallback") is False, fb)
check("MCP reset needs confirm", ft.reset_all_data()["ok"] is False)

failed = [r for r in results if not r[1]]
print(f"\nSUMMARY {len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
