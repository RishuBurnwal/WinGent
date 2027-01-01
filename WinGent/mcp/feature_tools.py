"""WinGent MCP tools for Remote Control, logs, Telegram and profile data.

Kept separate from tools.py so the core observation/action tools stay small.
All heavy WinGent imports happen lazily inside each function, as in tools.py.
"""

import asyncio
import json
import os
import threading


def _remote_state(status, secrets=False):
    status = status or {}
    direct = status.get("direct") or {}
    tailscale = status.get("tailscale") or {}
    direct_out = {
        "enabled": bool(direct.get("enabled")),
        "running": bool(direct.get("running")),
        "port": direct.get("port"),
        "share_url": direct.get("share_url", ""),
        "urls": direct.get("urls", []),
        "error": direct.get("error", ""),
    }
    if secrets:
        direct_out["passcode"] = direct.get("passcode", "")
        direct_out["host_key"] = direct.get("host_key", "")
    return {
        "ok": bool(status.get("ok", True)),
        "enabled": bool(status.get("enabled")),
        "running": bool(status.get("running")),
        "direct": direct_out,
        "tailscale": tailscale,
        "trusted": status.get("trusted", []),
        "sessions": status.get("sessions", []),
        "peers": status.get("peers", []),
        "firewall": status.get("firewall", {}),
    }


def _remote_log(action, message, **fields):
    try:
        from WinGent.utils import activity_log
        activity_log.log_event("remote", action=action, message=message, **fields)
    except Exception:
        pass


def _remote_service():
    from WinGent.remote import server as remote_server
    return remote_server.get_service()


def remote_status():
    """Return Remote Control state: host, Direct, Tailscale, sessions, trusted devices."""
    try:
        from WinGent.remote import server as remote_server
        state = _remote_state(remote_server.status_snapshot(), secrets=True)
        state["status"] = "running" if state.get("running") else "stopped"
        return state
    except Exception as error:
        return {"ok": False, "error": str(error)}


def remote_start(direct=True, tailscale=False, rotate_code=False, port=None):
    """Enable Remote Host, start Direct Network (and optional Tailscale serve), return link/code."""
    try:
        from WinGent.remote import config as remote_config
        svc = _remote_service()
        if not remote_config.load().get("enabled"):
            res = svc.set_host(True)
            if not res.get("ok"):
                return {"ok": False, "error": res.get("error", "Could not enable Remote Host")}
        if direct:
            res = svc.set_direct(enabled=True, port=port, rotate_code=bool(rotate_code))
            if not res.get("ok"):
                state = _remote_state(res.get("status") or svc.status(), secrets=True)
                state.update({"ok": False, "error": res.get("error", "Could not start Direct Network")})
                return state
        else:
            svc.set_direct(enabled=False)
        if tailscale:
            res = svc.set_tailscale(True)
            if not res.get("ok"):
                state = _remote_state(res.get("status") or svc.status(), secrets=True)
                state.update({"ok": False, "error": res.get("error", "Could not enable Tailscale serve")})
                return state
        state = _remote_state(svc.status(), secrets=True)
        _remote_log("start", "Remote Control started via MCP", direct=bool(direct),
                    tailscale=bool(tailscale), rotated=bool(rotate_code),
                    running=state["direct"]["running"])
        return state
    except Exception as error:
        return {"ok": False, "error": str(error)}


def remote_stop():
    """Turn Remote Host off and stop Direct/Tailscale listeners."""
    try:
        res = _remote_service().set_host(False)
        state = _remote_state(res.get("status"), secrets=True)
        _remote_log("stop", "Remote Control stopped via MCP", ok=bool(res.get("ok")))
        return state
    except Exception as error:
        return {"ok": False, "error": str(error)}


def remote_direct(enabled=True, port=None, rotate_code=False):
    """Enable/disable Direct Network, and optionally change port or rotate the access code."""
    try:
        from WinGent.remote import config as remote_config
        svc = _remote_service()
        if enabled and not remote_config.load().get("enabled"):
            svc.set_host(True)
        res = svc.set_direct(enabled=bool(enabled), port=port, rotate_code=bool(rotate_code))
        state = _remote_state(res.get("status") if res.get("status") else svc.status(), secrets=True)
        if not res.get("ok"):
            state.update({"ok": False, "error": res.get("error", "Could not update Direct Network")})
        _remote_log("direct", "Direct Network updated via MCP", enabled=bool(enabled),
                    rotated=bool(rotate_code), ok=bool(res.get("ok")))
        return state
    except Exception as error:
        return {"ok": False, "error": str(error)}


def remote_tailscale(enabled=True):
    """Enable/disable Tailscale serve for Remote Control."""
    try:
        from WinGent.remote import config as remote_config
        svc = _remote_service()
        if enabled and not remote_config.load().get("enabled"):
            svc.set_host(True)
        res = svc.set_tailscale(bool(enabled))
        state = _remote_state(res.get("status") if res.get("status") else svc.status(), secrets=True)
        if not res.get("ok"):
            state.update({"ok": False, "error": res.get("error", "Could not update Tailscale serve")})
        _remote_log("tailscale", "Tailscale serve updated via MCP", enabled=bool(enabled),
                    ok=bool(res.get("ok")))
        return state
    except Exception as error:
        return {"ok": False, "error": str(error)}


def remote_qr(scale=6, border=4):
    """Return (metadata, PNG bytes) with the QR code for the current Direct URL."""
    meta = {"ok": False, "share_url": "", "error": ""}
    try:
        from WinGent.remote import server as remote_server, native
        status = remote_server.status_snapshot()
        direct = status.get("direct") or {}
        share_url = str(direct.get("share_url") or "")
        if not share_url:
            meta["error"] = "Direct Network is not running. Call wingent_remote_start first."
            return meta, None
        scale = max(2, min(int(scale or 6), 20))
        border = max(0, min(int(border or 4), 10))
        png = native.qr_png(share_url, scale=scale, border=border)
        meta.update({
            "ok": bool(png),
            "share_url": share_url,
            "passcode": direct.get("passcode", ""),
            "host_key": direct.get("host_key", ""),
            "bytes": len(png) if png else 0,
            "error": "" if png else "Could not render the QR image.",
        })
        return meta, png
    except Exception as error:
        meta["error"] = str(error)
        return meta, None


def remote_pairing(action="pending", request_id=""):
    """List pending pairing requests or decide one: approve_once, approve_trust, deny."""
    try:
        svc = _remote_service()
        act = str(action or "pending").strip().lower().replace("-", "_")
        if act in ("pending", "list"):
            out = svc.pairing_pending()
            return {"ok": True, "requests": out.get("requests", [])}
        decisions = {"approve_once": "once", "once": "once", "approve": "once",
                     "approve_trust": "trust", "trust": "trust", "deny": "deny"}
        if act not in decisions:
            return {"ok": False, "error": "action must be pending, approve_once, approve_trust, or deny"}
        request_id = str(request_id or "").strip()
        if not request_id:
            return {"ok": False, "error": "request_id is required"}
        code, body = svc.pairing_decision(request_id, decisions[act])
        result = {k: v for k, v in (body or {}).items() if k != "status"}
        state = _remote_state((body or {}).get("status") or svc.status(), secrets=False)
        ok = int(code) < 400
        _remote_log("pairing", "Pairing decision via MCP", action=act, ok=ok)
        return {"ok": ok, "http_status": int(code), "result": result, "state": state}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def remote_session(action="list", id=""):
    """List or manage Remote sessions/devices: list, disconnect, revoke_device."""
    try:
        svc = _remote_service()
        act = str(action or "list").strip().lower().replace("-", "_")
        if act in ("list", "status", "sessions"):
            return _remote_state(svc.status(), secrets=True)
        target = str(id or "").strip()
        if act in ("disconnect", "disconnect_session"):
            if not target:
                return {"ok": False, "error": "id is required"}
            res = svc.disconnect_session(target)
            out = _remote_state(res.get("status") or svc.status(), secrets=False)
            out["ok"] = bool(res.get("ok"))
            if res.get("error"):
                out["error"] = res.get("error")
            _remote_log("session", "Remote session disconnect via MCP", id=target, ok=out["ok"])
            return out
        if act in ("revoke_device", "revoke", "revoke_trusted"):
            if not target:
                return {"ok": False, "error": "id is required"}
            res = svc.revoke_trusted(target)
            out = _remote_state(res.get("status") or svc.status(), secrets=False)
            out["ok"] = bool(res.get("ok"))
            _remote_log("session", "Trusted device revoked via MCP", id=target, ok=out["ok"])
            return out
        return {"ok": False, "error": "action must be list, disconnect, or revoke_device"}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def remote_firewall_sync():
    """Sync Windows Firewall rules for the Direct Network port."""
    try:
        svc = _remote_service()
        res = svc.firewall_sync()
        out = _remote_state(res.get("status") or svc.status(), secrets=False)
        out["ok"] = bool(res.get("ok"))
        out["firewall"] = res.get("firewall", out.get("firewall", {}))
        _remote_log("firewall", "Firewall rule sync via MCP", ok=out["ok"])
        return out
    except Exception as error:
        return {"ok": False, "error": str(error)}


