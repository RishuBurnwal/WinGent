"""BUG-025 check: repeated Chrome takeover + first `tabs` request timing.

Takes the person's Chrome through WinGentBridge the way a browser run does,
sends the same first `tabs` request (10 s timeout), then restores Chrome via
chrome_restore. Repeats 2 cycles and records timings / errors in
memory/evidence/check_bug025_tabs_flake.txt.
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "memory" / "evidence"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(EVIDENCE))

from live_chrome_restore_run import chrome_snap  # noqa: E402
from WinGent.utils.chrome_restore import restore_chrome_extensions  # noqa: E402

log_lines = []
results = []


def log(*a):
    s = " ".join(str(x) for x in a)
    log_lines.append(s)
    print(s, flush=True)


def wait_normal(timeout=70):
    deadline = time.time() + timeout
    snap = None
    while time.time() < deadline:
        snap = chrome_snap()
        if not snap["taken"] and snap["mains"] and snap["ext"] > 0 and \
                any("--restore-last-session" in m for m in snap["mains"]):
            return snap
        time.sleep(2.5)
    return snap


def one_cycle(i):
    from WinGent.browser.agent import Bridge
    log("\n--- CYCLE %d --- %s" % (i, time.strftime("%H:%M:%S")))
    before = chrome_snap()
    log("before: mains=%d ext=%d windows=%d taken=%d" %
        (len(before["mains"]), before["ext"], len(before["wins"]), len(before["taken"])))
    bridge = Bridge()
    t0 = time.time()
    bridge.take_chrome()
    take_s = round(time.time() - t0, 2)
    taken = chrome_snap()["taken"]
    log("take_chrome %.2fs; taken=%s" % (take_s, (taken[0][:150] if taken else None)))
    row = {"cycle": i, "take_s": take_s}
    for attempt in (1, 2):
        t1 = time.time()
        try:
            tabs = bridge.request({"type": "tabs"}, timeout=10.0)
            dt = round(time.time() - t1, 2)
            log("tabs attempt %d: OK in %.2fs (%d agent tabs)" % (attempt, dt, len(tabs or [])))
            row["tabs_%d" % attempt] = {"ok": True, "secs": dt, "count": len(tabs or [])}
        except Exception as e:  # noqa: BLE001
            dt = round(time.time() - t1, 2)
            log("tabs attempt %d: FAILED in %.2fs: %s" % (attempt, dt, e))
            row["tabs_%d" % attempt] = {"ok": False, "secs": dt, "error": str(e)}
    bridge = None
    res = restore_chrome_extensions(log=lambda *a: log("restore:", *a))
    row["restore"] = res
    after = wait_normal()
    row["after_ext"] = after["ext"] if after else None
    row["after_taken"] = len(after["taken"]) if after else None
    row["after_mains"] = len(after["mains"]) if after else None
    row["after_windows"] = len(after["wins"]) if after else None
    log("after: ext=%s taken=%s mains=%s windows=%s" %
        (row["after_ext"], row["after_taken"], row["after_mains"], row["after_windows"]))
    results.append(row)
    time.sleep(3)


def main():
    log("BUG-025 TABS TIMEOUT CHECK —", time.strftime("%Y-%m-%d %H:%M:%S"))
    error = None
    try:
        for i in (1, 2):
            one_cycle(i)
    except Exception as e:  # noqa: BLE001
        error = repr(e)
        log("CHECK ERROR:", error)
    finally:
        # Never leave the person's Chrome taken.
        try:
            if chrome_snap()["taken"]:
                log("cleanup restore:", restore_chrome_extensions(log=lambda *a: log("restore:", *a)))
                after = wait_normal()
                log("cleanup after: ext=%s taken=%d mains=%d windows=%d" %
                    (after["ext"], len(after["taken"]), len(after["mains"]), len(after["wins"])))
        except Exception as e:  # noqa: BLE001
            log("cleanup error:", repr(e))

    fails = []
    for r in results:
        for k in ("tabs_1", "tabs_2"):
            if not r.get(k, {}).get("ok"):
                fails.append("cycle %d %s: %s" % (r["cycle"], k, r.get(k, {}).get("error")))
        if r.get("after_taken") != 0 or not r.get("after_ext"):
            fails.append("cycle %d restore incomplete: %s" % (r["cycle"], r))
    log("\nSUMMARY cycles=%d tabs_failures=%d other=%d" % (len(results), len(fails), 1 if error else 0))
    log("BUG025_TABS_CHECK:", "ALL_OK_NO_FLAKE" if not fails and not error else "FLAKE_OR_FAIL")
    log("RESULTS " + json.dumps(results))
    (EVIDENCE / "check_bug025_tabs_flake.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    sys.exit(0 if not fails and not error else 1)


if __name__ == "__main__":
    main()
