# VISUAL MAP — AutoCua
Graph built: 2026-12-31 (graphify 0.9.139, `graphify extract . --code-only`, then
`graphify cluster-only . --no-label`). 14491 nodes · 41454 edges · 361 communities.
Static AST only — dynamic imports, Rust↔Python bridge, env-driven behaviour not captured.

## Architecture in one picture
```
autocua.py  (run_agent(ui=True))
   │
   ├─ AutoCua/agent_launcher.py  ── mode routing: computer use / browser / coder / mobile
   │      └─ resolve_agent_service() → AutoCua/<mode>/... AgentService
   │
   ├─ AutoCua/__init__.py  ── data_root(), env_file(), set_env(), read_env()
   │      └─ AutoCua_data/ + .env  (keys, chats, vault, skills, browser profiles)
   │
   ├─ AutoCua/ui/service.py (Flask, 6603 lines)  ── desktop app backend
   │      ├─ /api/providers, /api/keys/save|status|delete, /api/last-selection
   │      ├─ /api/start-agent, /api/stop-agent, /api/start-coder, /api/shell-exec
   │      └─ settings, chats, skills, device connect, agent screen
   │
   ├─ AutoCua/llm_provider/  ── provider/model table + LLM manager (Rust modules in
   │      agent_native; __init__.py holds Python constants + TLS probe + loader)
   │      ├─ provider folders (openai, anthropic, google, openrouter, ...) each have
   │      │   __init__.py loader + Rust view.rs (model table) + service.rs (client)
   │      └─ llm_manager.rs, responses.rs, thinking.json
   │
   └─ Rust crate AutoCua/ (Cargo.toml, lib.rs) → AutoCua.agent_native  (.pyd on Windows)
          ├─ computer/  desktop agent + controller (Win_CUA.rs, Mac_CUA.rs, Linux_CUA)
          ├─ browser/   CDP browser agent + Chrome extension (connector/AutoCuaBridge)
          ├─ coder/     coder agent + sandbox + subagent
          ├─ android/ ios/  phone agents
          ├─ universal_tool/ web/ shell  shared tools
          ├─ vault/, memory_compression/, image_to_text/, agent_conversation/, ai_browser/
          └─ llm_provider/ (llm_manager.rs + provider view/service)
```
Python-side computer control used directly on Windows:
`AutoCua/windows/controller/service.py` (pyautogui/pywin32/interception), `tool/kernel_input.py`,
`tool/screenshot.py`, `windows/tree/element.py` (UI Automation + OCR scan).

No existing MCP code anywhere in the repo (grep `mcp` in AutoCua → only a base64 logo hit).

## Tiers
### Tier 1 — read (or structurally indexed) in full
- `autocua.py` (full)
- `AutoCua/agent_launcher.py` (full read in earlier turn; mode routing + platform handling)
- `AutoCua/__init__.py` (full — data_root/env/skills/vault paths)
- `AutoCua/llm_provider/__init__.py` (full — constants, TLS probe, native loader)
- `AutoCua/ui/service.py` — routes + provider/settings section (887–1046) read; rest indexed by
  grep of `@app.route` (76 routes). 6603 lines, not line-by-line all read.
- `AutoCua/utils/rust.py` (1–140 read — build-on-first-import of `agent_native`)
- `AutoCua/windows/controller/service.py` — first ~900 lines read, rest not line-by-line.
- `pyproject.toml`, `.env.example`, `requirements_windows.txt`, `model_list.txt` providers,
  `AutoCua/Structure.md`, `thinking.json` (full)
- `README.md` (full), `agent_capabilities.md` (headings only — 165 KB)

### Tier 2 — read by targeted search
- `AutoCua/ui/settings/settings.tsx` (only SettingsButton component — 2 KB)
- `AutoCua/windows/controller/tool/__init__.py`, `llm_provider/openai/__init__.py` (loader pattern)
- Rust entry points indexed: `AutoCua/lib.rs`, `computer/service.rs`, `browser/agent/main_driver/service.rs`,
  `windows/tree/element.py`, `windows/controller/service.py` — sizes and god-node data only.

### Tier 3 — sampled, not fully read
- All Mac/Linux/Android/iOS controllers and trees (sample only), Chrome extension JS,
  UI React `.tsx` components, setup scripts, default_skills markdown, note/fixes docs.

## Dependency rules (from AutoCua/Structure.md)
- `windows`, `mac`, `ios`, `linux` implementations are independent; never import across them.
- Tool definitions live in each platform's `tool_registry/service.py` (browser: `.rs`).
- Provider/model tables live once in `AutoCua/llm_provider/` — shared by all agents.
- Browser/Android/coder are Rust; computer/iOS are Python + Rust native modules.
- Python ↔ Rust: each Rust module is loaded into `sys.modules` under its old dotted Python name
  by the package `__init__.py` (see llm_provider/openai/__init__.py).

## Change-impact table (quick)
| Change area | Touch points |
|---|---|
| Add provider/model | `llm_provider/<provider>/view.rs` (MODEL_MAPPINGS) + `service.rs`, `thinking.json`, `ui/service.py get_llm_providers` / `PROVIDER_KEY_MAP`, `.env.example`, `model_list.txt` |
| Custom "Other API" provider | `llm_provider/custom/__init__.py` + `service.py` (store, keys, discovery, 3 protocols, FallbackProvider, `install()`), `llm_provider/__init__.py` `_install_custom_providers()`, `ui/service.py` routes (`/api/custom-providers*`, `/api/fallback`, providers/keys), `ui/index.tsx` + rebuilt `ui/index.js`, `ui/script.js`, `ui/css/style.css` (NOT in graph.json yet — graph predates these files) |
| Add UI API key field | `ui/service.py` PROVIDER_KEY_MAP, `ui/script.js` settings overlay, `.env.example` |
| Change agent prompt/soul | `AutoCua/<agent>/<os>/system_prompt.md` etc., consumed by Rust agents |
| Change computer control | `windows/controller/service.py` + `tool_registry` + Rust `computer/service.rs` |
| Run agent programmatically | `agent_launcher.run_agent(mode, provider, model, task, ...)` |

## Coverage log
| Total files | Tier 1 count (100% read) | Tier 2 count (read by search) | Tier 3 count (sampled — % opened) |
|---|---|---|---|
| 513 files under AutoCua/ (149 .py, 146 .rs, 45 .md) + 20 repo-root files | 10 (autocua.py, __init__.py, llm_provider/__init__.py, agent_launcher.py, utils/rust.py, pyproject.toml, .env.example, requirements_windows.txt, Structure.md, README.md) | ~10 (ui/service.py targeted, settings.tsx, provider loaders, windows controller partial) | ~480 (sampled via graph god-nodes + grep headings; <5% lines opened) |

## Update 2026-12-31 — custom provider feature
- New files not present in graph.json (built 2026-12-31 before this feature):
  `AutoCua/llm_provider/custom/__init__.py`, `AutoCua/llm_provider/custom/service.py`.
- Changed: `AutoCua/llm_provider/__init__.py`, `AutoCua/ui/service.py`, `AutoCua/ui/index.tsx`
  (+ rebuilt `index.js`), `AutoCua/ui/script.js`, `AutoCua/ui/css/style.css`.
- `graphify query` at scope time returned `SettingsOverlay()`, `PROVIDERS`, `App()`, `KeyRow()`
  (AutoCua/ui/index.tsx, community 211) and `_auto()` (ui/markdown.py) — graph did not yet contain
  the `custom/` nodes. Graph refresh pending.
- Wire-up: Settings (`ui/index.tsx` + `script.js`) → `/api/custom-providers*` + `/api/fallback`
  (ui/service.py) → `AutoCua.llm_provider.custom` store → `install()` wraps
  `llm_manager.build_provider` / `resolve_model_info` / `_META_PROVIDERS` → Rust agent LLM calls
  reach `CustomProvider` or `FallbackProvider` → protocol HTTP call → `responses.send` for
  `openai_responses`.

## Update 2026-12-31 — Settings 2.0
- New files (not in graph.json): `main.py`, `AutoCua/llm_provider/catalog.py`, `AutoCua/souls.py`, `AutoCua/default_souls/<plat>/system_prompt.md`.
- Wire-up: Settings (`ui/index.tsx` nav/panes + `script.js`) → `/api/models*` (`catalog` + `custom.discover_models`), `/api/souls*` (`AutoCua.souls`), `/api/rag` (`settings.json`), `/api/reset`, `/api/skills*` (`AutoCua/__init__.py` removed-defaults + overrides) → agent run task gets `[Active Soul: name]` prefix in `ui/service.py` → Rust `agent.process_request`.
- Settings nav: `ai-agents`, `telegram`, `soul`, `skills`, `remote`, `rag`, `device`, `reset` — Soul and Skills are separate panes/cards.


## Update 2026-12-31 — Graph Refresh + TailRemote Architecture Mapping
- **Knowledge graph rebuilt (`graphify extract . --code-only` + `graphify cluster-only . --no-label`)**:
  - `.graphifyignore` added to exclude `temp/`, `memory/`, `project-audit/`, `node_modules/`, `target/`, `venv/`.
  - Updated totals: **14,700 nodes · 41,854 edges · 372 communities**. Now covers `main.py`, `catalog.py`, `souls.py`, `custom/*`, and updated `ui/index.tsx` (`SettingsOverlay`, `FetchModelsWindow`, `OtherApiForm`, `KeyRow`, `LeftBar`, `start_server`, `_block_foreign_requests`, `run_coder`, `set_selected`, `get_selected`, `filter_models`).
- **Complete TailRemote audit (`temp/tailremote`)**: saved in [`memory/tailremote-audit.md`](file:///c:/Users/rishu/Desktop/AutoCua-main/memory/tailremote-audit.md). Covers Tailscale CLI/serve/Tailnet auth, single-port dual TLS+HTTP Direct Network mode, MiniQr/TailOpus/TailVision/TailRTC C architecture, all 28 `web/` viewer modules, binary/text WebRTC DataChannel protocol (`0x01..0x17`), Windows capture/encoder/input/display/VirtualDisplay/transfer/clipboard/WoL/Firewall/SAS internals.
- **Target Architecture for Overhaul (`AutoCua` → `WinGent`)**:
  - Root single entry: `wingent.py` (consolidates `main.py` + `autocua.py` + automatic `venv` bootstrap).
  - Package root: `WinGent/` (`WinGent_data/`, Chrome extension `WinGentBridge`, Rust native extension `WinGent.agent_native`).
  - MCP Server package: `WinGent/mcp/` (stdio + managed in-app HTTP/SSE on `:27322`, toggled via LeftBar + Settings).
  - Remote Control package: `WinGent/remote/` (MinGW-compiled `wg_remote_native.dll` from `tailvision` + `MiniQr` + `TailOpus`, `aiortc` + `av` WebRTC engine, `tailnet.py`, `direct.py`, `display.py`, `input_inj.py`, `transfer.py`, `system_ops.py`, + rebranded 28-file `web/` viewer).

## Update 2026-12-31 — WinGent Overhaul Final State
- **Entry & brand**: `wingent.py` (venv bootstrap, `--mcp`, `--remote`), `WinGent/` package, `WinGent_data/`, `WinGentBridge/`, `Win_Agent.rs` / `Mac_Agent.rs` / `Linux_Agent.rs`, `WinGent/android_connector/wingent-helper.jar`, UI title/aria `"WinGent"`.
- **Settings UI**: panes `ai-agents`, `telegram`, `soul`, `skills`, `remote`, `mcp`, `rag`, `device`, `reset`; `#modelSelectionBlock` gone; model pills + Edit/Rename/Delete for non-default providers and custom models; MCP pane (`#settingsMcpView`) and Remote Control pane (`#settingsRemoteControlView`) with pairing modal (`#pairingApprovalOverlay`); LeftBar expanded MCP button `#mcpSidebarToggle` + collapsed rail pill `#mcpRailToggle`.
- **MCP**: `WinGent/mcp/` (11 tools) + `/api/mcp/{status,toggle,config}`.
- **Remote**: `WinGent/remote/` (`wg_remote_native.dll`, rebranded `web/` 28 files, `host_app.py` remote APIs, `direct.py` dual listener/auth, `tailnet.py`, `rtc_host.py` aiortc VP8 video/audio/data channels, `input_inj.py` 0x01..0x09, `transfer.py` clipboard/uploads/downloads/drop-target, `display.py`, `system_ops.py`) + `/api/remote/*` routes.
- **Graph**: refreshed `graphify-out/` (15913 nodes / 45292 edges / 424 communities).
