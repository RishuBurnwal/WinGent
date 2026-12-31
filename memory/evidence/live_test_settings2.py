"""Live test for Settings 2.0 features against a running AutoCua app.

Usage (app started with main.py on 27321 and AUTOCUA_API_TOKEN=uitesttoken123,
mock API on 28199, temp AutoCua_DATA_DIR):
    venv/Scripts/python.exe memory/evidence/live_test_settings2.py

Checks: fixed-provider model list + selection filter, Other API model fetch,
soul CRUD + active soul applied to a real agent run, skills CRUD (custom +
default override/remove/restore), RAG settings, chat history storage,
and the complete reset.
"""
import json
import os
import sys
import time
from pathlib import Path

import requests

BASE = "http://127.0.0.1:27321"
MOCK = "http://127.0.0.1:28199"
TOKEN = "uitesttoken123"
H = {"X-AutoCua-Token": TOKEN}
DATA = Path(os.environ.get("AutoCua_DATA_DIR") or r"C:/Users/rishu/AppData/Local/Temp/autocua-settings2")

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + ((" — " + str(detail)[:200]) if detail else ""))


def get(path):
    r = requests.get(BASE + path, headers=H, timeout=30)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, {}


def post(path, body=None):
    r = requests.post(BASE + path, headers=H, json=body or {}, timeout=30)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, {}


def put(path, body=None):
    r = requests.put(BASE + path, headers=H, json=body or {}, timeout=30)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, {}


def delete(path):
    r = requests.delete(BASE + path, headers=H, timeout=30)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, {}


def provider(pid):
    _, providers = get("/api/providers")
    return next((p for p in providers if p.get("id") == pid), None)


# 1. Fixed provider list only
_, providers = get("/api/providers")
ids = [p["id"] for p in providers]
check("providers = fixed 5 only (no legacy)", ids == ["openai", "anthropic", "google", "groq", "nvidia"], ids)
check("no removed providers in keys status", all(k not in get("/api/keys/status")[1] for k in ("openrouter", "perplexity", "together", "cerebras", "requesty", "aws", "hcompany", "inco", "ollama")), sorted(get("/api/keys/status")[1]))

# 2. OpenAI key save + model fetch (mock not used here: real API answered/rejected, falls back to table)
code, d = post("/api/keys/save", {"provider": "openai", "key": "sk-test-openai-123"})
check("save OpenAI key via /api/keys/save", code == 200 and d.get("status") == "saved", d)
code, d = post("/api/keys/save", {"provider": "oldprovider", "key": "x"})
check("removed provider key rejected (400)", code == 400, code)
_, st = get("/api/keys/status")
check("OpenAI key status true", st.get("openai") is True, st)

code, d = get("/api/models?provider=openai&refresh=1")
openai_models = [m["id"] for m in d.get("models", [])]
check("fetch models openai returns a list", code == 200 and len(openai_models) > 0, {"source": d.get("source"), "n": len(openai_models), "error": d.get("error", "")[:120]})
check("fetch models openai source api or table fallback", d.get("source") in ("api", "table"), d.get("source"))
pick = openai_models[0]
code, sel = post("/api/models/selection", {"provider": "openai", "models": [pick]})
check("save model selection (single model)", code == 200 and sel.get("selected") == [pick], sel)
p = provider("openai")
check("main page provider list shows only selected model", p is not None and [m["id"] for m in p["models"]] == [pick], p and [m["id"] for m in p["models"]])
code, sel = post("/api/models/selection", {"provider": "openai", "models": []})
check("clear selection -> all models shown", code == 200 and sel.get("selected") is None and len(provider("openai")["models"]) >= len(openai_models), len(provider("openai")["models"]))

# 3. Other API (custom) provider + model fetch + multi-select
requests.get(MOCK + "/__reset", timeout=10)
code, saved = post("/api/custom-providers/save", {
    "name": "Mock OpenAI API", "protocol": "openai", "base_url": MOCK + "/ok",
    "api_key": "sk-test-ui-key", "context_window": 200000, "max_output": 32768, "thinking_effort": "low",
})
cid = (saved.get("provider") or {}).get("id")
check("Other API saved", code == 200 and cid and cid.startswith("custom_"), cid)
code, d = get(f"/api/models?provider={cid}&refresh=1")
cmodels = [m["id"] for m in d.get("models", [])]
check("Other API fetch models from API", code == 200 and cmodels == ["mock-model", "mock-model-2"] and d.get("source") == "api", {"models": cmodels, "source": d.get("source")})
code, d = post("/api/models/fetch", {"name": "Unsaved", "protocol": "openai", "base_url": MOCK + "/ok", "api_key": "sk-x"})
check("fetch models before saving (POST /api/models/fetch)", code == 200 and [m["id"] for m in d.get("models", [])] == ["mock-model", "mock-model-2"], d)
code, sel = post("/api/models/selection", {"provider": cid, "models": ["mock-model-2"]})
check("multi/selected models saved for custom provider", code == 200 and sel.get("selected") == ["mock-model-2"], sel)
p = provider(cid)
check("main page custom provider shows only ticked model", p is not None and [m["id"] for m in p["models"]] == ["mock-model-2"], p and [m["id"] for m in p["models"]])

