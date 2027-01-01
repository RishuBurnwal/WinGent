# Temporal durable workflow: fetch models and save the model selection

## What Temporal does

When a step fails, Temporal retries it. When the process crashes, the workflow resumes from the last saved step instead of starting over. Temporal calls this durable execution, and it is open source (MIT).

## The process

Process: **fetch a provider's live models and save the selected model**
(through the MCP feature tools).

File: `WinGent/mcp/feature_tools.py` (which delegates to
`WinGent/llm_provider/catalog.py`).

The process has two module-level steps. Each becomes one Temporal activity;
each activity is retried up to 5 attempts by the workflow (`RetryPolicy(maximum_attempts=5)`).

1. `fetch_models(provider, refresh=True)` - fetch the provider's live model list
   (`GET /models`). Retryable failures: network timeouts, dropped connections,
   transient 5xx or rate-limit responses.
2. `set_model_selection(provider, models=[model_id])` - save which models show
   in the chat model picker. Retryable failures: temporary file lock or disk I/O
   error while writing the app data file.

Workflow input: `{"provider": "...", "model_id": "..."}`. The workflow runs the
two activities in order with `start_to_close_timeout` above each step's
slowest run (120 s for the network fetch, 60 s for the file write). The app
code is unchanged: `temporal/activities.py` only imports and wraps the existing
functions inside each activity body, and workflow code stays deterministic
(all network and file work is in activities).

## Files

- `temporal/README.md` - this plan and guide.
- `temporal/activities.py` - `@activity.defn` wrappers around the existing
  `WinGent/mcp/feature_tools.py` functions; imports them lazily inside the body.
- `temporal/workflows.py` - deterministic `@workflow.defn` class
  `SelectModelWorkflow`; calls `workflow.execute_activity` per step with a
  retry policy.
- `temporal/worker.py` - connects a `Client` with
  `ClientConfig.load_client_connect_config()` and runs a `Worker` for the task
  queue `wingent-model-selection`.
- `temporal/starter.py` - connects a `Client` and starts the workflow.
- `temporal/server.py` - starts a local development Temporal server with the
  Web UI on http://localhost:8233 (history in memory, development only) and
  stays running until Ctrl+C or SIGTERM.
- `temporal/check.py` - isolated test with stand-in activities on a local
  Temporal server. It makes no real service calls and needs no account.

## Developer commands

The app dependencies must be installed in `.venv`, plus `temporalio==1.37.0`
(already listed in `pyproject.toml` for Python 3.11+). On Windows the project
interpreter is `.venv\Scripts\python.exe` (use `.venv/bin/python` on Linux/macOS).

1. Start the local Temporal development server and Web UI (terminal 1):

   ```
   .venv\Scripts\python.exe temporal\server.py
   ```

   Open http://localhost:8233 to inspect workflow runs and retries.

2. Start the worker (terminal 2):

   ```
   .venv\Scripts\python.exe temporal\worker.py
   ```

3. Run the starter (terminal 3):

   ```
   .venv\Scripts\python.exe temporal\starter.py openai gpt-4o-mini
   ```

   The starter arguments are `provider` and `model_id`. **Warning:** the starter
   runs the real activities: it fetches models from the provider using the API
   key configured in the app and changes the saved model selection. The app is
   unchanged until wired into it.

4. Run only the isolated retry test (no real service calls, no account):

   ```
   .venv\Scripts\python.exe -B temporal\check.py
   ```

Each entry script imports `temporalio` first and, if it is missing, relaunches
once with the project `.venv` interpreter.

### Idempotency

The starter uses a stable workflow ID (`model-selection-<provider>-<model_id>`)
so starting the same request twice does not create a second run. The selection
activity is safe to retry because it overwrites the same saved selection.

### Safety

Never store API keys, secrets, hashes or tokens in workflow inputs or results.
Only provider and model IDs are passed. `temporal/check.py` runs the real
workflow class with stand-in activities that use the real activity names; it
never calls the real app functions or a provider API.

Learn more: https://learn.temporal.io/getting_started/python/