"""Local Temporal development server with the Web UI, for development only.

History lives in memory and is lost when the server stops. Do not use this as
production. Press Ctrl+C (or send SIGTERM) to stop.
"""

try:
    import temporalio
except ImportError:
    import os
    import subprocess
    import sys
    from pathlib import Path

    project_venv = Path(__file__).resolve().parent.parent / ".venv"
    venv_python = project_venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    same_prefix = os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(os.path.abspath(str(project_venv)))
    if same_prefix or not venv_python.exists():
        raise
    raise SystemExit(subprocess.call([str(venv_python), "-B", *sys.argv]))

import asyncio
import signal
from datetime import timedelta

from temporalio.testing import WorkflowEnvironment


async def main() -> None:
    env = await WorkflowEnvironment.start_local(
        dev_server_download_version="v1.10.1",
        dev_server_startup_timeout=timedelta(minutes=1),
        port=7233,
        ui=True,
        ui_port=8233,
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    handlers = 0
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
            handlers += 1
        except (NotImplementedError, RuntimeError, ValueError):
            pass
    try:
        print("Temporal development server: localhost:7233", flush=True)
        print("Temporal Web UI: http://localhost:8233", flush=True)
        print("Development only (history in memory). Press Ctrl+C to stop.", flush=True)
        if handlers:
            await stop.wait()
        else:
            await asyncio.Event().wait()
    finally:
        await env.shutdown()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass