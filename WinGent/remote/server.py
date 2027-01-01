"""RemoteService: owns Direct + Tailscale listeners, auth, RTC sessions and status."""

import socket
import threading
import time

from . import config, direct, host_app, native, rtc_host, system_ops, tailnet


class RemoteService:
    def __init__(self):
        self._lock = threading.RLock()
        self.cfg = config.load()
        self.identity = direct.Identity()
        self.auth = direct.AuthManager()
        self.rtc = rtc_host.SessionManager()
        self.app = host_app.create_host_app(self)
        self.direct = None
        self.local = None
        self.direct_error = ""
        self.tailscale_state = {"enabled": False, "url": "", "error": ""}
        self._firewall_note = ""
        self._lan_cache = None

    # ------------------------------------------------------------------ helpers
    def refresh_cfg(self):
        self.cfg = config.load()
        return self.cfg

    def lan_ip(self):
        if self._lan_cache:
            return self._lan_cache
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.5)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith("127."):
                self._lan_cache = ip
                return ip
        except Exception:
            pass
        return "127.0.0.1"

    def direct_urls(self):
        cfg = self.cfg
        port = int(cfg.get("direct_port", config.DEFAULT_DIRECT_PORT))
        token = cfg.get("token", "")
        urls = []
        for ip in ("127.0.0.1", self.lan_ip()):
            url = "https://%s:%d/T/%s" % (ip, port, token)
            if url not in urls:
                urls.append(url)
        return urls

    def share_url(self):
        urls = self.direct_urls()
        lan = self.lan_ip()
        for u in urls:
            if "//%s:" % lan in u:
                return u
        return urls[0] if urls else ""

    def tailscale_url(self):
        return self.tailscale_state.get("url", "")

    # ------------------------------------------------------------------ listeners
    def _start_direct(self):
        cfg = self.cfg
        port = int(cfg.get("direct_port", config.DEFAULT_DIRECT_PORT))
        if self.direct is not None and self.direct.running and self.direct.port == port:
            self.direct_error = ""
            return True
        self._stop_direct()
        listener = direct.DirectListener(self.app, port, self.identity)
        ok = listener.start()
        if ok:
            self.direct = listener
            self.direct_error = ""
            if listener.port != port:
                # Windows reserved/blocked the requested port (WSAEACCES): keep the
                # listener on the fallback port and persist it so URLs/QR/firewall match.
                try:
                    config.update(direct_port=listener.port)
                    self.refresh_cfg()
                except Exception:
                    pass
        else:
            self.direct_error = listener.error or "Could not bind Direct Network port %d" % port
        return ok

    def _stop_direct(self):
        if self.direct is not None:
            try:
                self.direct.stop()
            except Exception:
                pass
            self.direct = None

    def _ensure_local(self, start=True):
        if not start:
            return True
        if self.local is not None and self.local.running:
            return True
        listener = direct.LocalHTTPListener(self.app, config.LOCAL_HTTP_PORT)
        ok = listener.start()
        if ok:
            self.local = listener
        else:
            self.tailscale_state["error"] = listener.error or "Could not bind loopback listener for Tailscale serve"
        return ok

    def _stop_local(self):
        if self.local is not None:
            try:
                self.local.stop()
            except Exception:
                pass
            self.local = None

    def _apply_tailscale(self, enable):
        if not enable:
            try:
                tailnet.disable_serve()
            except Exception:
                pass
            self._stop_local()
            self.tailscale_state = {"enabled": False, "url": "", "error": ""}
            return {"ok": True}
        if not self._ensure_local(True):
            err = self.tailscale_state.get("error") or "Could not start loopback listener"
            self.tailscale_state = {"enabled": False, "url": "", "error": err}
            return {"ok": False, "error": err}
        ts = tailnet.get_status(refresh=True)
        res = tailnet.enable_serve(config.LOCAL_HTTP_PORT, config.TAILSCALE_SERVE_PORT, ts.get("dns_name", ""))
        if not res.get("ok"):
            self._stop_local()
            self.tailscale_state = {"enabled": False, "url": "", "error": res.get("error", "Tailscale serve failed")}
            return res
        self.tailscale_state = {"enabled": True, "url": res.get("url", ""), "error": ""}
        return res

    # ------------------------------------------------------------------ lifecycle
    def start_enabled(self):
        cfg = self.refresh_cfg()
        if not (cfg.get("direct_enabled") or cfg.get("tailscale_enabled")):
            return
        if not cfg.get("enabled"):
            cfg = config.update(enabled=True)
            self.cfg = cfg
        if cfg.get("direct_enabled"):
            self._start_direct()
        if cfg.get("tailscale_enabled"):
            res = self._apply_tailscale(True)
            if not res.get("ok"):
                config.update(tailscale_enabled=False)
                self.refresh_cfg()

    def shutdown(self):
        self._stop_direct()
        try:
            if self.tailscale_state.get("enabled"):
                tailnet.disable_serve()
        except Exception:
            pass
        self._stop_local()
        try:
            self.rtc.shutdown()
        except Exception:
            pass

    # ------------------------------------------------------------------ management API
    def status(self):
        cfg = self.refresh_cfg()
        ts = tailnet.get_status()
        direct_running = bool(self.direct is not None and self.direct.running)
        direct_enabled = bool(cfg.get("direct_enabled"))
        # Remote Control is ON when either option is on; both off means off.
        enabled = bool(cfg.get("enabled") and (direct_enabled or cfg.get("tailscale_enabled")))
        share_url = self.share_url() if direct_enabled else ""
        direct_info = {
            "enabled": direct_enabled,
            "port": int(cfg.get("direct_port", config.DEFAULT_DIRECT_PORT)),
            "running": direct_running,
            "passcode": cfg.get("token", ""),
            "urls": self.direct_urls() if direct_enabled else [],
            "share_url": share_url,
            "host_key": self.identity.host_key,
            "host_key_error": self.identity.load_error,
            "qr_png_data_url": native.qr_data_url(share_url) if (direct_enabled and share_url) else "",
            "mdns": ("mDNS: _wingent._tcp.local advertised" if direct_enabled else ""),
            "error": self.direct_error,
        }
        serve_enabled = bool(cfg.get("tailscale_enabled") and ts.get("logged_in"))
        serve_url = self.tailscale_state.get("url") or (
            "https://%s:%d" % (ts.get("dns_name"), config.TAILSCALE_SERVE_PORT) if serve_enabled and ts.get("dns_name") else ""
        )
        tail = {
            "installed": bool(ts.get("installed")),
            "version": ts.get("version", ""),
            "backend_state": ts.get("backend_state", ""),
            "logged_in": bool(ts.get("logged_in")),
            "dns_name": ts.get("dns_name", ""),
            "self_ips": ts.get("self_ips", []),
            "serve_enabled": serve_enabled,
            "serve_url": serve_url,
            "error": self.tailscale_state.get("error") or ts.get("error", ""),
        }
        fw = system_ops.firewall_status(cfg.get("direct_port", config.DEFAULT_DIRECT_PORT))
        if not self._firewall_note:
            fw["note"] = "" if fw["admin"] else "Run WinGent as administrator to sync Windows Firewall rules."
        else:
            fw["note"] = self._firewall_note
        sessions = self.rtc.list_status()
        return {
            "ok": True,
            "enabled": enabled,
            "running": enabled,
            "direct": direct_info,
            "tailscale": tail,
            "peers": ts.get("peers", []) if ts.get("logged_in") else [],
            "trusted": self.auth.list_trusted(),
            "sessions": [{
                "id": s["id"], "display": s.get("displayId"), "connected": s.get("connected", False),
                "created": s.get("created"), "peer": s.get("peer", ""),
                "framesEncoded": s.get("framesEncoded", 0), "inputCounts": s.get("inputCounts", {}),
                "videoReady": s.get("videoReady", False), "codec": s.get("codec", ""),
                "width": s.get("width", 0), "height": s.get("height", 0),
                "audioReady": s.get("audioReady", False),
                "audioFrames": s.get("audioFrames", 0),
                "audioLoopback": s.get("audioLoopback", False),
            } for s in sessions],
            "firewall": fw,
        }

    def _stop_host(self):
        self._stop_direct()
        try:
            if self.tailscale_state.get("enabled"):
                tailnet.disable_serve()
        except Exception:
            pass
        self._stop_local()
        self.tailscale_state = {"enabled": False, "url": "", "error": ""}
        self.rtc.close_all()

    def set_host(self, enabled):
        """Compatibility endpoint: on turns Direct Network on, off turns both off."""
        with self._lock:
            if enabled:
                return self.set_direct(enabled=True)
            cfg = config.update(enabled=False, direct_enabled=False, tailscale_enabled=False)
            self.cfg = cfg
            self._stop_host()
            self.direct_error = ""
            return {"ok": True, "status": self.status()}

    def set_direct(self, enabled=None, port=None, rotate_code=False):
        with self._lock:
            changes = {}
            if enabled is not None:
                changes["direct_enabled"] = bool(enabled)
            if port is not None:
                changes["direct_port"] = int(port)
            try:
                cfg = config.update(rotate_code=bool(rotate_code), **changes)
            except (ValueError, TypeError) as error:
                return {"ok": False, "error": str(error), "status": self.status()}
            if cfg.get("direct_enabled") and not cfg.get("enabled"):
                cfg = config.update(enabled=True)
            self.cfg = cfg
            if cfg["enabled"] and cfg.get("direct_enabled"):
                self._start_direct()
                if not self.direct or not self.direct.running:
                    return {"ok": False, "error": self.direct_error or "Could not start Direct Network", "status": self.status()}
            else:
                self._stop_direct()
                self.direct_error = ""
            if not cfg.get("direct_enabled") and not cfg.get("tailscale_enabled"):
                cfg = config.update(enabled=False)
                self.cfg = cfg
                self._stop_host()
                self.direct_error = ""
            return {"ok": True, "status": self.status()}

    def set_tailscale(self, enabled):
        with self._lock:
            if enabled:
                cfg = config.update(tailscale_enabled=True)
                if not cfg.get("enabled"):
                    cfg = config.update(enabled=True)
                self.cfg = cfg
                res = self._apply_tailscale(True)
                if not res.get("ok"):
                    config.update(tailscale_enabled=False)
                    self.refresh_cfg()
                    if not cfg.get("direct_enabled"):
                        config.update(enabled=False)
                        self.refresh_cfg()
                        self._stop_host()
                    return {"ok": False, "error": res.get("error", "Tailscale serve failed"), "status": self.status()}
                return {"ok": True, "status": self.status()}
            cfg = config.update(tailscale_enabled=False)
            self.cfg = cfg
            self._apply_tailscale(False)
            if not cfg.get("direct_enabled"):
                cfg = config.update(enabled=False)
                self.cfg = cfg
                self._stop_direct()
                self._stop_local()
                self.tailscale_state = {"enabled": False, "url": "", "error": ""}
                self.rtc.close_all()
            return {"ok": True, "status": self.status()}

    def revoke_trusted(self, credential_id):
        ok = self.auth.revoke(credential_id)
        if ok:
            valid = set(self.auth.grants.keys())
            for s in list(self.rtc.sessions.values()):
                if not str(s.owner).startswith("tailnet:") and s.owner not in valid:
                    self.rtc.delete(s.id)
        return {"ok": True, "status": self.status()}

    def disconnect_session(self, session_id):
        ok = self.rtc.delete(session_id)
        return {"ok": bool(ok), "error": "" if ok else "Session not found", "status": self.status()}

    def firewall_sync(self):
        cfg = self.refresh_cfg()
        res = system_ops.sync_firewall(cfg.get("direct_port", config.DEFAULT_DIRECT_PORT))
        self._firewall_note = res.get("note", "")
        return {"ok": True, "firewall": res, "status": self.status()}

    def wake(self, mac):
        try:
            sent = tailnet.wake_on_lan(mac)
            return {"ok": True, "mac": sent, "status": self.status()}
        except ValueError as error:
            return {"ok": False, "error": str(error)}
        except Exception as error:
            return {"ok": False, "error": "Wake-on-LAN failed: %s" % error}

    def open_viewer(self):
        cfg = self.refresh_cfg()
        if not cfg.get("direct_enabled") or not (self.direct and self.direct.running):
            return {"ok": False, "error": "Turn on Direct Network first."}
        url = self.share_url()
        system_ops.open_url(url)
        return {"ok": True, "url": url}

    def pairing_pending(self):
        prompt = self.auth.pending_prompt()
        return {"requests": [prompt] if prompt else []}

    def pairing_decision(self, request_id, decision):
        status, result = self.auth.decide(request_id, decision)
        result["status"] = self.status()
        return status, result


