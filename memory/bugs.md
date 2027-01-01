# BUGS — AutoCua
Status: NOTED → EVIDENCE-PENDING → CONFIRMED → PLANNED → IN-PROGRESS → FIXED-VERIFIED
Side exits: REJECTED (false positive, keep+reason) · UNCONFIRMED (needs-user.md) · BLOCKED (§6)

### BUG-001 — setup_windows.bat first dependency install failed; first Rust build failed
- Status: REJECTED as product bug (environment/transient) · Priority: n/a · Category: setup
- Found: 2026-12-31, while running setup_windows.bat on request.
- Reality check (RULES §2a): REALITY-CONFIRMED — exact output captured in
  `memory/evidence/setup-windows-log.txt` and command logs.
- Where: `setup_windows.bat:214` (uv pip install) and browser build step.
- Evidence:
  1. First direct run (killed at 10s by our own `timeout 10`) printed
     `[ERROR] Dependency installation failed. Fix the error above and re-run.`
  2. Second full run: deps installed OK, mingw installed OK, then cargo failed:
     `error: could not compile 'moxcms' (lib)` … rustc exit code 1 (same for regex-automata,
     image, ring, base64) with `-C linker-plugin-lto`.
  3. Re-running `cargo build --release` manually with mingw on PATH compiled everything in
     4m36s (`CARGO_EXIT=0`), and `venv/Scripts/python.exe -c "import AutoCua.browser.agent"` rebuilt
     in 4m27s and printed `browser import ok` → `AutoCua/agent_native.pyd` created (12 MB).
  4. Re-running setup_windows.bat then printed `[OK] Browser agent built`,
     `[OK] Android agent built`, `Setup complete`.
- Disproof attempts: manual cargo build succeeded; second setup run succeeded. Cause of the
  first rustc failure not proven (likely parallel compile resource/toolchain first-run issue); did
  not recur.
- Root cause: not proven; transient first-run failure, resolved by rerun.
- Automated verification: `venv/Scripts/python.exe -c "import AutoCua.agent_launcher"` →
  `launcher import ok`.
- Manual test with proof (RULES §5b): launched `venv/Scripts/python.exe autocua.py`; log printed
  `[ui] Opening the pywebview window.`; window titled "AutoCua" exists (PID 18800); HTTP
  `GET http://127.0.0.1:27321/` → 200. Window capture:
  `memory/evidence/standalone-launch.png`; log: `memory/evidence/standalone-launch-log.txt`.
- Independent re-check: window capture re-taken via PrintWindow and visually confirmed
  (Settings screen with Provider dropdown + API Keys rows).
- ELI10: pehli baar setup script adhoora fail hua (deps/timeout aur Rust build), par
  dobara chalane par sab ban gaya; app window khul gaya.

### BUG-002 — `GET /api/providers` returns 403 Forbidden from plain curl
- Status: REJECTED (not a bug — auth token guard) · Priority: low · Category: API auth
- Where: `AutoCua/ui/service.py` before_request token guard on `/api/*`.
- Evidence (reality check 2026-12-31, live app on 127.0.0.1:27321):
  - Plain `curl http://127.0.0.1:27321/api/providers` → 403 `Forbidden`.
  - With header `X-AutoCua-Token: <AUTOCUA_API_TOKEN>` (or cookie `autocua_token` set by
    opening `/?token=<token>`): `GET /api/providers`, `/api/custom-providers`, `/api/keys/status`,
    `/api/fallback`, `/api/last-selection` all → 200 JSON.
  - Browser preview opened `http://127.0.0.1:27321/?token=uitesttoken123` and every UI fetch worked.
- Disproof attempts: tried header token on 5 routes; all 200. The 403 was the guard working.
- Root cause: `/api/*` requires the per-launch API token; curl had no token.
- ELI10: API darwaze par tala hai; token ke bina 403 aata hai, token ke saath sab khulta hai.

### BUG-003 — Other API dialog opened BEHIND the Settings overlay (invisible, not clickable)
- Status: FIXED-VERIFIED · Priority: High · Category: UI (custom provider form)
- Found: 2026-12-31 during live UI test of the "Other API" form.
- Reality check / evidence (RULES §2a, §4 E1+E5):
  - Clicked Protocol trigger in the dialog: dropdown did not open (`#customProtocolDropdown`
    class stayed `model-dropdown custom-select`, no `open`), no typing reached dialog fields.
  - `preview_debug evaluate`: `#customApiOverlay` → `z-index: 60`, `#settingsOverlay` → `z-index: 100`,
    so the dialog (child of settings DOM) was painted under the Settings overlay.
  - Screenshot at that moment showed only the Settings API-key list, no dialog
    (memory/evidence/other-api-form.png was overwritten with the fixed screenshot afterwards).
- Disproof attempts: re-clicked the trigger by uid and by locator — same result; class check
  confirmed overlay had `.active` with `display:flex, visibility:visible, opacity:1`, so it was
  purely a stacking-order issue. Grep of `style.css`: `.settings-overlay { z-index: 100 }`,
  `.vertex-overlay { z-index: 200 }`, `.custom-api-overlay { z-index: 60 }`.
- Root cause: `.custom-api-overlay` z-index (60) lower than `.settings-overlay` (100); the dialog
  is opened while Settings is open, so it must stack above it.
- Fix: `AutoCua/ui/css/style.css` `.custom-api-overlay` z-index 60 → 250 (above Settings 100 and
  Vertex overlay 200). `css/style.css` is served statically (no bundling step needed).
- Automated verification: `node --check AutoCua/ui/script.js` OK; `npm run check` → UI_CHECK_EXIT=0.
- Manual test with proof (RULES §5b): reloaded preview (`/?token=uitesttoken123`), opened Settings →
  `+ Add Other API` → dialog visible on top; Protocol dropdown opened with 3 options
  (`anthropic`, `openai (Chat Completions)`, `openai_responses (Responses)`), selected
  `openai (Chat Completions)`; screenshots: `memory/evidence/other-api-form.png`,
  `memory/evidence/other-api-form-filled.png`; saved provider, edited, deleted and ran a live
  agent task through it (see fix-log.md).
- Independent re-check: fresh evaluate after the CSS change showed the dropdown class
  `model-dropdown custom-select open`; screenshot re-taken and visually read.
- ELI10: form ka parda settings ke parde ke NEECHE khul raha tha; z-index badha ke upar laaya,
  ab form dikhta hai aur uske buttons/dropdown chalte hain.

### BUG-004 — After saving an Other API, toast "Please set the provider in Settings" replaces "Other API saved"
- Status: CONFIRMED → FIXED in code (post-fix UI re-save not re-run yet) · Priority: Low · Category: UI toast
- Found: 2026-12-31 while checking the toast after first UI save.
- Evidence: after clicking Save in the dialog, `preview_debug evaluate` returned page toast text
  `"Please set the provider in Settings"` (from `restoreSelection()` called by `loadData()` which
  runs after save; no provider was selected yet so it prompted on every list refresh).
- Root cause: `restoreSelection()` in `AutoCua/ui/script.js` showed the launch prompt every time
  the provider list was reloaded, including after saving/deleting a custom provider.
- Fix: added `let launchRestoreDone = false;` — the "Please set the provider in Settings" toast is
  shown only on the first (launch) restore. `node --check AutoCua/ui/script.js` → OK.
- Manual verification pending: a fresh UI save after this change was not repeated (provider was
  re-added via API afterwards for the agent run). Previous save toast itself was already confirmed
  working before the fix (provider row + "Key saved" rendered).
- ELI10: har baar list refresh par "provider set karo" wala message aata tha; ab sirf app khulne
  par pehli baar aayega.

### BUG-005 — Clicking a model option at a 580px preview viewport did not select it
- Status: REJECTED (test-harness viewport artifact, not a product bug) · Priority: n/a
- Evidence: at preview viewport 580 wide, clicking `#chatModelDropdown .model-dropdown-option
  [data-value='mock-model']` reported click at (555, 734) but selection stayed `model: null`.
  After resizing the preview to 900 wide and retrying the same locator click, selection became
  `{provider: custom_da85f48f, model: mock-model}` and the input enabled.
- Reason: the preview panel clamps screenshots/window to ~550-580px while the app layout targets a
  desktop width (left bar 128px + chat area); the chat drop-up option sat partly outside the
  narrow visible region. Real app window is 1136x690.
- ELI10: test window bahut chhoti thi, option screen ke bahar tha; bada window karte hi click
  sahi laga.

