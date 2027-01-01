"""Temporal workflow for selecting a model from a provider's live list."""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    import activities

TASK_QUEUE = "wingent-model-selection"
RETRY_POLICY = RetryPolicy(maximum_attempts=5)
FETCH_TIMEOUT = timedelta(seconds=120)
SAVE_TIMEOUT = timedelta(seconds=60)


@workflow.defn
class SelectModelWorkflow:
    @workflow.run
    async def run(self, request: dict) -> dict:
        provider = str((request or {}).get("provider") or "").strip()
        model_id = str((request or {}).get("model_id") or "").strip()
        if not provider or not model_id:
            raise ValueError("provider and model_id are required")

        fetched = await workflow.execute_activity(
            activities.fetch_models,
            {"provider": provider, "refresh": True},
            start_to_close_timeout=FETCH_TIMEOUT,
            retry_policy=RETRY_POLICY,
        )
        selected = await workflow.execute_activity(
            activities.set_model_selection,
            {"provider": provider, "models": [model_id]},
            start_to_close_timeout=SAVE_TIMEOUT,
            retry_policy=RETRY_POLICY,
        )
        return {
            "provider": provider,
            "model_id": model_id,
            "fetched": fetched,
            "selected": selected,
        }