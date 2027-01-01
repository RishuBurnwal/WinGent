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

## BUG-016 fix — rebrand native splash video (WinGent wordmark) + real pywebview proof (2026-12-31)
- Root cause confirmed live: `WinGent/ui/intro_animation.mp4` still showed the old "AutoCua" wordmark (saved before-frame `memory/evidence/BUG-016-pywebview-splash-auto.png`).
- Rebuilt the video via `memory/evidence/rebuild_intro_video.py`: same 2280x1344, 60 fps, 400 frames, 6.6667 s, H.264 yuv420p, same bot animation; central text band (y 618–744) replaced with "Automatic Computer use agent" rising 1.50–2.05 s, collapsing 3.25–3.72 s, "WinGent" in 3.55–4.30 s, shimmer 4.50–5.50 s, fade-out 5.75–6.55 s. New file 816,688 bytes. Previews checked: `memory/evidence/BUG-016-intro-preview-win.png`.
- Fixed `memory/evidence/capture_pywebview.py` to be DPI-aware (`SetProcessDpiAwareness(2)`) so Win32 rect matches ImageGrab physical pixels, and to find the venv child process window.
- Real pywebview window proof (`WINGENT_UI=webview`, isolated data dir, `wingent.py`; log `memory/evidence/pywebview_shell_proof.log`, `pywebview_capture.log`): window title `WinGent` (class `WindowsForms10.Window.8.app.0.aec740_r46_ad1`, rect 32,32–1452,895, client 1402x816), splash frames show WinGent wordmark + team, main UI shows sidebar MCP toggle row + settings cog above footer with no overlap. Screenshots: `wingent-pywebview-splash.png`, `wingent-pywebview-splash-tagline.png`, `wingent-pywebview-main.png`, `wingent-pywebview-title.png`, `wingent-pywebview-mcp-toggle.png`, `wingent-pywebview-sidebar-bottom.png`. App closed with WM_CLOSE, exit code 0.

## 2026-12-31 — Fresh-eyes cleanup, remote/audio proof, Telegram QR, services, activity logs, intro prompts
- Cleaned MCP/Remote: removed unused imports across MCP/Remote (`mcp/tools.py`, `mcp/config.py`, `remote/build_native.py`, `direct.py`, `host_app.py`, `media.py`, `rtc_host.py`, `server.py`), dead branch in `mcp/tools.py`, simplified `transfer.save_upload` clipboard grouping, removed wild `drop_target` downloads fallback.
- Fixed BUG-017 remote audio (`RemoteAudioTrack` timing + packed s16 frame). Live proof in `memory/evidence/remote_input_audio_test.log`: viewer click focused real Tk Entry (`down`/`up` 1), keyboard typed `wingent` into it (14 key events), audio frames 229→386, track live, silent fallback (no soundcard installed).
- Telegram `/remote` added in `threads.../telegram/service.py`: sends QR photo to owner with URL, passcode, host key and Refresh QR/Change code buttons; `/remote rotate` works. Live proof `memory/evidence/telegram_remote_test.log` (messages 10/11 sent, code rotated, handler registered).
- Tailscale logged-in serve test added: `memory/evidence/test_tailscale_serve.py` passed and restored pre-existing serve target `http://127.0.0.1:17581`.
- System services + Tailscale controls: `system_ops.list_services/start_service/start_tailscale`, `tailnet.up`, MCP tools `wingent_list_services` / `wingent_start_service`, `/api/system/services*`, Remote settings System services card. Proof `memory/evidence/logs_services_test.log`.
- Activity logs: `WinGent/utils/activity_log.py`, `/api/logs`, `/api/logs/clear`, controller action hooks, run/milestone/todo/flow/shell hooks, sidebar Logs button + overlay panel. Live UI proof `memory/evidence/live_ui_remote2.log`, screenshot `wingent-logs-panel.png`.
- Intro/resource prompt doc: `memory/intro_animation_prompt.md`.
- Existing tests re-passed: `remote_backend_test2.log`, `mcp_test2.log`, `step3_models_test2.log`.

## 2026-12-31 — Add-models search + Chrome extensions restore
- `WinGent/ui/index.tsx` FetchModelsWindow: search input `#fetchModelsSearch`, clear ✕ `#fetchModelsSearchClear`, counter `#fetchModelsSearchCount`. `WinGent/ui/script.js`: `fetchPopupQuery`, `applyFetchPopupSearch()`, `resetFetchPopupSearch()`; rows hidden instead of removed so ticks survive; tick-all/`updateTickAll` only count visible rows; Enter toggles a single match. `WinGent/ui/css/style.css`: `.model-search-row/.model-search-input/.model-search-clear/.model-search-count/.model-search-empty`, `.model-pick-row[hidden]`. Rebuilt `WinGent/ui/index.js`. Proof: `live_models_search_ui.txt` ALL_OK, `live-models-search.png`.
- Chrome extensions: new `WinGent/utils/chrome_restore.py` (+ calls in `WinGent/ui/service.py` run_agent finally and `WinGent/agent_launcher.py` run_parallel_web_agents) closes a WinGent-taken Chrome (WM_ENDSESSION) and starts it again with `--restore-last-session`, no extension switches, so the person's extensions come back after a browser run. Proof: `chrome_restore_test.txt` ALL_OK. Probes: `probe_chrome_flags.py`, `probe_cdp_load_unpacked.py`.
- Telegram/skills auto-call check (code): Telegram `_run_agent` calls `app_service.start_run_from_telegram` → same run path as the app: prompt = active soul + skills index (`souls.build_run_prompt`), tools = computer agent with auto-loaded matched skill (`DomainKnowledgeService`). No separate tool list in the Telegram bot. No live Telegram chat tested (needs the owner's phone).

## 2026-12-31 — Live restart: Chrome restore after browser run + live Telegram proof
- App restarted (`WINGENT_UI=webview WINGENT_API_TOKEN=livetest123 venv/Scripts/python.exe -m WinGent.ui.service`, log `memory/evidence/live-full-app-2.log`, token lines scrubbed): up on :27321, Telegram bot polling live, 60 MCP tools.
- Chrome restore live proof `memory/evidence/live_chrome_restore_run.py` → `live_chrome_restore_run.txt` **12/12 ALL_OK**: before run normal Chrome (4 extension renderer processes, 11 user-installed extensions, 5 windows); during browser run (`/api/start-agent` mode=browser, Fake loggings `gpt-4o`) Chrome started with `--disable-extensions-except=C:\Users\rishu\.WinGent\WinGentBridge` (pid 18572, 1 extension renderer process); after run end taken Chrome closed, Chrome relaunched `--restore-last-session` with no extension-hiding switch (pid 1720), 6 extension renderer processes, all 11 user-installed extensions still in Secure Preferences, 5 windows restored. App log chrome lines confirm both steps. Test chat deleted.
- Telegram live proof `memory/evidence/live_telegram_test.py` → `live_telegram_test.txt` **10/10 ALL_OK**: app `/api/telegram/status` connected `RishuAutoCuaBot` + app log `[telegram] polling loop is live`; real Bot API `getMe` + `getWebhookInfo` (no webhook); owner `/start` real delivered message ids 31/32, non-owner ignored, owner `/reset` real message id 33, owner `/remote show` real QR photo message id 34; handlers registered start/reset/remote/callback/text. Token never printed; log/evidence scrubbed.


## 2026-12-31 late — fresh-eyes review + live re-proof (Chrome restore, models UI, Telegram flow)
- Fresh-eyes fixes:
  - `WinGent/ui/script.js` `openFetchModelsWindow`: removed leftover `isCustom` reference (ReferenceError after previous cleanup) -> `customProvidersData.some(p => p.id === provider)` scope label; `node --check` OK; live `live_models_search_ui.txt` ALL_OK.
  - `WinGent/utils/chrome_restore.py`: proper ctypes argtypes/restype for Win32 calls (`GetWindowThreadProcessId`, `IsWindowVisible`, `GetClassNameW`, `PostMessageW`, `OpenProcess`, `GetExitCodeProcess`, `CloseHandle`).
  - `WinGent/agent_launcher.py` `run_agent` finally: added missing Chrome restore hook for single-task `kind == "browser"` and not headless.
  - `WinGent/windows/remote_connection/telegram/service.py`: `_parse_new_chat_task` + `_NEW_CHAT_PREFIX` for "new chat me ...", "naya chat ...", "fresh conversation ...", "नए चैट में ..." -> clears history, strips marker, starts new chat without asking Continue/Fresh; queued/follow-up `_run_agent` also clears prior history + strips marker.
  - `WinGent/windows/remote_connection/telegram/service.py`: quiet `httpx`/`httpcore` loggers at WARNING (BUG-026: token was leaking into app logs via httpx request URLs).
- Live proofs (restarted app, logs token-free):
  - `memory/evidence/live_chrome_restore_run.py` -> `live_chrome_restore_run.txt` **12/12 ALL_OK** (UI browser run: taken Chrome -> restore -> `--restore-last-session`, ext renderers back, 11/11 user extensions, 5 windows); screenshot `chrome-restored-extensions.png`; first attempt saved as `live_chrome_restore_run_first_attempt.txt`.
  - `memory/evidence/live_terminal_browser_hook.py` -> `live_terminal_browser_hook.txt` **7/7 ALL_OK** (terminal `run_agent` browser path: took Chrome -> success -> restore hook relaunched normal Chrome, ext 4, 5 windows).
  - `memory/evidence/test_chrome_restore.py` -> `chrome_restore_test.txt` ALL_OK.
  - `memory/evidence/live_models_search_ui.py custom_500c892b` -> `live_models_search_ui.txt` ALL_OK (105 live models, scope label `Other API · provider: custom_500c892b`, search/clear/empty/ticks, 0 console errors).
  - `memory/evidence/live_telegram_agent_flow.py` -> `live_telegram_agent_flow.txt` **23/23 ALL_OK** (real Telegram bot getMe/status/polling, provider picker includes `custom_253af139`, model picker, task via real message, `todo_list` tool auto-call, Skill `pending` auto-load, plain follow-up asks Continue/Fresh, "new chat me screen dekho aur batao" starts new chat B directly with cleaned task `screen dekho aur batao`; token never printed).
  - Token leak cleanup: 1082 raw token occurrences removed from `live-full-app-2..5.log`; restarted app log `live-full-app-6.log` has 0 raw token lines and Telegram connected/polling live.
## 2026-12-31 — BUG-027/028/029/030/031 fixes + attach-primary Chrome live proof
- Files changed: `WinGent/browser/connector/bridge.rs` (attach-primary `take_chrome` with `Launch::{Switched,Attached}`, `launch_chrome_normal`, dedicated `fallback_profile`, `take_profile`, `chrome_gone`/`relaunch`), `WinGent/browser/agent/main_driver/service.rs` (passes dedicated fallback dir to `open_on_chrome`), `WinGent/utils/chrome_restore.py` (JSON pid/exe/cmdline, named-profile parser, retry/fallback `_close_gracefully`, profile-preserving relaunch), `WinGent/agent_launcher.py` (outer `try/finally` around parallel run with restore in `finally`), `WinGent/windows/remote_connection/telegram/service.py` (queued bare `new chat` handled like ready phase in `_run_agent`), `WinGent/mac/remote_connection/telegram/service.py` + `WinGent/linux/remote_connection/telegram/service.py` (`httpx`/`httpcore` WARNING in `start_bot` + `__main__`).
- Rust rebuild: `cargo build --release` → `Finished release profile [optimized] target(s) in 6m 17s`, `CARGO_EXIT=0`; copied `WinGent/target/release/agent_native.dll` → `WinGent/agent_native.pyd` (12,032,000 bytes); `from WinGent.browser.agent import Bridge` OK; app restarted on 127.0.0.1:27321 (HTTP 200, Telegram `RishuAutoCuaBot` connected).
- Proofs: `test_chrome_restore_fixes.py` → `test_chrome_restore_fixes.txt` 8/8 ALL_OK; `test_telegram_fixes.py` → `test_telegram_fixes.txt` 8/8 ALL_OK; `live_attach_mode_run.py` → `live_attach_mode_run.txt` 12/12 ALL_OK (mode dedicated-fallback, real browser run, user Chrome pid 24736 never closed; app log `live-full-app-7.log` token-free); `live_parallel_restore_fix.py` → `live_parallel_restore_fix.txt` 14/14 ALL_OK (injected failure after take_chrome still restored + 2 real parallel tasks 2/2 in 17.2s, restored).
- Doubt check: normal Chrome here does not have an active WinGentBridge worker (wake URL blocked / not loaded), so live attach chose the dedicated fallback; attach-success branch is implemented but not live-verified in the person's normal Chrome. mac/linux Telegram edits verified only by py_compile + AST test (not run on mac/linux). Chrome ended normal after cleanup: only `MAIN 24736` (no switch), `TAKEN_BY_WINGENT_COUNT=0`, extension renderers 4; temporary test png/ps1 removed. One blocked `wake.html` tab opened by the attach probe may remain in the user's normal Chrome window.
- Test-diagnostic fixes only (not app code): `live_chrome_restore_run.py` polls extension renderers up to 60 s and ignores Chrome-bundled Google Docs Offline extension; `live_models_search_ui.py` random CDP port + `taskkill /T` so stale headless Edge cannot answer.

## 2027-01-01 — BUG-032 restore→immediate next-run race fix
- Files changed: `WinGent/browser/connector/bridge.rs` Windows `quit_chrome_on` only (retry lookup + `WM_ENDSESSION` ~9 s, then graceful `taskkill /PID` 3 s, then `taskkill /F /T /PID` 4 s, returning true once `profile_locked_by_live_chrome` is false). Evidence scripts added under `memory/evidence/` (`repro_restore_race_suspended.py`, `repro_restore_race2.py`, `live_restore_then_next_run_fix.py`).
- Proof before fix: `repro_restore_race_suspended_before.txt` → `REPRO_RESULT: BUG_REPRODUCED` (exact `... without the WinGent extension and could not be quit from here` error after 30.3 s on a still-starting/ignoring-WM_ENDSESSION restored-style Chrome).
- Build: `cargo build --release` → `Finished release profile [optimized] target(s) in 6m 19s`, `CARGO_EXIT=0`; copied `WinGent/target/release/agent_native.dll` → `WinGent/agent_native.pyd` (12,034,048 bytes), `BRIDGE_IMPORT_OK`. App restarted (background 29284): HTTP 200 on :27321, Telegram `{"bot_username":"RishuAutoCuaBot","connected":true}`, token-free log `memory/evidence/live-full-app-8.log`.
- Proof after fix: `repro_restore_race_suspended_after.txt` → `REPRO_RESULT: FIXED_OK` (taskkill fallback closed the starting Chrome, `take_chrome` connected); `live_restore_then_next_run_fix.txt` **16/16 ALL_OK** `LIVE_RESTORE_THEN_NEXT_RUN_FIX: ALL_OK` (suspended starting Chrome quit + connected; real run A failure → finally restore → immediate run B 2/2 success in 32.3 s, 2 mock LLM calls, restored again; user Chrome pid 24736 alive). Independent re-check `repro_restore_race2.py`: B 2/2 success in 25.0 s, err=None, 2 LLM calls; final Chrome snapshot `MAIN 24736`, `TAKEN_BY_WINGENT_COUNT=0`, `EXTENSION_RENDERER_COUNT=5`.

## 2027-01-01 — BUG-033..037 fixes verified live (UI screenshots, backend, dedicated Edge run)
- UI fixes (files: `WinGent/ui/index.tsx`, `script.js`, `index.js`, `css/style.css`, `left_bar/left_bar.css`, `chat_input/mode_bot.css`): collapsed sidebar hides clipped Logs row (rail icon stays); `#modeBot` fades out when agent/model menu opens; Fetch Models window is search-only (no Add model row); Remote Control shows only Tailscale + Direct Network (Remote Host card removed); Settings -> Browser pane added with status/Pair again/Local address/meta/3 steps/Open extension folder.
- Backend/cleanup (files: `WinGent/ui/service.py`, `WinGent/remote/server.py`, `WinGent/llm_provider/catalog.py`, `WinGent/llm_provider/custom/service.py`, `WinGent/mcp/*`, `temporal/*`): custom model add/rename/delete routes/store/MCP/temporal removed; remote enabled derived from direct OR tailscale; `/api/browser/status|pair|open-folder` added.
- Browser safety (files: `WinGent/browser/connector/bridge.rs`, `browser.rs`, `WinGent/utils/chrome_restore.py`, `WinGent/agent_launcher.py`, `WinGent/browser/agent/main_driver/service.rs`): extension mode attaches to normal Chrome only when it already has WinGentBridge; never launches/flags/quits normal Chrome; dedicated fallback uses Edge on `browser_profiles/wingent-edge/chrome`; dedicated profiles close only, no relaunch. `PyBridge.take_chrome` fallback name fixed to `wingent-edge` and Python callers pass one arg.
- Build/install: `cargo build --release` -> `Finished release profile [optimized] target(s) in 11m 20s`, `CARGO_EXIT=0`; `agent_native.dll` copied to `WinGent/agent_native.pyd` (12,036,608 bytes); app restarted (new process, log `/tmp/wingent_live10.log`); `/api/browser/status` 200 engine Microsoft Edge, extension 0.4.0 installed, profile `...\WinGent_data\browser_profiles\wingent-edge\chrome`.
- Live proofs:
  - `memory/evidence/live_fix_backend_20261231.txt`: browser status/pair data, remote direct on/off derived state, custom save route 405, no custom catalog funcs/routes.
  - UI screenshots `memory/evidence/fix2-sidebar-collapsed-after.png`, `fix2-agentmenu-mascot-after.png`, `fix2-settings-browser-after.png`, `fix2-settings-remote-after.png`, `fix2-fetch-models-after.png` (DOM: collapsed logsWrap hidden; botOpacity 0 with menu open; browser pane Waiting + meta + local address; remote 2 toggles; fetch search-only, no add input/button, hint "Only ticked models show on the main page.").
  - `memory/evidence/live_edge_dedicated_browser.txt` **EDGE_DEDICATED_TEST ALL_OK**: before/after Chrome main `[24736]`; fallback message printed; `take_chrome()` connected in 22.8s; taken info Edge `msedge.exe` pid 4848 on `browser_profiles\wingent-edge\chrome`; restore closed pid 4848, `dedicated: True`, no Edge main left, Chrome pid 24736 still alive.
- Not live-proven: attach-success path in the person's normal Chrome (WinGentBridge unpacked load/manual step still pending) and actual Edge UI pane Connected state/pair button click; `quit_chrome_on` Edge close worked in the run above.
