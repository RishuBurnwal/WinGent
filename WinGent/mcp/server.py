"""WinGent MCP server — dual mode.

1. Standalone stdio (`python wingent.py --mcp`): MCP JSON-RPC over stdin/stdout.
   The MCP SDK's stdio transport claims fd 0/1 for the wire: it duplicates the
   real stdout pipe for JSON-RPC, points fd 1 at stderr and rebinds the Windows
   std output handle, so Rust `println!` and Python `print` never corrupt
   frames. WinGent modules load lazily inside tool calls (after the claim).
2. Managed in-app Streamable HTTP (`MCPServerManager`): Starlette + uvicorn on
   127.0.0.1:<port>/mcp (default 27322) with Bearer token auth and a loopback
   Host guard, started/stopped live by the sidebar toggle and Settings pane.
"""

import asyncio
import base64
import hmac
import json
import socket
import sys
import threading
import time

from . import config as mcp_config
from . import tools


def _text(data):
    from mcp.types import TextContent
    return [TextContent(type="text", text=json.dumps(data, ensure_ascii=False, indent=2, default=str))]


def _image(data):
    from mcp.types import ImageContent
    return ImageContent(type="image", data=base64.b64encode(data).decode("ascii"), mimeType="image/png")


def build_server():
    from mcp.server.mcpserver import MCPServer

    server = MCPServer(
        name="wingent",
        title="WinGent",
        version=tools.VERSION,
        instructions=(
            "WinGent is a Windows agent desktop app. Use wingent_status to inspect "
            "the environment, wingent_screenshot / wingent_scan_ui to observe the "
            "Agent screen or desktop, wingent_computer_action and wingent_shell to "
            "act, wingent_remote_start / wingent_remote_stop / wingent_remote_status "
            "and other wingent_remote_* tools for Remote Control, wingent_read_logs / "
            "wingent_clear_logs for activity logs, wingent_list_services / "
            "wingent_start_service for Windows services (including Tailscale), "
            "wingent_list_souls / wingent_list_skills / wingent_list_chats for profile "
            "data, wingent_run_agent for full autonomous tasks, wingent_api_key_status / "
            "wingent_save_api_key / wingent_fetch_models / wingent_set_model_selection / "
            "wingent_list_custom_providers for model and provider settings, and "
            "wingent_get_thinking_levels for reasoning effort. "
            "Desktop control requires allow_full_control in Settings -> MCP Server."
        ),
    )

    @server.tool(
        name="wingent_status",
        description="Show WinGent status: version, OS, configured providers, Agent screen state, MCP and Remote Control state, running tasks.",
    )
    def _tool_status():
        return _text(tools.wingent_status())

    @server.tool(
        name="wingent_list_models",
        description="List every WinGent provider (fixed + Other API) with its live/custom models and saved selection.",
    )
    def _tool_list_models():
        return _text(tools.wingent_list_models())

    @server.tool(
        name="wingent_list_souls",
        description="List WinGent soul profiles and the active soul id.",
    )
    def _tool_list_souls():
        return _text(tools.wingent_list_souls())

    @server.tool(
        name="wingent_list_skills",
        description="List WinGent skills: shipped defaults and user-added skill files.",
    )
    def _tool_list_skills():
        return _text(tools.wingent_list_skills())

    @server.tool(
        name="wingent_screenshot",
        description="Capture the Agent screen (default) or the desktop as a PNG image plus metadata (width, height, active_window).",
    )
    def _tool_screenshot(target: str = "agent_screen"):
        meta, png = tools.screenshot(target)
        return _text(meta) + [_image(png)]

    @server.tool(
        name="wingent_scan_ui",
        description="Capture the screen and list visible top-level UI elements (window title, class, rect, pid).",
    )
    def _tool_scan_ui(target: str = "agent_screen"):
        meta, png = tools.scan_ui(target)
        return _text(meta) + [_image(png)]

    @server.tool(
        name="wingent_computer_action",
        description=(
            "Send one mouse/keyboard action. action: click | double_click | right_click | move | "
            "type | key | hotkey | scroll | drag. id is 'x,y' pixels, text is typed text or key name, "
            "hotkey is like 'ctrl+c'. target 'desktop' needs allow_full_control."
        ),
    )
    def _tool_action(action: str, id: str | None = None, text: str | None = None,
                     hotkey: str | None = None, direction: str | None = None,
                     clicks: int = 1, target: str = "agent_screen"):
        return _text(tools.computer_action(action=action, id=id, text=text, hotkey=hotkey,
                                            direction=direction, clicks=clicks, target=target))

    @server.tool(
        name="wingent_shell",
        description="Run a PowerShell command locally (or on the Agent screen when target='agent_screen' and it is running). Needs allow_shell.",
    )
    def _tool_shell(command: str, folder: str | None = None, target: str = "local"):
        return _text(tools.shell(command=command, folder=folder, target=target))

    @server.tool(
        name="wingent_run_agent",
        description=(
            "Start a WinGent autonomous agent task. mode: computer | browser | coder | ios | android. "
            "control: agent_screen or full. wait=True blocks up to 600 s and returns the result."
        ),
    )
    def _tool_run_agent(task: str, mode: str = "computer", sub_mode: str = "thispc",
                        control: str = "agent_screen", headless: bool = False,
                        provider: str | None = None, model: str | None = None,
                        wait: bool = False):
        return _text(tools.run_agent(task=task, mode=mode, sub_mode=sub_mode, control=control,
                                     headless=headless, provider=provider, model=model, wait=wait))

    @server.tool(
        name="wingent_get_task",
        description="Get the status and result of an MCP agent task started with wingent_run_agent.",
    )
    def _tool_get_task(task_id: str):
        return _text(tools.get_task(task_id))

    @server.tool(
        name="wingent_stop_agent",
        description="Request the running WinGent agent run to stop.",
    )
    def _tool_stop_agent():
        return _text(tools.stop_agent())

    @server.tool(
        name="wingent_list_services",
        description="Inspect Windows services (name, display name, running state). Optional query filters by name.",
    )
    def _tool_list_services(query: str = "", limit: int = 100):
        return _text(tools.list_services(query=query, limit=limit))

    @server.tool(
        name="wingent_start_service",
        description=(
            "Start a Windows service by name and verify it reaches Running. "
            "Name 'Tailscale' also runs 'tailscale up' and re-enables Remote Control Tailscale serve when configured. "
            "Some services need WinGent/PowerShell to run as administrator."
        ),
    )
    def _tool_start_service(name: str):
        return _text(tools.start_service(name=name))

    # ------------------------------------------------------------------
    # Remote Control tools
    # ------------------------------------------------------------------

    @server.tool(
        name="wingent_remote_status",
        description="Show Remote Control state: host, Direct Network URL/code, Tailscale serve, sessions, trusted devices, firewall.",
    )
    def _tool_remote_status():
        return _text(tools.remote_status())

    @server.tool(
        name="wingent_remote_start",
        description=(
            "Start Remote Control: enables Remote Host and Direct Network (default), optionally enables Tailscale serve "
            "and rotates the access code. Returns share URL, access code and host key. Call wingent_remote_qr for a QR image."
        ),
    )
    def _tool_remote_start(direct: bool = True, tailscale: bool = False,
                           rotate_code: bool = False, port: int | None = None):
        return _text(tools.remote_start(direct=direct, tailscale=tailscale,
                                        rotate_code=rotate_code, port=port))

    @server.tool(
        name="wingent_remote_stop",
        description="Stop Remote Control: turn Remote Host off and stop Direct and Tailscale listeners.",
    )
    def _tool_remote_stop():
        return _text(tools.remote_stop())

    @server.tool(
        name="wingent_remote_direct",
        description=(
            "Turn Direct Network on or off. Optionally set the port and rotate the access code. "
            "Enabling it also turns Remote Host on when needed."
        ),
    )
    def _tool_remote_direct(enabled: bool = True, port: int | None = None, rotate_code: bool = False):
        return _text(tools.remote_direct(enabled=enabled, port=port, rotate_code=rotate_code))

    @server.tool(
        name="wingent_remote_tailscale",
        description=(
            "Turn Tailscale serve for Remote Control on or off. Enabling it also turns Remote Host on when needed. "
            "Requires Tailscale installed and logged in."
        ),
    )
    def _tool_remote_tailscale(enabled: bool = True):
        return _text(tools.remote_tailscale(enabled=enabled))

    @server.tool(
        name="wingent_remote_qr",
        description="Return the Remote Access QR code as a PNG image plus its share URL, access code and host key.",
    )
    def _tool_remote_qr(scale: int = 6, border: int = 4):
        meta, png = tools.remote_qr(scale=scale, border=border)
        return _text(meta) + ([_image(png)] if png else [])

    @server.tool(
        name="wingent_remote_pairing",
        description=(
            "List pending Remote pairing requests, or decide one. action: pending | approve_once | approve_trust | deny. "
            "request_id is required for a decision."
        ),
    )
    def _tool_remote_pairing(action: str = "pending", request_id: str = ""):
        return _text(tools.remote_pairing(action=action, request_id=request_id))

    @server.tool(
        name="wingent_remote_session",
        description=(
            "List Remote sessions/trusted devices, disconnect a session, or revoke a trusted device. "
            "action: list | disconnect | revoke_device. id is required for disconnect/revoke_device."
        ),
    )
    def _tool_remote_session(action: str = "list", id: str = ""):
        return _text(tools.remote_session(action=action, id=id))

    @server.tool(
        name="wingent_remote_firewall_sync",
        description="Sync Windows Firewall rules for the Direct Network port.",
    )
    def _tool_remote_firewall_sync():
        return _text(tools.remote_firewall_sync())

    @server.tool(
        name="wingent_remote_wake",
        description="Send a Wake-on-LAN magic packet to a MAC address.",
    )
    def _tool_remote_wake(mac: str):
        return _text(tools.remote_wake(mac=mac))

    @server.tool(
        name="wingent_remote_open_viewer",
        description="Open the Remote viewer URL in the default browser.",
    )
    def _tool_remote_open_viewer():
        return _text(tools.remote_open_viewer())

    # ------------------------------------------------------------------
    # Activity log tools
    # ------------------------------------------------------------------

    @server.tool(
        name="wingent_read_logs",
        description="Read the newest activity log events (oldest first). Optional kind filter, for example system, remote, action_start, task.",
    )
    def _tool_read_logs(limit: int = 100, kind: str | None = None):
        return _text(tools.read_logs(limit=limit, kind=kind))

    @server.tool(
        name="wingent_clear_logs",
        description="Clear all stored activity log events.",
    )
    def _tool_clear_logs():
        return _text(tools.clear_logs())

    # ------------------------------------------------------------------
    # Telegram tools
    # ------------------------------------------------------------------

    @server.tool(
        name="wingent_telegram_status",
        description="Show Telegram connection state: connected, paired, bot username (never returns the token).",
    )
    def _tool_telegram_status():
        return _text(tools.telegram_status())

    @server.tool(
        name="wingent_telegram_remote_qr",
        description=(
            "Send the Remote Access QR message to the paired Telegram owner chat. mode: show | refresh | rotate. "
            "In rotate mode it also changes the access code."
        ),
    )
    def _tool_telegram_remote_qr(mode: str = "show"):
        return _text(tools.telegram_remote_qr(mode=mode))

    # ------------------------------------------------------------------
    # Soul / skill / chat tools
    # ------------------------------------------------------------------

    @server.tool(
        name="wingent_get_soul",
        description="Read one soul profile by id (default reads the built-in Default Soul).",
    )
    def _tool_get_soul(soul_id: str = "default"):
        return _text(tools.get_soul(soul_id=soul_id))

    @server.tool(
        name="wingent_set_soul",
        description="Set the active soul profile used for agent runs.",
    )
    def _tool_set_soul(soul_id: str):
        return _text(tools.set_soul(soul_id=soul_id))

    @server.tool(
        name="wingent_save_soul",
        description="Create or update a soul profile. Use soul_id 'default' to save an override of the Default Soul.",
    )
    def _tool_save_soul(soul_id: str, name: str, content: str):
        return _text(tools.save_soul(soul_id=soul_id, name=name, content=content))

    @server.tool(
        name="wingent_delete_soul",
        description="Delete a custom soul, or remove the Default Soul override when soul_id is 'default'.",
    )
    def _tool_delete_soul(soul_id: str):
        return _text(tools.delete_soul(soul_id=soul_id))

    @server.tool(
        name="wingent_get_skill",
        description="Read one skill markdown file (user override or shipped default).",
    )
    def _tool_get_skill(name: str):
        return _text(tools.get_skill(name=name))

    @server.tool(
        name="wingent_save_skill",
        description="Create or update a skill markdown file in the user's skills folder.",
    )
    def _tool_save_skill(name: str, content: str):
        return _text(tools.save_skill(name=name, content=content))

    @server.tool(
        name="wingent_delete_skill",
        description="Delete a user skill, or hide a shipped default skill.",
    )
    def _tool_delete_skill(name: str):
        return _text(tools.delete_skill(name=name))

    @server.tool(
        name="wingent_list_chats",
        description="List saved WinGent chats, newest first (extension chats excluded).",
    )
    def _tool_list_chats(limit: int = 20):
        return _text(tools.list_chats(limit=limit))

    @server.tool(
        name="wingent_get_chat",
        description="Read one saved chat session with its exchanges.",
    )
    def _tool_get_chat(chat_id: str):
        return _text(tools.get_chat(chat_id=chat_id))

    @server.tool(
        name="wingent_delete_chat",
        description="Delete one saved chat session by id. Also stops its run so the old task memory is not reused.",
    )
    def _tool_delete_chat(chat_id: str):
        return _text(tools.delete_chat(chat_id=chat_id))

    # ------------------------------------------------------------------
    # Providers, API keys, models, fallback, thinking, RAG, Vertex, app
    # ------------------------------------------------------------------

    @server.tool(
        name="wingent_api_key_status",
        description="List providers (fixed + Other API) and whether each has an API key saved. Keys are never returned.",
    )
    def _tool_api_key_status():
        return _text(tools.api_key_status())

    @server.tool(
        name="wingent_save_api_key",
        description="Save a provider's API key (fixed provider id or Other API id). Send an empty api_key to clear it.",
    )
    def _tool_save_api_key(provider: str, api_key: str):
        return _text(tools.save_api_key(provider=provider, api_key=api_key))

    @server.tool(
        name="wingent_fetch_models",
        description="Fetch the live model list for one provider (refreshes the cache).",
    )
    def _tool_fetch_models(provider: str, refresh: bool = True):
        return _text(tools.fetch_models(provider=provider, refresh=refresh))

    @server.tool(
        name="wingent_set_model_selection",
        description="Save which models show in the chat model picker for one provider. Empty list clears the selection (all models show).",
    )
    def _tool_set_model_selection(provider: str, models: list[str]):
        return _text(tools.set_model_selection(provider=provider, models=models))

    @server.tool(
        name="wingent_list_custom_providers",
        description="List custom (Other API) providers without their API keys, plus auto fallback state.",
    )
    def _tool_list_custom_providers():
        return _text(tools.list_custom_providers())

    @server.tool(
        name="wingent_save_custom_provider",
        description="Create or update a custom (Other API) provider. protocol: openai | anthropic | openai_responses. Pass provider_id to update an existing one.",
    )
    def _tool_save_custom_provider(name: str, protocol: str = "openai", base_url: str = "",
                                   api_key: str = "", provider_id: str = "",
                                   context_window: int | None = None, max_output: int | None = None,
                                   thinking_effort: str = "low"):
        return _text(tools.save_custom_provider(name=name, protocol=protocol, base_url=base_url,
                                                api_key=api_key, provider_id=provider_id,
                                                context_window=context_window, max_output=max_output,
                                                thinking_effort=thinking_effort))

    @server.tool(
        name="wingent_rename_custom_provider",
        description="Rename a custom (Other API) provider.",
    )
    def _tool_rename_custom_provider(provider_id: str, name: str):
        return _text(tools.rename_custom_provider(provider_id=provider_id, name=name))

    @server.tool(
        name="wingent_delete_custom_provider",
        description="Delete a custom (Other API) provider and clear its key.",
    )
    def _tool_delete_custom_provider(provider_id: str):
        return _text(tools.delete_custom_provider(provider_id=provider_id))

    @server.tool(
        name="wingent_get_auto_fallback",
        description="Show whether a failed API call falls back to the next configured API.",
    )
    def _tool_get_auto_fallback():
        return _text(tools.get_auto_fallback())

    @server.tool(
        name="wingent_set_auto_fallback",
        description="Turn auto API fallback on or off.",
    )
    def _tool_set_auto_fallback(enabled: bool = True):
        return _text(tools.set_auto_fallback(enabled=enabled))

    @server.tool(
        name="wingent_get_thinking_levels",
        description="Show reasoning-effort (Thinking) levels for provider models. Optional provider and model filters.",
    )
    def _tool_get_thinking_levels(provider: str = "", model: str = ""):
        return _text(tools.get_thinking_levels(provider=provider, model=model))

    @server.tool(
        name="wingent_get_rag_settings",
        description="Read RAG memory settings.",
    )
    def _tool_get_rag_settings():
        return _text(tools.get_rag_settings())

    @server.tool(
        name="wingent_save_rag_settings",
        description="Save RAG memory settings: enabled, static_memory, chunk_size (100-8000), chunk_overlap (< chunk_size).",
    )
    def _tool_save_rag_settings(enabled: bool = True, static_memory: bool = True,
                                chunk_size: int = 800, chunk_overlap: int = 120):
        return _text(tools.save_rag_settings(enabled=enabled, static_memory=static_memory,
                                             chunk_size=chunk_size, chunk_overlap=chunk_overlap))

    @server.tool(
        name="wingent_get_vertex_config",
        description="Read Vertex AI project id and location.",
    )
    def _tool_get_vertex_config():
        return _text(tools.get_vertex_config())

    @server.tool(
        name="wingent_save_vertex_config",
        description="Save Vertex AI project id and location.",
    )
    def _tool_save_vertex_config(project_id: str = "", location: str = "global"):
        return _text(tools.save_vertex_config(project_id=project_id, location=location))

    @server.tool(
        name="wingent_permissions_status",
        description="Show OS permission (screen recording, accessibility, etc.) state.",
    )
    def _tool_permissions_status():
        return _text(tools.permissions_status())

    @server.tool(
        name="wingent_request_permission",
        description="Ask the OS for a permission by key (see wingent_permissions_status).",
    )
    def _tool_request_permission(permission: str = ""):
        return _text(tools.request_permission(permission=permission))

    @server.tool(
        name="wingent_reset_all_data",
        description="Erase all saved API keys and WinGent_data (chats, skills, souls overrides, custom providers, settings). Needs confirm=true.",
    )
    def _tool_reset_all_data(confirm: bool = False):
        return _text(tools.reset_all_data(confirm=confirm))

    @server.tool(
        name="wingent_new_chat",
        description="Stop the running agent and start a fresh chat in the app; the old chat's memory is not carried over.",
    )
    def _tool_new_chat():
        return _text(tools.new_chat())

    @server.tool(
        name="wingent_paired_devices",
        description="List paired iPhone / Android devices (no secrets).",
    )
    def _tool_paired_devices():
        return _text(tools.paired_devices())

    return server


