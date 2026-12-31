"""Live-API-only model fetch test against a running AutoCua app (token uitesttoken123,
mock API on :28199, temp AutoCua_DATA_DIR). Run:
    venv/Scripts/python.exe memory/evidence/live_test_live_models.py
"""
import json
import sys
import requests

BASE = "http://127.0.0.1:27321"
MOCK = "http://127.0.0.1:28199"
H = {"X-AutoCua-Token": "uitesttoken123"}
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + ((" — " + str(detail)[:180]) if detail != "" else ""))


def get(path, **kw):
    r = requests.get(BASE + path, headers=H, timeout=60, **kw)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, {}


def post(path, body=None):
    r = requests.post(BASE + path, headers=H, json=body or {}, timeout=60)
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


def save_custom(name, base, key, proto="openai"):
    code, d = post("/api/custom-providers/save", {
        "name": name, "protocol": proto, "base_url": base, "api_key": key,
        "context_window": 200000, "max_output": 32768, "thinking_effort": "low",
    })
    return (d.get("provider") or {}).get("id")


requests.get(MOCK + "/__reset", timeout=10)

# 1. Search services removed from the app's surface
code, d = get("/api/search-services")
check("search services removed (/api/search-services -> [])", code == 200 and d == [], d)
code, d = get("/api/keys/status")
check("keys status = fixed 5 only", sorted(d.keys()) == ["anthropic", "google", "groq", "nvidia", "openai"], sorted(d.keys()))

# 2. No fake/table models: no key -> no models everywhere
code, provs = get("/api/providers")
check("providers = fixed 5 only", [p["id"] for p in provs] == ["openai", "anthropic", "google", "groq", "nvidia"], [p["id"] for p in provs])
check("no key -> no fake model list on /api/providers", all(len(p["models"]) == 0 for p in provs), [(p["id"], len(p["models"])) for p in provs])
code, d = get("/api/models?provider=openai&refresh=1")
check("fetch without key -> empty + 'Add the API key first'", code == 200 and d.get("models") == [] and d.get("source") == "none" and "API key" in (d.get("error") or ""), d)

# 3. With a (fake) key the fixed provider is asked live; 401 -> error, still no fake list
post("/api/keys/save", {"provider": "openai", "key": "sk-test-live-fetch-123"})
code, d = get("/api/models?provider=openai&refresh=1")
check("fixed provider live fetch fails honestly (401, models=[])", d.get("models") == [] and d.get("source") == "none" and "HTTP 401" in (d.get("error") or ""), {"n": len(d.get("models") or []), "src": d.get("source"), "err": (d.get("error") or "")[:60]})

# 4. Other API: live /models list from the mock; failure -> empty (no fake fallback name)
cid = save_custom("Mock OpenAI API", MOCK + "/ok", "sk-test-1")
code, d = get(f"/api/models?provider={cid}&refresh=1")
check("Other API live /models (mock) -> models from API", code == 200 and d.get("models") and [m["id"] for m in d["models"]] == ["mock-model", "mock-model-2"] and d.get("source") == "api", {"models": [m["id"] for m in d.get("models", [])], "src": d.get("source")})
fid = save_custom("Failing API", MOCK + "/fail", "sk-test-2")
code, d = get(f"/api/models?provider={fid}&refresh=1")
check("failed live fetch -> empty list, no placeholder model", d.get("models") == [] and d.get("source") == "none" and bool(d.get("error")), {"models": d.get("models"), "src": d.get("source"), "err": (d.get("error") or "")[:60]})
nid = save_custom("Keyless API", MOCK + "/ok", "")
code, d = get(f"/api/models?provider={nid}&refresh=1")
check("keyless Other API -> empty + 'Add the API key first'", d.get("models") == [] and "API key" in (d.get("error") or ""), {"models": d.get("models"), "err": d.get("error")})

# 5. Overview (grouped categories for Model Selection): every provider + live models + selection
code, ov = get("/api/models/overview?refresh=1")
provs = {p["id"]: p for p in (ov.get("providers") or [])}
check("overview lists fixed 5 in order + custom providers", [p["id"] for p in ov.get("providers", [])][:5] == ["openai", "anthropic", "google", "groq", "nvidia"] and cid in provs and fid in provs, [p["id"] for p in ov.get("providers", [])])
check("overview: fixed provider with bad key shows error, no models", provs["openai"]["models"] == [] and provs["openai"]["has_key"] is True and "HTTP 401" in provs["openai"]["error"], {"n": len(provs["openai"]["models"]), "err": provs["openai"]["error"][:50]})
check("overview: mock Other API group has its 2 live models, none selected yet", [m["id"] for m in provs[cid]["models"]] == ["mock-model", "mock-model-2"] and provs[cid]["selected"] is None, provs[cid]["selected"])
code, d = post("/api/models/selection", {"provider": cid, "models": ["mock-model-2"]})
check("save selection for mock Other API", code == 200 and d.get("selected") == ["mock-model-2"], d)
code, ov = get("/api/models/overview")
provs = {p["id"]: p for p in (ov.get("providers") or [])}
check("overview: saved selection appears in group", provs[cid]["selected"] == ["mock-model-2"], provs[cid]["selected"])
code, prov = get("/api/providers")
cp = next(p for p in prov if p["id"] == cid)
check("main-page provider list keeps only ticked model", [m["id"] for m in cp["models"]] == ["mock-model-2"], [m["id"] for m in cp["models"]])

# keep only the good mock provider for the UI test
for pid in (fid, nid):
    post("/api/custom-providers/delete", {"id": pid})

print(f"\nSUMMARY: {sum(1 for x in results if x)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
