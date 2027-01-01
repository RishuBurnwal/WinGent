"""Live model fetch + selection + reasoning-menu check (isolated data dir)."""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="wingent-fetch-")
atexit.register(shutil.rmtree, TMP, True)
os.environ["WINGENT_DATA_DIR"] = TMP
for name in ("custom_providers.json",):
    src = os.path.join(ROOT, "WinGent_data", name)
    if os.path.isfile(src):
        shutil.copy2(src, os.path.join(TMP, name))

results = []
def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + ((" :: " + str(detail)) if detail else ""))

from WinGent.llm_provider import catalog as cat  # noqa: E402
from WinGent.llm_provider import custom as cp  # noqa: E402
from WinGent.ui import service as svc  # noqa: E402

# 1) Fake loggings custom provider: live model list from its /v1/models
r = cat.fetch_models("custom_253af139", force=True, timeout=10.0)
ids = [m["id"] for m in r.get("models") or []]
check("custom provider fetch returns live models", r.get("source") == "api" and len(ids) > 0,
      f"source={r.get('source')} count={len(ids)} error={r.get('error')}")

# 2) Token Harbor custom provider live fetch
r2 = cat.fetch_models("custom_500c892b", force=True, timeout=12.0)
ids2 = [m["id"] for m in r2.get("models") or []]
print("Token Harbor fetch:", r2.get("source"), len(ids2), r2.get("error"))
check("Token Harbor fetch returns models (or a clear error, not a crash)",
      len(ids2) > 0 or bool(r2.get("error")), f"source={r2.get('source')} error={r2.get('error')}")

# 3) Fixed provider with no key gives a clear error (no fake list)
no_key = next((pid for pid in cat.FIXED_ORDER if not cat.fixed_api_key(pid)), None)
if no_key:
    r3 = cat.fetch_models(no_key, force=True, timeout=5.0)
    check("fixed provider without key explains the error", not r3.get("models") and "key" in str(r3.get("error", "")).lower(),
          f"{no_key}: {r3.get('error')}")

# 4) Save model selection -> only ticked models show in /api/providers (+ thinking menu)
pick = ids[:2] if len(ids) >= 2 else ids
saved = cat.set_selected("custom_253af139", pick)
check("save model selection persists", saved == pick, f"saved={saved}")
providers = svc.get_llm_providers()
entry = next((p for p in providers if p["id"] == "custom_253af139"), None)
shown = [m["id"] for m in (entry or {}).get("models") or []]
check("chat provider list shows saved selected models", shown == pick, f"shown={shown}")
check("every shown custom model has effort menu",
      all(m.get("thinking") == ["off", "low", "medium", "high", "max"] for m in (entry or {}).get("models") or []))
# Saving a selection that leaves a model out hides it
if len(ids) >= 2:
    cat.set_selected("custom_253af139", ids[:1])
    shown2 = [m["id"] for m in next(p for p in svc.get_llm_providers() if p["id"] == "custom_253af139")["models"]]
    check("unticked models are hidden from the picker", shown2 == ids[:1], f"shown={shown2}")
cat.set_selected("custom_253af139", pick)

# 5) Overview (all providers live) contains both custom providers without crashing
ov = cat.models_overview(force=False, timeout=8.0)
check("models overview lists providers", len(ov) >= 2 and any(e["id"] == "custom_253af139" for e in ov), f"{len(ov)} providers")

failed = [x for x in results if not x[1]]
print(f"\nSUMMARY {len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
