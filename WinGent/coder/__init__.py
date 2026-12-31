"""The coder agent in Rust, one copy for macOS, Windows and Linux, laid out like WinGent/android.

This __init__ is the loader plus the re-export facade, the copy of
WinGent/android/agent/__init__.py: the coder is its part of the one Rust
extension, WinGent.agent_native.coder (the crate is WinGent/Cargo.toml). The
build itself lives in WinGent/utils/rust.py beside the other Rust agents': a
checkout builds or refreshes the extension with cargo; a module shipped
without a target/ folder beside it is used as it is.

The build and the import happen on first use of AgentService or Sandbox (the
sandbox the shell tools of computer use and the iPhone agent run in), not when the
package is imported: `python -m WinGent.coder` (computer use's coder child)
then reaches __main__.py, which writes the result file even when the build
fails, so a parent with no process handle never waits for one that will not
come.
"""

__all__ = ["AgentService", "Sandbox"]


def __getattr__(name):
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib

    from WinGent.utils.rust import ensure_built

    ensure_built()
    value = getattr(importlib.import_module("WinGent.agent_native.coder"), name)
    globals()[name] = value
    return value