def remote_wake(mac):
    """Send a Wake-on-LAN packet to a MAC address."""
    try:
        svc = _remote_service()
        res = svc.wake(str(mac or "").strip())
        out = _remote_state(res.get("status") or svc.status(), secrets=False)
        out["ok"] = bool(res.get("ok"))
        if res.get("mac"):
            out["mac"] = res.get("mac")
        if res.get("error"):
            out["error"] = res.get("error")
        _remote_log("wake", "Wake-on-LAN via MCP", mac=str(mac or ""), ok=out["ok"])
        return out
    except Exception as error:
        return {"ok": False, "error": str(error)}


def remote_open_viewer():
    """Open the Remote viewer URL in the default browser."""
    try:
        res = _remote_service().open_viewer()
        _remote_log("open_viewer", "Remote viewer opened via MCP", ok=bool(res.get("ok")))
        return res
    except Exception as error:
        return {"ok": False, "error": str(error)}


# ---------------------------------------------------------------------------
# Activity log tools
# ---------------------------------------------------------------------------

def read_logs(limit=100, kind=None):
    """Read the newest activity log events (oldest first). Optional kind filter."""
    try:
        from WinGent.utils import activity_log
        events = activity_log.read_events(limit=limit, kind=str(kind).strip() if kind else None)
        return {"ok": True, "count": len(events), "log_file": str(activity_log.log_file()), "events": events}
    except Exception as error:
        return {"ok": False, "error": str(error), "events": []}


def clear_logs():
    """Clear all stored activity log events."""
    try:
        from WinGent.utils import activity_log
        ok = activity_log.clear_events()
        if ok:
            activity_log.log_event("system", action="clear_logs", message="Cleared activity logs via MCP", ok=True)
        return {"ok": bool(ok), "log_file": str(activity_log.log_file())}
    except Exception as error:
        return {"ok": False, "error": str(error)}


# ---------------------------------------------------------------------------
# Telegram tools
# ---------------------------------------------------------------------------

