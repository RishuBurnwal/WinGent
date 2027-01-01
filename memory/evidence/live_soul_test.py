"""Live proof: a real WinGent run (computer mode, Fake loggings provider) sends
the active Default Soul + bounded skills index as the system prompt, sends the
picked reasoning effort, and a deleted chat is not saved back."""
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="wingent-live-")
os.environ["WINGENT_DATA_DIR"] = TMP
# Copy only the provider list + saved model selection the user already has.
for name in ("custom_providers.json", "selected_models.json"):
    src = os.path.join(ROOT, "WinGent_data", name)
    if os.path.isfile(src):
        shutil.copy2(src, os.path.join(TMP, name))

def fake_state():
    with urllib.request.urlopen("http://127.0.0.1:8787/api/state", timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))

results = []
def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + ((" :: " + str(detail)) if detail else ""))

before = fake_state()
req_before = len(before.get("requests") or [])
chats_before = len(before.get("chats") or [])

from WinGent.ui import service as svc  # noqa: E402
from WinGent import souls  # noqa: E402
from WinGent import data_root  # noqa: E402

check("test uses isolated data dir", os.path.normcase(str(data_root())) == os.path.normcase(os.path.abspath(TMP)), str(data_root()))

expected_prompt = souls.build_run_prompt()
check("expected prompt starts with default soul", expected_prompt.startswith(souls.default_soul_content().strip()))

with svc.app.app_context():
    resp = svc._start_agent_run({
        "provider": "custom_253af139", "model": "gpt-4o",
        "task": "Reply with OK only.", "session_id": "new",
        "mode": "computer", "os": "windows", "speed": "fast",
        "thinking": "high",
    })
    status = resp.status_code if hasattr(resp, "status_code") else None
    body = resp.get_json(silent=True) if hasattr(resp, "get_json") else resp
    print("start response:", status, body)

thread = svc._run_thread
if thread is not None:
    thread.join(timeout=150)

session_id = svc.active_agent_session_id
sessions = svc.conversation.list_sessions()
chat_ids = [c.get("id") or c.get("session_id") or c.get("chat_id") for c in sessions]
print("sessions after run:", chat_ids, "active:", session_id)

after = fake_state()
requests = after.get("requests") or []
check("fake logger captured a new request", len(requests) > req_before, f"before={req_before} after={len(requests)}")
new_reqs = requests[req_before:]
# The run makes main acting turns plus small helper calls (image-to-text).
# Main acting turns are the ones that get the skills index in the system prompt.
acting_reqs = [r for r in new_reqs if "<available_skills>" in (r.get("combined_system_prompt") or "")]
acting = acting_reqs[0] if acting_reqs else {}
actor_prompt = acting.get("combined_system_prompt") or ""
base_prompt = actor_prompt.split("\n\n<available_skills>", 1)[0].strip()
text_blob = json.dumps(acting, ensure_ascii=False)
print("new requests:", len(new_reqs), "acting turns:", len(acting_reqs))
print("acting system chars:", len(actor_prompt), "effort:", (acting.get("params") or {}).get("reasoning_effort"))

default_text = souls.default_soul_content().strip()
fast_head = ""
fast_path = os.path.join(ROOT, "WinGent", "computer", "windows", "fast_system_prompt.md")
if os.path.isfile(fast_path):
    fast_head = open(fast_path, encoding="utf-8").read().strip()
    if fast_head == default_text:
        fast_head = ""
check("acting request exists", bool(acting))
check("captured system prompt IS the Default Soul (exact text)", base_prompt == default_text,
      f"captured={len(base_prompt)} default={len(default_text)} prefix={actor_prompt.strip().startswith(default_text)}")
check("captured system prompt is not the fast prompt", (not fast_head) or (base_prompt != fast_head and fast_head not in actor_prompt))
check("captured request has <available_skills> index with names + descriptions",
      "<available_skills>" in actor_prompt and "- browser:" in actor_prompt and "- libreoffice_calc:" in actor_prompt)
check("skills index is bounded in request", len(souls.skills_catalog_text()) <= souls.SKILLS_TOTAL_CHARS,
      f"{len(souls.skills_catalog_text())} chars")
effort = (acting.get("params") or {}).get("reasoning_effort")
check("picked reasoning effort 'high' reached the provider", effort == "high", f"reasoning_effort={effort}")
check("all new requests used effort 'high'", all((r.get("params") or {}).get("reasoning_effort") == "high" for r in new_reqs),
      str(sorted({(r.get("params") or {}).get("reasoning_effort") for r in new_reqs})))
check("old '[Active Soul' task prefix is gone", "[Active Soul" not in text_blob)

check("run saved a chat", bool(sessions), f"{len(sessions)} sessions")
if chat_ids:
    cid = chat_ids[0]
    svc._purge_chat(cid)
    check("deleted chat is gone from saved chats", svc.conversation.get_session(cid) is None)
    check("deleted chat id is tombstoned for late saves", cid in svc._deleted_chat_ids)

# A fresh chat must not inherit memory from any earlier chat.
with svc.app.app_context():
    nsid, prior = svc.conversation.start_or_resume(None, "new task")
check("fresh chat starts with no prior history", not prior, str(type(prior)))
svc.conversation.delete_session(nsid)

failed = [r for r in results if not r[1]]
print(f"\nSUMMARY {len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
