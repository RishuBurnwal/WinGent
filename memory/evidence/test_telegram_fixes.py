"""Focused proof for BUG-030 (mac/linux Telegram httpx token-logging fix) and
BUG-031 (queued bare 'new chat' handled like ready phase)."""
import ast
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
results = []
log_lines = []


def log(*a):
    s = " ".join(str(x) for x in a)
    log_lines.append(s)
    print(s, flush=True)


def check(name, ok, detail=""):
    results.append(bool(ok))
    log(("PASS " if ok else "FAIL ") + name + ((" :: " + str(detail)) if detail != "" else ""))


def quiet_calls(node):
    """Set of logger names passed to logging.getLogger(name).setLevel(...) in node."""
    names = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "setLevel":
            f = n.func.value
            if isinstance(f, ast.Call) and isinstance(f.func, ast.Attribute) and f.func.attr == "getLogger" \
                    and f.args and isinstance(f.args[0], ast.Constant):
                names.add(f.args[0].value)
    return names


def test_logging_quiet(path):
    src = Path(path).read_text(encoding="utf-8")
    tree = ast.parse(src)
    start_bot = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "start_bot"), None)
    main = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main"), None)
    main_block = [n for n in tree.body if isinstance(n, ast.If) and
                  any(isinstance(x, ast.Compare) and isinstance(x.left, ast.Name) and x.left.id == "__name__" for x in ast.walk(n))]
    log(" ", path)
    log("   start_bot quiets:", sorted(quiet_calls(start_bot)) if start_bot else None)
    log("   main quiets:", sorted(quiet_calls(main)) if main else None)
    log("   __main__ quiets:", sorted(quiet_calls(main_block[0])) if main_block else None)
    ok = bool(start_bot) and {"httpx", "httpcore"} <= quiet_calls(start_bot) and \
        ((main and {"httpx", "httpcore"} <= quiet_calls(main)) or
         (main_block and {"httpx", "httpcore"} <= quiet_calls(main_block[0])))
    check("httpx/httpcore quieted in start_bot and standalone entry: " + path, ok)


def test_windows_service():
    from WinGent.windows.remote_connection.telegram import service as svc

    log("\n--- queued bare 'new chat' ---")
    check("parser: 'new chat' -> (True, '')", svc._parse_new_chat_task("new chat") == (True, ""),
          svc._parse_new_chat_task("new chat"))
    check("parser: 'new chat me open notepad' -> (True, 'open notepad')",
          svc._parse_new_chat_task("new chat me open notepad") == (True, "open notepad"))
    check("parser: plain task unchanged", svc._parse_new_chat_task("open notepad") == (False, "open notepad"))

    chat_id = 999999
    state = {"phase": "running", "history": {"session_id": "old-chat"}, "queue": []}
    svc._chat_state[chat_id] = state
    sent = []
    drained = []
    orig_send, orig_maybe = svc._send_chat, svc._maybe_run_next_queued
    svc._send_chat = lambda bot, cid, text, loop, wait=False, timeout=5.0: sent.append((cid, text, wait))
    svc._maybe_run_next_queued = lambda cid, bot, loop: drained.append(cid)
    try:
        svc._run_agent("new chat", "p", "m", chat_id, bot=None, loop=None,
                       prior_history={"session_id": "old-chat"}, run_state=state)
    finally:
        svc._send_chat, svc._maybe_run_next_queued = orig_send, orig_maybe
        svc._chat_state.pop(chat_id, None)
    log("state after:", {k: state[k] for k in ("phase", "history")})
    log("sent:", sent, "drained:", drained)
    check("queued bare 'new chat' runs nothing: phase back to ready, history cleared",
          state.get("phase") == "ready" and state.get("history") is None, state)
    check("queued bare 'new chat' sends the ready-phase message and drains next queued task",
          len(sent) == 1 and "New chat started" in sent[0][1] and sent[0][2] is True and drained == [chat_id],
          (sent, drained))


def main():
    log("TELEGRAM FIX TEST —", time.strftime("%Y-%m-%d %H:%M:%S"))
    err = None
    try:
        log("\n--- BUG-030 mac/linux logging ---")
        test_logging_quiet("WinGent/mac/remote_connection/telegram/service.py")
        test_logging_quiet("WinGent/linux/remote_connection/telegram/service.py")
        log("\n--- BUG-030 windows (already live-verified) ---")
        test_logging_quiet("WinGent/windows/remote_connection/telegram/service.py")
        test_windows_service()
    except Exception as e:  # noqa: BLE001
        import traceback
        err = repr(e)
        traceback.print_exc()
    log("\nSUMMARY %d/%d passed%s" % (sum(1 for r in results if r), len(results),
                                       (" error=" + err) if err else ""))
    log("TELEGRAM_FIX_TEST:", "ALL_OK" if results and all(results) and not err else "FAILED")
    Path(__file__).with_name("test_telegram_fixes.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    sys.exit(0 if results and all(results) and not err else 1)


if __name__ == "__main__":
    main()