# 4. Souls CRUD + active soul applied to a real run
_, d = get("/api/souls")
check("default soul loaded (builtin, not overridden)", d.get("active") == "default" and any(s["id"] == "default" and s["builtin"] and not s["overridden"] and len(s["content"]) > 1000 for s in d.get("souls", [])), [(s["id"], s["builtin"], len(s["content"])) for s in d.get("souls", [])])
code, d = post("/api/souls/save", {"name": "Hinglish Tutor", "content": "Always answer in simple Hinglish. Keep replies short."})
sid = (d.get("soul") or {}).get("id")
check("create custom soul", code == 200 and sid == "hinglish_tutor" and d["soul"]["name"] == "Hinglish Tutor", d.get("soul", {}).get("id"))
code, d = post("/api/souls/save", {"id": sid, "name": "Hinglish Tutor", "content": "Always answer in simple Hinglish. Be brief and friendly."})
check("edit custom soul", code == 200 and "friendly" in d["soul"]["content"], d["soul"]["content"][:80])
code, d = post("/api/souls/save", {"id": "default", "name": "Default Soul", "content": "OVERRIDDEN DEFAULT SOUL TEXT"})
check("edit default soul -> override", code == 200 and d["soul"]["overridden"] is True and d["soul"]["content"] == "OVERRIDDEN DEFAULT SOUL TEXT", d.get("soul", {}).get("overridden"))
code, d = post("/api/souls/active", {"id": sid})
check("set active soul", code == 200 and d.get("active") == sid, d)
code, d = post("/api/souls/active", {"id": "nope"})
check("unknown soul active rejected (400)", code == 400, code)
code, d = post("/api/souls/delete", {"id": "default"})
check("delete default override restores default", code == 200 and d.get("restored") is True and get("/api/souls")[1]["souls"][0]["overridden"] is False, d)
code, d = post("/api/souls/save", {"id": "default", "name": "Default Soul", "content": "OVERRIDDEN DEFAULT SOUL TEXT"})
check("re-apply default override for run test", code == 200 and d["soul"]["overridden"] is True, d.get("soul", {}).get("overridden"))
# default override is NOT active (active is hinglish_tutor) -> use custom soul for run
requests.get(MOCK + "/__reset", timeout=10)
code, run = post("/api/start-agent", {"provider": cid, "model": "mock-model", "task": "Say hello", "mode": "computer", "os": "", "speed": "quality"})
check("start agent accepted", code == 200, run)
deadline = time.time() + 15
seen_soul = False
while time.time() < deadline and not seen_soul:
    time.sleep(1)
    try:
        log = requests.get(MOCK + "/__log", timeout=10).json()
    except Exception:
        log = []
    for entry in log:
        raw = json.dumps(entry.get("body", {}))
        if "[Active Soul: Hinglish Tutor]" in raw and "friendly" in raw:
            seen_soul = True
            break
post("/api/stop-agent", {})
check("active soul prepended to the agent task (seen in mock request)", seen_soul)
# restore default override so reset test is clean
post("/api/souls/delete", {"id": "default"})

# 5. Chat history: stored under AutoCua_data/agent_conversation
_, chats = get("/api/chats")
check("chat session saved after run", isinstance(chats, list) and len(chats) >= 1, [(c.get("id"), c.get("title")) for c in chats[:2]])
if chats:
    chat_id = chats[0].get("id") or chats[0].get("session_id")
    code, chat = get(f"/api/chats/{chat_id}")
    check("chat reopen payload has exchanges", code == 200 and isinstance(chat.get("exchanges"), list) and len(chat.get("exchanges")) >= 1, {"status": code, "keys": list(chat)[:8], "n": len(chat.get("exchanges") or [])})
    conv_dir = DATA / "agent_conversation"
    idx = conv_dir / "index.json"
    check("chat index.json exists in AutoCua_data/agent_conversation", idx.is_file(), str(idx))
    sess_dirs = [p for p in conv_dir.iterdir() if p.is_dir()] if conv_dir.is_dir() else []
    has_conv = any((p / "conversation.json").is_file() for p in sess_dirs)
    check("per-chat folder with conversation.json exists", has_conv, [p.name for p in sess_dirs][:4])
    conv = next((p for p in sess_dirs if (p / "conversation.json").is_file()), None)
    if conv:
        try:
            cj = json.loads((conv / "conversation.json").read_text(encoding="utf-8"))
            check("conversation.json is valid JSON with messages", isinstance(cj, dict) and ("messages" in cj or "exchanges" in cj or "history" in cj), list(cj)[:6])
        except Exception as e:
            check("conversation.json is valid JSON with messages", False, str(e))
    code, d = post(f"/api/chats/{chat_id}/download", {})
    check("export chat log returns a saved path", code == 200 and bool(d.get("path")), d)

