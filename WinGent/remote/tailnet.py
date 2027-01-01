"""Tailscale control plane for Remote Control: CLI discovery, status, serve, auth guard, WoL."""

import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time

from . import config

_LOCK = threading.RLock()
_PEER_CACHE = {"time": 0.0, "status": None}


def find_cli():
    exe = shutil.which("tailscale")
    if exe:
        return exe
    for cand in (
        os.path.expandvars(r"%ProgramFiles%\Tailscale\tailscale.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Tailscale\tailscale.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Tailscale\tailscale.exe"),
    ):
        if os.path.isfile(cand):
            return cand
    return None


def _run(args, timeout=12):
    cli = find_cli()
    if not cli:
        return 127, "", "Tailscale CLI not found"
    try:
        proc = subprocess.run([cli] + args, capture_output=True, text=True, timeout=timeout,
                              errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except Exception as error:
        return 1, "", str(error)


def _tailnet_ip(ip):
    try:
        addr = ipaddress.ip_address(str(ip).strip())
        if addr.version == 4 and addr in ipaddress.ip_network("100.64.0.0/10"):
            return True
        if addr.version == 6 and addr in ipaddress.ip_network("fd7a:115c:a1e0::/48"):
            return True
    except Exception:
        pass
    return False


def is_tailnet_ip(ip):
    return _tailnet_ip(ip)


def mac_from_arp(ip):
    try:
        proc = subprocess.run(["arp", "-a", str(ip)], capture_output=True, text=True, timeout=4, errors="replace",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        m = re.search(r"([0-9a-fA-F]{2}(?:[-:][0-9a-fA-F]{2}){5})", proc.stdout or "")
        if m:
            return m.group(1).replace("-", ":").upper()
    except Exception:
        pass
    return ""


def get_status(refresh=False):
    cli = find_cli()
    if not cli:
        return {
            "installed": False, "logged_in": False, "backend_state": "NotInstalled",
            "version": "", "dns_name": "", "self_ips": [], "cert_domains": [], "peers": [],
            "error": "Tailscale CLI not found. Install Tailscale to enable Tailnet access.",
        }
    with _LOCK:
        if not refresh and _PEER_CACHE["status"] and time.time() - _PEER_CACHE["time"] < 5:
            return dict(_PEER_CACHE["status"])
    rc, out, err = _run(["status", "--json"], timeout=10)
    data = {}
    if out.strip().startswith("{"):
        try:
            data = json.loads(out)
        except Exception:
            data = {}
    backend = data.get("BackendState") or ("NoState" if rc != 0 else "Stopped")
    self_info = data.get("Self") or {}
    dns = str(self_info.get("DNSName") or "").rstrip(".")
    ips = list(self_info.get("TailscaleIPs") or [])
    cert_domains = list(data.get("CertDomains") or [])
    logged_in = backend == "Running" and bool(ips)
    peers = []
    for key, p in (data.get("Peer") or {}).items():
        if not isinstance(p, dict):
            continue
        p_ips = list(p.get("TailscaleIPs") or [])
        ip = p_ips[0] if p_ips else ""
        peers.append({
            "id": key,
            "name": p.get("HostName") or (p.get("DNSName") or "").split(".")[0] or ip or "Peer",
            "dns_name": str(p.get("DNSName") or "").rstrip("."),
            "ip": ip,
            "online": bool(p.get("Online")),
            "os": p.get("OS") or "",
            "network_path": "direct" if p.get("CurAddr") else ("relay" if p.get("Relay") else ""),
            "wake_mac": mac_from_arp(ip) if p.get("Online") else "",
            "last_seen": p.get("LastSeen") or "",
        })
    peers.sort(key=lambda x: (not x["online"], x["name"].lower()))
    status = {
        "installed": True, "logged_in": logged_in, "backend_state": backend,
        "version": str(data.get("Version") or ""), "dns_name": dns, "self_ips": ips,
        "cert_domains": cert_domains, "peers": peers,
        "error": "" if logged_in else (
            "Tailscale is not logged in (%s). Run 'tailscale up' on this PC." % backend if backend not in ("NotInstalled",) else ""
        ),
    }
    with _LOCK:
        _PEER_CACHE["time"] = time.time()
        _PEER_CACHE["status"] = status
    return dict(status)


def up(timeout=20):
    """Turn Tailscale back on (`tailscale up`) and return the refreshed state."""
    status = get_status(refresh=True)
    if not status.get("installed"):
        return {"ok": False, "error": status.get("error") or "Tailscale CLI not found", "status": status}
    rc, out, err = _run(["up"], timeout=timeout)
    after = get_status(refresh=True)
    ok = bool(after.get("logged_in")) and rc == 0
    detail = (out or err or "").strip()
    error = "" if ok else (detail[-400:] or "Tailscale did not come online.")
    if not ok and after.get("error"):
        error = error + " " + after["error"]
    return {"ok": ok, "output": detail[-400:], "error": error, "status": after}


def evaluate_serve_config(serve_port=config.TAILSCALE_SERVE_PORT):
    rc, out, err = _run(["serve", "status", "--json"], timeout=10)
    result = {"ok": True, "funnel_blocked": False, "note": "", "raw": {}}
    text = (out or "").strip()
    if not text.startswith("{"):
        return result
    try:
        parsed = json.loads(text)
    except Exception:
        return result
    result["raw"] = parsed
    allow_funnel = parsed.get("AllowFunnel")
    if isinstance(allow_funnel, dict) and (allow_funnel.get(str(serve_port)) or allow_funnel.get(":%d" % serve_port)):
        result["ok"] = False
        result["funnel_blocked"] = True
        result["note"] = "Tailscale Funnel is enabled on port %d; disable it before using Remote Control." % serve_port
    return result


def enable_serve(local_port=config.LOCAL_HTTP_PORT, serve_port=config.TAILSCALE_SERVE_PORT, dns_name=""):
    status = get_status(refresh=True)
    if not status["installed"]:
        return {"ok": False, "error": status["error"]}
    if not status["logged_in"]:
        return {"ok": False, "error": status["error"] or "Tailscale is not logged in"}
    check = evaluate_serve_config(serve_port)
    if not check["ok"]:
        return {"ok": False, "error": check["note"]}
    rc, out, err = _run(["serve", "--bg", "--https=%d" % serve_port, "http://127.0.0.1:%d" % local_port], timeout=20)
    if rc != 0:
        return {"ok": False, "error": (err or out or "tailscale serve failed").strip()}
    dns = (dns_name or status.get("dns_name") or "").rstrip(".")
    url = ("https://%s:%d" % (dns, serve_port)) if dns else ""
    return {"ok": True, "url": url, "error": ""}


def disable_serve(serve_port=config.TAILSCALE_SERVE_PORT):
    if not find_cli():
        return {"ok": True}
    _run(["serve", "--https=%d" % serve_port, "off"], timeout=12)
    return {"ok": True}


def check_tailnet_request(headers, remote_addr="", tls=False):
    """Validate a request arriving through tailscale serve (or directly)."""
    lower = {str(k).lower(): str(v) for k, v in (headers.items() if hasattr(headers, "items") else headers)}
    if lower.get("tailscale-funnel-request"):
        return False, "Funnel requests are not allowed."
    xff = lower.get("x-forwarded-for", "")
    if xff:
        last = xff.split(",")[-1].strip()
        if _tailnet_ip(last):
            return True, "tailnet"
        return False, "Tailnet access required."
    host = lower.get("host", "").lower()
    ra = str(remote_addr or "").replace("::ffff:", "")
    if ra in ("127.0.0.1", "::1", "") and (host.startswith("127.0.0.1") or host.startswith("localhost") or host.startswith("[::1]") or host == ""):
        return True, "local"
    if _tailnet_ip(ra):
        return True, "tailnet-direct"
    return False, "Tailnet access required."


def wake_on_lan(mac, broadcast="255.255.255.255"):
    raw = re.sub(r"[^0-9a-fA-F]", "", str(mac or ""))
    if len(raw) != 12:
        raise ValueError("Invalid MAC address. Expected XX:XX:XX:XX:XX:XX.")
    mac_bytes = bytes.fromhex(raw)
    packet = b"\xff" * 6 + mac_bytes * 16
    bcast = broadcast or "255.255.255.255"
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (bcast, 9))
    finally:
        sock.close()
    return ":".join("%02X" % b for b in mac_bytes)