def _run_coro_sync(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    box = {}

    def _worker():
        try:
            box["value"] = asyncio.run(coro)
        except Exception as error:
            box["error"] = error

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    thread.join(timeout=90)
    if thread.is_alive():
        return {"ok": False, "error": "Telegram request timed out"}
    if "error" in box:
        raise box["error"]
    return box.get("value")


def telegram_status():
    """Show Telegram connection state + truthful health (no token values).
    Additive: existing keys (ok, connected, paired, bot_username,
    pairing_required) are preserved. Does not call getMe on every call —
    uses the running bot's captured username/health."""
    try:
        from WinGent.windows.remote_connection.telegram import service as tg
        token = tg._resolve_token()
        paired = bool(tg._resolve_owner_chat_id())
        try:
            health = tg.get_health() or {}
        except Exception:
            health = {}
        state = str(health.get("state") or "stopped")
        polling = bool(health.get("polling"))
        bot_username = str(health.get("bot_username") or "")
        return {
            "ok": True,
            "connected": bool(token),
            "configured": bool(token),
            "paired": paired,
            "bot_username": bot_username,
            "pairing_required": bool(token and not paired),
            "healthy": bool(token and polling and state == "polling"),
            "state": state,
            "initialized": bool(health.get("initialized")),
            "polling": polling,
            "stopping": bool(health.get("stopping")),
            "started_at": health.get("started_at"),
            "last_ok": health.get("last_ok"),
            "last_error": tg._scrub(health.get("last_error") or ""),
            "last_error_at": health.get("last_error_at"),
            "last_update_at": health.get("last_update_at"),
        }
    except Exception as error:
        try:
            from WinGent.windows.remote_connection.telegram import service as tg
            msg = tg._scrub(str(error))
        except Exception:
            msg = str(error)
        return {"ok": False, "error": msg}


def telegram_remote_qr(mode="show"):
    """Send the Remote Access QR message to the paired Telegram owner chat."""
    mode = str(mode or "show").strip().lower()
    if mode not in ("show", "refresh", "rotate"):
        return {"ok": False, "error": "mode must be show, refresh, or rotate"}
    try:
        from WinGent.windows.remote_connection.telegram import service as tg
        token = tg._resolve_token()
        owner = tg._resolve_owner_chat_id()
        if not token:
            return {"ok": False, "error": "Telegram bot token is not configured in the .env file."}
        if not owner:
            return {"ok": False, "error": "Telegram owner chat is not paired yet. Pair in Settings > Remote Connection."}

        async def _send():
            from telegram import Bot
            from telegram.request import HTTPXRequest
            verify = True
            try:
                verify = tg._telegram_ssl_verify()
            except Exception:
                verify = True
            bot = Bot(token=token, request=HTTPXRequest(httpx_kwargs={"verify": verify}))
            await bot.initialize()
            try:
                return await tg._send_remote_access(bot, owner, "rotate" if mode == "rotate" else "show")
            finally:
                try:
                    await bot.shutdown()
                except Exception:
                    pass

        result = _run_coro_sync(_send()) or {"ok": False, "error": "Telegram send failed"}
        try:
            from WinGent.utils import activity_log
            activity_log.log_event(
                "telegram", action="remote_qr",
                message=("Remote QR sent via Telegram from MCP" if result.get("ok")
                         else (result.get("error") or "Telegram remote QR failed")),
                mode=mode, ok=bool(result.get("ok")), message_id=result.get("message_id"))
        except Exception:
            pass
        return result
    except Exception as error:
        return {"ok": False, "error": str(error)}


# ---------------------------------------------------------------------------
# Soul tools
# ---------------------------------------------------------------------------

def get_soul(soul_id="default"):
    """Read one soul profile by id."""
    try:
        from WinGent import souls as soul_store
        soul = soul_store.get_soul(str(soul_id or "default"))
        if not soul:
            return {"ok": False, "error": "Unknown soul"}
        return {"ok": True, "soul": soul}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def set_soul(soul_id):
    """Set the active soul profile used for agent runs."""
    try:
        from WinGent import souls as soul_store
        active = soul_store.set_active_soul(str(soul_id or "default"))
        try:
            from WinGent.utils import activity_log
            activity_log.log_event("souls", action="set_active", message="Active soul changed via MCP", soul_id=active)
        except Exception:
            pass
        return {"ok": True, "active": active}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def save_soul(soul_id, name, content):
    """Create or update a soul profile. Edit default to store an override."""
    try:
        from WinGent import souls as soul_store
        saved = soul_store.save_soul(str(soul_id or "").strip(), str(name or "").strip(), content)
        try:
            from WinGent.utils import activity_log
            activity_log.log_event("souls", action="save", message="Soul saved via MCP", soul_id=saved.get("id"))
        except Exception:
            pass
        return {"ok": True, "soul": saved}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def delete_soul(soul_id):
    """Delete a custom soul or remove the default soul override."""
    try:
        from WinGent import souls as soul_store
        result = soul_store.delete_soul(str(soul_id or "").strip())
        try:
            from WinGent.utils import activity_log
            activity_log.log_event("souls", action="delete", message="Soul deleted via MCP", soul_id=soul_id)
        except Exception:
            pass
        return {"ok": True, **result}
    except Exception as error:
        return {"ok": False, "error": str(error)}


# ---------------------------------------------------------------------------
# Skill tools
# ---------------------------------------------------------------------------

def _valid_skill_name(name):
    name = str(name or "").strip()
    if (not name or not name.lower().endswith(".md") or "/" in name or "\\" in name
            or name != os.path.basename(name) or name.startswith(".")):
        return None
    return name


def get_skill(name):
    """Read one skill markdown file (user override or shipped default)."""
    try:
        from WinGent import skills_dir, default_skills
        filename = _valid_skill_name(name)
        if not filename:
            return {"ok": False, "error": "Invalid skill name"}
        user_path = skills_dir() / filename
        if user_path.is_file():
            return {"ok": True, "name": filename, "content": user_path.read_text(encoding="utf-8", errors="replace")}
        defaults = default_skills()
        if filename in defaults:
            return {"ok": True, "name": filename, "content": defaults[filename], "default": True}
        return {"ok": False, "error": "Skill not found"}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def save_skill(name, content):
    """Create or update a skill markdown file in user data."""
    try:
        from WinGent import skills_dir, default_skills, removed_default_skills, set_default_skill_removed
        filename = _valid_skill_name(name)
        if not filename:
            return {"ok": False, "error": "Invalid skill name"}
        if not isinstance(content, str):
            return {"ok": False, "error": "content must be text"}
        folder = skills_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / filename
        tmp = folder / (filename + ".tmp")
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, path)
        try:
            if filename in removed_default_skills() or filename in default_skills():
                set_default_skill_removed(filename, False)
        except Exception:
            pass
        try:
            from WinGent.utils import activity_log
            activity_log.log_event("skills", action="save", message="Skill saved via MCP", name=filename)
        except Exception:
            pass
        return {"ok": True, "name": filename, "path": str(path), "bytes": len(content.encode("utf-8"))}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def delete_skill(name):
    """Delete a user skill, or hide a shipped default skill."""
    try:
        from WinGent import skills_dir, default_skills, set_default_skill_removed
        filename = _valid_skill_name(name)
        if not filename:
            return {"ok": False, "error": "Invalid skill name"}
        folder = skills_dir()
        path = folder / filename
        deleted = False
        hidden = False
        if path.is_file():
            path.unlink()
            deleted = True
        elif filename in default_skills():
            set_default_skill_removed(filename, True)
            hidden = True
        idx = folder / "skills.json"
        if idx.is_file():
            try:
                data = json.loads(idx.read_text(encoding="utf-8"))
                changed = False
                if isinstance(data, dict):
                    for mapping in data.values():
                        if isinstance(mapping, dict):
                            for key in [k for k, v in mapping.items() if v == filename]:
                                del mapping[key]
                                changed = True
                if changed:
                    tmp = folder / "skills.json.tmp"
                    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
                    os.replace(tmp, idx)
            except Exception:
                pass
        try:
            from WinGent.utils import activity_log
            activity_log.log_event("skills", action="delete", message="Skill deleted via MCP",
                                   name=filename, deleted=deleted, default_hidden=hidden)
        except Exception:
            pass
        return {"ok": True, "name": filename, "deleted": deleted, "default_hidden": hidden}
    except Exception as error:
        return {"ok": False, "error": str(error)}


