# 03 — Features Status (honest, static audit)
Legend: Working / Partial / Broken / Unknown (not verified at runtime on this machine).

| Feature | Status | Evidence / notes |
|---|---|---|
| Desktop app launch (`autocua.py`) | Unknown at runtime | code present; deps + native ext not installed here |
| Standalone agent modes (computer/browser/coder/mobile) | Working upstream / Unknown here | `agent_launcher.py` routing complete; Rust crate not built here |
| Provider list + model tables (13 providers) | Working (static) | `ui/service.py get_llm_providers`; Rust `view.rs` tables; `thinking.json` |
| API key save/status/delete via Settings | Working (static) | `/api/keys/save|status|delete`, `.env` via `AutoCua.set_env` |
| Retries / fallback inside llm_manager | Partial | `llm_manager.rs` has timeout/fallback logic; no user-configurable multi-provider auto-fallback |
| Custom / "other API" provider (own base URL + key) | Missing | no generic OpenAI-compatible custom provider found |
| Remove image option | Unknown (needs user clarification + screenshot) | referenced "attached image" not present in chat |
| Active window / screen / UI tree | Working (static) | `windows/controller/service.py`, `windows/tree/element.py`, `tool/screenshot.py` |
| Agent screen (second desktop) | Working (static) | `agent_screen/` |
| Chats / conversation storage | Working (static) | `agent_conversation/`, `/api/chats` |
| Parallel tasks | Working (static) | parallel helpers in `agent_launcher.py` |
| MCP server mode | Missing (0% implemented) | grep `mcp` in AutoCua → none |
| Mode manager (standalone/mcp) | Missing | no `--mode` flag in `autocua.py`/`agent_launcher.py` |
| Shared execution core abstraction | Partial (implicit) | platform controllers exist but are coupled to agents/prompts |
| Central permission manager | Missing | only OS permissions status endpoints (`/api/permissions/*`) exist |
