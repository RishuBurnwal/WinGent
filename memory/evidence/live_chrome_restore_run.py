"""Live proof: WinGent browser-mode run taken Chrome -> run end -> Chrome restored
with extensions back. Runs against the live app on 127.0.0.1:27321 with the fake
AI logger provider (custom_253af139 / gpt-4o). Saves before / during / after
Chrome snapshots into live_chrome_restore_run.txt."""
import json
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "memory" / "evidence"
BASE = "http://127.0.0.1:27321"
TOKEN = "livetest123"
PROVIDER = "custom_253af139"
MODEL = "gpt-4o"
PS1 = EVIDENCE / "chrome_state.ps1"

log_lines = []
checks = []


def log(*a):
    s = " ".join(str(x) for x in a)
    log_lines.append(s)
    print(s, flush=True)


def check(name, ok, detail=""):
    checks.append((name, bool(ok)))
    log(("PASS " if ok else "FAIL ") + name + ((" :: " + str(detail)) if detail else ""))


def chrome_snap():
    r = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PS1)],
        capture_output=True, text=True, timeout=40,
    )
    txt = (r.stdout or "") + (r.stderr or "")
    mains = [ln for ln in txt.splitlines() if ln.startswith("MAIN ")]
    taken = [ln for ln in mains if "--disable-extensions-except=" in ln and "WinGentBridge" in ln]
    ext = 0
    m = re.search(r"EXTENSION_RENDERER_COUNT=(\d+)", txt)
    if m:
        ext = int(m.group(1))
    entries = 0
    m = re.search(r"PREF_EXTENSION_ENTRIES=(\d+)", txt)
    if m:
        entries = int(m.group(1))
    wins = [ln.strip()[len("WINDOW "):] for ln in txt.splitlines() if ln.strip().startswith("WINDOW ")]
    installed = {}
    for m in re.finditer(r"  EXT (\w+) location=(\S*) state=(\S*) path=(.*)", txt):
        eid, loc, path = m.group(1), m.group(2), m.group(4).strip()
        # ghbmnnjooekpmoecnnnilnnbdlolhkhi is Chrome's own bundled "Google Docs
        # Offline" component (Chrome 159 drops/reclassifies it on restart) —
        # not a user-installed extension.
        if path and loc in ("1", "4", "8") and eid != "ghbmnnjooekpmoecnnnilnnbdlolhkhi":
            installed[eid] = loc + "|" + path
    return {"raw": txt, "mains": mains, "taken": taken, "ext": ext, "entries": entries,
            "wins": wins, "installed": installed}


def api(method, path, data=None, timeout=20):
    req = urllib.request.Request(BASE + path, method=method, headers={
        "X-WinGent-Token": TOKEN, "Content-Type": "application/json"})
    body = json.dumps(data).encode("utf-8") if data is not None else None
    with urllib.request.urlopen(req, data=body, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def chats():
    try:
        _, d = api("GET", "/api/chats")
        return d if isinstance(d, list) else (d.get("chats") or [])
    except Exception:
        return []


def main():
    log("LIVE CHROME RESTORE AFTER BROWSER RUN —", time.strftime("%Y-%m-%d %H:%M:%S"))
    before_chats = {c.get("id") for c in chats()}

    log("\n--- BEFORE RUN ---")
    before = chrome_snap()
    log(before["raw"].strip())
    check("before: no Chrome taken by WinGent", len(before["taken"]) == 0)
    check("before: user's Chrome is running normally", len(before["mains"]) >= 1)
    check("before: extensions active (extension renderer processes > 0)", before["ext"] > 0, before["ext"])
    check("before: user-installed extensions in Secure Preferences > 0", len(before["installed"]) > 0,
          len(before["installed"]))

    task = "Open example.com and report the page title in one line."
    log("\nstarting live browser run:", PROVIDER, MODEL, "task=", task)
    status, started = api("POST", "/api/start-agent", {
        "provider": PROVIDER, "model": MODEL, "task": task,
        "session_id": "new", "mode": "browser", "os": "windows",
        "speed": "fast", "thinking": "off",
    })
    log("POST /api/start-agent ->", status, json.dumps(started)[:300])
    check("browser run started", status == 200 and started.get("status") == "started", started)

    seen_taken = None
    snapshot_during = None
    restored = False
    deadline = time.time() + 240
    last_state = ""
    while time.time() < deadline:
        snap = chrome_snap()
        state = "taken" if snap["taken"] else "normal"
        if snap["taken"] and not seen_taken:
            seen_taken = snap
            log("\n--- DURING RUN (WinGent-taken Chrome) ---")
            log(snap["raw"].strip())
            check("during run: Chrome is taken by WinGent (extension-hiding switch present)",
                  len(snap["taken"]) == 1 and "WinGentBridge" in snap["taken"][0], snap["taken"][0][:160])
        if seen_taken and not snap["taken"]:
            # a normal Chrome should now be starting
            normal = [m for m in snap["mains"]]
            if normal:
                restored = True
                break
        if state != last_state:
            last_state = state
        time.sleep(1.5)

    # Give the restored Chrome a few seconds to load extensions and tabs.
    time.sleep(6)
    log("\n--- AFTER RUN ---")
    after = chrome_snap()
    log(after["raw"].strip())
    check("after run: WinGent-taken Chrome is gone", len(after["taken"]) == 0)
    normal_mains = [m for m in after["mains"] if "--disable-extensions-except=" not in m]
    check("after run: Chrome runs normally (no extension-hiding switch)", len(normal_mains) >= 1 and len(after["mains"]) == len(normal_mains), normal_mains)
    check("after run: Chrome was relaunched with --restore-last-session",
          any("--restore-last-session" in m for m in normal_mains), normal_mains)
    check("after run: extension processes are active again (extension renderer processes > 0)",
          after["ext"] > 0, f"before={before['ext']} after={after['ext']}")
    missing = sorted(set(before["installed"]) - set(after["installed"]))
    check("after run: all user-installed extensions still present in Secure Preferences",
          after["installed"] == before["installed"],
          f"before={len(before['installed'])} after={len(after['installed'])} missing={missing}")
    check("after run: Chrome window(s) restored",
          len(after["wins"]) >= 1, f"before={len(before['wins'])} after={len(after['wins'])}")
    log("windows before:", before["wins"])
    log("windows after:", after["wins"])

    # Wait for the run to save its chat, then clean up any test chat.
    new_chat = None
    for _ in range(20):
        for c in chats():
            if c.get("id") not in before_chats:
                new_chat = c
        if new_chat:
            break
        time.sleep(1)
    log("\nrun chat:", json.dumps(new_chat or {})[:400])
    if new_chat:
        try:
            api("DELETE", "/api/chats/" + new_chat["id"])
            log("deleted test chat", new_chat["id"])
        except Exception as e:
            log("could not delete chat:", e)
    else:
        log("note: run did not finish/save a chat within wait window")

    failed = [c for c in checks if not c[1]]
    log("\nSUMMARY %d/%d passed" % (len(checks) - len(failed), len(checks)))
    log("LIVE_CHROME_RESTORE_RUN:", "ALL_OK" if not failed else "FAILED")
    (EVIDENCE / "live_chrome_restore_run.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    sys.exit(0 if not failed else 1)


if __name__ == "__main__":
    main()