# 6. Skills CRUD (custom + default override/remove/restore)
code, d = post("/api/skills", {"name": "notepad.md", "target": "notepad", "content": "# Notepad\nOpen notepad and type."})
check("create custom skill", code == 200 and d.get("name") == "notepad.md", d)
code, d = put("/api/skills/notepad.md", {"content": "# Notepad\nUpdated instructions."})
check("edit custom skill", code == 200 and "Updated" in get("/api/skills/notepad.md")[1].get("content", ""), d)
code, d = delete("/api/skills/notepad.md")
check("delete custom skill", code == 200 and "notepad.md" not in get("/api/skills")[1].get("skills", []), d)
_, sk = get("/api/skills")
check("default skills listed", "browser.md" in sk.get("defaults", []), sk)
code, d = get("/api/skills/browser.md")
check("default skill readable (default: true)", code == 200 and d.get("default") is True and len(d.get("content", "")) > 50, {"status": code, "default": d.get("default")})
code, d = put("/api/skills/browser.md", {"content": "# Browser\nMy edited default skill."})
_, after = get("/api/skills/browser.md")
check("edit default skill -> saved as override", code == 200 and after.get("default") is None and "My edited" in after.get("content", ""), d)
code, d = delete("/api/skills/browser.md")
_, after = get("/api/skills/browser.md")
check("delete override -> default visible again", code == 200 and after.get("default") is True, after.keys())
code, d = delete("/api/skills/browser.md")
_, sk = get("/api/skills")
_, after = get("/api/skills/browser.md")
check("remove default skill -> hidden + listed as removed", code == 200 and d.get("default_hidden") is True and "browser.md" in sk.get("removed", []) and after.get("error") == "Not found" or (code == 200 and "browser.md" in get("/api/skills")[1].get("removed", []) and get("/api/skills/browser.md")[0] == 404), {"removed": sk.get("removed"), "get": get("/api/skills/browser.md")[0]})
code, d = post("/api/skills/browser.md/restore", {})
_, after = get("/api/skills/browser.md")
check("restore default skill", code == 200 and after.get("default") is True and "browser.md" not in get("/api/skills")[1].get("removed", []), d)

# 7. RAG settings
code, d = post("/api/rag", {"enabled": True, "static_memory": True, "chunk_size": 1200, "chunk_overlap": 150})
_, rag = get("/api/rag")
check("RAG settings save + reload", code == 200 and rag == {"enabled": True, "static_memory": True, "chunk_size": 1200, "chunk_overlap": 150}, rag)
code, d = post("/api/rag", {"enabled": True, "chunk_size": 500, "chunk_overlap": 600})
check("RAG validation (overlap >= size rejected)", code == 400, d)

# 8. Complete reset
code, d = post("/api/reset", {})
check("reset without confirm rejected (400)", code == 400, d)
code, d = post("/api/reset", {"confirm": True})
check("reset ok", code == 200 and d.get("status") == "reset", d)
_, st = get("/api/keys/status")
check("reset cleared all provider keys", not any(st.get(k) for k in ("openai", "anthropic", "google", "groq", "nvidia")), st)
_, cps = get("/api/custom-providers")
check("reset removed custom providers", cps.get("providers") == [] and cps.get("auto_fallback") is True, cps.get("providers"))
_, sl = get("/api/souls")
check("reset restored default soul only", len(sl.get("souls", [])) == 1 and sl["souls"][0]["id"] == "default" and sl["souls"][0]["overridden"] is False and sl.get("active") == "default", [(s["id"], s["overridden"]) for s in sl.get("souls", [])])
_, sk = get("/api/skills")
check("reset restored skills (no user skills, no removed defaults)", sk.get("skills") == [] and sk.get("removed") == [] and "browser.md" in sk.get("defaults", []), sk)
_, rag = get("/api/rag")
check("reset restored RAG defaults", rag == {"enabled": False, "static_memory": True, "chunk_size": 800, "chunk_overlap": 100}, rag)
_, chats = get("/api/chats")
check("reset cleared chats", chats == [], chats)
_, prov = get("/api/providers")
check("reset: providers back to built-in tables, no selection", len(prov) == 5 and len(next(p for p in prov if p["id"] == "openai")["models"]) >= 4, [(p["id"], len(p["models"])) for p in prov])
env_text = ""
try:
    env_text = (DATA / ".env").read_text(encoding="utf-8")
except Exception:
    pass
leftover = [ln for ln in env_text.splitlines() if ln.strip() and not ln.startswith("#") and ln.split("=", 1)[-1].strip() not in ("", "''", '""')]
check("reset cleared .env key values", leftover == [], leftover[:3])
check("reset emptied AutoCua_data (only .env written after)", all(p.name == ".env" for p in DATA.iterdir()) if DATA.is_dir() else True, [p.name for p in DATA.iterdir()] if DATA.is_dir() else [])

passed = sum(1 for _, ok, _ in results if ok)
print(f"\nSUMMARY: {passed}/{len(results)} checks passed")
sys.exit(0 if passed == len(results) else 1)
