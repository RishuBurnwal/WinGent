# VERIFIED COMMANDS — AutoCua
Only commands actually run and confirmed. Check here before re-running an install/build/test command.

| Purpose | Doc-suggested command | Actual command that worked | Real output (short) | Date | Platform |
|---|---|---|---|---|---|
| check graphify | `graphify --version` | `graphify --version` | `graphify 0.9.67` (skill 0.9.93 warning) | 2026-12-30 | Windows 11 |
| upgrade graphify | `uv tool install graphifyy` | `uv tool upgrade graphifyy` | `Installed 2 executables: graphify, graphify-mcp`; now `graphify 0.9.139` | 2026-12-30 | Windows 11 |
| refresh skills | `graphify install` | `graphify install --platform claude` / `--platform agents` / `--platform windows` | each printed install success + `/graphify .` | 2026-12-30 | Windows 11 |
| build graph | `/graphify .` | `graphify extract . --code-only` | `14491 nodes, 41454 edges, 361 communities` → graphify-out/graph.json | 2026-12-30 | Windows 11 |
| report+html | (skill) | `graphify cluster-only . --no-label` | `Done - 361 communities. GRAPH_REPORT.md, graph.json and graph.html updated.` | 2026-12-30 | Windows 11 |
| check uv | `uv --version` | `uv --version` | `uv 0.11.17` | 2026-12-30 | Windows 11 |
| check node | `node --version` | `node --version` | `v24.22.0` | 2026-12-30 | Windows 11 |
| check git | `git status` | `git rev-parse --is-inside-work-tree` | `fatal: not a git repository` | 2026-12-30 | Windows 11 |
| run setup (bash, no stdin redirect) | `setup_windows.bat` | `printf '\nn\nn\n\n\n' \| cmd //c "call C:\Users\rishu\Desktop\AutoCua-main\setup_windows.bat" > /tmp/autocua_setup4.log 2>&1` | `[OK] Browser agent built` / `[OK] Android agent built` / `Setup complete` | 2026-12-31 | Windows 11 |
| manual deps reinstall | (script step) | `uv pip install --python "venv/Scripts/python.exe" -r requirements_windows.txt` | installed all packages, exit 0 | 2026-12-31 | Windows 11 |
| manual cargo build | (script step) | `export PATH="<winget mingw64 bin>:$HOME/.cargo/bin:$PATH"; cd AutoCua && cargo build --release` | `Finished release profile [optimized] target(s) in 4m 36s`, `CARGO_EXIT=0` | 2026-12-31 | Windows 11 |
| import native agent | `python -c "import AutoCua.browser.agent"` | `venv/Scripts/python.exe -c "import AutoCua.browser.agent"` | rebuild 4m27s, `browser import ok`, `AutoCua/agent_native.pyd` 12 MB | 2026-12-31 | Windows 11 |
| launch standalone | `python autocua.py` | `venv/Scripts/python.exe autocua.py` | log: `[ui] Opening the pywebview window.`; window "AutoCua" (PID 18800); `GET /` → 200 | 2026-12-31 | Windows 11 |
| capture window | (none) | PowerShell GetWindowRect + PrintWindow → `memory/evidence/standalone-launch.png` | `window 1136 x 690 at 51,51`, `printwindow=True saved` | 2026-12-31 | Windows 11 |
| UI deps + rebuild | `npm install` / `npm run build` in `AutoCua/ui` | `cd AutoCua/ui && npm install` then `npm run check` | `added 26 packages`; `tsc --noEmit` + `vite build` OK, `/index.js 442.72 kB`, `UI_CHECK_EXIT=0` | 2026-12-31 | Windows 11 |
| JS/Python syntax | `node --check` / `py_compile` | `node --check AutoCua/ui/script.js`; `venv/Scripts/python.exe -m py_compile AutoCua/llm_provider/custom/*.py AutoCua/ui/service.py` | `JS_OK`, py_compile exit 0 | 2026-12-31 | Windows 11 |
| backend custom-API live test | (self-written) | `venv/Scripts/python.exe memory/evidence/live_test_custom_api.py` (mock API on :28199 started by test) | `45/45 checks pass`, `TEST_EXIT=0`; output `memory/evidence/custom-api-live-test.txt` | 2026-12-31 | Windows 11 |
| mock custom API server | (self-written) | `venv/Scripts/python.exe memory/evidence/mock_custom_api.py 28199` (BACKGROUND) | paths `/ok/v1/models|chat/completions|messages|responses`, `/fail/v1/...` → 500, `/__log`, `/__reset` | 2026-12-31 | Windows 11 |
| launch app for UI test | `python autocua.py` | `AutoCua_DATA_DIR="C:/Users/rishu/AppData/Local/Temp/autocua-ui-test" AUTOCUA_API_TOKEN="uitesttoken123" venv/Scripts/python.exe autocua.py > /tmp/autocua-ui-run.log 2>&1` (BACKGROUND) | `[ui] Opening the pywebview window.`, HTTP 200 on :27321 | 2026-12-31 | Windows 11 |
| call app API from curl | (none) | `curl -s -H "X-AutoCua-Token: uitesttoken123" http://127.0.0.1:27321/api/custom-providers` (also `/api/providers`, `/api/keys/status`, `/api/fallback`, `/api/last-selection`) | all 200 JSON; without token → 403 `Forbidden` | 2026-12-31 | Windows 11 |
| UI live flow + screenshot | (none) | Freebuff preview browser opened `http://127.0.0.1:27321/?token=uitesttoken123`; preview clicks/typing + `preview_debug screenshot savePath=memory/evidence/...` | screenshots `other-api-form.png`, `other-api-form-filled.png`, `other-api-saved.png`, `settings-custom-provider.png`, `chat-model-custom.png`, `chat-live-run.png` | 2026-12-31 | Windows 11 |
| mock request summary | (none) | `curl -s http://127.0.0.1:28199/__log` after live UI agent run | 53 POSTs; first: Bearer key, model `mock-model`, `max_tokens 32768`, `reasoning_effort low`, `tool_choice auto`, 22 tools, 2 messages, 0 image parts → `memory/evidence/ui-live-run-summary.txt` | 2026-12-31 | Windows 11 |

