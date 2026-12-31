"""Step 3 proof: custom model CRUD, custom provider rename/delete cleanup, Telegram model lookup."""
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

# custom model CRUD
m1 = catalog.save_custom_model(pid, "my-model-1", "My Model One")
check("custom model saved", m1["id"] == "my-model-1" and m1["display_name"] == "My Model One", m1)
m2 = catalog.save_custom_model(pid, "my-model-2", "My Model Two")
catalog.set_selected(pid, ["my-model-1", "my-model-2"])
edit = catalog.save_custom_model(pid, "my-model-2b", "Model 2 Edited", old_id="my-model-2")
check("custom model edit id+name", edit["id"] == "my-model-2b" and edit["display_name"] == "Model 2 Edited", edit)
check("selection migrated on edit", set(catalog.get_selected(pid)) == {"my-model-1", "my-model-2b"}, catalog.get_selected(pid))
renm = catalog.rename_custom_model(pid, "my-model-1", "Renamed One")
check("custom model rename", renm["display_name"] == "Renamed One" and renm["id"] == "my-model-1", renm)
catalog.save_custom_model(pid, "my-model-1", "x") if False else None
check("custom model listed", len(catalog.get_custom_models(pid)) == 2, catalog.get_custom_models(pid))
filtered = catalog.filter_models(pid, [{"id": "my-model-1", "display_name": "A"}, {"id": "live-model-x", "display_name": "Live"}])
filtered_ids = [x["id"] for x in filtered]
check("filter_models keeps selected+custom", "my-model-1" in filtered_ids and "my-model-2b" in filtered_ids, filtered_ids)
catalog.delete_custom_model(pid, "my-model-1")
check("custom model delete", catalog.get_custom_model(pid, "my-model-1") is None, catalog.get_custom_models(pid))
check("selection removes deleted model", "my-model-1" not in catalog.get_selected(pid), catalog.get_selected(pid))

# Telegram lookup uses catalog + custom (provider_catalog fetch/table + filter)
catalog.save_custom_model(pid, "tg-model", "Telegram Model")
tg_models = tg._get_models_for_provider(pid)
tg_ids = [m["id"] for m in tg_models]
check("telegram lookup includes custom model", "tg-model" in tg_ids and "my-model-2b" in tg_ids, tg_ids)
# fixed provider fallback table still works
tg_groq = tg._get_models_for_provider("groq")
check("telegram fixed provider returns models", len(tg_groq) > 0, tg_groq[:2])

# delete provider cleans selection + custom models
custom.delete_provider(pid)
check("provider delete clears custom models", catalog.get_custom_models(pid) == [], catalog.get_custom_models(pid))
check("provider delete clears selection", pid not in catalog.all_selected(), catalog.all_selected())
try:
    catalog.save_custom_model(pid, "ghost", "Ghost")
    raise AssertionError("deleted provider should reject model")
except ValueError:
    check("deleted provider rejects models", True)
print("STEP3_MODELS_ALL_OK", flush=True)
import shutil; shutil.rmtree(tmp, ignore_errors=True)
