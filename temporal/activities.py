"""Temporal activity wrappers for the WinGent model-selection workflow.

Each wrapper imports the existing app function lazily inside its body, so the
workflow test can run with stand-in activities and no app dependencies.
"""

import temporalio  # noqa: F401  (imported first so entry scripts can check it)
from temporalio import activity


@activity.defn
def fetch_models(payload: dict) -> dict:
    """Fetch the provider's live model list (existing feature_tools.fetch_models)."""
    from WinGent.mcp import feature_tools

    provider = str(payload.get("provider") or "").strip()
    if not provider:
        raise ValueError("provider is required")
    return feature_tools.fetch_models(provider=provider, refresh=bool(payload.get("refresh", True)))


@activity.defn
def set_model_selection(payload: dict) -> dict:
    """Save the picker's selected models (existing feature_tools.set_model_selection)."""
    from WinGent.mcp import feature_tools

    provider = str(payload.get("provider") or "").strip()
    models = [str(m).strip() for m in (payload.get("models") or []) if str(m).strip()]
    if not provider or not models:
        raise ValueError("provider and models are required")
    return feature_tools.set_model_selection(provider=provider, models=models)