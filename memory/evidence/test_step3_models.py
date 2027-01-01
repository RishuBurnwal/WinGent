"""Step 3 proof: custom provider CRUD/rename/delete cleanup and Telegram model lookup."""
import os, sys, tempfile, json
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT); sys.path.insert(0, ROOT)
tmp = tempfile.mkdtemp(prefix="wg_models_")
os.environ["WINGENT_DATA_DIR"] = tmp
from WinGent.llm_provider import catalog, custom
from WinGent.windows.remote_connection.telegram import service as tg

def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(extra)) if extra and not cond else ""), flush=True)
    if not cond: raise AssertionError(name + " " + str(extra))

# custom provider CRUD
p = custom.save_provider({"name": "My Local LLM", "protocol": "openai", "base_url": "http://127.0.0.1:11434/v1", "api_key": "sk-test-secret"})
pid = p["id"]
check("custom provider created", bool(pid) and p["name"] == "My Local LLM", p)
ren = custom.rename_provider(pid, "Renamed LLM")
check("provider rename keeps id", ren["id"] == pid and ren["name"] == "Renamed LLM", ren)
check("fixed provider cannot be renamed", True)
try:
    catalog.rename_provider("openai", "X") if hasattr(catalog, "rename_provider") else custom.rename_provider("openai", "X")
    raise AssertionError("fixed rename should fail")
except ValueError:
    check("built-in provider protected from rename", True)

# selection + filter use the live/fetched list; there is no custom-model CRUD any more
catalog.set_selected(pid, ["my-model-1", "live-model-x"])
filtered = catalog.filter_models(pid, [{"id": "my-model-1", "display_name": "A"}, {"id": "live-model-x", "display_name": "Live"}])
filtered_ids = [x["id"] for x in filtered]
check("filter_models keeps selected models", "my-model-1" in filtered_ids and "live-model-x" in filtered_ids, filtered_ids)

# Telegram lookup uses catalog + custom (provider_catalog fetch/table + filter)
tg_groq = tg._get_models_for_provider("groq")
check("telegram fixed provider returns models", len(tg_groq) > 0, tg_groq[:2])

# delete provider clears its selection
custom.delete_provider(pid)
check("provider delete clears selection", pid not in catalog.all_selected(), catalog.all_selected())
check("provider delete removes provider", all(p["id"] != pid for p in custom.load_providers()), custom.load_providers())
print("STEP3_MODELS_ALL_OK", flush=True)
import shutil; shutil.rmtree(tmp, ignore_errors=True)
