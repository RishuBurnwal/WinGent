"""Flask app for the WinGent Remote Web Viewer + host APIs (Direct + Tailscale)."""

import os
import time
import traceback
from pathlib import Path

from flask import Flask, abort, jsonify, make_response, redirect, request, send_file, send_from_directory

from . import config, display, input_inj, system_ops, tailnet, transfer

WEB_DIR = Path(__file__).resolve().parent / "web"
COOKIE_NAME = "wg_sess"


def _json(status, body):
    return make_response(jsonify(body), status)


def _json_with_cookie(status, body, is_tls):
    cookie = body.pop("cookie", None)
    resp = make_response(jsonify(body), status)
    if cookie:
        resp.set_cookie(COOKIE_NAME, cookie, httponly=True, samesite="Strict",
                        secure=bool(is_tls), path="/")
    return resp


def create_host_app(service):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = None
    app.config["JSON_SORT_KEYS"] = False

    def context():
        headers = {str(k).lower(): str(v) for k, v in request.headers.items()}
        is_tls = bool(request.environ.get("wingent.tls")) or request.scheme == "https"
        result = {"is_tls": is_tls, "tailnet": False, "authorized": False, "owner": "",
                  "ip": "", "cookie": "", "funnel": False}
        if headers.get("tailscale-funnel-request"):
            result["funnel"] = True
            return result
        xff = headers.get("x-forwarded-for", "")
        if xff:
            last = xff.split(",")[-1].strip()
            result["tailnet"] = True
            result["ip"] = last
            result["is_tls"] = True
            if tailnet.is_tailnet_ip(last):
                result["authorized"] = True
                result["owner"] = "tailnet:" + last
            else:
                result["forbidden"] = "Tailnet access required."
            return result
        ip = str(request.environ.get("wingent.peer") or request.remote_addr or "").replace("::ffff:", "")
        cookie = request.cookies.get(COOKIE_NAME, "")
        result["ip"] = ip
        result["cookie"] = cookie
        if cookie and service.auth.validate_cookie(cookie):
            result["authorized"] = True
            result["owner"] = service.auth.owner_key(cookie)
        return result

    def guard(ctx, owner_scoped=True):
        if ctx.get("funnel") or ctx.get("forbidden"):
            return _json(403, {"error": ctx.get("forbidden") or "Funnel requests are not allowed."})
        if not ctx.get("authorized"):
            return _json(401, {"error": "Authentication required.", "authRequired": True})
        return None

    def current_cfg():
        return service.cfg

    def owner_for(ctx):
        return ctx.get("owner", "") if ctx.get("tailnet") else ctx.get("owner", "")

    # ------------------------------------------------------------------ pages / static
    @app.route("/")
    @app.route("/display/<path:_display_id>")
    def index(_display_id=None):
        return send_from_directory(str(WEB_DIR), "index.html")

    @app.route("/<path:filename>")
    def static_file(filename):
        if filename.startswith("api/") or filename.startswith("T/") or filename.startswith("t/"):
            abort(404)
        parts = Path(filename).parts
        if filename.startswith("/") or ".." in parts:
            abort(404)
        target = (WEB_DIR / filename).resolve()
        root = WEB_DIR.resolve()
        if root not in target.parents or not target.is_file():
            abort(404)
        return send_from_directory(str(WEB_DIR), filename)

    # ------------------------------------------------------------------ direct link login
    @app.route("/T/<code>")
    @app.route("/t/<code>")
    def link_login(code):
        ctx = context()
        if ctx.get("funnel") or ctx.get("forbidden"):
            return _json(403, {"error": ctx.get("forbidden") or "Funnel requests are not allowed."})
        cfg = current_cfg()
        status, cookie = service.auth.link_login(ctx["ip"], ctx["is_tls"], code, cfg)
        if status != 200 or not cookie:
            resp = make_response("Invalid or expired access code.", 401 if status == 401 else 403)
            resp.mimetype = "text/plain"
            return resp
        resp = make_response(redirect("/"))
        resp.set_cookie(COOKIE_NAME, cookie, httponly=True, samesite="Strict",
                        secure=bool(ctx["is_tls"]), path="/")
        return resp

    @app.route("/api/auth-info", methods=["GET"])
    def auth_info():
        ctx = context()
        if ctx.get("funnel") or ctx.get("forbidden"):
            return _json(403, {"error": ctx.get("forbidden") or "Funnel requests are not allowed."})
        return jsonify({
            "authRequired": not ctx["authorized"],
            "methods": ["code", "approval"],
            "tls": bool(ctx["is_tls"]),
            "name": system_ops.machine_name(),
            "hostKey": service.identity.host_key,
        })

    @app.route("/api/auth", methods=["POST"])
    def auth_login():
        ctx = context()
        if ctx.get("funnel") or ctx.get("forbidden"):
            return _json(403, {"error": ctx.get("forbidden") or "Funnel requests are not allowed."})
        body = request.get_json(silent=True) or {}
        ip = ctx["ip"]
        if ip in service.auth.denied:
            return _json(403, {"error": "Direct access denied."})
        with service.auth._lock:
            retry = service.auth._limited(service.auth.failures, ip, 8)
        if retry:
            resp = _json(429, {"error": "Too many attempts.", "retryAfter": retry})
            resp.headers["Retry-After"] = str(retry)
            return resp
        status, result = service.auth.authenticate(ip, ctx["is_tls"], body, current_cfg())
        return _json_with_cookie(status, result, ctx["is_tls"])

    @app.route("/api/pair-request", methods=["POST"])
    def pair_request():
        ctx = context()
        if ctx.get("funnel") or ctx.get("forbidden"):
            return _json(403, {"error": ctx.get("forbidden") or "Funnel requests are not allowed."})
        body = request.get_json(silent=True) or {}
        status, result = service.auth.request_pair(ctx["ip"], ctx["is_tls"], body)
        if status == 429:
            resp = _json(status, result)
            resp.headers["Retry-After"] = str(result.pop("retryAfter", 1))
            return resp
        return _json(status, result)

    @app.route("/api/pair-result", methods=["POST"])
    def pair_result():
        ctx = context()
        if ctx.get("funnel") or ctx.get("forbidden"):
            return _json(403, {"error": ctx.get("forbidden") or "Funnel requests are not allowed."})
        body = request.get_json(silent=True) or {}
        status, result = service.auth.pair_result(ctx["ip"], ctx["is_tls"], body)
        if status == 200:
            return _json_with_cookie(status, result, ctx["is_tls"])
        if status == 202:
            resp = _json(200 + 2, {"pending": True})
            return resp
        return _json(status, result)

    # ------------------------------------------------------------------ status
    @app.route("/api/status", methods=["GET"])
    def api_status():
        ctx = context()
        denied = guard(ctx)
        if denied is not None:
            return denied
        cfg = current_cfg()
        displays = display.list_displays()
        sessions = service.rtc.list_status()
        locked = system_ops.session_locked()
        return jsonify({
            "name": system_ops.machine_name(),
            "platform": "windows",
            "deviceType": "Windows PC",
            "deviceId": cfg.get("device_id", ""),
            "url": service.tailscale_url(),
            "screenRecording": bool(displays),
            "accessibility": True,
            "stylus": False,
            "supportsQualityMode": True,
            "codecs": ["H264", "VP8"],
            "sameDevice": False,
            "localSettings": bool(ctx.get("authorized") and not ctx.get("tailnet")),
            "displays": displays,
            "connections": len(sessions),
            "networkError": "",
            "launchAtLogin": False,
            "remoteUnlock": False,
            "displayModes": True,
            "virtualDisplays": True,
            "virtualDisplayDriverInstalled": display.virtual_display_available(),
            "virtualDisplayDriverDisabled": False,
            "sessions": sessions,
            "sessionLocked": bool(locked),
            "canUnlock": False,
            "update": {"state": "idle", "current": "1.0.0"},
            "direct": {"enabled": bool(cfg.get("direct_enabled")), "port": int(cfg.get("direct_port", 7444))},
        })

    # ------------------------------------------------------------------ WebRTC sessions
    @app.route("/api/offer", methods=["POST"])
    def api_offer():
        ctx = context()
        denied = guard(ctx)
        if denied is not None:
            return denied
        if system_ops.session_locked():
            return _json(423, {"error": "This PC is locked.", "code": "session-locked", "canUnlock": False})
        body = request.get_json(silent=True) or {}
        if not isinstance(body.get("sdp"), str):
            return _json(400, {"error": "Missing sdp"})
        try:
            session_id, answer_sdp = service.rtc.create_offer(ctx["owner"], body)
        except ValueError as error:
            return _json(400, {"error": str(error)})
        except Exception as error:
            traceback.print_exc()
            return _json(500, {"error": "Session offer failed: %s" % error})
        return jsonify({"sessionID": session_id, "sdp": answer_sdp})

    def _session_route(session_id, method):
        ctx = context()
        denied = guard(ctx)
        if denied is not None:
            return denied
        owner = ctx["owner"]
        if not service.rtc.has_session(session_id, owner):
            return _json(404, {"error": "Session closed"})
        if method == "DELETE":
            service.rtc.delete(session_id, owner)
            return _json(200, {"ok": True})
        if method == "STATS":
            return jsonify(service.rtc.stats(session_id, owner) or {})
        body = request.get_json(silent=True) or {}
        if method == "STREAM":
            result = service.rtc.update_stream(session_id, owner, body) or {}
            return jsonify(result)
        if method == "DISPLAY":
            display_id = body.get("displayId", body.get("displayID"))
            if not display_id:
                return _json(400, {"error": "Missing displayId"})
            ok = service.rtc.switch_display(session_id, owner, str(display_id), body)
            if not ok:
                return _json(404, {"error": "Display unavailable"})
            try:
                service.rtc._send_text_now(service.rtc.sessions.get(session_id), "display-configuration-changed")
            except Exception:
                pass
            return _json(200, {"ok": True})
        if method == "AUDIO":
            result = service.rtc.answer_audio(session_id, owner, body)
            if result is None:
                return _json(404, {"error": "Session closed"})
            return jsonify(result)
        return _json(404, {"error": "Not found"})

    @app.route("/api/sessions/<session_id>", methods=["DELETE"])
    def session_delete(session_id):
        return _session_route(session_id, "DELETE")

    @app.route("/api/sessions/<session_id>/stats", methods=["GET"])
    def session_stats(session_id):
        return _session_route(session_id, "STATS")

    @app.route("/api/sessions/<session_id>/stream", methods=["POST"])
    def session_stream(session_id):
        return _session_route(session_id, "STREAM")

    @app.route("/api/sessions/<session_id>/display", methods=["POST"])
    def session_display(session_id):
        return _session_route(session_id, "DISPLAY")

    @app.route("/api/sessions/<session_id>/audio", methods=["POST"])
    def session_audio(session_id):
        return _session_route(session_id, "AUDIO")

    # ------------------------------------------------------------------ displays
    @app.route("/api/displays", methods=["POST"])
    def displays_create():
        ctx = context()
        denied = guard(ctx)
        if denied is not None:
            return denied
        body = request.get_json(silent=True) or {}
        width = int(body.get("width") or 1920)
        height = int(body.get("height") or 1080)
        try:
            row = display.create_virtual_display(width, height, bool(body.get("hiDPI")))
            return jsonify(row)
        except display.VddNotInstalled as error:
            return _json(412, {"error": str(error), "code": "vdd-not-installed"})
        except RuntimeError as error:
            return _json(500, {"error": str(error)})

    @app.route("/api/displays/<display_id>", methods=["DELETE"])
    def displays_delete(display_id):
        ctx = context()
        denied = guard(ctx)
        if denied is not None:
            return denied
        try:
            display.remove_virtual_display(display_id)
            return _json(200, {"ok": True})
        except display.VddNotInstalled as error:
            return _json(412, {"error": str(error), "code": "vdd-not-installed"})
        except RuntimeError as error:
            return _json(404, {"error": str(error)})

    @app.route("/api/displays/<display_id>/modes", methods=["GET"])
    def displays_modes(display_id):
        ctx = context()
        denied = guard(ctx)
        if denied is not None:
            return denied
        if display.get_display(display_id) is None:
            return _json(404, {"error": "Display unavailable"})
        return jsonify(display.list_modes(display_id))

    @app.route("/api/displays/<display_id>/mode", methods=["POST"])
    def displays_mode(display_id):
        ctx = context()
        denied = guard(ctx)
        if denied is not None:
            return denied
        body = request.get_json(silent=True) or {}
        if display.get_display(display_id) is None:
            return _json(404, {"error": "Display unavailable"})
        try:
            if body.get("restore"):
                row = display.set_mode(display_id, restore=True)
            else:
                row = display.set_mode(display_id, body.get("width"), body.get("height"))
            if row is not None:
                row["modes"] = display.list_modes(display_id)
            return jsonify(row or {})
        except RuntimeError as error:
            return _json(400, {"error": str(error)})

    # ------------------------------------------------------------------ clipboard / files / drop target
    @app.route("/api/drop-target", methods=["GET", "POST"])
    def drop_target():
        ctx = context()
        denied = guard(ctx)
        if denied is not None:
            return denied
        if request.method == "POST":
            body = request.get_json(silent=True) or {}
            x, y, did = body.get("x"), body.get("y"), body.get("display")
        else:
            x, y, did = request.args.get("x"), request.args.get("y"), request.args.get("display")
        try:
            return jsonify(transfer.drop_target(x, y, did))
        except ValueError as error:
            return _json(400, {"error": str(error)})

    @app.route("/api/clipboard", methods=["GET", "POST"])
    def clipboard():
        ctx = context()
        denied = guard(ctx)
        if denied is not None:
            return denied
        if request.method == "GET":
            return jsonify({"text": transfer.get_text()})
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return _json(400, {"error": "Expected clipboard payload"})
        try:
            if isinstance(body.get("html"), str):
                transfer.set_html(body["html"], body.get("text", "") if isinstance(body.get("text"), str) else "")
                return _json(200, {})
            if isinstance(body.get("text"), str):
                transfer.set_text(body["text"])
                return _json(200, {})
            if isinstance(body.get("files"), list):
                transfer.set_files([f for f in body["files"] if isinstance(f, str)])
                if body.get("paste") and body.get("x") is not None and body.get("y") is not None:
                    nx, ny = float(body["x"]), float(body["y"])
                    did = body.get("display")
                    ux, uy = int(max(0, min(1, nx)) * 65535), int(max(0, min(1, ny)) * 65535)
                    input_inj.move(did, ux, uy)
                    time.sleep(0.05)
                    input_inj.button(did, ux, uy, 0, True)
                    input_inj.button(did, ux, uy, 0, False)
                    time.sleep(0.12)
                    input_inj.send_ctrl_v()
                    return jsonify({"pasted": True})
                return _json(200, {})
            return _json(400, {"error": "Expected clipboard payload"})
        except (ValueError, RuntimeError) as error:
            return _json(400, {"error": str(error) or "Clipboard write failed."})

    @app.route("/api/files/upload", methods=["POST"])
    def files_upload():
        ctx = context()
        denied = guard(ctx)
        if denied is not None:
            return denied
        try:
            result = transfer.save_upload(request.headers, request.stream,
                                          request.headers.get("Content-Length"))
            return jsonify(result)
        except ValueError as error:
            return _json(400, {"error": str(error)})
        except Exception as error:
            traceback.print_exc()
            return _json(500, {"error": "File upload failed: %s" % error})

    @app.route("/api/files/download", methods=["GET"])
    def files_download():
        ctx = context()
        denied = guard(ctx)
        if denied is not None:
            return denied
        token = request.args.get("token", "")
        item = transfer.open_download(token)
        if not item:
            return _json(404, {"error": "File is no longer available."})
        resp = send_file(str(item["path"]), as_attachment=True, download_name=item["name"],
                         mimetype="application/octet-stream")
        resp.headers["X-Frame-Options"] = "DENY"
        return resp

    @app.route("/api/update/install", methods=["POST"])
    def update_install():
        ctx = context()
        denied = guard(ctx)
        if denied is not None:
            return denied
        return _json(400, {"error": "No update available."})

    @app.route("/api/control-state", methods=["GET", "POST"])
    def control_state():
        ctx = context()
        denied = guard(ctx)
        if denied is not None:
            return denied
        return jsonify({"controlling": False, "controlled": False, "active": False})

    @app.errorhandler(404)
    def not_found(_error):
        if request.path.startswith("/api/"):
            return _json(404, {"error": "Not found"})
        return ("Not found", 404)

    @app.errorhandler(Exception)
    def server_error(error):
        traceback.print_exc()
        return _json(500, {"error": "Remote host error: %s" % error})

    return app
