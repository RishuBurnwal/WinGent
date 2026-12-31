# 02 — Entry points & Endpoints (static, verified by grep)

## Entry points
- `autocua.py` — desktop app launcher (`run_agent(ui=True)`).
- `AutoCua/agent_launcher.py:run_agent(...)` — programmatic API for every mode.
- `AutoCua/ui/service.py:main` — Flask app + webview/Electron shell.
- `AutoCua/__init__.py` — path/env single source of truth (`data_root`, `env_file`, `set_env`).
- Rust crate entry: `AutoCua/lib.rs` → `AutoCua.agent_native` (built lazily via
  `AutoCua/utils/rust.py:ensure_built`).

## UI HTTP routes (from `@app.route` in AutoCua/ui/service.py — 76 total)
Providers/keys/settings:
- GET  `/api/providers` → `get_llm_providers()` (13 providers + models + thinking levels)
- GET  `/api/keys/status`
- GET  `/api/search-services`
- GET  `/api/ollama/status`
- POST `/api/keys/save`, `/api/keys/delete`
- GET/POST `/api/last-selection`
- GET `/api/chrome`; GET/POST `/api/vertex/status|save`
Runs:
- POST `/api/start-agent`, `/api/start-coder`, `/api/stop-agent`, `/api/shell-exec`,
  `/api/shell-kill`, `/api/user-answer`, `/api/leave-question`, `/api/new-chat`
- GET  `/api/shell-cwd`, `/api/screenshot`, `/api/recordings/<name>`
- Agent screen: `/api/agent_screen/live|opened|made|hands|lent|take_back`
Chats/skills:
- GET `/api/chats`, `/api/chats/<id>`, DELETE `/api/chats/<id>`, POST `/api/chats/<id>/download`
- GET/POST `/api/skills`, GET/PUT/DELETE `/api/skills/<name>`
Devices:
- iOS: `/api/ios/setup-server|paired|bundle-prefix|paired/add|paired/remove|activate|session-status|deactivate`
- Android: `/api/android/detect|install-adb|connect|paired|paired/remove|activate|deactivate`
- POST `/api/phone-link`, `/api/ai-browser`, `/api/open-github`
Permissions/app:
- GET `/api/permissions/status`, POST `/api/permissions/request`, `/api/permissions/reset_all`
- POST `/api/app/relaunch`, `/api/app/quit`
Misc: GET `/`, `/<path:filename>`, `/setup`, `/api/desktop/events`, `/telegram/...`, `/logo.png`.

## Provider key names (ui/service.py PROVIDER_KEY_MAP)
openrouter→OPENROUTER_API_KEY, groq→GROQ_API_KEY, openai→OPENAI_API_KEY,
anthropic→ANTHROPIC_API_KEY, google→GOOGLE_API_KEY, perplexity→PERPLEXITY_API_KEY,
together→TOGETHER_API_KEY, cerebras→CEREBRAS_API_KEY, requesty→REQUESTY_API_KEY,
aws→AWS_API_KEY, hcompany→HCOMPANY_API_KEY, inco→INCO_API_KEY.
Keyless: ollama. Extra keys: VERTEX_PROJECT_ID, VERTEX_LOCATION (EXTRA_KEYS).
No MCP endpoints exist.
