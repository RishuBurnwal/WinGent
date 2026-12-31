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
