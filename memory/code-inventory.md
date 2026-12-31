# CODE INVENTORY — AutoCua
Labels: IMPLEMENTED-WORKING / HALF-IMPLEMENTED / BROKEN / UPCOMING / ABANDONED-DEAD / UNKNOWN
First pass (2026-12-30) — static + partial read only. Runtime results added 2026-12-31.

## Core entry / routing
| Item | Status | Notes |
|---|---|---|
| `autocua.py` | IMPLEMENTED-WORKING | loads .env, `run_agent(ui=True)`; launched with temp data dir |
| `AutoCua/agent_launcher.py` | IMPLEMENTED-WORKING | mode → AgentService routing; parallel tasks; phone setup; UI launch |
| `AutoCua/__init__.py` | IMPLEMENTED-WORKING | data_root, env_file, set_env/read_env, skills, vault, app port |
| `AutoCua/utils/rust.py` | IMPLEMENTED-WORKING | builds `agent_native` crate on first import (needs Rust toolchain) |

## UI backend (Flask)
| Item | Status | Notes |
|---|---|---|
| `AutoCua/ui/service.py` | IMPLEMENTED-WORKING (live-tested for provider flows) | 76+ routes; `/api/*` guarded by API token (`X-AutoCua-Token` header or `autocua_token` cookie, BUG-002 rejected). Custom provider routes: `GET /api/custom-providers`, `POST /api/custom-providers/save`, `POST /api/custom-providers/delete`, `GET/POST /api/fallback`; `get_llm_providers`, `/api/keys/status`, `get_provider_api_key` include custom ids. |
| `AutoCua/ui/index.tsx` + `index.js` | IMPLEMENTED-WORKING | Settings overlay has Auto API fallback switch `#autoFallbackToggle`, `#customProviderList`, `#customApiAddBtn`, `OtherApiForm` overlay `#customApiOverlay` (no Image input field). Build: `cd AutoCua/ui && npm run check`. |
| `AutoCua/ui/script.js` + `AutoCua/ui/css/style.css` | IMPLEMENTED-WORKING | load/render/edit/delete custom providers, dropdowns, save → reload providers/keys, fallback toggle, Escape close; `.custom-api-overlay` z-index 250 (BUG-003). |

## LLM providers / routing
| Item | Status | Notes |
|---|---|---|
| `AutoCua/llm_provider/__init__.py` | IMPLEMENTED-WORKING | Python constants, TLS probe, Rust module loader (`llm_manager`, `responses`); calls `_install_custom_providers()` at end. |
| Provider folders (13: openrouter, openai, anthropic, google, groq, together, cerebras, requesty, aws, perplexity, hcompany, inco, ollama) | IMPLEMENTED-WORKING (static) | Rust `view.rs` model table + `service.rs` client; `__init__.py` loader |
| Custom "Other API" provider | IMPLEMENTED-WORKING (live-tested) | `AutoCua/llm_provider/custom/__init__.py` (store in `AutoCua_data/custom_providers.json`, key in `.env` as `CUSTOM_<ID>_API_KEY`, validation, `/models` discovery, `MetaProviders`) + `service.py` (`CustomProvider` for anthropic / openai / openai_responses, tool dialect conversion, text-only — images never sent). 45/45 backend checks + UI flow + live agent run. |
| Auto API fallback | IMPLEMENTED-WORKING (live-tested) | `FallbackProvider` in `AutoCua/llm_provider/custom/service.py`, wrapped into `llm_manager.build_provider`; toggle stored as `auto_fallback` in `custom_providers.json`, `/api/fallback`. |

## Agents (Rust native + Python platform code)
| Item | Status | Notes |
|---|---|---|
| computer use (win/mac/linux) | IMPLEMENTED-WORKING (upstream) | `computer/service.rs` + platform controllers; Windows controller is Python-heavy |
| browser agent + extension | IMPLEMENTED-WORKING (upstream) | `browser/` + `connector/AutoCuaBridge` |
| coder | IMPLEMENTED-WORKING (upstream) | `coder/` |
| mobile ios / android | IMPLEMENTED-WORKING (upstream) | `ios/`, `android/`, connectors |
| agent screen | IMPLEMENTED-WORKING (upstream) | `agent_screen/` |
| MCP server | ABSENT | grep `mcp` → no implementation anywhere |

## MCP status
- No MCP server, no mode manager, no shared execution abstraction, no permission manager.
- `AutoCua/agent_launcher.py` is the single entry for agent runs; MCP mode does not exist yet.

## Flow / wiring notes
- Provider key rows in Settings are driven by `ui/service.py` `PROVIDER_KEY_MAP` + `key_names()`;
  the settings UI is a single overlay inside `ui/script.js` (not `settings.tsx`).
- `AutoCua/ui/settings/settings.tsx` only holds the Settings cog button (comment says
  `script.js` owns the overlay).
- `llm_provider/__init__.py` imports native extension at import time; importing
  `AutoCua.llm_provider` triggers `ensure_built()` → first run compiles the Rust crate.
- No `AutoCua/ui/.gitignore`/lock issue: `AutoCua/ui/node_modules` installed for local rebuilds.

## Runtime environment on this machine (updated 2026-12-31)
- `venv/` (Python 3.11.15) with all requirements; `AutoCua/agent_native.pyd` built (12 MB);
  `setup_windows.bat` completed (`Setup complete`).
- Node v24.22.0 / npm 11.19.1; `npm install` done in `AutoCua/ui`; `npm run check` passes.
- App launches via `venv/Scripts/python.exe autocua.py` → Flask 127.0.0.1:27321; `/api/*` needs
  the launch token.

## Update 2026-12-31 — Settings 2.0 / fixed providers / soul-skills
- `main.py` (root, new) — IMPLEMENTED-WORKING: chdir repo, `load_dotenv()`, `run_agent(ui=True)`; live launch verified.
- `AutoCua/llm_provider/catalog.py` (new) — IMPLEMENTED-WORKING: FIXED_ORDER/FIXED_PROVIDERS (openai, anthropic, google, groq, nvidia), `/models` fetch + table fallback (120s cache), NVIDIA runtime config, `selected_models.json`.
- `AutoCua/souls.py` (new) + `AutoCua/default_souls/<plat>/system_prompt.md` (new) — IMPLEMENTED-WORKING: soul profiles in `AutoCua_data/souls/*.md`, default override/restore, `_active.txt`, `soul_for_run()`.
- `AutoCua/ui/service.py` — Settings 2.0 routes live-tested: `/api/models`, `/api/models/fetch`, `/api/models/selection`, `/api/souls`, `/api/souls/save|delete|active`, `/api/rag`, `/api/reset`; skills default override/remove/restore; active soul prefixed in `_start_agent_run`.
- Legacy LLM provider key rows removed from Settings; `PROVIDER_KEY_MAP` = openai/anthropic/google/groq/nvidia (+custom ids via store). Rust provider folders still exist in the codebase (unused by the UI list).
- `AutoCua/ui/index.tsx` + `script.js` + `style.css` (+ `index.js` rebuilt) — IMPLEMENTED-WORKING (live UI + screenshots): left-nav panes AI Agents / Telegram / Soul Management / Skills Management / Remote Control (future) / RAG Memory (future, settings saved) / Connect Device / Reset; model pick list with tick-all; Other API form models block.
- Chat history — VERIFIED: files under `AutoCua_data/agent_conversation/` (`index.json`, `<chat>/conversation.json {session_id, history}`, `exchanges.json`, `memory_log.txt`); runs save on completion (async after stop).
