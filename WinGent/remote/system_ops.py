"""Windows system helpers for Remote Control: admin, firewall, services, lock state, SAS."""

import ctypes
import ctypes.wintypes as wt
import json
import re
import subprocess
import webbrowser

from . import input_inj

FIREWALL_RULE = "WinGent Remote Control"
_SERVICE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\- ]{0,79}$")


def _ps(script, timeout=25):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=timeout, errors="replace",
            creationflags=flags,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except Exception as error:
        return 1, "", str(error)


def _parse_json(out):
    text = (out or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        return None


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def firewall_status(port=7444):
    rule = FIREWALL_RULE + " (TCP %d)" % int(port)
    exists = False
    try:
        out = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", "name=" + rule],
            capture_output=True, text=True, timeout=10, errors="replace",
        )
        exists = out.returncode == 0 and len(out.stdout.strip()) > 10
    except Exception:
        pass
    return {"port": int(port), "rule": rule, "exists": exists, "admin": is_admin()}


def sync_firewall(port=7444):
    rule = FIREWALL_RULE + " (TCP %d)" % int(port)
    status = firewall_status(port)
    if not is_admin():
        status["synced"] = False
        status["note"] = "Run WinGent as administrator to sync Windows Firewall rules automatically."
        return status
    try:
        if not status["exists"]:
            subprocess.run(
                ["netsh", "advfirewall", "firewall", "add", "rule", "name=" + rule,
                 "dir=in", "action=allow", "protocol=TCP", "localport=" + str(int(port)),
                 "profile=domain,private", "enable=yes"],
                capture_output=True, text=True, timeout=15, errors="replace",
            )
        status = firewall_status(port)
        status["synced"] = bool(status["exists"])
        status["note"] = ("Firewall rule active for TCP %d." % int(port)) if status["exists"] else "Could not add firewall rule."
    except Exception as error:
        status["synced"] = False
        status["note"] = "Firewall sync failed: " + str(error)
    return status


def list_services(query="", limit=200):
    """Inspect Windows services (name, display name, running state)."""
    try:
        limit = max(1, min(int(limit or 200), 500))
    except (TypeError, ValueError):
        limit = 200
    needle = str(query or "").strip()[:80].replace("'", "''")
    script = (
        "$ErrorActionPreference='SilentlyContinue'; $q='%s'; "
        "Get-Service | Where-Object { -not $q -or $_.Name -like \"*$q*\" -or $_.DisplayName -like \"*$q*\" } | "
        "Sort-Object @{Expression={$_.Status -ne 'Running'}}, Name | Select-Object -First %d "
        "Name,DisplayName,@{N='Status';E={$_.Status.ToString()}} | ConvertTo-Json -Compress"
    ) % (needle, limit)
    rc, out, err = _ps(script, timeout=20)
    rows = _parse_json(out)
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list):
        rows = []
    services = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        services.append({
            "name": str(row.get("Name") or ""),
            "display_name": str(row.get("DisplayName") or ""),
            "status": str(row.get("Status") or ""),
            "running": str(row.get("Status") or "").lower() == "running",
        })
    result = {"ok": bool(services) or rc == 0, "services": services, "count": len(services),
              "query": str(query or ""), "admin": is_admin()}
    if rc != 0 and not services:
        result["error"] = (err or out or "Could not list Windows services").strip()[:300]
    return result


def start_service(name):
    """Start one Windows service by name and confirm it reaches Running."""
    name = str(name or "").strip()
    if not _SERVICE_NAME.match(name):
        return {"ok": False, "error": "Invalid Windows service name."}
    safe = name.replace("'", "''")
    script = (
        "try { "
        "$s = Get-Service -Name '%s' -ErrorAction Stop; "
        "$already = ($s.Status -eq 'Running'); "
        "if (-not $already) { Start-Service -Name '%s' -ErrorAction Stop; "
        "$s.WaitForStatus('Running', [TimeSpan]::FromSeconds(15)) }; "
        "$s.Refresh(); "
        "[pscustomobject]@{name=$s.Name; displayName=$s.DisplayName; status=$s.Status.ToString()} | "
        "ConvertTo-Json -Compress; exit 0 "
        "} catch { Write-Output $_.Exception.Message; exit 1 }"
    ) % (safe, safe)
    rc, out, err = _ps(script, timeout=25)
    data = _parse_json(out)
    if rc != 0:
        detail = (out or err or "Start-Service failed").strip()[:400]
        hint = ""
        if not is_admin() and ("access" in detail.lower() or "denied" in detail.lower() or "administrator" in detail.lower()):
            hint = " Run WinGent as administrator to start Windows services."
        return {"ok": False, "error": detail + hint, "service": name, "admin": is_admin()}
    if not isinstance(data, dict):
        data = {"name": name, "status": "Running" if rc == 0 else ""}
    running = str(data.get("status") or "").lower() == "running"
    return {
        "ok": running,
        "error": "" if running else "Service did not reach Running state.",
        "service": {
            "name": str(data.get("name") or name),
            "display_name": str(data.get("displayName") or ""),
            "status": str(data.get("status") or ""),
            "running": running,
        },
        "admin": is_admin(),
    }


def start_tailscale():
    """Start the Tailscale Windows service, then bring the tailnet connection up."""
    service = start_service("Tailscale")
    from . import tailnet
    up = tailnet.up()
    status = tailnet.get_status(refresh=True)
    ok = bool(up.get("ok")) or bool(status.get("logged_in"))
    error = up.get("error") or ("" if ok else service.get("error") or "Could not start Tailscale.")
    return {
        "ok": ok,
        "error": "" if ok else error,
        "service": service,
        "tailscale": {"ok": bool(up.get("ok")), "output": up.get("output", ""),
                      "error": up.get("error", "")},
        "status": status,
    }


def session_locked():
    try:
        user32 = ctypes.windll.user32
        user32.OpenInputDesktop.restype = wt.HANDLE
        h = user32.OpenInputDesktop(0, False, 0x0100)
        if h:
            user32.CloseDesktop(h)
            return False
        return True
    except Exception:
        return False


def send_sas():
    return input_inj.send_sas()


def open_url(url):
    try:
        webbrowser.open(url)
        return True
    except Exception:
        return False


def machine_name():
    try:
        import socket
        return socket.gethostname() or "Windows PC"
    except Exception:
        return "Windows PC"
