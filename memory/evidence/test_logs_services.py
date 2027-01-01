"""Proof for activity logging + MCP/service control (no UI): controller wrapper log,
system service inspection/start, Tailscale on, MCP tool functions."""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.chdir(str(ROOT))
sys.path.insert(0, str(ROOT))
tmp = tempfile.mkdtemp(prefix="wg_logs_svc_")
os.environ["WINGENT_DATA_DIR"] = tmp

from WinGent.utils import activity_log
from WinGent.remote import system_ops
from WinGent.mcp import tools as mcp_tools


class DummyController:
    tool_callback = None

    def __init__(self):
        self.turn_results = []
        self._activity_actions = None

    def _route_action_impl(self, items):
        for index, item in enumerate(items):
            self._call_starts(index)
            self.turn_results.append({"status": "success", "action": item["type"], "message": "ok"})
        return {"status": "success", "action": "multiple", "results": self.turn_results}

    _call_starts = __import__("WinGent.windows.controller.view", fromlist=["ControllerView"]).ControllerView._call_starts
    route_action = __import__("WinGent.windows.controller.view", fromlist=["ControllerView"]).ControllerView.route_action


def main():
    activity_log.clear_events()
    print("LOG_FILE", activity_log.log_file(), flush=True)
    assert activity_log.log_file().parent == Path(tmp) / "logs"

    dummy = DummyController()
    res = dummy.route_action([{"type": "left_click", "id": 3}, {"type": "typewrite", "text": "hello"}])
    print("DUMMY_ROUTE", res, flush=True)
    events = activity_log.read_events(limit=50)
    kinds = [(e["kind"], e["action"], e.get("status")) for e in events]
    print("ACTION_EVENTS", json.dumps(kinds), flush=True)
    assert any(k == "action_batch" for k, _, _ in kinds)
    assert sum(1 for k, _, _ in kinds if k == "action_start") == 2
    assert sum(1 for k, _, _ in kinds if k == "action_result") == 2
    assert any(k == "action_batch_result" and s == "success" for k, _, s in kinds)

    # Real controller `_call_starts` logs the action payload before the tool callback
    dummy2 = DummyController()
    dummy2._activity_actions = [{"type": "hotkey", "value": "ctrl+c"}]
    dummy2._call_starts(0)
    ev = activity_log.read_events(limit=1)[0]
    assert ev["kind"] == "action_start" and ev["action"] == "hotkey", ev
    print("REAL_CALL_STARTS_OK", flush=True)

    # System services: inspect + start check (Tailscale is already running on this PC)
    listing = system_ops.list_services(query="Tailscale", limit=10)
    print("SERVICES", json.dumps(listing), flush=True)
    assert listing["ok"] and any(s["name"].lower() == "tailscale" for s in listing["services"]), listing
    started = system_ops.start_service("Tailscale")
    print("START_SERVICE", json.dumps(started), flush=True)
    assert started["ok"] and started["service"]["running"], started
    turned_on = system_ops.start_tailscale()
    print("START_TAILSCALE", json.dumps({k: turned_on.get(k) for k in ("ok", "error", "service", "tailscale")}), flush=True)
    assert turned_on["ok"] and turned_on["status"]["logged_in"], turned_on

    # MCP tool functions (called by wingent_list_services / wingent_start_service)
    mlist = mcp_tools.list_services(query="Tailscale", limit=5)
    mstart = mcp_tools.start_service("Tailscale")
    print("MCP_TOOLS", json.dumps({"list_ok": mlist.get("ok"), "count": mlist.get("count"), "start_ok": mstart.get("ok")}), flush=True)
    assert mlist.get("ok") and mstart.get("ok"), (mlist, mstart)
    kinds2 = [e["kind"] for e in activity_log.read_events(limit=10)]
    assert kinds2.count("system") >= 2, kinds2
    print("LOGS_SERVICES_ALL_OK", flush=True)
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    raise SystemExit(code)
