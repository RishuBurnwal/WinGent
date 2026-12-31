"""Direct LAN/HTTPS mode: ECDSA identity, auth/rate limiting/pairing, dual HTTP+TLS listener."""

import base64
import datetime
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import ssl
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler

from . import config, system_ops, tailnet

MSG_PEEK = getattr(socket, "MSG_PEEK", 2)
_SSL_REQUEST = 0x16
_WINDOW_SECONDS = 300
_MAX_FAILURES = 8
_COOKIE = "wg_sess"


def _sha256hex(value):
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _const_eq(a, b):
    try:
        return hmac.compare_digest(str(a), str(b))
    except Exception:
        return False


class Identity:
    def __init__(self):
        self.key_path = config.remote_dir() / "direct_key.pem"
        self.cert_path = config.remote_dir() / "direct_cert.pem"
        self.load_error = ""
        self.host_key = ""
        self._ensure()

    def _ensure(self):
        try:
            from cryptography import x509
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import ec
            from cryptography.x509.oid import NameOID
            key = None
            cert = None
            if self.key_path.exists() and self.cert_path.exists():
                try:
                    key = serialization.load_pem_private_key(self.key_path.read_bytes(), password=None)
                    cert = x509.load_pem_x509_certificate(self.cert_path.read_bytes())
                except Exception:
                    key = None
                    cert = None
            if key is None or cert is None:
                key = ec.generate_private_key(ec.SECP256R1())
                subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "WinGent Remote")])
                now = datetime.datetime.now(datetime.timezone.utc)
                san = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                       x509.IPAddress(ipaddress.ip_address("::1"))]
                try:
                    hn = socket.gethostname()
                    if hn:
                        san.append(x509.DNSName(hn))
                    for info in socket.getaddrinfo(hn, None, socket.AF_INET):
                        addr = info[4][0]
                        if addr and addr not in ("127.0.0.1",):
                            san.append(x509.IPAddress(ipaddress.ip_address(addr)))
                except Exception:
                    pass
                cert = (
                    x509.CertificateBuilder()
                    .subject_name(subject).issuer_name(subject)
                    .public_key(key.public_key())
                    .serial_number(x509.random_serial_number())
                    .not_valid_before(now - datetime.timedelta(days=1))
                    .not_valid_after(now + datetime.timedelta(days=3650))
                    .add_extension(x509.SubjectAlternativeName(san), critical=False)
                    .sign(key, hashes.SHA256())
                )
                self.key_path.write_bytes(key.private_bytes(
                    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
                self.cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
                try:
                    os.chmod(self.key_path, 0o600)
                except OSError:
                    pass
            spki = key.public_key().public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
            digest = hashlib.sha256(spki).digest()
            self.host_key = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
        except Exception as error:
            self.load_error = str(error)

    def ssl_context(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        if self.cert_path.exists() and self.key_path.exists():
            ctx.load_cert_chain(str(self.cert_path), str(self.key_path))
        return ctx


class AuthManager:
    """Direct-mode access codes, sessions, device pairing, trusted devices, rate limits."""

    def __init__(self):
        self._lock = threading.RLock()
        self.grants = {}          # cookie hash -> {credential_id, once, created}
        self.trusted = config.load_trusted()
        self.pair = None
        self.denied = set()
        self.failures = {}        # ip -> [timestamps]
        self.pair_requests = {}   # ip -> [timestamps]

    # ---- rate limit ----
    def _limited(self, store, ip, max_events, window=_WINDOW_SECONDS):
        now = time.time()
        events = [t for t in store.get(ip, []) if now - t < window]
        store[ip] = events
        if len(events) >= max_events:
            retry = max(1, int(window - (now - events[0])) + 1)
            return retry
        return 0

    def _record(self, store, ip):
        store.setdefault(ip, []).append(time.time())

    def clear_failures(self, ip):
        self.failures.pop(ip, None)

    # ---- sessions ----
    def issue(self, tls, credential_id=""):
        with self._lock:
            cookie = secrets.token_urlsafe(32)
            self.grants[_sha256hex(cookie)] = {
                "credential_id": credential_id, "once": not credential_id, "created": time.time(), "tls": bool(tls),
            }
            return cookie

    def validate_cookie(self, cookie):
        if not cookie:
            return None
        with self._lock:
            grant = self.grants.get(_sha256hex(cookie))
            if not grant:
                return None
            return dict(grant)

    def owner_key(self, cookie):
        return _sha256hex(cookie) if cookie else ""

    # ---- authenticate ----
    def authenticate(self, ip, tls, body, cfg):
        if ip in self.denied:
            return 403, {"error": "Direct access denied."}
        method = str(body.get("method") or "")
        if method == "code":
            code = config.normalize_code(body.get("code", ""))
            valid = _const_eq(code, cfg["token"])
            if not valid:
                with self._lock:
                    self._record(self.failures, ip)
                return 401, {"error": "Authentication failed.", "authRequired": True}
            self.clear_failures(ip)
            cookie = self.issue(tls)
            return 200, {"ok": True, "cookie": cookie}
        if method == "credential":
            cid, secret = str(body.get("id") or ""), str(body.get("credential") or "")
            valid = False
            with self._lock:
                for item in self.trusted:
                    if item.get("id") == cid and _const_eq(item.get("digest", ""), _sha256hex(secret)):
                        valid = True
                        item["last_seen"] = time.strftime("%Y-%m-%d %H:%M")
                        config.save_trusted(self.trusted)
                        break
            if not valid:
                with self._lock:
                    self._record(self.failures, ip)
                return 401, {"error": "Authentication failed.", "authRequired": True}
            self.clear_failures(ip)
            cookie = self.issue(tls, cid)
            return 200, {"ok": True, "cookie": cookie}
        return 400, {"error": "Invalid authentication request."}

    def link_login(self, ip, tls, code, cfg):
        if ip in self.denied:
            return 403, None
        if not _const_eq(config.normalize_code(code), cfg["token"]):
            with self._lock:
                self._record(self.failures, ip)
            return 401, None
        self.clear_failures(ip)
        return 200, self.issue(tls)

    # ---- pairing ----
    def request_pair(self, ip, tls, body):
        with self._lock:
            if ip in self.denied:
                return 403, {"error": "Direct access denied."}
            retry = self._limited(self.pair_requests, ip, 6)
            if retry:
                return 429, {"error": "Too many pairing requests.", "retryAfter": retry}
            name = str(body.get("name") or "").strip()
            platform = str(body.get("platform") or "").strip()
            if not name or len(name) > 128 or not platform or len(platform) > 64:
                return 400, {"error": "Invalid device information."}
            now = time.time()
            if self.pair and self.pair["expires"] > now and not self.pair.get("decision"):
                return 429, {"error": "Approval already in progress.", "retryAfter": 1}
            handle = secrets.token_urlsafe(18)
            self._record(self.pair_requests, ip)
            self.pair = {
                "request": handle, "peer": ip, "name": name, "platform": platform,
                "tls": bool(tls), "created": now, "expires": now + 60, "decision": "",
            }
            return 202, {"request": handle, "expiresIn": 60}

    def pair_result(self, ip, tls, body):
        with self._lock:
            pair = self.pair
            if not pair or time.time() >= pair["expires"]:
                self.pair = None
                return 410, {"error": "Request expired."}
            if pair["peer"] != ip or bool(pair["tls"]) != bool(tls) or not _const_eq(body.get("request", ""), pair["request"]):
                return 410, {"error": "Request expired."}
            decision = pair.get("decision") or ""
            if not decision:
                return 202, {"pending": True}
            if decision == "deny":
                self.denied.add(ip)
                self.pair = None
                return 403, {"error": "Pairing denied."}
            if decision in ("once", "unavailable"):
                cookie = self.issue(tls)
                self.pair = None
                return 200, {"ok": True, "scope": "once", "cookie": cookie}
            if decision in ("trust", "persistent"):
                cid = secrets.token_hex(8)
                secret = secrets.token_urlsafe(24)
                rec = {
                    "id": cid, "name": pair["name"], "platform": pair["platform"],
                    "digest": _sha256hex(secret), "added": time.strftime("%Y-%m-%d %H:%M"),
                    "last_seen": "", "ip": pair["peer"], "method": "approval",
                }
                self.trusted.append(rec)
                config.save_trusted(self.trusted)
                cookie = self.issue(tls, cid)
                self.pair = None
                out = {"ok": True, "scope": "persistent", "cookie": cookie}
                if tls:
                    out["credentialId"] = cid
                    out["credential"] = secret
                return 200, out
            return 400, {"error": "Invalid decision."}

    def pending_prompt(self):
        with self._lock:
            pair = self.pair
            if not pair or pair.get("decision") or time.time() >= pair["expires"]:
                return None
            return {
                "id": pair["request"], "request": pair["request"], "name": pair["name"],
                "platform": pair["platform"], "ip": pair["peer"], "tls": pair["tls"],
                "scheme": "HTTPS" if pair["tls"] else "HTTP", "created": pair["created"],
                "expires": pair["expires"],
            }

    def decide(self, request_id, decision):
        with self._lock:
            pair = self.pair
            if not pair or time.time() >= pair["expires"]:
                return 410, {"ok": False, "error": "No active pairing request."}
            if request_id and not _const_eq(request_id, pair["request"]):
                return 410, {"ok": False, "error": "Pairing request is no longer active."}
            if decision not in ("deny", "once", "trust", "persistent"):
                return 400, {"ok": False, "error": "Invalid decision."}
            if decision == "deny":
                self.denied.add(pair["peer"])
            pair["decision"] = "persistent" if decision == "persistent" else decision
            return 200, {"ok": True, "decision": decision}

    def list_trusted(self):
        with self._lock:
            return [{k: v for k, v in item.items() if k != "digest"} for item in self.trusted]

    def revoke(self, credential_id):
        with self._lock:
            before = len(self.trusted)
            self.trusted = [item for item in self.trusted if item.get("id") != credential_id]
            if len(self.trusted) == before:
                return False
            config.save_trusted(self.trusted)
            for key in [k for k, g in self.grants.items() if g.get("credential_id") == credential_id]:
                self.grants.pop(key, None)
            return True


class _DualHandler(WSGIRequestHandler):
    protocol_version = "HTTP/1.0"
    server_version = "WinGentRemote/1.0"

    def log_message(self, fmt, *args):
        return

    def get_environ(self):
        env = super().get_environ()
        env["wsgi.url_scheme"] = "https" if getattr(self.server, "is_tls", False) else "http"
        env["wingent.tls"] = bool(getattr(self.server, "is_tls", False))
        env["wingent.peer"] = self.client_address[0] if self.client_address else ""
        return env

    def handle(self):
        try:
            super().handle()
        except Exception:
            pass


class _Adapter:
    """WSGI server shim so wsgiref's request handler can drive one socket."""

    server_name = "wingent"
    server_port = 80
    base_environ = {}

    def __init__(self, app, is_tls, port, peer):
        self.app = app
        self.is_tls = is_tls
        self.server_name = "127.0.0.1"
        self.server_port = port
        self.base_environ = {
            "SERVER_NAME": "127.0.0.1",
            "SERVER_PORT": str(port),
            "SCRIPT_NAME": "",
            "SERVER_SOFTWARE": "WinGentRemote/1.0",
            "wsgi.version": (1, 0),
            "wsgi.url_scheme": "https" if is_tls else "http",
            "wsgi.errors": __import__("sys").stderr,
            "wsgi.multithread": True,
            "wsgi.multiprocess": False,
            "wsgi.run_once": False,
            "REMOTE_ADDR": peer,
            "wingent.tls": bool(is_tls),
        }

    def get_app(self):
        return self.app


class DirectListener:
    """Single-port HTTP + TLS 1.2 listener. TLS is chosen when the first byte is 0x16."""

    def __init__(self, app, port, identity):
        self.app = app
        self.port = int(port)
        self.requested_port = int(port)
        self.allow_fallback = True
        self.identity = identity
        self._sock = None
        self._thread = None
        self._running = False
        self._ctx = None
        self.error = ""

    def _candidates(self):
        cands = [self.port]
        if not self.allow_fallback:
            return cands
        blocked = {7443, 27321, 27322, 27323}
        extra = list(range(self.port + 1, self.port + 21)) + [8444, 9443, 10444]
        for p in extra:
            if 1024 <= p <= 65535 and p not in blocked and p not in cands:
                cands.append(p)
        return cands

    def start(self):
        if self._running:
            return True
        self.error = ""
        last_error = None
        try:
            self._ctx = self.identity.ssl_context()
        except Exception as error:
            self.error = str(error)
            return False
        for port in self._candidates():
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("0.0.0.0", port))
                sock.listen(128)
                sock.settimeout(1.0)
                self.port = port
                self._sock = sock
                self._running = True
                self._thread = threading.Thread(target=self._accept_loop, name="wingent-remote-direct", daemon=True)
                self._thread.start()
                return True
            except Exception as error:
                last_error = error
                try:
                    sock.close()
                except Exception:
                    pass
                continue
        self.error = str(last_error) if last_error else "No port available"
        self._running = False
        return False

    def stop(self):
        self._running = False
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

    @property
    def running(self):
        return bool(self._running and self._sock is not None)

    def _accept_loop(self):
        while self._running and self._sock is not None:
            try:
                conn, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            except Exception:
                continue
            threading.Thread(target=self._serve_conn, args=(conn, addr), daemon=True).start()

    def _serve_conn(self, conn, addr):
        peer = addr[0] if addr else ""
        try:
            conn.settimeout(20)
            first = b""
            try:
                first = conn.recv(1, MSG_PEEK)
            except Exception:
                first = b"\x00"
            is_tls = (first == bytes([_SSL_REQUEST]))
            if is_tls:
                try:
                    conn = self._ctx.wrap_socket(conn, server_side=True)
                except Exception:
                    return
            adapter = _Adapter(self.app, is_tls, self.port, peer)
            _DualHandler(conn, addr, adapter)
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass


class LocalHTTPListener:
    """Plain loopback HTTP listener used as the upstream for tailscale serve."""

    def __init__(self, app, port=config.LOCAL_HTTP_PORT):
        self.app = app
        self.port = int(port)
        self._sock = None
        self._thread = None
        self._running = False
        self.error = ""

    def start(self):
        if self._running:
            return True
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", self.port))
            sock.listen(64)
            sock.settimeout(1.0)
            self._sock = sock
            self._running = True
            self._thread = threading.Thread(target=self._loop, name="wingent-remote-local", daemon=True)
            self._thread.start()
            return True
        except Exception as error:
            self.error = str(error)
            self._running = False
            return False

    def stop(self):
        self._running = False
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

    @property
    def running(self):
        return bool(self._running and self._sock is not None)

    def _loop(self):
        while self._running and self._sock is not None:
            try:
                conn, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            except Exception:
                continue
            threading.Thread(target=self._serve, args=(conn, addr), daemon=True).start()

    def _serve(self, conn, addr):
        try:
            conn.settimeout(20)
            adapter = _Adapter(self.app, False, self.port, addr[0] if addr else "127.0.0.1")
            _DualHandler(conn, addr, adapter)
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass
