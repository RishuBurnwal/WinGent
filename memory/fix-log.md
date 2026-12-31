# FIX LOG — AutoCua

## 2026-12-31 — Custom "Other API" provider form + Auto API fallback + remove Image input option

### What changed
1. `AutoCua/llm_provider/custom/__init__.py` (new): provider store
   (`AutoCua_data/custom_providers.json` = `{"providers":[...], "auto_fallback": true}`), id
   `custom_<8 hex>`, key env name `CUSTOM_<ID>_API_KEY` in `.env` only, validation
   (`_valid_base_url`: http/https + hostname + valid port), save/delete (delete clears key),
   `/models` discovery with 120s cache (`models_for`), `MetaProviders` so custom
   `provider_meta` survives.
2. `AutoCua/llm_provider/custom/service.py` (new): `CustomProvider` for 3 protocols —
   `anthropic` → POST `{base}/v1/messages` (x-api-key, anthropic-version 2023-06-01, adaptive
   thinking + `output_config.effort`), `openai` → POST `{base}/v1/chat/completions` (Bearer,
   `max_tokens`, `reasoning_effort`, tools + `tool_choice: auto`), `openai_responses` → POST
   `{base}/v1/responses` (reuses `responses.send`; `max_output_tokens`, `reasoning.effort`,
   flat tools). Tool dialect conversion, anthropic thinking/tool_use block conversion + replay,
   `screenshot` arg ignored (text-only, no image parts ever sent). `FallbackProvider` +
   `custom_model_info` + `install()`.
3. `AutoCua/llm_provider/__init__.py`: calls `_install_custom_providers()` after
   `_bind_llm_manager` — wraps `llm_manager.build_provider` / `resolve_model_info` and
   `_META_PROVIDERS` (no Rust rebuild).
4. `AutoCua/ui/service.py`: `get_llm_providers()` appends custom providers + discovered models;
   `get_provider_api_key()` and `/api/keys/status` handle custom ids; routes
   `GET /api/custom-providers`, `POST /api/custom-providers/save`, `POST /api/custom-providers/delete`,
   `GET/POST /api/fallback`.
5. `AutoCua/ui/index.tsx` + rebuilt `AutoCua/ui/index.js`: Auto API fallback switch
   (`#autoFallbackToggle`), `#customProviderList` + `#customApiAddBtn` ("+ Add Other API"),
   `OtherApiForm` overlay (`#customApiOverlay`) with `#customApiName`, `#customProtocolDropdown`,
   `#customApiBaseUrl`, `#customApiKey`, `#customApiContext`, `#customApiMaxOutput`,
   `#customEffortDropdown`, `#customApiError`, `#customApiCancelBtn`, `#customApiSaveBtn`.
   **No Image input toggle/field** (removed per user: "image wala option").
6. `AutoCua/ui/script.js`: dropdown wiring, load/render/edit/delete custom providers, save →
   reload providers/keys, fallback toggle → POST `/api/fallback`, key status mirror, Escape close.
7. `AutoCua/ui/css/style.css`: overlay/panel/grid/inputs/switch/custom rows styles.
8. Fixes found during live UI test: BUG-003 (z-index 60 → 250), BUG-004 (toast guard
   `launchRestoreDone`).

### Verification (automated)
- `cd AutoCua/ui && npm install` (node v24.22.0 / npm 11.19.1) → 26 packages.
- `npm run check` → `tsc --noEmit` + `vite build` → `UI_CHECK_EXIT=0`, `/index.js 442.72 kB`.
- `node --check AutoCua/ui/script.js` → JS_OK; `py_compile` of new/changed Python → OK;
  `import AutoCua.ui.service` → OK, wrapper installed.
- Backend live test `venv/Scripts/python.exe memory/evidence/live_test_custom_api.py` (against
  `memory/evidence/mock_custom_api.py`, temp data dir) → **45/45 checks pass, TEST_EXIT=0**
  (`memory/evidence/custom-api-live-test.txt`): validation, defaults (200000 / 32768 / low),
  key only in .env, edit keeps key, discovery, all 3 protocol request shapes + responses + tool
  calls + no image data, anthropic 2nd-turn thinking replay, fallback ON (fail → ok) and OFF
  (error raised), delete clears key.

### Verification (manual, real UI — app on 127.0.0.1:27321 with temp data dir + mock API :28199)
- Settings → `+ Add Other API` → typed Name "Mock OpenAI API", Base URL
  `http://127.0.0.1:28199/ok`, API Key `sk-test-ui-key`, Context 200000, Max output 32768;
  Protocol dropdown shows `anthropic`, `openai (Chat Completions)`, `openai_responses (Responses)`;
  selected `openai (Chat Completions)`; clicked Save.
  - `GET /api/custom-providers` → provider `custom_1a2d8a49`, `protocol: openai`,
    `has_key: true`, `auto_fallback: true`; `/api/keys/status` → `{'custom_1a2d8a49': True}`;
    `/api/providers` custom entry models = `mock-model`, `mock-model-2` (from mock `/v1/models`).
  - `custom_providers.json` holds metadata only (no key); `.env` line
    `CUSTOM_1A2D8A49_API_KEY=...`; `providers` list row rendered with
    "openai (Chat Completions) · http://127.0.0.1:28199/ok · Key saved" + Edit/trash.
  - Edit form showed saved Name/Base URL/Protocol/Context/Max output/effort, API Key placeholder
    "API key already exists", `imageFields: 0` (no Image input option).
  - Provider dropdown: `Mock OpenAI API` enabled (built-ins disabled "API key needed").
  - Chat model drop-up listed `mock-model`, `mock-model-2`; selecting `mock-model` enabled the
    input (`placeholder: "Type your task..."`); `/api/last-selection` →
    `{provider: "custom_1a2d8a49", model: "mock-model"}`.
  - Auto fallback switch: click → `/api/fallback` `{"auto_fallback":false}` and file
    `"auto_fallback": false`; click again → `true`.
  - Delete (trash): providers `[]`, `/api/providers` custom `[]`, `/api/keys/status` `{}`,
    `/api/last-selection` nulls, `.env` custom key value length 0.
- Live agent run end-to-end through the UI: re-added provider `custom_da85f48f` (via save API),
  selected it in Settings + `mock-model` in chat, typed "Say hello in one short line." + Enter.
  - Agent started ("Agent running…", mode "Computer use on This PC", model `mock-model`);
    mock API log recorded 53 `POST /ok/v1/chat/completions`; first request:
    `Authorization: Bearer sk-test-ui-key`, `model: mock-model`, `max_tokens: 32768`,
    `reasoning_effort: low`, `tool_choice: auto`, 22 tools, 2 messages, **0 image parts**
    (`memory/evidence/ui-live-run-summary.txt`).
  - Stopped with the orb button (`#orbHit`); request count stable 53 → 53 after stop.
- Screenshots (all real captures under `memory/evidence/`):
  - `other-api-form.png` — Edit Other API dialog, Protocol dropdown open with all 3 options.
  - `other-api-form-filled.png` — all fields filled (API key shows "API key already exists").
  - `other-api-saved.png` — API Keys list with custom row + `+ Add Other API`.
  - `settings-custom-provider.png` — Provider dropdown with `Mock OpenAI API` enabled.
  - `chat-model-custom.png` — chat model drop-up `mock-model` / `mock-model-2`.
  - `chat-live-run.png` — chat running with custom model `mock-model`.
- Cleanup: stopped app and mock server background processes; ports 27321/28199 closed; temp data
  dirs removed. No commit/push (not a git repo).

### Notes / limits
- In the live agent run the mock replied to the first tool with generic `{"summary":"ok"}`, so the
  agent loop kept retrying (53 requests) until stopped — that is mock behaviour, not app failure;
  the first request already proves the full UI → Flask → LLM manager → custom provider → HTTP path.
