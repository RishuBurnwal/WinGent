"""Reusable Tailscale logged-in serve test.

Requires Tailscale signed in on this PC. Starts WinGent Remote Control's
loopback listener + `tailscale serve` on port 7443, fetches the public
tailnet HTTPS URL, verifies auth, then restores the previous serve config.
Skips cleanly (exit 0) when Tailscale is missing or not logged in.
"""
import os
import sys
import tempfile
import urllib3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.chdir(str(ROOT))
sys.path.insert(0, str(ROOT))
urllib3.disable_warnings()

import requests


def capture_serve(port):
    from WinGent.remote import tailnet
    rc, out, err = tailnet._run(["serve", "status", "--json"], timeout=10)
    target = ""
    raw = {}
    try:
        import json
        raw = json.loads(out) if (out or "").strip().startswith("{") else {}
        web = raw.get("Web") or {}
        for key, value in web.items():
            if str(key).endswith(":%d" % port) and isinstance(value, dict):
                handlers = value.get("Handlers") or {}
                root = handlers.get("/") if isinstance(handlers, dict) else None
                if isinstance(root, dict):
                    target = str(root.get("Proxy") or root.get("Path") or "")
    except Exception:
        pass
    return {"target": target, "raw": raw, "rc": rc}


def restore_serve(port, backup):
    from WinGent.remote import tailnet
    target = (backup or {}).get("target") or ""
    if target:
        tailnet._run(["serve", "--bg", "--https=%d" % port, target], timeout=20)
    else:
        tailnet.disable_serve(port)
    now = capture_serve(port)
    return now


def main():
    tmp = tempfile.mkdtemp(prefix="wg_ts_serve_")
    os.environ["WINGENT_DATA_DIR"] = tmp
    from WinGent.remote import config as remote_config, tailnet
    from WinGent.remote.server import RemoteService

    ts = tailnet.get_status(refresh=True)
    if not ts.get("installed"):
        print("SKIP Tailscale CLI not installed", flush=True)
        return 0
    if not ts.get("logged_in"):
        print("SKIP Tailscale not signed in: %s" % ts.get("error"), flush=True)
        return 0

    dns = ts.get("dns_name") or ""
    print("TAILSCALE_LOGGED_IN", dns, ts.get("backend_state"), flush=True)
    port = remote_config.TAILSCALE_SERVE_PORT
    backup = capture_serve(port)
    print("SERVE_BEFORE", backup["target"] or "(none)", flush=True)

    svc = RemoteService()
    ok = False
    try:
        r = svc.set_host(True)
        assert r.get("ok"), r
        r = svc.set_tailscale(True)
        assert r.get("ok"), r
        st = svc.status()
        serve_url = st["tailscale"]["serve_url"]
        print("SERVE_URL", serve_url, flush=True)
        assert serve_url.startswith("https://") and ":%d" % port in serve_url, serve_url

        base = serve_url.rstrip("/")
        r = requests.get(base + "/", timeout=20, verify=False)
        print("TAILNET_ROOT", r.status_code, len(r.text), flush=True)
        assert r.status_code == 200 and "WinGent" in r.text, (r.status_code, r.text[:160])

        # Tailnet clients are trusted by tailscale serve (X-Forwarded-For 100.64/10).
        r = requests.get(base + "/api/auth-info", timeout=20, verify=False)
        info = r.json()
        print("TAILNET_AUTH_INFO", r.status_code, info.get("authRequired"), info.get("name"), flush=True)
        assert r.status_code == 200 and info.get("authRequired") is False, (r.status_code, r.text[:160])
        r = requests.get(base + "/api/status", timeout=20, verify=False)
        data = r.json()
        print("TAILNET_STATUS", r.status_code, data.get("platform"), len(data.get("displays") or []), flush=True)
        assert r.status_code == 200 and data.get("platform") == "windows" and data.get("displays"), data[:300]
        # Direct header guard is covered by test_remote_backend.py; tailscale serve
        # strips/controls that header itself, so the live path proves tailnet auth.
        ok = True
        print("TAILSCALE_SERVE_TEST_OK", flush=True)
    finally:
        try:
            svc.set_host(False)
        except Exception:
            pass
        try:
            svc.shutdown()
        except Exception:
            pass
        try:
            now = restore_serve(port, backup)
            print("SERVE_RESTORED", now.get("target") or "(none)", flush=True)
        except Exception as error:
            print("SERVE_RESTORE_ERROR", error, flush=True)
        try:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
        except Exception:
            pass
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
