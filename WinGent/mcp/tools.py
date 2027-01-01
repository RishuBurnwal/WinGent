"""WinGent MCP tool implementations.

Heavy imports (WinGent submodules, the Rust extension, PIL/mss/pyautogui) happen
lazily inside each function. Importing this module must never touch Rust stdout
before the MCP stdio transport has claimed fd 1 for its JSON-RPC wire.
"""

import io
import json
import os
import platform
import subprocess
import sys
import threading
import time
import uuid

from . import config as mcp_config
from .feature_tools import (
    _remote_state,
    remote_status, remote_start, remote_stop, remote_direct, remote_tailscale,
    remote_qr, remote_pairing, remote_session, remote_firewall_sync, remote_wake,
    remote_open_viewer,
    read_logs, clear_logs,
    telegram_status, telegram_remote_qr,
    get_soul, set_soul, save_soul, delete_soul,
    get_skill, save_skill, delete_skill,
    list_chats, get_chat, delete_chat,
    api_key_status, save_api_key, fetch_models, set_model_selection,
    list_custom_providers, save_custom_provider, rename_custom_provider,
    delete_custom_provider, get_auto_fallback, set_auto_fallback,
    get_thinking_levels, get_rag_settings, save_rag_settings,
    get_vertex_config, save_vertex_config, permissions_status,
    request_permission, reset_all_data, new_chat, paired_devices,
)

VERSION = "1.0.0"

_TASKS = {}
_TASKS_LOCK = threading.RLock()
_TASK_COUNTER = 0

_ALLOWED_ACTIONS = (
    "click", "double_click", "right_click", "move", "type", "write",
    "key", "hotkey", "scroll", "drag",
)


def _cfg():
    try:
        return mcp_config.load()
    except Exception:
        return dict(mcp_config._DEFAULTS)


# ---------------------------------------------------------------------------
# Introspection tools
# ---------------------------------------------------------------------------

def wingent_status():
    out = {
        "app": "WinGent",
        "version": VERSION,
        "os": platform.system(),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
    }
    providers = []
    try:
        from WinGent.llm_provider import catalog as cat
        from WinGent.llm_provider import custom as custom_providers
        for pid in cat.FIXED_ORDER:
            meta = cat.FIXED_PROVIDERS[pid]
            providers.append({
                "id": pid, "name": meta["name"], "custom": False,
                "has_key": bool(cat.fixed_api_key(pid)),
                "selected": cat.get_selected(pid),
            })
        for cfg in custom_providers.load_providers():
            providers.append({
                "id": cfg.get("id"), "name": cfg.get("name") or cfg.get("id"),
                "custom": True, "has_key": bool(custom_providers.api_key_for(cfg)),
                "selected": cat.get_selected(cfg.get("id")),
            })
    except Exception as error:
        out["provider_error"] = str(error)
    out["providers"] = providers

    agent_screen = {"running": False}
    try:
        if platform.system() == "Windows":
            from WinGent.agent_screen.windows.service import running
            one = running()
        elif platform.system() == "Darwin":
            from WinGent.agent_screen.mac.service import running
            one = running()
        else:
            from WinGent.agent_screen.linux.service import running
            one = running()
        if one is not None:
            agent_screen = {"running": True, "apps": one.opened() if hasattr(one, "opened") else []}
    except Exception:
        pass
    out["agent_screen"] = agent_screen

    cfg = _cfg()
    out["mcp"] = {
        "enabled": bool(cfg.get("enabled")),
        "port": cfg.get("port"),
        "allow_full_control": bool(cfg.get("allow_full_control")),
        "allow_shell": bool(cfg.get("allow_shell")),
    }
    remote = {"enabled": False}
    try:
        from WinGent.remote import server as remote_server
        remote = _remote_state(remote_server.status_snapshot())
    except Exception as error:
        remote = {"enabled": False, "detail": str(error)}
    out["remote"] = remote

    with _TASKS_LOCK:
        out["tasks"] = [_public_task(info) for info in _TASKS.values()]
    return out


def wingent_list_models():
    try:
        from WinGent.llm_provider import catalog as cat
        overview = cat.models_overview(force=False, timeout=6.0)
        providers = []
        for entry in overview:
            providers.append({
                "id": entry.get("id"),
                "name": entry.get("name"),
                "custom_provider": bool(entry.get("custom")),
                "has_key": bool(entry.get("has_key")),
                "selected": entry.get("selected"),
                "source": entry.get("source"),
                "error": entry.get("error") or "",
                "models": entry.get("models") or [],
            })
        return {"providers": providers}
    except Exception as error:
        return {"providers": [], "error": str(error)}