# ---------------------------------------------------------------------------
# Chat history tools
# ---------------------------------------------------------------------------

def _conversation():
    from WinGent.agent_conversation import conversation
    return conversation


def list_chats(limit=20):
    """List saved WinGent chats (newest first, extension chats excluded)."""
    try:
        limit = max(1, min(int(limit or 20), 200))
        sessions = [c for c in _conversation().list_sessions() if c.get("agent_mode") != "extension"]
        return {"ok": True, "count": len(sessions[:limit]), "total": len(sessions), "chats": sessions[:limit]}
    except Exception as error:
        return {"ok": False, "error": str(error), "chats": []}


def get_chat(chat_id):
    """Read one saved chat session with its exchanges."""
    try:
        chat_id = str(chat_id or "").strip()
        if not chat_id:
            return {"ok": False, "error": "chat_id is required"}
        data = _conversation().get_session(chat_id)
        if not data:
            return {"ok": False, "error": "Chat not found"}
        return {"ok": True, "chat": data}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def delete_chat(chat_id):
    """Delete one saved chat session."""
    try:
        chat_id = str(chat_id or "").strip()
        if not chat_id:
            return {"ok": False, "error": "chat_id is required"}
        _conversation().delete_session(chat_id)
        try:
            from WinGent.utils import activity_log
            activity_log.log_event("chats", action="delete", message="Chat deleted via MCP", chat_id=chat_id)
        except Exception:
            pass
        return {"ok": True, "chat_id": chat_id}
    except Exception as error:
        return {"ok": False, "error": str(error)}


