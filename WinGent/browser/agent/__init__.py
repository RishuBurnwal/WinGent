"""The browser agent — implemented in Rust (agent_native), same import surface as
the old Python package.

This __init__ is the loader plus the re-export facade: the browser agent is its
part of the one Rust extension, WinGent.agent_native.browser (the crate is
WinGent/Cargo.toml). The build itself lives in WinGent/utils/rust.py, beside
the WebDriverAgent fetch: both are the one-time setup step a checkout gets from
a shell script and a pip install has to do for itself.
"""

from WinGent.utils.rust import ensure_built

# A checkout (WinGent/Cargo.toml) builds or refreshes the extension with
# cargo. A pip wheel ships it prebuilt (agent_native.abi3.so, no sources), so
# it is imported as it is — cargo is never touched from a wheel.
ensure_built()

from WinGent.agent_native.browser import (   # noqa: E402
    AgentService,
    AgentResponseFormatter,
    BrowserScanner,
    launch_chrome,
    Bridge,
    idle_bridge_start,
    idle_bridge_stop,
    idle_bridge_requests,
    idle_bridge_answer,
    idle_bridge_connected,
    idle_bridge_info,
    ScannerError,
    CHROME_PORT,
)

__all__ = [
    "AgentService",
    "AgentResponseFormatter",
    "BrowserScanner",
    "launch_chrome",
    "Bridge",
    "idle_bridge_start",
    "idle_bridge_stop",
    "idle_bridge_requests",
    "idle_bridge_answer",
    "idle_bridge_connected",
    "idle_bridge_info",
    "ScannerError",
    "CHROME_PORT",
]