## Notes
- In Git Bash use `cmd //c "call C:\...\setup_windows.bat"` with piped newlines
  (`printf '\n\n'`) for the `pause` prompts. Do NOT put `< /dev/null` inside the cmd quoted
  string (cmd treats it as a path → "The system cannot find the path specified").
- The background `process` tool ran cmd commands with a mangled path in this environment; use
  `run_terminal_command` with `process_type: BACKGROUND` and plain bash commands instead.
- mingw64 bin path: `C:\Users\rishu\AppData\Local\Microsoft\WinGet\Packages\BrechtSanders.WinLibs.POSIX.UCRT_Microsoft.Winget.Source_8wekyb3d8bbwe\mingw64\bin`
| Settings 2.0 backend live test | (self-written) | `AutoCua_DATA_DIR=<temp> venv/Scripts/python.exe memory/evidence/live_test_settings2.py` while app runs via `main.py` (token uitesttoken123) + mock :28199 | `48/52`; 4 timing-related test fails re-checked by hand (chat files present, `/api/chats/chat_1a2c8e7cc97` exchanges 1, export saved) → `memory/evidence/settings2-live-test.txt` | 2026-12-31 | Windows 11 |
| Launch app via main.py | `python main.py` | `AutoCua_DATA_DIR="C:/Users/rishu/AppData/Local/Temp/autocua-settings2" AUTOCUA_API_TOKEN="uitesttoken123" venv/Scripts/python.exe main.py > /tmp/autocua-main-run.log 2>&1` (BACKGROUND) | `[ui] Opening the pywebview window.`, `/api/providers` → 5 fixed providers | 2026-12-31 | Windows 11 |
| UI build | `npm run check` / `npm run build` in `AutoCua/ui` | `cd AutoCua/ui && npx tsc --noEmit; npm run build` | TSC_EXIT=0, BUILD_EXIT=0, `/index.js 453.16 kB` | 2026-12-31 | Windows 11 |
| Settings 2.0 UI checks | (none) | preview evaluate on `#modelConfigProviderDropdown` → OpenAI → `#fetchModelsBtn` → `#modelSelectAll`; nav click checks | 6 dropdown items (5 fixed + Mock OpenAI API (Other API)); 4 models built-in list; tick-all 4→0→4; partial indeterminate; console empty after reload | 2026-12-31 | Windows 11 |
| Fetch models at API-key add time | (none) | live UI: type key → click row "Fetch models" / footer Save; curl `/api/providers` | panels appear under Groq and OpenAI rows, tick-all + Save selection work, `/api/providers` shows only ticked OpenAI models, console `[]`; `memory/evidence/settings2-fetch-models.png` | 2026-12-31 | Windows 11 |
| Live-only models test | (self-written) | `venv/Scripts/python.exe memory/evidence/live_test_live_models.py` (app via main.py + mock :28199) | 14/15 (fail = test text expectation; real error "The API did not list any models"); `memory/evidence/live-models-test.txt` | 2026-12-31 | Windows 11 |
| Live-only + grouped UI check | (none) | preview evaluate on home `#chatModelDropdown`, settings `#modelPickList .model-group`, `#fetchModelsOverlay`, `#fetchModelsCloseBtn` | groups by provider, tick-all 2→0→2, save selection filters main page, Fetch window has ✕ and shows honest 401 error, console `[]`; screenshots `live-models-window.png`, `live-models-selection.png`, `home-models-grouped.png` | 2026-12-31 | Windows 11 |
| real pywebview capture | `venv/Scripts/python.exe memory/evidence/capture_pywebview.py` | `WINGENT_UI=webview` inside script; DPI-aware Win32 + ImageGrab | `WINDOW {'title': 'WinGent', 'class': 'WindowsForms10...', 'rect': (32,32,1452,895), 'client': (1402,816)}`, `APP_EXIT_CODE 0`; shots in `memory/evidence/wingent-pywebview-*.png` | 2026-12-31 | Windows 11 |