# ---------------------------------------------------------------------------
# Provider, API key, model, fallback, RAG, Vertex, permissions and app tools
# ---------------------------------------------------------------------------

def _service():
    from WinGent.ui import service as svc
    return svc


def api_key_status():
    """Which providers have an API key saved (keys are never returned)."""
    try:
        from WinGent.llm_provider import catalog as cat
        from WinGent.llm_provider import custom as custom_providers
        out = []
        for pid in cat.FIXED_ORDER:
            meta = cat.FIXED_PROVIDERS[pid]
            out.append({"provider": pid, "name": meta["name"], "custom": False,
                        "has_key": bool(cat.fixed_api_key(pid))})
        for cfg in custom_providers.load_providers():
            out.append({"provider": cfg.get("id"), "name": cfg.get("name") or cfg.get("id"),
                        "custom": True, "has_key": bool(custom_providers.api_key_for(cfg))})
        return {"ok": True, "providers": out}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def save_api_key(provider, api_key):
    """Save (or clear, with an empty key) a provider's API key into the .env."""
    try:
        svc = _service()
        provider = str(provider or "").strip()
        env_name = svc.key_names().get(provider)
        if not env_name:
            return {"ok": False, "error": "Unknown provider: " + provider}
        svc.set_env({env_name: str(api_key or "").strip()})
        return {"ok": True, "provider": provider, "has_key": bool(str(api_key or "").strip())}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def fetch_models(provider, refresh=True):
    """Fetch (live when refresh=True) models for one provider."""
    try:
        from WinGent.llm_provider import catalog as cat
        provider = str(provider or "").strip()
        if not provider:
            return {"ok": False, "error": "provider is required"}
        if refresh:
            try:
                cat.clear_cache()
                from WinGent.llm_provider import custom as custom_providers
                custom_providers.clear_model_cache()
            except Exception:
                pass
        result = dict(cat.fetch_models(provider, force=bool(refresh), timeout=12.0) or {})
        result["ok"] = not bool(result.get("error"))
        result["provider"] = provider
        return result
    except Exception as error:
        return {"ok": False, "error": str(error)}


