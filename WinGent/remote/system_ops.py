"""Windows system helpers for Remote Control: admin, firewall, lock state, SAS."""

import ctypes
import ctypes.wintypes as wt
import subprocess
import webbrowser

from . import input_inj

FIREWALL_RULE = "WinGent Remote Control"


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