## 2026-12-31 — cleanup/features verification commands (all exit 0 unless noted)
- `cd WinGent/ui && npm run check` -> UI built `index.js 466.97 kB`.
- `venv/Scripts/python.exe memory/evidence/test_remote_backend.py` -> `REMOTE_BACKEND_ALL_OK` (tailscale toggle block now read-only so serve config untouched).
- `venv/Scripts/python.exe memory/evidence/test_mcp.py` -> `MCP_ALL_OK` (13 tools).
- `venv/Scripts/python.exe memory/evidence/test_step3_models.py` -> `STEP3_MODELS_ALL_OK`.
- `venv/Scripts/python.exe memory/evidence/test_tailscale_serve.py` -> `TAILSCALE_SERVE_TEST_OK`, `SERVE_RESTORED http://127.0.0.1:17581`.
- `venv/Scripts/python.exe memory/evidence/live_remote_input_audio_test.py` -> `LIVE_REMOTE_INPUT_AUDIO_ALL_OK` (click `down/up` 1, key 14, typed `wingent`, audio frames 229→386, viewer track live).
- `venv/Scripts/python.exe memory/evidence/test_telegram_remote.py` -> `TELEGRAM_REMOTE_ALL_OK` (live photo messages message_id 10/11, code rotated).
- `venv/Scripts/python.exe memory/evidence/test_logs_services.py` -> `LOGS_SERVICES_ALL_OK`.
- `venv/Scripts/python.exe memory/evidence/live_remote_ui_test.py` -> `LIVE_UI_REMOTE_ALL_OK` (13 MCP tools, service card finds Tailscale, Logs panel shows cleared event).