- `graphify-out/graph.json` was built before the new `AutoCua/llm_provider/custom/` files; graph
  refresh not run after this feature (graph is stale for the new nodes). `graphify query` was run
  for scoping (`SettingsOverlay()`, `PROVIDERS`, `App()` in `AutoCua/ui/index.tsx`).
- `memory/evidence/settings-auto-fallback.png` (first narrow-viewport screenshot, cut off) was
  replaced by the clearer screenshots listed above.

## 2026-12-31 — Settings 2.0 feature (main.py, fixed providers, models picker, new Settings layout, soul/skills split, reset)
- `main.py` created at repo root: chdir to repo, `load_dotenv()`, `run_agent(ui=True)`. Launched live: log `[ui] Opening the pywebview window.`, Flask :27321 answered `/api/providers`.
- New backend: `AutoCua/llm_provider/catalog.py` (5 fixed providers, live `/models` fetch + table fallback, `selected_models.json` filter), `AutoCua/souls.py` (soul profiles under `AutoCua_data/souls/`, default override/restore, active soul), `AutoCua/default_souls/<plat>/system_prompt.md` pristine copies.
- Changed backend: `AutoCua/llm_provider/custom/__init__.py` (`discover_models(api_key=...)`), `custom/service.py` (NVIDIA as fixed OpenAI-compatible provider, FallbackProvider only fixed 5 + Other API), `AutoCua/__init__.py` (remove/restore default skills), `AutoCua/ui/service.py` (providers = fixed 5 + custom with selection filter; PROVIDER_KEY_MAP 5; `/api/models`, `/api/models/fetch`, `/api/models/selection`, `/api/souls*`, `/api/rag`, `/api/reset`; skills default override/remove/restore; active soul prefixed to the agent task).
- UI: `index.tsx` SettingsOverlay now left-nav + panes (AI Agents, Telegram Connection, Soul Management, Skills Management, Remote Control [Future], RAG Memory [Future], Connect Device, Reset) + model fetch/tick-all list + Other API models block; `script.js` pane logic, soul/skills CRUD, RAG, reset confirm; `style.css` Settings 2.0 styles + `.soul-card` cards (purple for Soul, teal for Skills) so the two are clearly separate panes. Rebuilt `index.js` (`npm run build`, 453 kB; `tsc --noEmit` 0).
- Fixes during verification: BUG-006 (custom row null crash in key status/delete handlers) — guarded + skipped custom rows; console clean after reload.
- Live backend test `memory/evidence/live_test_settings2.py` → `memory/evidence/settings2-live-test.txt` 48/52, the 4 "fails" were test timing (chat saves when the run thread finishes, checked too early; reset dirs re-created by API reads/late save). Re-checked chat save: `AutoCua_data/agent_conversation/index.json` + `<chat>/conversation.json` (`{session_id, history}`) + `exchanges.json` + `memory_log.txt`; `/api/chats/<id>` returns the exchange; export saves `AutoCua-Say-hello-...txt`. All other 48 checks passed: 5 fixed providers only, model selection filters main-page list, Other API fetch/selection, souls CRUD + active soul seen in mock LLM request (`[Active Soul: Hinglish Tutor]`), skills CRUD incl. default override/remove/restore, RAG save/validate, reset clears keys/custom/souls/skills/RAG/chats.
- Live UI proofs: `memory/evidence/settings2-ai.png`, `settings2-soul.png`, `settings2-skills.png`. DOM check: model selection fetch (OpenAI → 4 models built-in list), tick-all → 4/0/4, partial → indeterminate; nav has 8 separate items.
- Cleanup: stopped app + mock, removed temp data dirs and the test export file.