# ---------------------------------------------------------------------------
# HTTP server manager (in-app Streamable HTTP on loopback)
# ---------------------------------------------------------------------------

async def _http_reply(send, status, body):
    payload = body.encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(payload)).encode("ascii")),
        ],
    })
    await send({"type": "http.response.body", "body": payload})


def _guarded_app(app, host, port, token):
    allowed_hosts = {
        f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}",
        "127.0.0.1", "localhost",
    }
    expected_auth = f"Bearer {token}"

    async def guarded(scope, receive, send):
        if scope["type"] == "lifespan":
            await app(scope, receive, send)
            return
        if scope["type"] != "http":
            return
        headers = {}
        for raw_key, raw_value in scope.get("headers") or []:
            headers[raw_key.decode("latin-1").lower()] = raw_value.decode("latin-1")
        host_header = headers.get("host", "").lower()
        if host_header not in allowed_hosts:
            await _http_reply(send, 403, '{"error":"Forbidden host"}')
            return
        auth = headers.get("authorization", "")
        if not hmac.compare_digest(auth, expected_auth):
            await _http_reply(send, 401, '{"error":"Unauthorized: send Authorization: Bearer <token>"}')
            return
        await app(scope, receive, send)

    return guarded


def _port_in_use(host, port):
    """True when something is already listening on host:port."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.settimeout(0.3)
        return probe.connect_ex((host, port)) == 0
    except OSError:
        return False
    finally:
        probe.close()


class MCPServerManager:
    """Starts/stops the managed HTTP MCP server in a daemon thread."""

    def __init__(self):
        self._lock = threading.RLock()
        self._thread = None
        self._server = None
        self._error = None
        self._host = None
        self._port = None

    def status(self):
        thread = self._thread
        server = self._server
        running = bool(thread is not None and thread.is_alive() and server is not None
                       and not getattr(server, "should_exit", False))
        return {
            "running": running,
            "host": self._host or "127.0.0.1",
            "port": self._port,
            "error": self._error,
        }

    def start(self, cfg=None):
        cfg = cfg or mcp_config.load()
        with self._lock:
            if self.status()["running"]:
                return self.status()
            self._error = None
            host = "127.0.0.1"
            port = int(cfg.get("port") or mcp_config.DEFAULT_PORT)
            token = cfg.get("token") or ""
            self._host = host
            self._port = port
            # Another WinGent instance (or another program) already owns the
            # port: skip uvicorn entirely so it does not dump its bind error /
            # StreamableHTTP shutdown traceback to the terminal.
            if _port_in_use(host, port):
                self._error = (f"Port {port} is already in use — MCP server is not started "
                               "here (another WinGent instance or program owns it).")
                return self.status()
            try:
                server = build_server()
                app = server.streamable_http_app(
                    streamable_http_path="/mcp", json_response=True,
                    stateless_http=False, host=host)
                guarded = _guarded_app(app, host, port, token)
                import uvicorn
                config = uvicorn.Config(guarded, host=host, port=port, log_level="warning",
                                        access_log=False, lifespan="on")
                uv = uvicorn.Server(config)
                thread = threading.Thread(target=uv.run, name="wingent-mcp-http", daemon=True)
                thread.start()
                deadline = time.time() + 8.0
                started = False
                while time.time() < deadline:
                    if getattr(uv, "started", False):
                        started = True
                        break
                    if not thread.is_alive():
                        break
                    time.sleep(0.05)
                self._thread = thread
                self._server = uv
                self._host = host
                self._port = port
                if not started:
                    self._error = "MCP HTTP server did not start (port may be in use)"
                    try:
                        uv.should_exit = True
                    except Exception:
                        pass
                    self._server = None
                    self._thread = None
            except Exception as error:
                self._error = str(error)
                self._server = None
                self._thread = None
            return self.status()

    def stop(self):
        with self._lock:
            uv, thread = self._server, self._thread
            self._server = None
            self._thread = None
            if uv is not None:
                try:
                    uv.should_exit = True
                except Exception:
                    pass
            if thread is not None and thread.is_alive():
                thread.join(timeout=5.0)
            return self.status()


def run_stdio(force=False):
    cfg = mcp_config.load()
    if not force and not cfg.get("enabled"):
        print(
            "[wingent] MCP server is disabled. Turn it on from the WinGent sidebar "
            "or Settings -> MCP Server, or run: python wingent.py --mcp --force",
            file=sys.stderr, flush=True)
        raise SystemExit(2)
    server = build_server()
    # mcp's stdio_server claims fd 0/1 for the JSON-RPC wire (private stdout
    # duplicate + fd 1 redirected to stderr + Windows std handle rebound).
    # WinGent/Rust modules are only imported inside tool handlers.
    asyncio.run(server.run_stdio_async())