## 2026-12-31 — restart, live app tests, browser-agent AutoCue fix
- Live app launched with `WINGENT_UI=webview WINGENT_API_TOKEN=livetest123 PYTHONUNBUFFERED=1 venv/Scripts/python.exe -m WinGent.ui.service > /tmp/wingent_live.log 2>&1` (background 10816, `http://127.0.0.1:27321`, header `X-WinGent-Token: livetest123`).
- Live API: `/api/providers` 200 (Token Harbor + Fake loggings `gpt-4o` with thinking `off/low/medium/high/max`); `/api/mcp/status` 60 tools; `/api/models?provider=custom_253af139&refresh=1` source=api 6 models selected `['gpt-4o']`.
- Live computer run (POST `/api/start-agent` mode=computer, Fake loggings, effort high): fake logger acting request system 40040 chars, Default Soul exact `soul_exact True`, skills block with `- browser:` and `- libreoffice_calc:`, `reasoning_effort=high`; test chat deleted -> 404.
- Live UI in preview (`127.0.0.1:27321`): chat picker model IDs only, Thinking Off/Low/Medium/High/Max; Settings AI Agents no Provider dropdown/Naam/display-name fields; Fetch models dialog "6 model(s) fetched live from the API", Save selection kept `['gpt-4o']`; screenshots `memory/evidence/live-settings-ai-agents.png`, `live-fetch-models-dialog.png`.
- AutoCue fix: overwrote `C:\Users\rishu\.AutoCua\AutoCuaBridge` with current WinGentBridge files (backup removed); live browser run (POST `/api/start-agent` mode=browser, Fake loggings, effort low) relaunched Chrome with `--disable-extensions-except=C:\Users\rishu\.WinGent\WinGentBridge`; chrome://extensions shows `WinGent 0.4.0` ID `olpplbfbjlmdbgchkfedcnknkadjcici`, side panel UI tree has `WinGent`, `Made To Do !`, `Message WinGent…` and zero AutoCue/AutoCua matches; screenshot `memory/evidence/live-browser-agent-sidepanel.png`; test chats deleted, `/api/chats` count 0. Full log `memory/evidence/live_browser_autocue_test.txt`.
- 2026-12-31: `venv/Scripts/python.exe memory/evidence/live_models_search_ui.py` (running app :27321 token livetest123, headless Edge CDP) → `live_models_search_ui.txt` `LIVE_MODELS_SEARCH_UI: ALL_OK`; screenshot `live-models-search.png`.
- 2026-12-31: `venv/Scripts/python.exe memory/evidence/test_chrome_restore.py` → `chrome_restore_test.txt` `CHROME_RESTORE_TEST: ALL_OK` (throwaway Chrome profile).
- 2026-12-31: probes `probe_chrome_flags.py` (load-extension ignored; disable-extensions-except hides other extensions) and `probe_cdp_load_unpacked.py` (CDP Extensions.loadUnpacked works on temp profile only).
- 2026-12-31 restart: killed old app PID tree, launched `WINGENT_UI=webview WINGENT_API_TOKEN=livetest123 PYTHONUNBUFFERED=1 venv/Scripts/python.exe -m WinGent.ui.service > memory/evidence/live-full-app-2.log 2>&1` (background process tool), up on :27321 after 1s.
- 2026-12-31: `python memory/evidence/live_chrome_restore_run.py` → `live_chrome_restore_run.txt` `LIVE_CHROME_RESTORE_RUN: ALL_OK` (12/12; real browser run + Chrome restore; test chat deleted).
- 2026-12-31: `venv/Scripts/python.exe memory/evidence/live_telegram_test.py` → `live_telegram_test.txt` `LIVE_TELEGRAM: ALL_OK` (10/10; real bot getMe/getWebhookInfo, real replies message ids 31–34).
- Helper scripts: `memory/evidence/chrome_state.ps1` (Chrome main cmdlines, extension renderer count, Secure Preferences entries, windows), snapshot `memory/evidence/chrome_after_restore.txt`.


## 2026-12-31 late — fresh-eyes fixes, Chrome restore, models UI, Telegram flow, token cleanup
- `node --check WinGent/ui/script.js` -> exit 0.
- `venv/Scripts/python.exe memory/evidence/test_chrome_restore.py` -> `CHROME_RESTORE_TEST: ALL_OK`.
- `venv/Scripts/python.exe memory/evidence/live_chrome_restore_run.py` (restarted app, real UI browser run) -> `LIVE_CHROME_RESTORE_RUN: ALL_OK` **12/12**; first attempt `LIVE_CHROME_RESTORE_RUN: FAILED` (saved `live_chrome_restore_run_first_attempt.txt`).
- `venv/Scripts/python.exe memory/evidence/live_terminal_browser_hook.py` -> `LIVE_TERMINAL_BROWSER_HOOK: ALL_OK` **7/7** (terminal run_agent browser path; after run Chrome `--restore-last-session`, ext 4, 5 windows).
- `venv/Scripts/python.exe memory/evidence/live_models_search_ui.py custom_500c892b` -> `LIVE_MODELS_SEARCH_UI: ALL_OK` (105 live models, scope `Other API · provider: custom_500c892b`, 0 console errors).
- `venv/Scripts/python.exe memory/evidence/live_telegram_agent_flow.py` -> **23/23 ALL_OK** `LIVE_TELEGRAM_AGENT_FLOW: ALL_OK` (real Bot API ids; token never printed; chat A `chat_1a2cd58efe4` -> chat B `chat_1a2cd594108`, task `screen dekho aur batao`).
- Token cleanup: 1082 raw token occurrences replaced across `live-full-app-2..5.log`; re-scan `memory/` 0 raw occurrences.
- Restart: `WINGENT_UI=webview WINGENT_API_TOKEN=livetest123 PYTHONUNBUFFERED=1 venv/Scripts/python.exe -m WinGent.ui.service > /tmp/wingent_live6.log 2>&1` (background 13620) -> `/api/telegram/status` = `{"bot_username":"RishuAutoCuaBot","connected":true,"pair_code":null}`; log `memory/evidence/live-full-app-6.log` has 0 raw token lines and `[telegram] polling loop is live`.
- `graphify query "..."` -> `memory/evidence/graphify-scope-review-2026-12-31.txt` (15913 nodes graph, truncated answer).

- 2026-12-31 late audit: `venv/Scripts/python.exe memory/evidence/check_bug025_tabs_flake.py` -> `check_bug025_tabs_flake.txt`: cycles 1-2 `tabs attempt 1/2: OK in 0.00s (0 agent tabs)`; restore failed both cycles + cleanup (`could not close WinGent-taken Chrome (pid 29280)`); cleanup snapshot `EXTENSION_RENDERER_COUNT=1 TAKEN_BY_WINGENT_COUNT=1`; manual `taskkill /F /T /PID 29280` + `chrome.exe` -> `MAIN 24736`, `EXTENSION_RENDERER_COUNT=5`, `TAKEN_BY_WINGENT_COUNT=0`, OpenRouter tab. BUG025_TABS_CHECK exit 1 only because restore failed (new BUG-027), tabs did not time out.
- 2026-12-31 (BUG-027..031 batch): `venv/Scripts/python.exe -m py_compile WinGent/utils/chrome_restore.py WinGent/agent_launcher.py WinGent/{windows,mac,linux}/remote_connection/telegram/service.py` → exit 0 (`PY_OK`).
- 2026-12-31: `export PATH="<winget mingw64 bin>:$HOME/.cargo/bin:$PWD/venv/Scripts:$PATH"; cd WinGent && cargo build --release` → `Finished release profile [optimized] target(s) in 6m 17s`, `CARGO_EXIT=0`; `cp WinGent/target/release/agent_native.dll WinGent/agent_native.pyd` → `COPY_OK`; `venv/Scripts/python.exe -c "from WinGent.browser.agent import Bridge"` → `BRIDGE_IMPORT_OK`.
- 2026-12-31: `venv/Scripts/python.exe memory/evidence/test_chrome_restore_fixes.py` → `test_chrome_restore_fixes.txt` **8/8 ALL_OK** `CHROME_RESTORE_FIX_TEST: ALL_OK` (immediate startup-race restore, named profile preserved, retry/fallback taskkill).
- 2026-12-31: `venv/Scripts/python.exe memory/evidence/test_telegram_fixes.py` → `test_telegram_fixes.txt` **8/8 ALL_OK** `TELEGRAM_FIX_TEST: ALL_OK` (httpx/httpcore quiet in all 3 services, queued bare new chat ready-phase behavior).
- 2026-12-31: app restart: `WINGENT_UI=webview WINGENT_API_TOKEN=livetest123 PYTHONUNBUFFERED=1 venv/Scripts/python.exe -m WinGent.ui.service > /tmp/wingent_live7.log 2>&1` (background 22120) → HTTP 200, Telegram `{"bot_username":"RishuAutoCuaBot","connected":true}`; token-free log `memory/evidence/live-full-app-7.log`.
- 2026-12-31: `venv/Scripts/python.exe memory/evidence/live_attach_mode_run.py` → `live_attach_mode_run.txt` **12/12 ALL_OK** `LIVE_ATTACH_MODE_RUN: ALL_OK` mode `dedicated-fallback` (real browser run 2 mock LLM calls, user Chrome pid 24736 never closed, dedicated fallback restored).
- 2026-12-31: `venv/Scripts/python.exe memory/evidence/live_parallel_restore_fix.py` → `live_parallel_restore_fix.txt` **14/14 ALL_OK** `LIVE_PARALLEL_RESTORE_FIX: ALL_OK` (injected failure after take_chrome still restored; 2 parallel tasks 2/2 success 17.2s; restored).
- 2026-12-31 late audit: `graphify query "restore_chrome_extensions find_taken_chrome run_parallel_web_agents _parse_new_chat_task _maybe_run_next_queued applyFetchPopupSearch httpx start_bot"` -> `memory/evidence/graphify-audit-2026-12-31.txt`.