_SERVICE = None
_SERVICE_LOCK = threading.RLock()


def get_service():
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None:
            _SERVICE = RemoteService()
        return _SERVICE


def status_snapshot():
    """Read Remote Control state without creating a service in this process."""
    svc = _SERVICE
    if svc is not None:
        return svc.status()
    cfg = config.load()
    ts = tailnet.get_status()
    direct_enabled = bool(cfg.get("direct_enabled"))
    enabled = bool((direct_enabled or cfg.get("tailscale_enabled")) and cfg.get("enabled"))
    serve_enabled = bool(cfg.get("tailscale_enabled") and ts.get("logged_in"))
    return {
        "ok": True,
        "enabled": enabled,
        "running": False,
        "direct": {
            "enabled": direct_enabled,
            "port": int(cfg.get("direct_port", config.DEFAULT_DIRECT_PORT)),
            "running": False,
            "passcode": cfg.get("token", ""),
            "urls": [],
            "share_url": "",
            "host_key": "",
            "host_key_error": "",
            "qr_png_data_url": "",
            "mdns": "",
            "error": "",
        },
        "tailscale": {
            "installed": bool(ts.get("installed")),
            "version": ts.get("version", ""),
            "backend_state": ts.get("backend_state", ""),
            "logged_in": bool(ts.get("logged_in")),
            "dns_name": ts.get("dns_name", ""),
            "self_ips": ts.get("self_ips", []),
            "serve_enabled": serve_enabled,
            "serve_url": "",
            "error": ts.get("error", ""),
        },
        "peers": ts.get("peers", []) if ts.get("logged_in") else [],
        "trusted": config.load_trusted(),
        "sessions": [],
        "firewall": {"admin": False, "note": ""},
    }


def remote_cli(argv=None):
    """`python wingent.py --remote`: run the remote host standalone in the console."""
    svc = get_service()
    cfg = config.load()
    if not cfg.get("enabled"):
        config.update(enabled=True, direct_enabled=True)
    svc.refresh_cfg()
    svc.start_enabled()
    st = svc.status()
    print("[wingent] Remote host started", flush=True)
    if st["direct"]["running"]:
        print("[wingent] Direct: " + st["direct"]["share_url"], flush=True)
        print("[wingent] Host key: " + st["direct"]["host_key"], flush=True)
    if st["direct"]["error"]:
        print("[wingent] Direct error: " + st["direct"]["error"], flush=True)
    if st["tailscale"]["serve_enabled"]:
        print("[wingent] Tailscale: " + st["tailscale"]["serve_url"], flush=True)
    print("[wingent] Press Ctrl+C to stop.", flush=True)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\n[wingent] Stopping remote host...", flush=True)
    finally:
        svc.shutdown()