def wingent_list_souls():
    try:
        from WinGent import souls as soul_store
        return {"active": soul_store.active_soul_id(), "souls": soul_store.list_souls()}
    except Exception as error:
        return {"active": None, "souls": [], "error": str(error)}


def wingent_list_skills():
    try:
        from WinGent import default_skills, skills_dir, skills_platform
        plat = skills_platform()
        defaults = sorted(k for k in (default_skills() or {}) if k.endswith(".md"))
        user = []
        try:
            for entry in sorted(skills_dir().iterdir()):
                if entry.is_file() and entry.suffix.lower() == ".md":
                    user.append(entry.name)
        except Exception:
            pass
        return {"platform": plat, "default": defaults, "user": user}
    except Exception as error:
        return {"default": [], "user": [], "error": str(error)}


# ---------------------------------------------------------------------------
# Screen capture / UI scan
# ---------------------------------------------------------------------------

def _active_window_title():
    if platform.system() != "Windows":
        return ""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value
    except Exception:
        return ""


def _agent_screen_service():
    try:
        if platform.system() == "Windows":
            from WinGent.agent_screen.windows.service import running
        elif platform.system() == "Darwin":
            from WinGent.agent_screen.mac.service import running
        else:
            from WinGent.agent_screen.linux.service import running
        return running()
    except Exception:
        return None


def _desktop_image():
    from PIL import ImageGrab
    return ImageGrab.grab(all_screens=True).convert("RGB")


def _png_bytes(image):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def screenshot(target="agent_screen"):
    """Return (metadata dict, PNG bytes) for the Agent screen or the desktop."""
    target = str(target or "agent_screen").strip().lower()
    meta = {"requested_target": target}
    image = None
    if target == "desktop":
        image = _desktop_image()
        meta.update({"target": "desktop"})
    else:
        agent = _agent_screen_service()
        if agent is not None:
            image = agent.shot()
            meta.update({"target": "agent_screen"})
        else:
            image = _desktop_image()
            meta.update({
                "target": "desktop_fallback",
                "note": "The Agent screen is not running; captured the desktop instead.",
            })
    png = _png_bytes(image)
    meta.update({
        "width": image.width,
        "height": image.height,
        "active_window": _active_window_title(),
        "format": "png",
        "bytes": len(png),
    })
    return meta, png