## 2027-01-01 — BUG-032 restore→next-run race
- `graphify query "quit_chrome_on take_profile restore_chrome_extensions chrome_on end_session"` -> 15913-node graph, community 22 (`bridge.rs` `quit_chrome_on`/`chrome_on`/`end_session`, `browser.rs` `profile_locked_by_live_chrome`).
- `venv/Scripts/python.exe memory/evidence/repro_restore_race_suspended.py` (before fix) -> `repro_restore_race_suspended_before.txt`: `take_chrome(profile) after 30.3s -> err=ScannerError('Chrome is running on ... without the WinGent extension and could not be quit from here...')`, `REPRO_RESULT: BUG_REPRODUCED`.
- `export PATH="<winget mingw64 bin>:$HOME/.cargo/bin:$PWD/venv/Scripts:$PATH"; cd WinGent && cargo build --release` (BACKGROUND, log /tmp/cargo_build_bug032.log) -> `Finished release profile [optimized] target(s) in 6m 19s`, `CARGO_EXIT=0`. Note: foreground tool call times out at ~295 s; run cargo in BACKGROUND.
- `cp WinGent/target/release/agent_native.dll WinGent/agent_native.pyd` -> failed (`Device or resource busy`) while app pid 29044 held the pyd; after `taskkill /F /T /PID 29044` copy succeeded (12,034,048 bytes), `from WinGent.browser.agent import Bridge` -> `BRIDGE_IMPORT_OK`.
- `venv/Scripts/python.exe memory/evidence/repro_restore_race_suspended.py` (after fix) -> `repro_restore_race_suspended_after.txt`: `The Chrome on this profile did not close on session-end; closing it with taskkill.` + `take_chrome(profile) after 24.0s -> err=None`, `REPRO_RESULT: FIXED_OK`.
- `venv/Scripts/python.exe memory/evidence/live_restore_then_next_run_fix.py` -> `live_restore_then_next_run_fix.txt` **16/16 ALL_OK** `LIVE_RESTORE_THEN_NEXT_RUN_FIX: ALL_OK` (suspended starting Chrome quit; run A failure→restore→immediate run B 2/2 success 32.3 s, 2 mock LLM calls, restored; user Chrome 24736 alive).
- Independent re-check: `venv/Scripts/python.exe memory/evidence/repro_restore_race2.py` -> B 2/2 success 25.0 s err=None, 2 mock LLM calls; `memory/evidence/chrome_state.ps1` after: `MAIN 24736`, `EXTENSION_RENDERER_COUNT=5`, `TAKEN_BY_WINGENT_COUNT=0`.
- App restart: `WINGENT_UI=webview WINGENT_API_TOKEN=livetest123 PYTHONUNBUFFERED=1 venv/Scripts/python.exe -m WinGent.ui.service > /tmp/wingent_live8.log 2>&1` (background 29284) -> HTTP 200, `/api/telegram/status` = `{"bot_username":"RishuAutoCuaBot","connected":true,"pair_code":null}`, token-free log `memory/evidence/live-full-app-8.log` (0 raw token hits).

## 2027-01-01 — BUG-033..037 live re-check
- `cd WinGent && cargo build --release` (BACKGROUND) -> `Finished release profile [optimized] target(s) in 11m 20s`, `CARGO_EXIT=0`; copy dll -> `WinGent/agent_native.pyd`; app restart log `/tmp/wingent_live10.log`.
- `venv/Scripts/python.exe` GET `/api/browser/status` -> engine Microsoft Edge, extension_installed True, version 0.4.0, extension_id `olpplbfbjlmdbgchkfedcnknkadjcici`, profile_dir `...\WinGent_data\browser_profiles\wingent-edge\chrome`, local_address `127.0.0.1:52104`.
- `PYTHONPATH="$PWD" venv/Scripts/python.exe /tmp/live_edge_dedicated_test.py > memory/evidence/live_edge_dedicated_browser.txt` -> `EDGE_DEDICATED_TEST ALL_OK` (Chrome pid 24736 untouched; Edge pid 4848 launched on wingent-edge profile, connected, restored/closed with no relaunch).
- Preview screenshots after fix: `fix2-sidebar-collapsed-after.png`, `fix2-agentmenu-mascot-after.png`, `fix2-settings-browser-after.png`, `fix2-settings-remote-after.png`, `fix2-fetch-models-after.png`.

## 2027-01-01 â€” BUG-040 extension merge + live Browser settings
- `cd WinGent && cargo build --release` -> `Finished release profile [optimized] target(s) in 5m 44s`; copied `target/release/agent_native.dll` -> `WinGent/agent_native.pyd`.
- `venv/Scripts/python.exe` in-place stage: `STAGE1` 711 ms / `STAGE2` 24 ms, id `djjobbfcinmmdnfaaiaephnaaeibccab`, manifest worker `background.6b40d987e7c1.js`, version_name `0.4.0`.
- Live app (PID 28460) + Edge headless with `--load-extension=WinGent/extension`: `/api/browser/status` -> `extension_connected: true`, `extension_id_verified: true`, `engine: Microsoft Edge 159.0.0.0`, `extension_version: 0.4.0`, `local_address: 127.0.0.1:19858`.
- `venv/Scripts/python.exe memory/evidence/live_browser_settings_ui.py` -> `LIVE_BROWSER_SETTINGS ALL_OK`; Explorer opened `file:///C:/Users/rishu/Desktop/AutoCua-main/WinGent/extension`; screenshot `memory/evidence/bug039-browser-settings.png`.

## 2027-01-01 — BUG-041 mode bot fully visible right of sidebar
- `venv/Scripts/python.exe memory/evidence/probe_modebot_fix.py` -> see `memory/evidence/modebot_fix_probe.txt`: rest bot x=255..449 (bar 0..240, no overlap), collapsed bot x=96..290 (bar 0..81), agent menu open bot y=118..387 vs menu y=408..580 with opacity 1, model menu x=732..1006 no overlap.
- `node --check WinGent/ui/chat_input/mode_bot.js` -> OK.

## 2027-01-01 — BUG-042 duplicate instance MCP/Telegram errors
- `venv/Scripts/python.exe memory/evidence/test_dup2.py` -> two real apps: secondary log clean (only fallback port notice + extension-line notice + telegram waiting line), `p1.poll= None`, `p2.poll= None`, remaining wingent processes = 0.
- MCP busy-port test: `MCPServerManager().start({port: busy})` -> `running=false`, `error="Port 27422 is already in use — MCP server is not started here..."`, stderr `''`; free port starts and stops cleanly.
- `venv/Scripts/python.exe memory/evidence/test_telegram_conflict.py` -> `CONFLICT_CALLBACK_OK` (one Conflict line, no traceback).
- `venv/Scripts/python.exe -m py_compile WinGent/mcp/server.py WinGent/windows/remote_connection/telegram/service.py` -> OK.