def set_model_selection(provider, models):
    """Save which models show in the chat model picker for one provider."""
    try:
        from WinGent.llm_provider import catalog as cat
        from WinGent.llm_provider import custom as custom_providers
        provider = str(provider or "").strip()
        if not provider:
            return {"ok": False, "error": "provider is required"}
        ids = [str(m).strip() for m in (models or []) if str(m).strip()]
        selected = cat.set_selected(provider, ids)
        return {"ok": True, "provider": provider, "selected": selected}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def list_custom_providers():
    """List custom ("Other API") providers without their API keys."""
    try:
        from WinGent.llm_provider import custom as custom_providers
        return {"ok": True, "auto_fallback": custom_providers.auto_fallback_enabled(),
                "providers": [custom_providers.public_view(p) for p in custom_providers.load_providers()],
                "protocols": list(custom_providers.PROTOCOLS)}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def save_custom_provider(name, protocol="openai", base_url="", api_key="",
                         provider_id="", context_window=None, max_output=None,
                         thinking_effort="low"):
    """Create or update a custom ("Other API") provider. protocol: openai | anthropic | openai_responses."""
    try:
        from WinGent.llm_provider import custom as custom_providers
        data = {"name": name, "protocol": protocol, "base_url": base_url,
                "api_key": api_key or "", "thinking_effort": thinking_effort}
        if provider_id:
            data["id"] = provider_id
        if context_window is not None:
            data["context_window"] = context_window
        if max_output is not None:
            data["max_output"] = max_output
        saved = custom_providers.save_provider(data)
        return {"ok": True, "provider": saved}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def rename_custom_provider(provider_id, name):
    """Rename a custom ("Other API") provider."""
    try:
        from WinGent.llm_provider import custom as custom_providers
        saved = custom_providers.rename_provider(provider_id, name)
        return {"ok": True, "provider": saved}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def delete_custom_provider(provider_id):
    """Delete a custom ("Other API") provider and clear its key."""
    try:
        from WinGent.llm_provider import custom as custom_providers
        removed = custom_providers.delete_provider(provider_id)
        if not removed:
            return {"ok": False, "error": "Unknown provider"}
        return {"ok": True, "provider_id": provider_id}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def get_auto_fallback():
    """Whether a failed API call falls back to the next configured API."""
    try:
        from WinGent.llm_provider import custom as custom_providers
        return {"ok": True, "auto_fallback": custom_providers.auto_fallback_enabled()}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def set_auto_fallback(enabled=True):
    """Turn auto API fallback on or off."""
    try:
        from WinGent.llm_provider import custom as custom_providers
        value = custom_providers.set_auto_fallback(bool(enabled))
        return {"ok": True, "auto_fallback": value}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def get_thinking_levels(provider="", model=""):
    """Reasoning-effort levels available per model (or one provider/model)."""
    try:
        from WinGent.ui import service as svc
        out = []
        for p in svc.get_llm_providers():
            if provider and p.get("id") != provider:
                continue
            for m in p.get("models") or []:
                if model and m.get("id") != model:
                    continue
                out.append({"provider": p.get("id"), "model": m.get("id"),
                            "thinking": m.get("thinking") or []})
        return {"ok": True, "models": out}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def get_rag_settings():
    """Read RAG memory settings."""
    try:
        svc = _service()
        data = svc.read_settings().get("rag") or {}
        out = dict(svc._RAG_DEFAULTS)
        if isinstance(data, dict):
            out.update({k: data[k] for k in svc._RAG_DEFAULTS if k in data})
        return {"ok": True, **out}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def save_rag_settings(enabled=True, static_memory=True, chunk_size=800, chunk_overlap=120):
    """Save RAG memory settings (chunk_size 100-8000, chunk_overlap < chunk_size)."""
    try:
        svc = _service()
        out = {"enabled": bool(enabled), "static_memory": bool(static_memory)}
        for key, low, high, value in (("chunk_size", 100, 8000, chunk_size),
                                      ("chunk_overlap", 0, 2000, chunk_overlap)):
            val = int(float(value))
            if val < low or val > high:
                return {"ok": False, "error": f"{key} must be between {low} and {high}"}
            out[key] = val
        if out["chunk_overlap"] >= out["chunk_size"]:
            return {"ok": False, "error": "chunk_overlap must be smaller than chunk_size"}
        svc.write_settings({"rag": out})
        return {"ok": True, **out}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def get_vertex_config():
    """Read Vertex AI project id and location (.env)."""
    try:
        svc = _service()
        keys = svc.read_env()
        return {"ok": True, "project_id": keys.get("VERTEX_PROJECT_ID", ""),
                "location": keys.get("VERTEX_LOCATION", "") or "global"}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def save_vertex_config(project_id="", location="global"):
    """Save Vertex AI project id and location into .env."""
    try:
        svc = _service()
        svc.set_env({"VERTEX_PROJECT_ID": str(project_id or "").strip(),
                     "VERTEX_LOCATION": str(location or "global").strip()})
        return {"ok": True, "project_id": str(project_id or "").strip(),
                "location": str(location or "global").strip()}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def permissions_status():
    """Show system permission state (screen recording, accessibility, mic, etc.)."""
    try:
        svc = _service()
        fn = getattr(svc, "_permission_states", None)
        if fn is None:
            return {"ok": False, "error": "Permissions status is not available on this platform"}
        return {"ok": True, "permissions": fn()}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def request_permission(permission=""):
    """Ask the OS for a permission (optional permission key from permissions_status)."""
    try:
        svc = _service()
        fn = getattr(svc, "request_permission", None)
        if fn is None:
            return {"ok": False, "error": "Permission requests are not available on this platform"}
        return {"ok": True, "result": fn(permission or None)}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def reset_all_data(confirm=False):
    """Erase all keys and WinGent_data (chats, skills, souls overrides, settings). Needs confirm=True."""
    if confirm is not True:
        return {"ok": False, "error": "confirm=True is required to erase all app data"}
    try:
        import shutil
        svc = _service()
        from WinGent import data_root
        keep = set(svc.PROVIDER_KEY_MAP.values()) | set(svc.EXTRA_KEYS) | {
            "TELEGRAM_BOT_TOKEN", "VERTEX_PROJECT_ID", "VERTEX_LOCATION"}
        try:
            for name in list(svc.read_env().keys()):
                if name.endswith("_API_KEY"):
                    keep.add(name)
        except Exception:
            pass
        svc.set_env({name: "" for name in sorted(keep)})
        root = data_root()
        removed = []
        for child in list(root.iterdir()):
            try:
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
                removed.append(child.name)
            except Exception:
                pass
        return {"ok": True, "removed": removed}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def new_chat():
    """Stop the running agent and start a fresh chat in the app (old chat memory is not carried)."""
    try:
        svc = sys.modules.get("WinGent.ui.service")
        if svc is not None:
            try:
                if getattr(svc, "active_agent_stop_event", None):
                    svc.active_agent_stop_event.set()
            except Exception:
                pass
            try:
                svc._stop_run_recording(getattr(svc, "active_agent_session_id", None))
            except Exception:
                pass
            try:
                svc.active_agent_session_id = None
                svc._active_chat_session_id = None
            except Exception:
                pass
        return {"ok": True, "stopped": True}
    except Exception as error:
        return {"ok": False, "error": str(error)}


def paired_devices():
    """Show iOS / Android paired phones (no secrets)."""
    try:
        out = {}
        for name, mod in (("ios", "WinGent.ios_connector.session"),
                          ("android", "WinGent.android_connector.session")):
            try:
                import importlib
                session = importlib.import_module(mod)
                out[name] = session.paired_devices()
            except Exception as error:
                out[name] = {"error": str(error)}
        return {"ok": True, "devices": out}
    except Exception as error:
        return {"ok": False, "error": str(error)}

