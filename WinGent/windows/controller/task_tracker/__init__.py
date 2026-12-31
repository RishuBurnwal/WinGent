"""The todo list, the Windows agent's numbered tasks (todo.md).

The service is Rust (service.rs, in place of service.py), in the windows part of
the one Rust extension, WinGent.agent_native (the crate is
WinGent/Cargo.toml, and WinGent/utils/rust.py builds it).

This __init__ is the loader, like WinGent/ios/controller/task_tracker/__init__.py. The
Rust module is put in sys.modules under its old dotted name,
WinGent.windows.controller.task_tracker.service, and set as an attribute here, so
every import of that name keeps working unchanged.
"""

import sys as _sys

from WinGent.utils.rust import ensure_built as _ensure_built

# A checkout builds or refreshes the extension with cargo. A pip wheel ships
# it prebuilt (no Cargo.toml in it), so cargo is never touched from a wheel.
_ensure_built()

try:
    from WinGent.agent_native import windows as _native  # noqa: E402
    service = _native.controller.task_tracker.service
except (ImportError, AttributeError) as _error:
    if "WinGent.agent_native" not in _sys.modules:
        raise
    # The extension is loaded but has no task_tracker part: it was built
    # before this code. An app that was open during an update keeps the one
    # it loaded when it started.
    raise ImportError(
        "WinGent/agent_native is an older build than this code: it has no "
        "'windows.controller.task_tracker' part (the Windows agent's todo list). "
        "Close every WinGent window and start again.") from _error

_sys.modules[__name__ + ".service"] = service

from .service import TaskTrackerService  # noqa: E402

__all__ = ['TaskTrackerService']
