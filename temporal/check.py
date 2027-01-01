"""Isolated Temporal retry test with stand-in activities only.

Runs the real model-selection workflow on a local Temporal dev server, with
stand-ins registered under the real activity names. No real service calls, no
app dependencies and no account are needed.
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
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

import workflows

ATTEMPTS = {
    "fetch_models": 0,
    "set_model_selection": 0,
}


@activity.defn(name="fetch_models")
def fetch_models_stand_in(payload: dict) -> dict:
    ATTEMPTS["fetch_models"] += 1
    return {
        "ok": True,
        "provider": payload["provider"],
        "models": [{"id": "stand-in-model"}],
        "source": "stand-in",
    }


@activity.defn(name="set_model_selection")
def set_model_selection_stand_in(payload: dict) -> dict:
    ATTEMPTS["set_model_selection"] += 1
    if ATTEMPTS["set_model_selection"] == 1:
        raise RuntimeError("stand-in transient failure on first attempt")
    return {
        "ok": True,
        "provider": payload["provider"],
        "selected": list(payload["models"]),
    }


async def main() -> None:
    async with await WorkflowEnvironment.start_local(
        dev_server_download_version="v1.10.1",
        dev_server_startup_timeout=timedelta(minutes=1),
    ) as env:
        worker = Worker(
            env.client,
            task_queue=workflows.TASK_QUEUE,
            workflows=[workflows.SelectModelWorkflow],
            activities=[
                fetch_models_stand_in,
                set_model_selection_stand_in,
            ],
            activity_executor=ThreadPoolExecutor(max_workers=4),
        )
        async with worker:
            result = await env.client.execute_workflow(
                workflows.SelectModelWorkflow.run,
                {"provider": "standin-provider", "model_id": "standin-model"},
                id="check-model-selection",
                task_queue=workflows.TASK_QUEUE,
            )
        description = await env.client.get_workflow_handle("check-model-selection").describe()

    assert result["provider"] == "standin-provider"
    assert result["model_id"] == "standin-model"
    assert result["fetched"]["ok"] is True
    assert result["selected"]["ok"] is True
    assert ATTEMPTS["fetch_models"] == 1, ATTEMPTS
    assert ATTEMPTS["set_model_selection"] == 2, ATTEMPTS

    status = getattr(description.status, "name", str(description.status))
    print(f"Completion status: {status}")
    print(f"Attempt counts: {ATTEMPTS}")
    print("PASS: workflow completed and the retried step ran exactly 2 attempts")


if __name__ == "__main__":
    asyncio.run(main())