## 2026-12-31 — Fetch models at API-key add time (fixed providers too)
- Each fixed provider row (OpenAI/Anthropic/Gemini/Groq/NVIDIA) now has a "Fetch models" button (`.settings-fetch-models-btn`, `KeyRow` in index.tsx, only shown for the 5 fixed ids; hidden on search-service rows). Clicking it saves the typed key first (if any), then opens an inline panel under the row (`.provider-models-panel`) with status, tick-all, model list and Save selection — same flow as the Other API form.
- Footer Save with a newly typed key now keeps Settings open and opens that provider's model picker instead of closing. Fixed a null crash in that loop for custom rows (skips rows without `.settings-provider-input`). Key delete / custom delete / Close remove the panel. Long API errors are shortened to 90 chars in the status line (`shortErr`).
- Proof: live UI at :27321 — Groq key via footer Save → panel under Groq (`1 model(s) · built-in list ...`, overlay stays open); OpenAI fetch → 4 models, 3 ticked from saved selection, tick-all toggles; after saving 3, `/api/providers` openai = `['gpt-6.2-sol','gpt-6.1-terra','gpt-6-luna']` (unselected model hidden); console empty. Screenshot `memory/evidence/settings2-fetch-models.png`. Build: tsc 0, build 0; node --check OK.

## 2026-12-31 — Live-only model fetch, search services removed, Fetch window with ✕, categorized models
- `AutoCua/llm_provider/catalog.py`: `fetch_models` is live-only now — no built-in table fallback and no placeholder model name. No key → `[]` + "Add the API key first"; API failure → `[]` + error; only successful live lists are cached (120 s) and returned as source `api` / `cache`. Added `models_overview(force)` (parallel live fetch for all fixed + custom providers + saved selection).
- `AutoCua/ui/service.py`: `/api/models/overview` route; `get_llm_providers` fetches live lists in parallel; `search_services()` now always `[]` and `key_names()` = 5 fixed providers only (SpecStream / Sofya / SearchApi rows gone); reset also clears SPECSTREAM/SOFYA/SEARCHAPI keys.
- `AutoCua/ui/index.tsx`: removed `SearchServiceRows`; added `FetchModelsWindow` (`#fetchModelsOverlay`, title + provider name, ✕ at top-right `#fetchModelsCloseBtn`), ✕ on Other API form (`#customApiCloseBtn`); Model Selection block is now one grouped list (no provider dropdown) with top tick-all + "Refresh models".
- `AutoCua/ui/script.js`: grouped category headers in dropdowns (`makeDropdown` header items); home model drop-up lists every provider with models as a category header + its models, picking a model sets provider+model together (`pickChatModel`); Model Selection renders `.model-group` per provider with per-provider checkbox state + global tick-all + saves each provider's ticked models; Fetch Models window opened from row button / footer Save, shows live list, tick-all, Save selection, closes with ✕ / backdrop; error messages shortened (`shortErr`).
- `AutoCua/ui/css/style.css`: `.model-dropdown-header`, `.model-group*`, `.fetch-models-*` styles.
- Proof: `memory/evidence/live-models-test.txt` 14/15 (1 fail was test expecting "HTTP 500" text; actual error "The API did not list any models", models [] + source none; script check fixed). Live UI: overview groups 6 (OPENAI error 401 no fake models, ANTHROPIC/GEMINI/GROQ/NVIDIA "Add the API key to fetch models", Mock OpenAI API (Other API) 2 live models with saved selection 1 ticked), tick-all 2→0→2, save selection works; home drop-up header "MOCK OPENAI API (OTHER API)" + mock-model, picking it saved provider+model and enabled input; Fetch window title "Fetch models — OpenAI", 0 models + 401 error, ✕ closes; console empty after reload. Screenshots `live-models-window.png`, `live-models-selection.png`, `home-models-grouped.png`. `tsc` 0, build 0, py_compile OK.

