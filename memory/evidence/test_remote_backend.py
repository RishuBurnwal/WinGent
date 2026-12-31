"""Step 5 backend proof: Direct dual HTTP/TLS, Tailscale guard, auth/rate-limit, pairing, files, clipboard, display."""
import json
import os
import sys
import time
import urllib3

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
urllib3.disable_warnings()

import requests

from WinGent.remote import config as rconfig
from WinGent.remote import transfer
from WinGent.remote.server import RemoteService

results = []


def check(name, cond, extra=""):
    results.append((name, bool(cond), extra))
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(extra)) if extra and not cond else ""), flush=True)
    if not cond:
        raise AssertionError(name + " :: " + str(extra))


def main():
    # isolate remote config/trusted for the test while keeping originals backed up
    rdir = rconfig.remote_dir()
    backup = {}
    for f in ("config.json", "trusted.json"):
        p = rdir / f
        backup[f] = p.read_bytes() if p.exists() else None
    svc = RemoteService()
    old_clip = transfer.get_text()
    try:
        cfg = rconfig.update(enabled=False, direct_enabled=False, tailscale_enabled=False)
        code = cfg["token"]
        res = svc.set_host(True)
        check("host enable", res["ok"] and res["status"]["enabled"], res)
        res = svc.set_direct(enabled=True, port=7444)
        check("direct start", res["ok"] and res["status"]["direct"]["running"], res)
        st = svc.status()
        check("qr data url generated", st["direct"]["qr_png_data_url"].startswith("data:image/png;base64,"), st["direct"].get("host_key_error"))
        check("host key 43 chars", len(st["direct"]["host_key"]) == 43, st["direct"]["host_key"])

        port = st["direct"]["port"]
        print("direct bound port:", port, flush=True)
        base = "https://127.0.0.1:%d" % port
        s = requests.Session()
        r = s.get(base + "/api/status", timeout=8, verify=False)
        check("no cookie -> 401", r.status_code == 401 and r.json().get("authRequired") is True, (r.status_code, r.text[:120]))
        r = s.get(base + "/T/BADCODE", timeout=8, verify=False, allow_redirects=False)
        check("bad link code -> 401", r.status_code == 401, r.status_code)
        r = s.get(base + "/T/" + code.lower(), timeout=8, verify=False, allow_redirects=False)
        check("link code -> 302 + cookie", r.status_code == 302 and "wg_sess" in s.cookies, (r.status_code, r.headers))
        r = s.get(base + "/", timeout=8, verify=False)
        check("viewer index HTML", r.status_code == 200 and "WinGent" in r.text and "screen" in r.text, r.status_code)
        r = s.get(base + "/api/status", timeout=8, verify=False)
        data = r.json()
        check("status ok with cookie", r.status_code == 200 and data["platform"] == "windows" and len(data["displays"]) >= 1, data)
        check("status codecs", "H264" in data["codecs"], data.get("codecs"))
        r = s.get(base + "/app.js", timeout=8, verify=False)
        check("static app.js", r.status_code == 200 and "WinGent" in r.text)
        r = s.get(base + "/api/auth-info", timeout=8, verify=False)
        check("auth-info methods", r.status_code == 200 and "approval" in r.json()["methods"], r.text)
        r = s.get(base + "/api/displays/0/modes", timeout=8, verify=False)
        check("display modes list", r.status_code == 200 and isinstance(r.json(), list) and len(r.json()) > 0, r.text[:100])
        r = s.get(base + "/api/drop-target?x=0.5&y=0.5&display=0", timeout=8, verify=False)
        check("drop-target", r.status_code == 200 and isinstance(r.json().get("kind"), str), r.text)
        r = s.post(base + "/api/displays", json={"width": 1280, "height": 720}, timeout=8, verify=False)
        check("virtual display graceful 412", r.status_code == 412 and r.json().get("code") == "vdd-not-installed", (r.status_code, r.text))

        # Funnel rejection
        r = requests.get(base + "/api/status", headers={"Tailscale-Funnel-Request": "1"}, timeout=8, verify=False)
        check("funnel header -> 403", r.status_code == 403, (r.status_code, r.text[:100]))

        # bypass TLS check: raw HTTP on the same port also works
        r = requests.get("http://127.0.0.1:%d/api/auth-info" % port, timeout=8)
        check("dual-port plain HTTP works", r.status_code == 200 and r.json()["tls"] is False, (r.status_code, r.text[:100]))

        # /api/auth code path + rate limit
        s2 = requests.Session()
        r = s2.post(base + "/api/auth", json={"method": "code", "code": "WRONG1"}, timeout=8, verify=False)
        check("wrong code auth 401", r.status_code == 401, (r.status_code, r.text))
        r = s2.post(base + "/api/auth", json={"method": "code", "code": code}, timeout=8, verify=False)
        check("code auth 200 + cookie", r.status_code == 200 and "wg_sess" in s2.cookies, (r.status_code, r.text))
        s3 = requests.Session()
        got429 = False
        for i in range(12):
            rr = s3.post(base + "/api/auth", json={"method": "code", "code": "XXXXXX"}, timeout=8, verify=False)
            if rr.status_code == 429:
                got429 = rr.headers.get("Retry-After") is not None
                break
        check("auth rate-limit 429 + Retry-After", got429, "never 429")
        # clear failures so later pairing from loopback is allowed
        svc.auth.failures.clear()

        # pairing: trust flow
        sp = requests.Session()
        r = sp.post(base + "/api/pair-request", json={"name": "Test Browser", "platform": "web"}, timeout=8, verify=False)
        check("pair-request 202", r.status_code == 202 and r.json().get("request") and r.json().get("expiresIn") == 60, (r.status_code, r.text))
        handle = r.json()["request"]
        r = sp.post(base + "/api/pair-result", json={"request": handle}, timeout=8, verify=False)
        check("pair-result pending 202", r.status_code == 202, r.status_code)
        pending = svc.pairing_pending()
        check("host pending prompt visible", len(pending["requests"]) == 1 and pending["requests"][0]["name"] == "Test Browser", pending)
        st_code, dec = svc.pairing_decision(handle, "trust")
        check("host decision trust ok", st_code == 200 and dec["ok"], dec)
        r = sp.post(base + "/api/pair-result", json={"request": handle}, timeout=8, verify=False)
        body = r.json()
        check("pair-result trust 200 + credential", r.status_code == 200 and body.get("ok") and body.get("credentialId") and body.get("credential"), body)
        cred_id, cred_secret = body["credentialId"], body["credential"]
        r = sp.get(base + "/api/status", timeout=8, verify=False)
        check("trusted device session authorized", r.status_code == 200, r.status_code)
        trusted = svc.status()["trusted"]
        check("trusted list contains device", any(t["id"] == cred_id and t["name"] == "Test Browser" for t in trusted), trusted)
        res = svc.revoke_trusted(cred_id)
        check("revoke trusted", res["ok"] and not any(t["id"] == cred_id for t in res["status"]["trusted"]), res)

        # pairing: deny flow then clean denied list
        sp2 = requests.Session()
        r = sp2.post(base + "/api/pair-request", json={"name": "Bad Device", "platform": "web"}, timeout=8, verify=False)
        handle2 = r.json()["request"]
        svc.pairing_decision(handle2, "deny")
        r = sp2.post(base + "/api/pair-result", json={"request": handle2}, timeout=8, verify=False)
        check("denied pair-result 403", r.status_code == 403, (r.status_code, r.text))
        r = sp2.post(base + "/api/pair-request", json={"name": "Bad Device", "platform": "web"}, timeout=8, verify=False)
        check("denied peer blocked 403", r.status_code == 403, (r.status_code, r.text))
        svc.auth.denied.clear()
        svc.auth.failures.clear()
        svc.auth.pair_requests.clear()

        # upload + path traversal + clipboard
        payload = b"wingent remote upload proof\n" + os.urandom(2048)
        r = s.post(base + "/api/files/upload", data=payload, timeout=15, verify=False,
                   headers={"X-Filename": "proof%20file.txt", "X-Transfer-Id": "testtr", "X-Destination": "clipboard"})
        up = r.json()
        check("clipboard upload ok", r.status_code == 200 and up.get("name") == "proof file.txt" and up.get("path", "").startswith("testtr/"), (r.status_code, r.text))
        uploads = rconfig.uploads_dir().resolve()
        resolved = transfer.resolve_upload_ref(up["path"])
        check("upload stored inside uploads root", uploads in resolved.resolve().parents and resolved.read_bytes() == payload, str(resolved))
        r = s.post(base + "/api/files/upload", data=b"evil", timeout=15, verify=False,
                   headers={"X-Filename": "..%2F..%2Fevil.txt", "X-Transfer-Id": "testtr", "X-Destination": "clipboard"})
        evil = r.json()
        evil_path = transfer.resolve_upload_ref(evil["path"])
        check("path traversal neutralized", uploads in evil_path.resolve().parents and "evil.txt" in evil_path.name, evil)
        import tempfile
        tmpdest = tempfile.mkdtemp(prefix="wingent-upload-")
        r = s.post(base + "/api/files/upload", data=b"folder-proof", timeout=15, verify=False,
                   headers={"X-Filename": "a.txt", "X-Relative-Path": "sub%2F..%2F..%2Fa.txt", "X-Destination": "folder", "X-Destination-Path": tmpdest})
        upf = r.json()
        contained = os.path.isfile(os.path.join(tmpdest, "sub", "a.txt")) or os.path.isfile(os.path.join(tmpdest, "a.txt"))
        outside = os.path.exists(os.path.join(os.path.dirname(tmpdest), "a.txt"))
        check("folder upload sanitized inside dest", r.status_code == 200 and contained and not outside, (r.status_code, r.text[:160], contained, outside))
        r = s.post(base + "/api/files/upload", data=b"bad", timeout=15, verify=False,
                   headers={"X-Filename": "a.txt", "X-Destination": "folder", "X-Destination-Path": "Z:/no/such/folder"})
        check("bad folder rejected 400", r.status_code == 400, (r.status_code, r.text[:120]))
        import shutil
        shutil.rmtree(tmpdest, ignore_errors=True)
        r = s.get(base + "/api/clipboard", timeout=8, verify=False)
        check("clipboard GET text", r.status_code == 200 and isinstance(r.json().get("text"), str), r.text[:100])
        marker = "WinGent clipboard proof " + str(int(time.time()))
        r = s.post(base + "/api/clipboard", json={"text": marker}, timeout=8, verify=False)
        check("clipboard POST text", r.status_code == 200 and transfer.get_text() == marker, (r.status_code, transfer.get_text()[:60]))
        # download registration
        token = transfer.register_download(resolved, "proof file.txt")
        r = s.get(base + "/api/files/download?token=" + token, timeout=8, verify=False)
        check("download token serves file", r.status_code == 200 and r.content == payload and "attachment" in r.headers.get("Content-Disposition", ""), r.status_code)
        r = s.get(base + "/api/files/download?token=nope", timeout=8, verify=False)
        check("bad download token 404", r.status_code == 404, r.status_code)

        # Tailscale guard on local HTTP upstream (port 27323)
        if not svc._ensure_local(True):
            raise AssertionError("local listener failed: " + svc.tailscale_state.get("error", ""))
        r = requests.get("http://127.0.0.1:27323/api/status", headers={"X-Forwarded-For": "1.2.3.4"}, timeout=8)
        check("tailnet guard rejects public XFF", r.status_code == 403, (r.status_code, r.text[:100]))
        r = requests.get("http://127.0.0.1:27323/api/status", headers={"X-Forwarded-For": "100.101.102.103"}, timeout=8)
        check("tailnet guard accepts 100.64/10 tailnet IP without cookie", r.status_code == 200 and r.json()["platform"] == "windows", (r.status_code, r.text[:100]))
        r = requests.get("http://127.0.0.1:27323/api/status", headers={"X-Forwarded-For": "100.101.102.103", "Tailscale-Funnel-Request": "1"}, timeout=8)
        check("funnel blocked on tailnet path", r.status_code == 403, r.status_code)

        # Tailscale status graceful (no login)
        ts = svc.status()["tailscale"]
        check("tailscale status graceful", ts["installed"] is True and isinstance(ts["logged_in"], bool), ts)
        r = svc.set_tailscale(True)
        check("tailscale toggle graceful error when not logged in", (r["status"]["tailscale"]["serve_enabled"] is False), r.get("error"))

        # Teardown
        r = svc.set_host(False)
        check("host disable stops listeners", r["ok"] and r["status"]["direct"]["running"] is False, r)
        print("REMOTE_BACKEND_ALL_OK", flush=True)
    finally:
        try:
            transfer.set_text(old_clip or "")
        except Exception:
            pass
        try:
            svc.shutdown()
        except Exception:
            pass
        for f, content in backup.items():
            p = rdir / f
            if content is None:
                try:
                    p.unlink()
                except OSError:
                    pass
            else:
                p.write_bytes(content)
        try:
            import shutil
            shutil.rmtree(rconfig.uploads_dir() / "testtr", ignore_errors=True)
        except Exception:
            pass


if __name__ == "__main__":
    main()