def _visible_windows(limit=80):
    if platform.system() != "Windows":
        return []
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        windows = []
        proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

        def _visit(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title:
                return True
            cls = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(hwnd, cls, 128)
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            windows.append({
                "title": title,
                "class": cls.value,
                "rect": [rect.left, rect.top, rect.right, rect.bottom],
                "pid": int(pid.value),
            })
            return len(windows) < limit

        user32.EnumWindows(proc_type(_visit), 0)
        return windows
    except Exception:
        return []


def scan_ui(target="agent_screen"):
    """Screenshot + visible top-level elements (window title, class, rect, pid)."""
    meta, png = screenshot(target)
    windows = _visible_windows()
    meta["element_kind"] = "top_level_windows"
    meta["elements"] = windows
    meta["element_count"] = len(windows)
    return meta, png


# ---------------------------------------------------------------------------
# Input actions
# ---------------------------------------------------------------------------

def computer_action(action, id=None, text=None, hotkey=None, direction=None,
                    clicks=1, target="agent_screen"):
    action = str(action or "").strip().lower()
    if action not in _ALLOWED_ACTIONS:
        raise ValueError("action must be one of: " + ", ".join(_ALLOWED_ACTIONS))
    target = str(target or "agent_screen").strip().lower()
    cfg = _cfg()
    using_desktop = target == "desktop"
    if not using_desktop:
        agent = _agent_screen_service()
        if agent is None:
            if not cfg.get("allow_full_control"):
                return {
                    "ok": False, "target": "agent_screen",
                    "error": "The Agent screen is not running. Start a run on the Agent screen, or enable 'Allow full desktop control via MCP' in Settings -> MCP Server.",
                }
            using_desktop = True
    elif not cfg.get("allow_full_control"):
        return {
            "ok": False, "target": "desktop",
            "error": "Full desktop control is disabled. Enable 'Allow full desktop control via MCP' in Settings -> MCP Server first.",
        }
    try:
        import pyautogui
    except Exception as error:
        return {"ok": False, "error": f"pyautogui is not available: {error}"}
    pyautogui.FAILSAFE = True
    x = y = None
    if id is not None and str(id).strip():
        parts = str(id).replace(" ", "").split(",")
        if len(parts) != 2:
            raise ValueError("id must be 'x,y' pixel coordinates")
        x, y = int(float(parts[0])), int(float(parts[1]))
    try:
        if action in ("click", "double_click", "right_click"):
            if action == "click" and x is None:
                pyautogui.click(clicks=max(1, int(clicks)), interval=0.05)
            else:
                pyautogui.click(x=x, y=y, clicks=2 if action == "double_click" else max(1, int(clicks)),
                                interval=0.05, button="right" if action == "right_click" else "left")
        elif action == "move":
            if x is None:
                raise ValueError("move needs id='x,y'")
            pyautogui.moveTo(x, y, duration=0.1)
        elif action in ("type", "write"):
            pyautogui.write(str(text or ""), interval=0.01)
        elif action == "key":
            if not text:
                raise ValueError("key needs text (e.g. 'enter')")
            pyautogui.press(str(text))
        elif action == "hotkey":
            raw = str(hotkey or text or "")
            parts = [p.strip() for p in raw.replace("+", " ").split() if p.strip()]
            if not parts:
                raise ValueError("hotkey needs hotkey='ctrl+c'")
            pyautogui.hotkey(*parts)
        elif action == "scroll":
            direction = str(direction or "down").lower()
            amount = max(1, int(clicks)) * (-1 if direction in ("down", "right") else 1)
            if x is not None:
                pyautogui.scroll(amount, x=x, y=y)
            else:
                pyautogui.scroll(amount)
        elif action == "drag":
            if x is None or not text or "," not in str(text):
                raise ValueError("drag needs id='x1,y1' and text='x2,y2'")
            tx, ty = [int(float(v)) for v in str(text).split(",", 1)]
            pyautogui.moveTo(x, y)
            pyautogui.dragTo(tx, ty, duration=0.2, button="left")
    except ValueError:
        raise
    except Exception as error:
        return {"ok": False, "error": str(error)}
    return {"ok": True, "action": action, "target": "desktop" if using_desktop else "agent_screen"}


def shell(command, folder=None, target="local"):
    cfg = _cfg()
    if not cfg.get("allow_shell", True):
        return {"ok": False, "error": "Shell execution is disabled in Settings -> MCP Server."}
    command = str(command or "").strip()
    if not command:
        raise ValueError("command is required")
    cwd = folder or os.getcwd()
    target = str(target or "local").strip().lower()
    if target == "agent_screen":
        agent = _agent_screen_service()
        if agent is not None and hasattr(agent, "run"):
            try:
                result = agent.run(command, cwd)
                return {"ok": bool(result.get("success")), "target": "agent_screen", **result}
            except Exception as error:
                return {"ok": False, "target": "agent_screen", "error": str(error)}
    try:
        argv = (["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command]
                if os.name == "nt" else ["/bin/sh", "-c", command])
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=120)
        return {
            "ok": proc.returncode == 0,
            "target": "local",
            "returncode": proc.returncode,
            "stdout": (proc.stdout or "")[-20000:],
            "stderr": (proc.stderr or "")[-4000:],
        }
    except Exception as error:
        return {"ok": False, "target": "local", "error": str(error)}


# ---------------------------------------------------------------------------
# Agent runs (shared concurrency lock with the app when loaded in its process)
# ---------------------------------------------------------------------------

def _ui_busy():
    service = sys.modules.get("WinGent.ui.service")
    thread = getattr(service, "_run_thread", None) if service is not None else None
    return bool(thread is not None and thread.is_alive())


def _default_provider_model(provider=None, model=None):
    try:
        from WinGent.llm_provider import catalog as cat
        from WinGent.llm_provider import custom as custom_providers
    except Exception as error:
        return None, None, f"WinGent providers unavailable: {error}"
    candidates = []
    for pid in cat.FIXED_ORDER:
        if cat.fixed_api_key(pid):
            candidates.append(pid)
    try:
        for cfg in custom_providers.load_providers():
            if custom_providers.api_key_for(cfg):
                candidates.append(cfg["id"])
    except Exception:
        pass
    pid = str(provider).strip() if provider else (candidates[0] if candidates else None)
    if not pid:
        return None, None, "No API key is configured. Add one in WinGent Settings -> AI Agents."
    mid = str(model).strip() if model else None
    if not mid:
        selected = cat.get_selected(pid)
        if selected:
            mid = selected[0]
    if not mid:
        try:
            models = cat.fetch_models(pid, timeout=8.0).get("models") or []
            if models:
                mid = models[0]["id"]
        except Exception:
            models = []
    if not mid:
        return pid, None, f"No model is available for provider '{pid}'. Fetch models in Settings."
    return pid, mid, None


def _public_task(info):
    return {
        "id": info.get("id"),
        "status": info.get("status"),
        "task": info.get("task"),
        "provider": info.get("provider"),
        "model": info.get("model"),
        "mode": info.get("mode"),
        "started": info.get("started"),
        "finished": info.get("finished"),
        "error": info.get("error"),
        "result": info.get("result"),
    }


def run_agent(task, mode="computer", sub_mode="thispc", control="agent_screen",
              headless=False, provider=None, model=None, wait=False):
    task = str(task or "").strip()
    if not task:
        raise ValueError("task is required")
    if _ui_busy():
        return {"status": "busy", "error": "WinGent is busy with another task in the app."}
    global _TASK_COUNTER
    with _TASKS_LOCK:
        for info in _TASKS.values():
            if info.get("status") == "running":
                return {"status": "busy", "error": f"Another MCP agent task is running ({info['id']})."}
        pid, mid, error = _default_provider_model(provider, model)
        if error:
            return {"status": "error", "error": error}
        _TASK_COUNTER += 1
        task_id = f"task-{_TASK_COUNTER}-{uuid.uuid4().hex[:6]}"
        info = {
            "id": task_id, "status": "running", "task": task,
            "provider": pid, "model": mid, "mode": mode, "control": control,
            "sub_mode": sub_mode,
            "started": time.time(), "finished": None, "result": None, "error": None,
        }
        _TASKS[task_id] = info

    def _work():
        try:
            from WinGent.agent_launcher import run_agent as launcher_run
            raw_mode = str(mode or "computer").strip().lower()
            mode_arg = {
                "computer": "computer use", "computer use": "computer use",
                "browser": "browser", "coder": "coder",
                "ios": "mobile use, ios", "mobile_ios": "mobile use, ios",
                "android": "mobile use, android", "mobile_android": "mobile use, android",
            }.get(raw_mode, "computer use")
            kwargs = {}
            if mode_arg == "browser" and headless:
                kwargs["headless"] = True
            result = launcher_run(task=task, provider=pid, model=mid, mode=mode_arg, **kwargs)
            info.update({"status": "done", "result": result, "finished": time.time()})
        except Exception as error:
            info.update({"status": "error", "error": str(error), "finished": time.time()})

    thread = threading.Thread(target=_work, name=f"wingent-mcp-{task_id}", daemon=True)
    thread.start()
    if wait:
        thread.join(timeout=600)
    return get_task(task_id)


def get_task(task_id):
    task_id = str(task_id or "").strip()
    with _TASKS_LOCK:
        info = _TASKS.get(task_id)
        if info is None:
            for candidate in _TASKS.values():
                if candidate.get("id") == task_id:
                    info = candidate
                    break
        if info is None:
            return {"status": "not_found", "id": task_id}
        return _public_task(info)


def stop_agent():
    stop_requested = False
    service = sys.modules.get("WinGent.ui.service")
    if service is not None:
        event = getattr(service, "active_agent_stop_event", None)
        if event is not None:
            try:
                event.set()
                stop_requested = True
            except Exception:
                pass
    with _TASKS_LOCK:
        running = [info["id"] for info in _TASKS.values() if info.get("status") == "running"]
    return {
        "ok": True,
        "app_run_stop_requested": stop_requested,
        "running_tasks": running,
        "note": "A running agent finishes its current step before stopping.",
    }


def list_services(query="", limit=100):
    """Inspect Windows services installed on this PC."""
    try:
        from WinGent.remote import system_ops
        result = system_ops.list_services(query=query, limit=limit)
    except Exception as error:
        return {"ok": False, "services": [], "error": str(error)}
    try:
        from WinGent.utils import activity_log
        activity_log.log_event("system", action="list_services",
                               message="Inspected Windows services",
                               query=query, count=result.get("count", 0),
                               ok=bool(result.get("ok")))
    except Exception:
        pass
    return result


def start_service(name):
    """Start a Windows service, or turn Tailscale back on when name is Tailscale."""
    name = str(name or "").strip()
    if not name:
        return {"ok": False, "error": "Service name is required."}
    try:
        from WinGent.remote import system_ops
        if name.lower() == "tailscale":
            result = system_ops.start_tailscale()
            if result.get("ok"):
                try:
                    from WinGent.remote import config as remote_config
                    from WinGent.remote.server import get_service
                    if remote_config.load().get("tailscale_enabled"):
                        get_service().set_tailscale(True)
                except Exception:
                    pass
        else:
            result = system_ops.start_service(name)
    except Exception as error:
        return {"ok": False, "error": str(error), "service": name}
    try:
        from WinGent.utils import activity_log
        activity_log.log_event("system", action="start_service",
                               message=("Started service " + name) if result.get("ok") else (result.get("error") or ("Could not start " + name)),
                               service=name, ok=bool(result.get("ok")))
    except Exception:
        pass
    return result
