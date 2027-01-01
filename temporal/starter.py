"""Starter for the WinGent model-selection Temporal workflow.

WARNING: this runs the REAL activities: it fetches models from the provider
(using the app's configured API key) and changes the saved model selection.
It is not run by the verification test.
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
import re
import sys

from temporalio.client import Client
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy
from temporalio.envconfig import ClientConfig

import workflows


async def main(provider: str, model_id: str) -> None:
    config = ClientConfig.load_client_connect_config()
    config.setdefault("target_host", "localhost:7233")
    client = await Client.connect(**config)
    request = {"provider": provider, "model_id": model_id}
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{provider}-{model_id}")
    workflow_id = f"model-selection-{slug}"
    handle = await client.start_workflow(
        workflows.SelectModelWorkflow.run,
        request,
        id=workflow_id,
        task_queue=workflows.TASK_QUEUE,
        id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
        id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
    )
    print(f"Started workflow {workflow_id} (run {handle.first_execution_run_id})")
    result = await handle.result()
    print(f"Completed workflow {workflow_id}: provider={result.get('provider')} model_id={result.get('model_id')}")


if __name__ == "__main__":
    provider_arg = sys.argv[1] if len(sys.argv) > 1 else "openai"
    model_arg = sys.argv[2] if len(sys.argv) > 2 else "gpt-4o-mini"
    try:
        asyncio.run(main(provider_arg, model_arg))
    except KeyboardInterrupt:
        pass