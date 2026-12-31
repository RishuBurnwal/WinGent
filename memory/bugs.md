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
