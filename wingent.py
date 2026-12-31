"""WinGent — Windows agent. Single entry point for the whole project.

Usage:
    python wingent.py              # opens the WinGent desktop app (window + backend)
    python wingent.py --mcp        # runs the MCP stdio server (JSON-RPC on stdout)
    python wingent.py --remote ... # runs a Remote Control CLI command

Works from any working directory and from any Python on PATH: when the
project's own virtual environment exists (venv\\Scripts\\python.exe on
Windows, venv/bin/python elsewhere) and this process is not that Python,
the script re-executes itself with it, so `python wingent.py` always uses
the installed dependencies.
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _venv_python():
    """Path to the project's venv Python, or None when it does not exist."""
    if sys.platform == "win32":
        candidate = os.path.join(ROOT, "venv", "Scripts", "python.exe")
    else:
        candidate = os.path.join(ROOT, "venv", "bin", "python")
    return candidate if os.path.isfile(candidate) else None


def _reexec_in_venv():
    """Re-run this script under the project's venv Python once, when needed."""
    if os.environ.get("WINGENT_NO_VENV_REEXEC") == "1":
        return
    if os.environ.get("WINGENT_REEXECED") == "1":
        return
    venv_py = _venv_python()
    if not venv_py:
        return
    norm = (lambda p: os.path.normcase(os.path.realpath(p)))
    if norm(venv_py) == norm(sys.executable):
        return
    env = dict(os.environ)
    env["WINGENT_REEXECED"] = "1"
    try:
        code = subprocess.call([venv_py, os.path.abspath(__file__), *sys.argv[1:]],
                               cwd=ROOT, env=env)
    except KeyboardInterrupt:
        code = 130
    except OSError as error:
        print(f"[wingent] could not start the venv Python ({venv_py}): {error}", file=sys.stderr)
        code = 1
    sys.exit(code)


def _require_deps():
    """Friendly message instead of a raw traceback when dependencies are missing."""
    missing = []
    for module in ("dotenv", "webview", "flask"):
        try:
            __import__(module)
        except ImportError:
            missing.append(module)
    if missing:
        print(
            "[wingent] Missing Python packages: " + ", ".join(missing) + "\n"
            "Run setup_windows.bat (or setup_mac.sh / setup_linux.sh), or create the venv and run:\n"
            f"  {os.path.join(ROOT, 'venv', 'Scripts', 'python.exe')} -m pip install -r requirements_windows.txt",
            file=sys.stderr, flush=True)
        sys.exit(1)


def _load_env():
    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, ".env"))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    _reexec_in_venv()
    _require_deps()
    _load_env()

    if "--mcp" in argv:
        from WinGent.mcp.server import run_stdio
        run_stdio(force="--force" in argv)
        return
    if "--remote" in argv:
        index = argv.index("--remote")
        from WinGent.remote.server import remote_cli
        remote_cli(argv[index + 1:])
        return

    from WinGent.agent_launcher import run_agent
    run_agent(ui=True)


if __name__ == "__main__":
    main()