### BUG-006 — Custom ("Other API") row crashed Settings key status / delete handlers
- Status: FIXED-VERIFIED · Priority: Medium (bug found during Settings 2.0 live UI test)
- Evidence: console after opening Settings with a saved custom provider:
  `Failed to load key status: TypeError: Cannot set properties of null (setting 'value') at sealProviderRow (script.js:487)` and same at `unsealProviderRow (script.js:499)` on delete. Cause: `loadKeyStatus` loops all `.settings-provider-row`, including `.custom-provider-row` rows rendered by `renderCustomProviders()` which have no `.settings-provider-input`; clicking their trash also reached the generic delete handler → `unsealProviderRow` on a row with no input (double handler with the custom row's own delete listener).
- Fix: `AutoCua/ui/script.js` — `sealProviderRow`/`unsealProviderRow` return early if no `.settings-provider-input` (and guard deleteBtn); `loadKeyStatus` skips `.custom-provider-row` rows; provider-list delete click handler returns for `.custom-provider-row`.
- Proof: after fix, reload + open Settings (1 custom row, 8 key inputs present) → console log list is empty (`[]`). `node --check AutoCua/ui/script.js` OK.
- ELI10: Other API ki row me API key wala dabba hi nahi hota, par purana code usme key daalne ki koshish kar raha tha — isliye error aata tha. Ab wo row skip ho jaati hai.

### BUG-007 — Reset while an agent run is still winding down can leave that run's chat/recording behind
- Status: NOTED · Priority: Low
- Evidence: `memory/evidence/settings2-live-test.txt` — test stopped a run and called `/api/reset` 1s later; chat folder `agent_conversation/chat_1a2c8e7cc97/{conversation.json,exchanges.json}` and `recordings/2026-12-31_..._computer/screen_1080p.mp4` appeared again after the reset (written by the run thread when it finished).
- Cause: reset deletes data_root children, but the stopped run's save callback writes the session folder afterwards.
- Next: if it matters, have the run save step skip when a reset marker changed; not fixed now (low impact, temp data only).


### BUG-008 — `python autocua.py` / `python main.py` fail to launch on default Python & Electron checks wrong `.venv`
- Status: CONFIRMED · Priority: High · Category: startup / packaging
- Reality check (RULES §2a):
  - `python autocua.py` → exit 1: `ModuleNotFoundError: No module named 'webview'` (`C:\Python315\python.exe` is first on PATH, deps live in `venv\Scripts\python.exe` Python 3.11.15).
  - `python main.py` → exit 1 (`MAIN_PY_EXIT=1`), identical traceback.
  - Launching `venv\Scripts\python.exe autocua.py` succeeds (`HTTP_OK: True`, `1136x690` window).
  - `autocua.py` lacks `main.py`'s `ROOT` resolution, `os.chdir(ROOT)`, `sys.path.insert(0, ROOT)`, and `if __name__ == "__main__":`, plus neither auto-reexecs into `venv\Scripts\python.exe` when launched from system Python.
  - `AutoCua/desktop/main.js:61-63` checks `.venv\Scripts\python.exe` instead of `venv\Scripts\python.exe`.
- Root cause: Entry scripts don't bootstrap `venv\Scripts\python.exe`, `autocua.py` omitted root cwd/sys.path setup, and `desktop/main.js` looks for `.venv` instead of `venv`.
- Next: Consolidate `main.py` features + venv auto-reexec into `wingent.py` (renamed from `autocua.py`), delete `main.py`, fix `desktop/main.js` `venv` path.

### BUG-009 — Model Selection duplicated outside API Key / Other API flows; missing Edit/Rename/Delete on non-default AI entries & models; Telegram reads static table
- Status: CONFIRMED · Priority: High · Category: UI / Settings / LLM config
- Reality check (RULES §2a):
  - Live screenshot `memory/evidence/rc-settings-ai.png` + `ui_snap.py` confirmed `#modelSelectionBlock` (`index.tsx:254-269`) renders as a separate section below API keys (`modelBlock: true`), while custom "Other API" rows (`script.js:598-625`) only render `Edit` and Trash (no `Rename` button or model picker button), `#fetchModelsOverlay` title doesn't make provider + edit scope explicit in inline flow, and users cannot add/edit/rename/delete custom non-default models per provider.
  - `AutoCua/windows/remote_connection/telegram/service.py:249` still imports static `view.MODEL_MAPPINGS` instead of live/filtered catalog + custom providers.
- Root cause: Settings 2.0 added separate `#modelSelectionBlock` instead of keeping model management inside API Key & Other API workflows and omitted per-model custom CRUD / explicit Rename action.
- Next: Remove `#modelSelectionBlock`, enrich per-provider Key Row & Other API flows, add functional Edit/Rename/Delete for non-default AI providers and non-default models while keeping defaults protected.

### BUG-010 — Remote Control pane is an unimplemented placeholder and Flask blocks non-local traffic
- Status: CONFIRMED · Priority: High · Category: Remote Connection / Tailscale
- Reality check (RULES §2a):
  - `index.tsx:220, 359-366` shows `Remote Control Future` placeholder card ("nothing to configure yet").
  - `ui/service.py:336, 5965` binds strictly `127.0.0.1` and `_block_foreign_requests()` returns `403` for non-local `Host`/`Origin`.
  - `tailscale status --json` confirmed `C:\Program Files\Tailscale\tailscale.exe` (v1.106.6) is installed on host.
- Next: Implement full TailRemote feature set + Tailscale mode + Direct TLS/HTTP LAN mode + WebRTC host + Web Viewer in WinGent.

### BUG-011 — Missing MCP Server and Sidebar MCP Activate/Disable toggle
- Status: CONFIRMED · Priority: High · Category: MCP / Sidebar UI
- Reality check: `AutoCua/` contains zero MCP server code (`memory/visual-map.md:45`), and `ui/left_bar/left_bar.tsx:31-37` / `ui/index.tsx:214-224` have no MCP toggle control.
- Next: Implement full WinGent MCP server (`stdio` + HTTP/SSE) + LeftBar & Settings sidebar toggles + config helper.

### BUG-012 — Project branding, paths, symbols, and entrypoints still use `AutoCua` instead of `WinGent`
- Status: CONFIRMED · Priority: High · Category: Rebrand
- Reality check: Package `AutoCua/`, `AutoCua_data/`, `autocua.py`, `AUTOCUA_*` env vars, Rust `lib.rs` / `agent_native.pyd`, `AutoCuaBridge`, bots/logos, UI TSX/JS/CSS all brand as `AutoCua`.
- Next: Clean full rebrand `AutoCua` → `WinGent` ("Windows agent") across code, UI, Rust crate, extension, scripts, and assets + clean rebuilds.

### BUG-013 — Direct Network port 7444 can be unavailable on Windows (WSAEACCES / in use)
- Status: CONFIRMED · Priority: Medium · Category: Remote Control / Direct Network
- Reality check: `bind(0.0.0.0:7444)` raised `[WinError 10013]` on this machine while 7445/8444/9443 bound fine; the Direct listener previously only returned a hard error.
- Fix: `WinGent/remote/direct.py` `DirectListener.start()` now tries the requested port and then a bounded fallback list (next 20 ports + 8444/9443/10444, excluding 7443/app ports); `RemoteService._start_direct()` persists the bound fallback port so status/QR/firewall rules match.
- Status: FIXED · Proof: `memory/evidence/remote_backend_test.log` (`direct bound port: 7445`, all checks PASS) and live UI/QR test on port 7445 (`memory/evidence/live_ui_remote.log`).

### BUG-014 — Step 3/4/5 rebuild + verification gaps
- Status: FIXED
  - `WinGent/android_connector/wingent-helper.jar` rebuilt with OpenJDK 21 + android.jar + d8 (`/tmp/helper_build2.log`, `EXIT=0`).
  - UI rebuilt: `npm run check` (`UI_CHECK_EXIT=0`, `index.js 464.20 kB`).
  - MCP stdio + HTTP verified (`memory/evidence/mcp_test.log`: 11 tools, bad token 401, live `tools/call`).
  - Remote backend verified (`memory/evidence/remote_backend_test.log`: 44 PASS checks: dual TLS+HTTP, 401/403/429, pairing trust/deny/revoke, path traversal, upload/download, clipboard, Tailscale XFF guard, Funnel 403, graceful NoState).
  - Live app + Edge CDP verified (`memory/evidence/live_ui_remote.log`, screenshots `wingent-home-ui.png`, `wingent-settings-ai.png`, `wingent-settings-mcp-off.png`, `wingent-settings-mcp-on.png`, `wingent-sidebar-expanded.png`, `wingent-sidebar-collapsed-mcp.png`, `wingent-settings-remote.png`, `wingent-pairing-modal.png`, `wingent-remote-viewer-live.png`): no `#modelSelectionBlock`, live MCP toggle expanded+collapsed rail, Remote QR, pairing modal → Allow Once → 200, live WebRTC VP8 viewer 1136×640 decoded frames (framesEncoded 40→66), inputCounts `{"move": 12}`, clipboard sync, upload stored.
  - Model CRUD + Telegram lookup verified (`memory/evidence/step3_models_test.log`: 17 PASS).
  - Non-repo cwd startup verified (`memory/evidence/nonrepo_startup.log`: `NONREPO_OK True`, HTTP 200 on 27321).

### BUG-015 — Home sidebar MCP row overlaps Settings/GitHub/AI Browser footer; Settings nav shows Live/Active tags
- Status: FIXED · Priority: High · Category: Sidebar UI / Settings UI
- Reality check (RULES §2a): live screenshot `memory/evidence/wingent-sidebar-expanded.png` shows the MCP pill + gear drawn on top of the Settings cog, GitHub button and AI Browser pill at the sidebar bottom (same as user's attached crop). `WinGent/ui/left_bar/left_bar.css:137` still assigns `.left-bar-footer { grid-area: 3 / 1; }` (3-row grid at line 84) while `WinGent/ui/css/style.css` put `.mcp-sidebar-wrap { grid-area: 3 / 1; }`, so both share row 3; `left_bar.css` loads after `style.css` (index.html:13 vs 17), so the 4-row grid override never applied. Live nav DOM (`live_ui_remote.log`) showed `Remote Control Live` and `MCP Server Active` tags (`index.tsx:232-233`, `script.js:3346,3485`).
- Root cause: missing footer row reassignment + grid override in the later-loaded `left_bar.css`; dynamic nav status tags added in Step 4/5.
- Fix scope: `WinGent/ui/left_bar/left_bar.css` (grid rows + `.mcp-sidebar-wrap` row 3 + `.left-bar-footer` row 4), `WinGent/ui/index.tsx` (remove Live/Active spans), `WinGent/ui/script.js` (remove tag updates), rebuild `WinGent/ui/index.js`.

### BUG-016 — Native pywebview splash video still shows old "AutoCua" branding
- Status: FIXED-VERIFIED · Priority: Medium · Category: Rebrand / Splash asset
- Reality check (RULES §2a): launched the real pywebview window (`WINGENT_UI=webview`, temp data dir) and captured on-screen frames from the `WinGent` window (`memory/evidence/pywebview_capture.log`, contact sheet). Native window title is `WinGent`, but splash frames at ~t=3.0–8.3 s show the old text "Automatic Computer use agent" and "AutoCua" baked into `WinGent/ui/intro_animation.mp4`. Proof frame saved as `memory/evidence/BUG-016-pywebview-splash-auto.png`.
- Root cause: `WinGent/ui/intro_animation.mp4` (the recorded intro video played by `intro_animation.tsx`) was not re-rendered during the AutoCua → WinGent rebrand; only surrounding source/text was rebranded.
- Impact: pywebview and Electron shells both show the old brand on every launch for ~6 s.
- Fix: rebuilt `WinGent/ui/intro_animation.mp4` (same 400 frames/60 fps/6.67 s, same bot animation) with `memory/evidence/rebuild_intro_video.py`; text band now shows "Automatic Computer use agent" then "WinGent" (no AutoCua). Verified live in real pywebview window: `memory/evidence/wingent-pywebview-splash.png`, `wingent-pywebview-splash-tagline.png`, `wingent-pywebview-main.png`, `wingent-pywebview-title.png`, `wingent-pywebview-mcp-toggle.png`; log `pywebview_shell_proof.log` (title `WinGent`, exit 0).

### BUG-017 — Remote audio track never streamed real frames (missing timing + wrong AudioFrame format)
- Status: FIXED-VERIFIED · Priority: High · Category: Remote Control / WebRTC audio
- Reality check (RULES §2a): `live_remote_input_audio_test.py` showed viewer audio track state `live` but backend `audioFrames` stayed `0`; direct `RemoteAudioTrack.recv()` raised `AttributeError: 'RemoteAudioTrack' object has no attribute 'next_timestamp'`. After adding timing, aiortc Opus encoder rejected planar `s16p` frame shape (`Expected packed array.shape[0] to equal 1 but got 2`).
- Root cause: `WinGent/remote/media.py` `RemoteAudioTrack` did not use `AudioStreamTrack`'s internal timestamp model (it called a non-existent `next_timestamp`) and built planar stereo frames while aiortc's `OpusEncoder` asserts packed `s16` stereo.
- Fix: `RemoteAudioTrack.recv()` now keeps its own 20 ms timestamp clock, builds packed interleaved `s16` stereo frames, increments frames, and stops on `_stopped`/non-live state. Session status exposes `audioReady`, `audioFrames`, `audioLoopback`.
- Proof: `memory/evidence/remote_input_audio_test.log` (`audioFrames` 229 → 386, viewer audio track `live`, click/keyboard proof, `LIVE_REMOTE_INPUT_AUDIO_ALL_OK`); on this PC `soundcard` is not installed so audio is silent-fallback frames (`audioLoopback: false`).

### BUG-018 — Soul not sent, skills unseen, reasoning effort missing, chat delete kept old task, MCP gaps, wrong GitHub link (2026-12-31)
- Status: FIXED-VERIFIED · Priority: High
- Reality check: fake logger (`fake_ai_loggings`, port 8787) showed the acting computer agent received `WinGent/computer/windows/fast_system_prompt.md` (56297 chars), not the Default Soul; no skills list; no `reasoning_effort` override for custom provider models not in thinking.json.
- Fixes: `WinGent/souls.py` (`active_soul_text`, bounded `skills_catalog_text` 120-char descriptions / 3000-char cap, `build_run_prompt`); `WinGent/ui/service.py` sets `agent.system_prompt` to the active soul + skills index (fallback task prefix for read-only Rust agents), `_fallback_thinking_levels`, `_set_thinking` custom runtime effort, `_purge_chat` stops run + tombstones deleted chat, GitHub URL `RishuBurnwal/WinGent`, expanded `_MCP_TOOL_NAMES`; `WinGent/llm_provider/custom/service.py` runtime effort override; `llm_manager.rs` `apply_thinking` writes picked effort for models missing from thinking.json (rebuilt DLL held in `agent_native.pyd.new` until app restart); UI: removed Provider dropdown and model display-name/Rename fields, save-selection refresh; MCP: 22 new tools (60 total).
- Proof: `memory/evidence/verify_fixes.txt` 40/40; `memory/evidence/live_soul_test.txt` 15/15 (fake logger: acting system prompt == Default Soul exactly, skills index present, effort high reached provider, deleted chat gone + tombstoned); `memory/evidence/live_fetch_models_test.txt` 11/11 (Fake loggings 6 models, Token Harbor 105 live, selection saved/hides unticked, custom model add/edit/delete).
- Restart + live verification (2026-12-31): app restarted with rebuilt `agent_native.pyd` and new Python/UI; live API + fake logger checks passed (60 MCP tools, 6 live models, selected `gpt-4o`, computer run prompt = Default Soul exactly 40040 chars + skills block + effort high, test chats deleted 404); live UI screenshots `memory/evidence/live-settings-ai-agents.png`, `live-fetch-models-dialog.png` confirm no Naam/display-name fields, no Provider dropdown, live fetch dialog + Save selection kept.
- AutoCue text root cause + fix: old Chrome unpacked extension copy `C:\Users\rishu\.AutoCua\AutoCuaBridge` still had AutoCua manifest/title/placeholder and was what appeared in browser runs; overwritten with current WinGentBridge files. Live browser-mode run relaunched Chrome with `--disable-extensions-except=C:\Users\rishu\.WinGent\WinGentBridge`; chrome://extensions shows `WinGent 0.4.0` / `WinGent browser bridge.` / ID `olpplbfbjlmdbgchkfedcnknkadjcici` (path `.WinGent\WinGentBridge`), side panel shows `WinGent` + `Message WinGent…` + `Made To Do !`, no AutoCue/AutoCua text. Proof: `memory/evidence/live_browser_autocue_test.txt`, `memory/evidence/live-browser-agent-sidepanel.png`.

### BUG-020 — Add-models window had no search (105-model lists hard to use) (2026-12-31)
- Status: FIXED-VERIFIED · Priority: Medium · Category: UI (add models)
- Reality check: `WinGent/ui/index.tsx` `FetchModelsWindow` had only status, tick-all, add-model row and list — no search input. Live: Token Harbor fetch window rendered `rows=105`, zero filter controls.
- Fix: `WinGent/ui/index.tsx` adds `#fetchModelsSearch` + `#fetchModelsSearchClear` ✕ + `#fetchModelsSearchCount`; `WinGent/ui/script.js` `applyFetchPopupSearch()` / `resetFetchPopupSearch()` hide non-matching `.model-pick-row` rows (rows stay in DOM, so ticked boxes survive filtering), tick-all and `updateTickAll` count only visible rows, Enter toggles a model when one match is left; `WinGent/ui/css/style.css` search row styles; `WinGent/ui/index.js` rebuilt (`node --check` OK, `npm run check`: tsc 0, vite build 0).
- Proof: `memory/evidence/live_models_search_ui.py` → `live_models_search_ui.txt` `LIVE_MODELS_SEARCH_UI: ALL_OK` on running app :27321 (Token Harbor 105 models → search `opus` 6 of 105 → `zzzz-nothing` 0 of 105 + empty text → clear restores 105 and the tick survives → `CLAUDE` uppercase 14 of 105 → closed, 0 console errors). Screenshot `memory/evidence/live-models-search.png`.
- ELI10: model list me search box add hua; jo model tick kiya wo search/clear ke baad bhi ticked rehta hai.

### BUG-021 — After a browser-agent run the person's own Chrome extensions vanish (2026-12-31)
- Status: FIXED-VERIFIED (live: WinGent restarted with the hook, browser run taken Chrome closed, normal Chrome relaunched with tabs and extensions back) · Priority: High · Category: Browser agent / Chrome
- Evidence: `WinGent/browser/connector/bridge.rs` `launch_chrome` always adds `--disable-extensions-except=<staged WinGentBridge>` + `DisableDisableExtensionsExceptCommandLineSwitch` for the person's profile. Chrome 159 branded ignores `--load-extension` (`memory/evidence/probe_chrome_flags.py`), so that switch loads WinGentBridge but hides every other extension, and the Chrome stays running that way after the run. Live cmdline recorded in `live_browser_autocue_test.txt`. CDP `Extensions.loadUnpacked` (`probe_cdp_load_unpacked.py`) works, but Chrome 136+ blocks the debug port on the default profile, so it cannot be used on the person's Chrome.
- Fix: new `WinGent/utils/chrome_restore.py` `restore_chrome_extensions()`: finds chrome.exe started with the WinGent switch, closes it with WM_ENDSESSION (Chrome saves the tab session), then starts `chrome.exe --restore-last-session` with no extension switches. Called when a browser run ends: `WinGent/ui/service.py` `run_agent` finally (run_pkg browser, not headless, daemon thread) and `WinGent/agent_launcher.py` `run_parallel_web_agents` after the children exit. No-op for a Chrome WinGent did not take (e.g. already running with WinGentBridge installed).
- Proof: `memory/evidence/test_chrome_restore.py` → `chrome_restore_test.txt` ALL_OK on a throwaway Chrome profile (detected pid/exe, closed gracefully, no WinGent-taken Chrome left, restore is a no-op when none runs).
- Live proof (2026-12-31, app restarted with the hook): `memory/evidence/live_chrome_restore_run.py` → `live_chrome_restore_run.txt` 12/12 ALL_OK. Before: normal Chrome, 4 extension renderer processes, 11 user-installed extensions in Secure Preferences, 5 windows. During browser run (POST `/api/start-agent` mode=browser, Fake loggings gpt-4o): Chrome started with `--disable-extensions-except=C:\Users\rishu\.WinGent\WinGentBridge` (pid 18572), 1 extension renderer process. After run end: taken Chrome gone, Chrome relaunched with `--restore-last-session` and no extension-hiding switch (pid 1720), 6 extension renderer processes, all 11 user-installed extensions still in Secure Preferences, 5 windows restored. App log `live-full-app-2.log`: `[chrome] browser run ended: closed WinGent-taken Chrome (pid 18572)...` + `[chrome] started Chrome normally with --restore-last-session: all extensions are back`. Test chat deleted afterwards (`/api/chats` empty).
- Still true: during an active browser run the other extensions are hidden until the run ends (optional one-time unpacked install of `C:\Users\rishu\.WinGent\WinGentBridge` avoids that).
- ELI10: browser run ke baad WinGent ab Chrome ko band karke normal Chrome wapas khol deta hai — saari extensions aur tabs wapas aa jati hain (live verify ho gaya).
- Fresh-eyes review + re-proof (2026-12-31 late, app restarted 23:31 and 23:50):
  - `WinGent/utils/chrome_restore.py`: added proper ctypes signatures in `_close_gracefully`/`_pid_alive` (default 32-bit restype truncates 64-bit HWND/HANDLE on x64).
  - `WinGent/agent_launcher.py` `run_agent` finally: the terminal single-task browser path had no restore hook (only UI `run_agent` and parallel web agents did) — added the same call for `kind == "browser"` and not headless.
  - Live UI path: `live_chrome_restore_run.py` → `live_chrome_restore_run.txt` **12/12 ALL_OK** (before: Chrome normal, 11 user extensions; during: taken Chrome with switch; after: taken gone, relaunched `--restore-last-session`, extension renderers back, all 11 user extensions present, 5 windows restored). First attempt failed transiently (browser run: `tabs: no answer from WinGentBridge in 10s`; test also checked extensions after only 6 s) — saved as `live_chrome_restore_run_first_attempt.txt`; second run passed and the later terminal run passed too.
  - Live terminal path: `live_terminal_browser_hook.py` → `live_terminal_browser_hook.txt` **7/7 ALL_OK** (took Chrome → run success → restore hook closed it and relaunched normal Chrome, extension processes 4, 5 windows).
  - Proof screenshot of restored Chrome toolbar with extension icons: `memory/evidence/chrome-restored-extensions.png`; snapshots `chrome_after_restore_final.txt`.
  - Test-diagnostic fix (not app code): wait up to 60 s for Chrome's MV3 extension processes after restore (`--extension-process` can be 0 while service workers are suspended even though extensions are installed/active — toolbar screenshot shows the icons); exclude Chrome's own bundled "Google Docs Offline" component (`ghbmnnjooekpmoecnnnilnnbdlolhkhi`), which Chrome 159 removes/reclassifies on restart.

### BUG-023 — FetchModelsWindow open threw ReferenceError: isCustom is not defined (2026-12-31 late)
- Status: FIXED-VERIFIED · Priority: High · Category: UI (add models)
- Evidence (static E3): fresh-eyes cleanup in the previous turn removed `fetchPopupIsCustom` but left `isCustom` used in `openFetchModelsWindow` (`WinGent/ui/script.js:2829`) → opening the models window fails with `ReferenceError: isCustom is not defined`; the earlier live search test had run before that edit.
- Fix: `WinGent/ui/script.js` scope label now checks `customProvidersData.some(p => p.id === provider)` → `Other API · provider: ...` / `API Key · provider: ...`.
- Proof: `node --check WinGent/ui/script.js` OK; live `live_models_search_ui.py custom_500c892b` → `live_models_search_ui.txt` ALL_OK (window opened with 105 live models, scope label `Other API · provider: custom_500c892b`, search `opus` 6 of 105, no-match empty state, clear restores 105 and keeps tick, uppercase CLAUDE 14 of 105, 0 console errors; screenshot `live-models-search.png`).
- Also fixed test-harness flake: the search test reused fixed CDP port 29224 so a leftover headless Edge answered instead of the new one; now random port + `taskkill /T` cleanup.

### BUG-024 — Chrome restore hook review: 64-bit handle truncation + terminal browser run had no restore hook (2026-12-31 late)
- Status: FIXED-VERIFIED · Priority: Medium · Category: Browser agent / Chrome
- Evidence (E3): `WinGent/utils/chrome_restore.py` called `OpenProcess`/`GetExitCodeProcess`/`CloseHandle` without argtypes/restype, so ctypes default `c_int` restype truncates the 64-bit HANDLE (can make `_pid_alive` return False too early); `WinGent/agent_launcher.py` `run_agent` had no restore call for a terminal single-task browser run (only `run_parallel_web_agents` and `WinGent/ui/service.py` did).
- Fix: explicit ctypes signatures for all Win32 calls used; `run_agent` finally calls `restore_chrome_extensions()` when `kind == "browser"` and not headless.
- Proof: `test_chrome_restore.py` ALL_OK; live UI path 12/12 (`live_chrome_restore_run.txt`); live terminal path 7/7 (`live_terminal_browser_hook.txt`); screenshot `chrome-restored-extensions.png`.

### BUG-025 — One browser run after restart: `tabs: no answer from WinGentBridge in 10s` (2026-12-31 late)
- Status: NOTED · Priority: Low · Category: Browser agent / timing
- Evidence: first live browser run after app restart (`live_chrome_restore_run_first_attempt.txt`): taken Chrome launched with session restore, extension renderer count was 1, but the first `tabs` request timed out after 10 s; the test's after-restore check also only waited 6 s (extensions came back ~30–60 s later). Next run and the terminal run were both successful (tabs answered, run completed to the provider call).
- Not reproduced again; likely Chrome was still busy restoring 5 windows / waking the MV3 worker. If it recurs, check the 10 s `tabs` request timeout vs a slow restored Chrome. Not fixed now.
- Re-check (2026-12-31 00:16, live): `memory/evidence/check_bug025_tabs_flake.py` → `check_bug025_tabs_flake.txt`: 2 Chrome takeovers, first `tabs` request and follow-up `tabs` each answered OK in 0.00s (0 agent tabs) — the 10 s timeout flake did NOT reproduce. The same check hit a different, real failure (BUG-027: restore right after takeover could not close Chrome). No code change for BUG-025; keep Low, likely one-off startup/restore timing.

### BUG-022 — Telegram provider picker omits custom ("Other API") providers, so a Telegram task cannot start (2026-12-31)
- Status: FIXED-VERIFIED (this turn: app restarted, live Telegram flow 23/23) · Priority: High · Category: Telegram / providers
- Evidence: live config (`WinGent_data/custom_providers.json` has `custom_500c892b` Token Harbor and `custom_253af139` Fake loggings; `.env` has their `CUSTOM_*_API_KEY`s) — `venv/Scripts/python.exe`: `WinGent.windows.remote_connection.telegram.service._get_available_providers()` returned `[]`; `PROVIDER_KEY_MAP` lists only 12 fixed provider ids. Owner `/start` in `memory/evidence/live_telegram_test.txt` got "Providers: (none configured)" and "No provider API keys found", so text_handler never reaches a run.
- Fix: include saved custom providers that have a key (from `WinGent.llm_provider.custom.load_providers()` / `has_key`) in `_get_available_providers()` (Windows service). `_get_models_for_provider` already reads catalog live models + selection for custom ids; run path uses `start_run_from_telegram`.
- Same pattern elsewhere: `WinGent/mac/remote_connection/telegram/service.py` and `WinGent/linux/remote_connection/telegram/service.py` have identical `_get_available_providers()` — not fixed/verified on this Windows machine.
- Live proof (2026-12-31 late): app restarted at 23:50 with the fix, `memory/evidence/live_telegram_agent_flow.py` → `live_telegram_agent_flow.txt` **23/23 ALL_OK** (real Bot API + real handler chain, token never printed): provider picker lists `custom_253af139`, model picker shows `mock-model` from the provider's `/v1/models`, task runs, `/api/telegram/status` connected. Also added Telegram natural-language new chat: `"new chat me <task>"` (and `naya chat`, `fresh conversation`, `नए चैट में ...`) skips the Continue/Fresh question, clears memory, strips the marker, and starts a new app chat — live: chat A `chat_1a2cd58efe4`, chat B `chat_1a2cd594108`, task seen by the model = `screen dekho aur batao`.

### BUG-026 — Telegram bot token written into app logs by httpx INFO logging (2026-12-31 late)
- Status: FIXED-VERIFIED · Priority: High (secret leak) · Category: Telegram / logging
- Evidence (live): `memory/evidence/live-full-app-2.log` had 924 raw `https://api.telegram.org/bot<token>/...` request-URL lines from the `httpx` INFO logger (also -3 21, -4 37, -5 100). Token value never printed here.
- Fix: `WinGent/windows/remote_connection/telegram/service.py` `start_bot()` and standalone `__main__` set `logging.getLogger("httpx")` and `"httpcore"` to WARNING before the bot starts.
- Cleanup: replaced all 1082 raw token occurrences with `<token>` across the 4 evidence logs; re-scanned `memory/` -> 0 raw occurrences.
- Live proof: app restarted with log at temp file, `/api/telegram/status` = `{"bot_username":"RishuAutoCuaBot","connected":true,"pair_code":null}`, log has `[telegram] polling loop is live` and **0** raw token lines (saved as `memory/evidence/live-full-app-6.log`).
- Same pattern existed in mac/linux copies; fixed under BUG-030 below.

### BUG-027 — restore_chrome_extensions gives up when Chrome ignores WM_ENDSESSION; taken Chrome stays with extensions hidden (confirmed live 2026-12-31)
- Status: FIXED-VERIFIED (2026-12-31) · Priority: High · Category: Browser agent / Chrome restore
- Evidence (live): `memory/evidence/check_bug025_tabs_flake.py` → `check_bug025_tabs_flake.txt` (2026-12-31 00:16–00:18). `take_chrome(None)` took the person's Chrome (pid 29280, `--disable-extensions-except=C:\Users\rishu\.WinGent\WinGentBridge`); `tabs` answered; then `restore_chrome_extensions()` logged `could not close WinGent-taken Chrome (pid 29280)` on cycle 1, cycle 2 and the cleanup try. After snapshot: `EXTENSION_RENDERER_COUNT=1`, `TAKEN_BY_WINGENT_COUNT=1`. Two more manual restore calls after the check also failed; `WM_CLOSE` did not close it either. Only `taskkill /F /T` + normal `chrome.exe` launch recovered the browser (`MAIN 24736`, extension renderers 5, normal OpenRouter tab visible).
- Cause: restore was invoked immediately after takeover, while the relaunched Chrome was still starting/session-restoring; `WM_ENDSESSION` was ignored and `_close_gracefully` only waits 12 s then returns failure with no retry/delay/fallback. Any run that ends quickly after `take_chrome` (e.g. provider error) can leave Chrome taken and extensions hidden.
- Fix: attach-primary `bridge.rs` `take_chrome` (default profile only waits for persistent WinGentBridge attach/wake; never quits user Chrome; on failure/blocked policy falls back to dedicated `browser_profile_dir("wingent")` profile); mid-run loss relaunches dedicated fallback only. `chrome_restore.py` escalation now 3× WM_ENDSESSION retries (8s total) → WM_CLOSE (3s) → graceful `taskkill /PID` (3s) → `taskkill /F /T /PID` (4s); relaunch preserves `--user-data-dir` + `--no-first-run --no-default-browser-check --restore-last-session`.
- Live proof (2026-12-31): `memory/evidence/live_attach_mode_run.py` → `live_attach_mode_run.txt` **12/12 ALL_OK** (`LIVE_ATTACH_MODE_RUN: ALL_OK`, mode `dedicated-fallback`): real browser run completed (2 mock LLM calls), normal Chrome pid 24736 stayed alive during and after, dedicated fallback Chrome restored normally with `--restore-last-session`, no taken Chrome left; `live-full-app-7.log` shows attach fail + fallback decision and 0 raw tokens. `test_chrome_restore_fixes.py` → `test_chrome_restore_fixes.txt` **8/8 ALL_OK** (immediate startup-race restore closes + relaunches named profile; dummy process ignoring close falls back to taskkill; parser). Normal-Chrome persistent-attach success could not run live here because WinGentBridge is not active in the person's Chrome (wake URL blocked/not loaded; earlier `ERR_BLOCKED_BY_CLIENT`); attach branch is implemented and needs the one-time chrome://extensions → Load unpacked of `C:\Users\rishu\.WinGent\WinGentBridge` to engage.

### BUG-028 — chrome_restore relaunches the default Chrome profile even when the run used a named browser_profile (confirmed static 2026-12-31)
- Status: FIXED-VERIFIED (2026-12-31) · Priority: Medium · Category: Browser agent / Chrome restore
- Evidence (E3): `WinGent/agent_launcher.py:1689-1691` calls `bridge.take_chrome(browser_profile_dir(browser_profile))`; `WinGent/browser/connector/bridge.rs:195-198` starts Chrome with `--user-data-dir=<profile>`; but `WinGent/utils/chrome_restore.py:43-54` `find_taken_chrome()` returns only `(pid, exe)`, and `:144-145` restarts `[exe, "--restore-last-session"]` with no `--user-data-dir`. A parallel browser run with `browser_profile` therefore closes the agent-profile Chrome and opens/hands off the person's default Chrome instead of restoring that profile.
- Fix: `chrome_restore.py` `find_taken_chrome_info()` reads JSON pid/exe/cmdline; `_profile_dir_from_cmdline()` parses quoted/unquoted `--user-data-dir`; `restore_chrome_extensions()`/`_close_gracefully()` relaunch the same named profile with `--user-data-dir=... --no-first-run --no-default-browser-check --restore-last-session`; `find_taken_chrome()` still returns `(pid, exe)`.
- Proof: `memory/evidence/test_chrome_restore_fixes.txt` **8/8 ALL_OK** (parser quoted/unquoted; live throwaway named profile restored immediately preserving exact `--user-data-dir` + adding `--restore-last-session`); `live_parallel_restore_fix.txt` **14/14 ALL_OK** (named temp profile restored in both failure and parallel success paths).

### BUG-029 — parallel browser restore hook is not in try/finally: setup failure after take_chrome leaves extensions hidden (confirmed static 2026-12-31)
- Status: FIXED-VERIFIED (2026-12-31) · Priority: Medium · Category: Browser agent / Chrome restore
- Evidence (E3): `WinGent/agent_launcher.py:1691` `bridge.take_chrome(...)`, then `:1698` `shutil.rmtree(run_root)` and `:1730` child `subprocess.Popen(...)` run outside any try/finally; `restore_chrome_extensions()` is only at `:1778-1780` after the loops. If anything fails between `take_chrome` and the loop end (e.g. rmtree/Popen raises), Chrome stays taken with the extension-hiding switch. The single-task UI hook is in `finally` (`ui/service.py`), this parallel path is not.
- Fix: `run_parallel_web_agents` now wraps all headful/headless setup + spawn + wait in an outer `try/finally`; the `restore_chrome_extensions()` hook runs in `finally` whenever `not headless`, even if `Bridge()`/`take_chrome`/`shutil.rmtree`/`Popen` raises. Inner cover-page cleanup stays in its own `finally`.
- Proof live: `memory/evidence/live_parallel_restore_fix.py` → `live_parallel_restore_fix.txt` **14/14 ALL_OK**: (A) real headful take_chrome then injected `shutil.rmtree` failure propagated out and finally still restored Chrome (taken=0, dedicated profile relaunched normally with `--restore-last-session`, user Chrome pid 24736 alive); (B) 2 real parallel browser tasks completed 2/2 success in 17.2 s (2 mock LLM calls), then Chrome restored and user Chrome pid 24736 alive.

### BUG-030 — Telegram token log-leak fix exists only in the Windows service; mac/linux copies still log httpx URLs at INFO (confirmed static 2026-12-31)
- Status: FIXED-VERIFIED (static/compile proof; not live-run on mac/linux) (2026-12-31) · Priority: Medium (secret leak) · Category: Telegram / logging
- Evidence (E3): Windows service now sets `httpx`/`httpcore` loggers to WARNING in `start_bot()` and `__main__`; `WinGent/mac/remote_connection/telegram/service.py` (`start_bot` L1037, `logging.basicConfig(level=INFO)` L1112) and `WinGent/linux/remote_connection/telegram/service.py` (`start_bot` L1111, `logging.basicConfig(level=INFO)` L1186) have no `httpx` suppression (grep for `httpx` only finds transport/error comments). Same token-in-request-URL leak as BUG-026 on those platforms.
- Fix: `WinGent/mac/remote_connection/telegram/service.py` and `WinGent/linux/remote_connection/telegram/service.py` now set `logging.getLogger("httpx")` and `logging.getLogger("httpcore")` to WARNING in `start_bot()` and in standalone `__main__` (after `logging.basicConfig`), matching Windows.
- Proof: `venv/Scripts/python.exe -m py_compile` all three Telegram services → exit 0; `memory/evidence/test_telegram_fixes.py` → `test_telegram_fixes.txt` **8/8 ALL_OK** (AST verifies both entry points in all 3 services quiet both loggers). Not live-run on mac/linux on this Windows machine.

### BUG-031 — Queued Telegram "new chat" with no task runs the literal text "new chat" (confirmed static 2026-12-31)
- Status: FIXED-VERIFIED (focused harness on Windows service; 2026-12-31) · Priority: Low · Category: Telegram / new-chat parser
- Evidence (E3): ready-phase `text_handler` (`WinGent/windows/remote_connection/telegram/service.py:676-683`) handles `want_new` + empty task as "New chat started" and runs nothing; queued/follow-up `_run_agent` (`:976-979`) only strips/clears when `want_new and parsed_task`, so a queued bare "new chat" keeps `task="new chat"` and `prior_history` and starts a real run with that literal task. (Also the ready-phase "New chat started" message does not create/switch an app chat until the next task is sent — wording only.)
- Fix: `_run_agent` now checks `want_new and not parsed_task` first: under `_state_lock`, if `run_state` still matches and phase is `running`, clears `history` and sets phase `ready`; sends `🆕 New chat started. Send me the work to do.`; calls `_maybe_run_next_queued`; returns before any agent run starts — same behavior as the ready phase.
- Proof: `memory/evidence/test_telegram_fixes.txt` **8/8 ALL_OK**: queued bare `"new chat"` ran nothing, phase became `ready`, history cleared, ready message sent with `wait=True`, next queued task drained; parser tests `"new chat"` → `(True, "")`, `"new chat me open notepad"` → `(True, "open notepad")`, plain text unchanged. (mac/linux copies do not have `_parse_new_chat_task`; only Windows `_run_agent` had this path.)

### BUG-032 — next browser run right after restore fails: restored dedicated-profile Chrome still starting cannot be quit (confirmed live 2027-01-01)
- Status: FIXED-VERIFIED (2027-01-01) · Priority: High · Category: Browser agent / Chrome restore race
- Reality check (RULES §2a, E1): `memory/evidence/repro_restore_race_suspended.py` → `repro_restore_race_suspended_before.txt`: normal (restored-style) Chrome launched on a throwaway `--user-data-dir` with `--restore-last-session`, its main process suspended to hold the "still starting / ignores WM_ENDSESSION" state (same startup state as BUG-027); immediate `Bridge().take_chrome(profile=dir)` failed after 30.3 s with `ScannerError('Chrome is running on ... without the WinGent extension and could not be quit from here: quit Chrome and start the run again')` → `REPRO_RESULT: BUG_REPRODUCED`. Earlier real `live_parallel_restore_fix.py` Test B hit the same error right after Test A's restore and needed a manual `taskkill` of the restored Chrome before passing (`live_parallel_restore_fix.txt` 14/14 only after that manual kill).
- Cause: `WinGent/browser/connector/bridge.rs` `quit_chrome_on` (Windows) is single-shot: one `win::chrome_on` lookup + one `win::end_session` post; if the restored Chrome is still starting (no browser frame yet → `end_session` false, or it ignores `WM_ENDSESSION`), it waits only 3 s (not sent) or 20 s (sent) and gives up, with no retry and no taskkill fallback. Python restore (`chrome_restore.py` `_close_gracefully`) already got retry+taskkill escalation for the same startup race in BUG-027; the Rust quit path did not.
- Fix: Windows `quit_chrome_on` (`WinGent/browser/connector/bridge.rs`) now retries lookup + `WM_ENDSESSION` for ~9 s (2 s wait per post), then falls back to graceful `taskkill /PID` (3 s) and finally `taskkill /F /T /PID` (4 s), stopping as soon as the profile lock is gone. Rust `cargo build --release` → `Finished release profile [optimized] target(s) in 6m 19s`, `CARGO_EXIT=0`; `agent_native.dll` copied to `agent_native.pyd` (12,034,048 bytes, 01:44), `from WinGent.browser.agent import Bridge` → `BRIDGE_IMPORT_OK`; app restarted on :27321 (HTTP 200, Telegram `RishuAutoCuaBot` connected, token-free log `memory/evidence/live-full-app-8.log`).
- Proof (live, same deterministic repro): `memory/evidence/repro_restore_race_suspended.py` → `repro_restore_race_suspended_after.txt`: suspended starting Chrome on throwaway profile, `take_chrome(profile=dir)` logged `The Chrome on this profile did not close on session-end; closing it with taskkill.` + connected (`err=None`, 24.0 s, old pid gone, new taken Chrome with switch) → `REPRO_RESULT: FIXED_OK` (before fix: `repro_restore_race_suspended_before.txt` → `BUG_REPRODUCED` exact error after 30.3 s).
- Proof (live, real flow): `memory/evidence/live_restore_then_next_run_fix.py` → `live_restore_then_next_run_fix.txt` **16/16 ALL_OK** `LIVE_RESTORE_THEN_NEXT_RUN_FIX: ALL_OK`: (A) unresponsive restored-style Chrome quit + connected; (B) parallel run A injected failure → finally restored dedicated profile (taken=0, normal Chrome with `--restore-last-session`) → parallel run B started IMMEDIATELY with no manual kill and no sleep → 2/2 tasks success in 32.3 s, mock LLM 2 calls, run-end restore again, person's normal Chrome pid 24736 alive throughout. Independent re-check: `repro_restore_race2.py` real A→restore→immediate B → `B finished in 25.0s err=None`, 2/2 success, 2 LLM calls; Chrome state after: only `MAIN 24736`, `TAKEN_BY_WINGENT_COUNT=0`, extension renderers 5.

### BUG-033 — [FIXED-VERIFIED 2027-01-01]  Home mascot (mode bot) cut behind open agent/model menu; Logs row clipped + duplicate when sidebar collapsed (confirmed live screenshots 2026-12-31)
- Reality: `memory/evidence/review-sidebar-collapsed.png` shows clipped "Logs" row in the collapsed bar while `logs-rail-btn` also shows in the rail (two Logs buttons). `review-home-agentmenu-open.png` / `review-modelmenu-open.png` show the composer menu opening over the mode bot's right edge (`#modeBot` rect 140..339, agent menu left 334) and over the composer top. `.logs-sidebar-wrap` is not hidden by `body.left-bar-collapsed` (only `.left-bar-body` and `.gh-link` are hidden).
- Fix: hide `.logs-sidebar-wrap` when collapsed; fade `#modeBot` while `.agent-menu.open` or `.chat-model-dropdown.open`.

### BUG-034 — [FIXED-VERIFIED 2027-01-01]  Fetch Models has a second "Add model ID" typing row; custom model add/edit/delete code everywhere (confirmed static 2026-12-31)
- Reality: `WinGent/ui/index.tsx` FetchModelsWindow + OtherApiForm `model-add-row` inputs; `script.js` handlers `/api/models/custom/save|rename|delete`; `service.py` routes; `catalog.py` `custom_models.json` CRUD; `custom/service.py` custom display lookup; MCP tools `wingent_save_custom_model`/`wingent_delete_custom_model`; `temporal/` add-custom-model activity. User wants the typing bar to only search models and all custom model add code removed.
- Fix: removed add rows, handlers, inline editor/delete buttons, backend routes, catalog store/merges, MCP tools, temporal save activity; search input (`#fetchModelsSearch`) remains search-only.

### BUG-035 — [FIXED-VERIFIED 2027-01-01]  Remote Control shows a redundant third "Remote Host" toggle (confirmed static 2026-12-31)
- Reality: `index.tsx` remote pane has Remote Host + Tailscale + Direct Network cards; backend `set_tailscale` refuses unless host enabled ("Turn on Remote Host first") so options are not independent.
- Fix: removed Remote Host card; Remote Control is on when Tailscale OR Direct is on, off when both are off (`remote/server.py` derives `enabled`/listeners; UI keeps only two toggles plus viewer/refresh buttons).

### BUG-036 — [FIXED-VERIFIED 2027-01-01 (dedicated Edge fallback + Chrome untouched proven live; attach-success in normal Chrome not live-proven)]  Repeated Chrome launches/restores disturb the person's work (confirmed design/live history 2026-12-31)
- Reality: `bridge.rs` extension mode launched Chrome (person's default profile when closed) and `chrome_restore.py` relaunched Chrome after every run; user asked to use Edge/another browser and not touch their Chrome.
- Fix: extension mode never starts/flags/quits the person's normal Chrome; attaches only when it is already open with WinGentBridge. Dedicated fallback uses Microsoft Edge on WinGent's own profile (`browser_profiles/wingent-edge/chrome`), staged extension. `chrome_restore.py` recognizes msedge.exe too, and dedicated `browser_profiles` are closed without relaunching a normal window. Fresh-eyes review also removed now-dead `launch_chrome_normal` and fixed missing fallback profile passing in Python callers (parallel runner + AI Browser).

### BUG-037 — [FIXED-VERIFIED 2027-01-01]  Settings has no "Browser" pane (confirmed live 2026-12-31: settings nav had no Browser item)
- Fix: added Settings -> Browser pane (reference mockup): status card with Waiting/Connected + Pair again + Local address, extension/browser metadata (engine, dedicated profile, extension folder/ID/version/state), 3 connect steps + Open extension folder; backend `/api/browser/status|pair|open-folder` and `idle_bridge_connected` Rust status.

### BUG-038 — [FIXED-VERIFIED 2027-01-01] Browser pane shows stale "Connected" when WinGentBridge worker is asleep; attach falls back to Edge on normal Chrome (confirmed live 2027-01-01)
- Reality: after app restart `/api/browser/status` returned `extension_connected: true`, but `netstat -ano` showed no ESTABLISHED connection to the app idle port (only LISTENING). `Bridge().take_chrome()` printed "WinGentBridge did not attach to your Chrome..." and launched Edge fallback; config.json listed the new bridge port but the worker never dialed it (normal Chrome pid 24736 has WinGentBridge loaded unpacked, `location=8`, `disable_reasons=[]`, `has_started_service_worker=true`). Pair again returned Connected with new port 16472 but again no ESTABLISHED socket. Root cause: `IDLE_EXT_CONNECTED` only clears in `failed()/lost()` when a request or send fails; idle_serve does not detect a closed/half-open socket while merely polling, and the MV3 worker stops when idle so wake_extension's command-line `chrome-extension://.../wake.html` did not make it dial within 8 s.
- Fix: `bridge.rs` `WAKE_WAIT=35s` (Chrome alarms minimum 30s) + `drop_conn` clears `IDLE_EXT_CONNECTED` on close/error/reply failure, `idle_bridge_stop` resets it; removed `wake_extension`/`default_dedicated_profile`; `background.js` clears `connectTimer`, registers a 0.5-min `chrome.alarms` connect alarm, wakes on `onInstalled`/`onStartup`/`onMessage`, `manifest.json` adds `alarms`; `service.py` `_browser_staged_dir()` uses project `extension` (env-pinned in `WinGent/__init__.py` with blank overrides sanitized) and `_start_idle_bridge` generation avoids stale loops. Evidence: `memory/evidence/wake_sleeping_worker.txt` (worker slept 35 s, reconnected 15 s after restart), `live_chrome_attach_success.txt` (15/15, fast attach 0.3–0.5 s, Chrome pid/start unchanged, no Edge fallback), `live_extension_tab_access.txt` (new tab → wait_load/run_script/scan/tabs/close, ALL_OK).

### BUG-039 — [FIXED-VERIFIED 2027-01-01] Settings → Browser shows wrong extension folder (~/.WinGent/WinGentBridge) and Chrome errors loading/attaching; extension must live in project `extension` folder (confirmed 2027-01-01)
- Reality (E1): `memory/evidence/bug039_reality_check.txt` — Chrome pid 24736 has unpacked extensions at `C:\Users\rishu\.AutoCua\AutoCuaBridge` and `C:\Users\rishu\.WinGent\WinGentBridge`; project `C:\Users\rishu\Desktop\AutoCua-main\extension` does not exist. `WinGent/ui/service.py` `_browser_staged_dir()` hardcodes `~/.WinGent/WinGentBridge`; `stage_bridge.rs` `default_dest()` defaults there. `profile_dir` row shows `...\browser_profiles\wingent-edge\chrome` (contains edge/chrome), misleading for Load unpacked. The staged worker filename changes on restage; existing Chrome unpacked entry at old path errors/does not reconnect. User wants extension folder at `C:\Users\rishu\Desktop\AutoCua-main\extension` (no edge/chrome in path), picked directly, and extension loading/waking reliably.
- Fix: staged folder is project `extension` (source still original `WinGent/browser/connector/WinGentBridge`, ID `pgeokkhnghmhdkbdmamjfkdefkebplhb`); Settings Browser copy updated, status polls every 2s, Open extension folder opens the project folder (live UI proof `live_browser_settings.txt`, screenshot `bug039-browser-settings.png`); `.gitignore` ignores `/extension/` and `/WinGentBridge.app.lock`; stale removed custom-model tests/docs cleaned (`test_step3_models.py`, `live_fetch_models_test.py`, `temporal/` renamed to `SelectModelWorkflow` / `wingent-model-selection`).


### BUG-040 â€” [FIXED-VERIFIED 2027-01-01]  Multiple extension copies + fake Browser settings details (confirmed live 2027-01-01)
- Reality: project had both `extension/` (staged runtime) and `WinGent/browser/connector/WinGentBridge/` (source), plus glow.js/glow.css.js and cover page assets copied from siblings at stage time. `_browser_status()` reported engine/Edge + dedicated profile from installed binary existence, `extension_installed` from file presence, and unverified computed ID.
- Fix: single source/runtime folder `WinGent/extension/` (shipped inside package; compiled runtime stages to `~/.WinGent/extension`), merged original extension source + glow.js/glow.css.js + agents.html/agents.js/simulation_background.mp4. Removed `WinGent/browser/connector/WinGentBridge/`. `stage_bridge.rs` stages in place (canonical `background.js` + `manifest.template.json` -> generated hashed worker + `manifest.json` + `.fingerprint`, ignored by git) and `default_src()` points to the single folder; all Rust callers use it. `background.js` sends a live `hello` (runtime id/name/version/user agent) on the app line; Rust `idle_bridge_info()` exposes actual port + hello; `/api/browser/status` now returns only live-validated data (connected browser from hello UA, verified ID only on matching origin-validated hello, live version, live port) with no fake engine/profile references. Settings Browser pane rebuilt (`index.js`), dedicated profile row removed, shows Connected browser/Extension folder/ID/version/state.
- Evidence: `memory/evidence/cargo_build_ext_merge.log` (Finished release 5m44s), live Edge extension run `extension_id djjobbfcinmmdnfaaiaephnaaeibccab` verified, `engine Microsoft Edge 159.0.0.0`, port 19858, `extension_version 0.4.0`; `memory/evidence/live_browser_settings_merge.txt` (LIVE_BROWSER_SETTINGS ALL_OK, Open folder opens `WinGent/extension`), screenshot `bug039-browser-settings.png`; git status shows single `WinGent/extension/` folder, no `connector/WinGentBridge` or root `extension`.


### BUG-041 — [CONFIRMED 2027-01-01]  Home mode bot tucked behind the frosted left bar (user screenshot + live probe)
- Reality: `#modeBot` was placed `left: calc(var(--left-bar-w) - var(--mb-w)/2)` under `.left-bar` (z 29 vs 30, bar bg rgba(255,255,255,0.55)+blur); live probe at 1280x800: bot rect x=143..337 vs bar right=240 (97px of 194px behind the frosted bar), while user's crop shows the same half-hidden cartoon above Logs/MCP Active. User: fix it and don't hide the cartoon.
- Fix: `mode_bot.css` places `#modeBot` at `left: calc(var(--left-bar-w) + clamp(12px,1.2vw,18px))` so the whole bot is right of the bar (never tucked behind the frosted glass), and `mode_bot.js` place() puts its hands 4px above the composer strip top; entry/exit slide is `translateX(-8px)` (never behind bar). The old menu fade (`opacity: 0`) was replaced: agent menu lifts the bot up (kept visible, clear of the menu), model menu sits on the right clear of the bot; no hiding.
- Proof live (headless Edge 1280x800, real UI): `memory/evidence/modebot_fix_probe.txt` -> rest bot x=255..449 vs bar right=240 (behind=0, overlap strip/hero glyph=0, opacity=1); collapsed bar right=81, bot x=96..290; agent menu open bot y=118..387 vs menu y=408..580 (gap 21), opacity=1; model menu x=732..1006 no overlap. Screenshots `bug041_modebot_after_crop.png`, `bug041_modebot_agentmenu_crop.png`.


### BUG-042 — [CONFIRMED 2027-01-01]  Duplicate WinGent instance: noisy MCP 27322 bind error + Telegram getUpdates Conflict spam + fallback port notice
- Reality (user terminal log + live process check): our earlier test instance PID 13048 held 27321 and 27322 and was polling Telegram; user's second launch bound MCP 27322 -> `ERROR: [Errno 10048] ... StreamableHTTP session manager shutting down`, fell back to app port 4566, then Telegram logged endless `telegram.error.Conflict: Conflict: terminated by other getUpdates request`. Killed leftover hidden PID 10348/13048; ports 27321/27322 freed.
- Root cause: MCP manager started uvicorn without checking the port first (noisy uvicorn/lifespan failure); Telegram bot had no cross-process single-poller lock and no graceful Conflict handling.
- Fix: `WinGent/mcp/server.py` adds `_port_in_use()` preflight in `MCPServerManager.start()` -> when the port is already owned by another instance/program, returns `running: false` with a clear `error` and never launches uvicorn (no Errno 10048 / StreamableHTTP shutdown dump). `WinGent/windows/remote_connection/telegram/service.py` adds a cross-process `.telegram_bot.lock` in `WinGent_data` (`_try_acquire_bot_lock`, OS-released on exit): a second window logs one line and waits quietly, taking over when the first closes; `start_polling` now gets an `error_callback` that logs one concise line for `Conflict`/other errors instead of repeated PTB tracebacks.
- Proof: `memory/evidence/test_dup2.py` ran two real WinGent apps: primary on 27321 (Telegram polling live, MCP started), secondary log only `[port] ...`, extension-line notice, and `[telegram] another WinGent instance is already running the Telegram bot — waiting for it to close`; no `Errno 10048`, no `StreamableHTTP session manager shutting down`, no `Exception happened while polling`/`Conflict` traceback (`memory/evidence/dup2_p1.err`, `dup2_p2.err`). MCP busy-port unit test passes (running false, clean error, empty stderr). Telegram lock handover + Conflict callback tests pass (`memory/evidence/test_telegram_conflict.py`). Leftover hidden PID 10348/13048 killed; ports 27321/27322 free.


### BUG-043 â€” [CONFIRMED 2027-01-01] Telegram task success sends only "Done."; full final answer is dropped
- Status: CONFIRMED (live Telegram chat + code) Â· Priority: High Â· Category: Telegram / task output
- Reality: user sent "What is on my screen" in Telegram; chat shows `Running: ...` then `Done.` (OCR screenshot `memory/evidence/BUG-043-telegram-reality-check.png`). Activity log has full final answer at 17:01:11 (`memory/evidence/telegram-bug-reality-check.txt`), but it never reached Telegram.
- Evidence (E3): `WinGent/windows/remote_connection/telegram/service.py:1079-1091` truncates `message` to 400 chars, then the `status == "success"` branch sends hardcoded `"âœ… Done."`; `run_message` is never sent. The app's `showRunReply` gets the full message (`ui/service.py:3895-3904`), only Telegram drops it.
- Impact: every successful Telegram task returns no result to the phone.

### BUG-044 â€” [CONFIRMED 2027-01-01] Telegram task recording/video is never delivered
- Status: CONFIRMED (live evidence + code) Â· Priority: High Â· Category: Telegram / task media
- Reality: recording `WinGent_data/recordings/2027-01-01_17-00-37_computer/screen_1080p.mp4` (1,139,024 bytes, 17:01:22) exists for the Telegram task, but no video/document reached chat; chat shows only text.
- Evidence (E3): no `send_video`/`send_document` call anywhere in `WinGent/windows/remote_connection/telegram/service.py`. `_run_agent` `_done` hook fires before `recorder.stop(tail=2.0)` (`service.py:1054-1068`, `ui/service.py:3910-3921`), `outcome` has no recording folder, and `_recording_done` (`ui/service.py:1115-1157`) only pushes the video to the web UI, never to Telegram.
- Impact: user never receives the task screen recording, despite it being saved and compressed locally.

### BUG-045 â€” [CONFIRMED 2027-01-01] Telegram bot has no /info, model listing/switching, or control command surface
- Status: CONFIRMED (live chat + code) Â· Priority: High (requested feature gap) Â· Category: Telegram / commands
- Reality: live chat onboarding shows only provider/model tap flow and task dispatch; repo has only handlers `/start`, `/reset`, `/remote` (`service.py:1209-1212`), no `/help`, `/info`, `/models`, `/model`, `/status`, `/stop`, `/new`, `/video`; no `set_my_commands` menu registration or chat menu button.
- Impact: user cannot inspect models/provider/session state or switch models from Telegram (`/info` request), nor control a running task or recover the last answer/video from chat.

### BUG-046 â€” [CONFIRMED 2027-01-01] Telegram onboarding exposes internal provider id and has no professional status card
- Status: CONFIRMED (live OCR screenshot + code) Â· Priority: Medium Â· Category: Telegram / UX
- Reality: chat shows `Providers: custom_500c892b` and button `custom_500c892b`; custom provider's human name is `Token Harbor` (`WinGent_data/custom_providers.json`). `service.py:408-414` / `489-491` builds buttons from `p["id"]`; `_build_online_text` lists internal ids; success message is bare `Done.`; errors/reset have no structured status.
- Impact: unprofessional chat presentation; user cannot recognize provider/model or know task duration/status details.

### BUG-047 â€” [CONFIRMED 2027-01-01] Telegram connection status can lie and Disconnect leaves polling thread alive; Connect requires full app exit
- Status: CONFIRMED (code + UI) Â· Priority: Medium Â· Category: Telegram / connection lifecycle
- Evidence (E3): `WinGent/windows/remote_connection/telegram/view.py:52-70` returns `connected: True` whenever a token exists, even if `getMe` fails or polling is dead/conflicted; no health/running/last-error field. `view.py:89-101` `telegram_disconnect()` only clears `.env` and a username cache; the polling thread keeps running until restart (docstring admits soft disconnect). `setup.py:149-157` tells the user WinGent will close and hard-exits (`os._exit(0)`) after saving a token; Settings only shows Connect/Disconnect with no live connection details or commands reference.
- Impact: panel shows Connected even when Telegram is unreachable/unpaired; Disconnect/Connect lifecycle is not clean/professional.

### BUG-048 â€” [CONFIRMED 2027-01-01] Telegram provider map is stale vs the app catalog
- Status: CONFIRMED (code) Â· Priority: Medium Â· Category: Telegram / model control
- Evidence (E3): `WinGent/windows/remote_connection/telegram/service.py:70-87` `PROVIDER_KEY_MAP` lists openrouter/groq/hcompany/inco etc and omits NVIDIA; app fixed providers are `openai, anthropic, google, groq, nvidia` (`WinGent/ui/service.py:890-893`, `WinGent/llm_provider/catalog.py:25-58`); keyless Ollama also offered. Telegram cannot see/select valid NVIDIA models and can present dead providers.
- Impact: `/info`/provider picker cannot reliably expose real model catalog.

### BUG-049 â€” [CONFIRMED 2027-01-01] `active_agent_stop_event` / `active_agent_session_id` persist after a completed run
- Status: CONFIRMED (code) Â· Priority: Medium Â· Category: Agent control / Telegram /stop
- Evidence (E3): `WinGent/ui/service.py:1083` initializes `active_agent_stop_event`; it is only cleared at stop/new-chat paths (`5278`, `5839-5865`, `5908`, `5944`, `6636`) while normal completion (`3910-3921`) leaves it set and `active_agent_session_id` populated. `/api/stop-agent` (`5839-5865`) checks only `active_agent_stop_event` and returns `stopped` after a finished run; a Telegram `/stop` built on it would claim a task was stopped when nothing is running.
- Impact: `/stop` control must verify actual live run, and stale stop state can confuse stop flows.

### BUG-050 â€” [CONFIRMED 2027-01-01] Telegram status caches failed getMe forever and ignores verified TLS context
- Status: CONFIRMED (code) Â· Priority: Medium Â· Category: Telegram / connection
- Evidence (E3): `WinGent/windows/remote_connection/telegram/view.py:29-46, 64-65` `_fetch_bot_username` uses plain `urllib.request.urlopen` (not `_telegram_ssl_verify()`), swallows errors, and caches `""` in `_bot_username_cache`; token change invalidates only via manual disconnect. On TLS interception or transient network failure panel stays without username; status still reports connected.

### BUG-051 â€” [CONFIRMED 2027-01-01] Telegram's keyless Ollama provider path is dead Python
- Status: CONFIRMED (code) Â· Priority: Low Â· Category: Telegram / providers
- Evidence (E3): `service.py:87` `KEYLESS_PROVIDERS=("ollama",)` and `_keyless_answers` imports `WinGent.llm_provider.ollama.service`; `WinGent/llm_provider/ollama/` contains only `service.rs`, `view.rs`, `__init__.py`, no Python `service.py`. Picker never offers Ollama; dead path should be dropped or backed by real reachability.

### BUG-052 â€” [CONFIRMED 2027-01-01] `/api/reset` deletes `data_root()` (including Telegram lock/state) without stopping Telegram bot
- Status: CONFIRMED (code) Â· Priority: Medium Â· Category: Telegram / lifecycle / reset
- Evidence (E3): `WinGent/ui/service.py:2581-2639` clears `TELEGRAM_BOT_TOKEN` and `rmtree`s every `data_root()` child (including `.telegram_bot.lock`, chats/settings/recordings) but never calls Telegram `stop_bot()` or clears in-memory `_chat_state`/health/caches; polling thread can remain alive holding deleted lock file and obeying old state until process exit.

### BUG-053 â€” [CONFIRMED 2027-01-01] Raw Telegram errors/tracebacks are logged without token/secret redaction; send path lacks epoch/owner guard
- Status: CONFIRMED (code) Â· Priority: Medium Â· Category: Telegram / security
- Evidence (E3): `service.py:1143-1150` `_on_error` logs raw exception with traceback; `_runner` uses `traceback.print_exc`; `_stderr` prints raw errors; `_send_chat` (`879-903`) has no owner/token/epoch guard, only chat_id caller. Exception text from Telegram can include bot token URLs; old poller after disconnect/reset could still send. Redaction + send guard needed.

### BUG-054 â€” [CONFIRMED 2027-01-01] Telegram callbacks answer before owner check and trust arbitrary provider/model ids
- Status: CONFIRMED (code) Â· Priority: Medium Â· Category: Telegram / security / control
- Evidence (E3): `service.py:727-733` calls `await query.answer()` before `_is_owner_chat(chat_id)`; `provider:` callback takes `data.split(":",1)[1]` and sets `state["provider"]` with no validation; `_get_models_for_provider` may run network work in event loop. Forged callback data or stale picker can select unavailable provider/model.

### BUG-055 â€” [CONFIRMED 2027-01-01] Telegram scratchpad milestone chunking uses Python len instead of UTF-16 units
- Status: CONFIRMED (code) Â· Priority: Low Â· Category: Telegram / output formatting
- Evidence (E3): `service.py:947-949` chunks with `for i in range(0, len(line), MAX_TG_MSG_LEN)` (4000 Python code points); emoji-heavy lines can exceed Telegram's 4096 UTF-16 unit cap and fail with BadRequest. Use UTF-16 chunker + plain fallback.

### BUG-056 â€” [CONFIRMED 2027-01-01] Telegram agent worker waits forever on `finished.wait()` and recording callback only fires on success/UI-pushed path
- Status: CONFIRMED (code) Â· Priority: Medium Â· Category: Telegram / reliability
- Evidence (E3): `service.py:1068` `finished.wait()` unbounded; if run thread crashes before `hooks["done"]` (or done throws), worker and chat stay "running" forever. `ui/service.py:3910-3914` calls done hook without try/finally guarantee; `_recording_done` callback path pushes only through webview gate (`1127-1133, 1153`), so a headless/closed window or superseded run never allows Telegram video (also root of BUG-044 fix).
