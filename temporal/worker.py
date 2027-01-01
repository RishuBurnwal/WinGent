"""Temporal worker for the WinGent model-selection workflow."""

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
from concurrent.futures import ThreadPoolExecutor

from temporalio.client import Client
from temporalio.envconfig import ClientConfig
from temporalio.worker import Worker

import activities
import workflows

TASK_QUEUE = workflows.TASK_QUEUE


async def main() -> None:
    config = ClientConfig.load_client_connect_config()
    config.setdefault("target_host", "localhost:7233")
    client = await Client.connect(**config)
    with ThreadPoolExecutor(max_workers=4) as executor:
        worker = Worker(
            client,
            task_queue=TASK_QUEUE,
            workflows=[workflows.SelectModelWorkflow],
            activities=[
                activities.fetch_models,
                activities.set_model_selection,
            ],
            activity_executor=executor,
        )
        print(f"Worker started on task queue {TASK_QUEUE}")
        await worker.run()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass