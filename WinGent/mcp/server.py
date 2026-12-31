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
            "act, and wingent_run_agent for full autonomous tasks. Desktop control "
            "requires allow_full_control in Settings -> MCP Server."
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