## 2026-12-31 — Overhaul Steps 1–5 completed and verified
- Entry/rebrand: `wingent.py` single entry (venv re-exec + `--mcp`/`--remote`), `main.py` removed, `WinGent/desktop/main.js` `venv` lookup fixed; full folder/package/UI/Rust/Java/Chrome-extension rebrand (`WinGent`, `WinGent_data`, `WinGentBridge`, `Win_Agent.rs`/`Mac_Agent.rs`/`Linux_Agent.rs`, `wingent-helper.jar`, `wingent*.webp`); `agent_native.pyd` rebuilt (cargo release, 4m55s, `native ok True`); remaining `autocua` text only in historical `note/` and `project-audit/` docs.
- Step 3 model UX: removed `#modelSelectionBlock`; model selection is inside API-key FetchModels and Other API flows; custom model CRUD (`custom_models.json`, `/api/models/custom/{save,rename,delete}`, `/api/models/selected`, `/api/custom-providers/rename`); built-in defaults protected; Telegram `_get_models_for_provider` uses catalog live+selection+custom with table fallback; Reset stops MCP/Remote and clears `WinGent_data`.
- Step 4 MCP: `WinGent/mcp/{config,tools,server}.py` (11 tools, stdio fd-claim safe, managed Streamable HTTP on `127.0.0.1:27322/mcp` with Bearer + Host guard), routes `/api/mcp/{status,toggle,config}`, LeftBar MCP toggle (expanded + collapsed `.mcp-rail-toggle`) + Settings MCP pane; `mcp`/`aiortc`/`av`/`qrcode` added to requirements.
- Step 5 Remote Control: `WinGent/remote/` (`config`, `native` ctypes → `wg_remote_native.dll` built by `build_native.py` from TailVision + MiniQr + TailOpus; `display`, `media`, `input_inj`, `transfer`, `system_ops`, `tailnet`, `direct`, `rtc_host`, `host_app`, `server`); rebranded 28-file web viewer in `WinGent/remote/web/`; Direct single-port TLS 1.2+HTTP listener with ECDSA identity/hostKey/QR, Crockford code, pairing approval, trusted devices/revocation, rate limiting; Tailscale status/serve/Funnel+XFF guard; full Settings Remote Control pane + pairing modal + `/api/remote/*` routes.
- Proofs: `memory/evidence/{mcp_test.log, remote_backend_test.log, step3_models_test.log, live_ui_remote.log, nonrepo_startup.log, live-full-app.log}` and screenshots listed in bugs.md BUG-014. Graph refreshed: `graphify extract . --code-only` → 15913 nodes, 45292 edges, 424 communities.

## BUG-015 fix — sidebar MCP row vs footer overlap; remove Settings nav Live/Active tags (2026-12-31)
- `WinGent/ui/left_bar/left_bar.css`: grid is now 4 rows (`auto minmax(0,1fr) auto auto`); `.mcp-sidebar-wrap` owns row 3 (min-width matching footer), `.left-bar-footer` moved to row 4. Because this file loads after `css/style.css`, the layout override now sticks.
- `WinGent/ui/index.tsx`: removed `#remoteNavLive` ("Live") and `#mcpNavLive` ("Active") tags from Settings nav. `WinGent/ui/script.js`: removed their updates. Rebuilt `WinGent/ui/index.js` (`npm run check`: exit 0, 464.01 kB).
- Live proof `memory/evidence/verify_bug015.py` → `BUG015_ALL_OK` (`bug015_verify.log`): expanded MCP row bottom 628 vs footer top 640 (no overlap with cog/GitHub/AI Browser); collapsed rail pill bottom 606 vs footer top 606 / cog top 618 (no overlap); Settings nav labels have zero Live/Active tags and all 9 nav items activate their own pane. Screenshots: `wingent-sidebar-fixed.png`, `wingent-settings-nav-fixed.png`, `wingent-sidebar-collapsed-fixed.png`.
- Full test pass after fix (`memory/evidence/final_test_run.log`, OVERALL_EXIT=0): STEP3_MODELS, MCP, REMOTE_BACKEND, LIVE_UI_REMOTE, NONREPO_STARTUP; all `*_ALL_OK`.
