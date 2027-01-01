# DECISIONS — AutoCua

## 2026-12-30 — Baseline
- Project root: `C:\Users\rishu\Desktop\AutoCua-main`. Not a git repo; no branches/commits.
- No pre-existing rule files or memory/. Bootstrap from scratch.
- ponytail not installed (needs Claude Code plugin commands) — needs-user.md.
- graphify upgraded 0.9.67 → 0.9.139; graph built code-only (14491 nodes, 41454 edges).
- Audit docs under project-audit/ + memory/ (no code changes).

## 2026-12-31 — Setup + standalone launch verification
- Ran `setup_windows.bat`. First attempt: deps install failed (we had killed it with a 10s
  timeout) and first Rust build failed compiling moxcms/regex-automata/image/ring/base64.
- Manual `uv pip install ... -r requirements_windows.txt` succeeded. Manual `cargo build
  --release` with WinLibs mingw on PATH succeeded in 4m36s. `import AutoCua.browser.agent`
  rebuilt (4m27s) and created `AutoCua/agent_native.pyd`. Re-ran setup → `Setup complete`.
- Verified standalone launch: `venv/Scripts/python.exe autocua.py` → pywebview window "AutoCua"
  (PID 18800), Flask 127.0.0.1:27321 `GET /` 200; log in memory/evidence/standalone-launch-log.txt
  and window capture memory/evidence/standalone-launch.png (Settings screen with Provider + API Keys).
- `curl /api/providers` returns 403 Forbidden (likely origin/CSRF guard; logged BUG-002
  EVIDENCE-PENDING, not treated as a bug).
- App left running in background (PID 18800) after verification.
- Assumption: "image wala option" in user's request = the Image input toggle in the attached
  custom-provider form (pending user confirmation).

## 2026-12-31 — Custom "Other API" provider + Auto API fallback
- User confirmed "image wala option" = the Image input (Supported) toggle in the attached
  form; it was NOT built. Custom providers are text-only, screenshots never sent.
- Custom provider metadata stored in `AutoCua_data/custom_providers.json`
  (`{"providers":[...], "auto_fallback": true}`); API key stored ONLY in `.env` as
  `CUSTOM_<ID>_API_KEY` (never in JSON). Provider id = `custom_<8 hex>`.
- Protocols: `anthropic` → POST `{base}/v1/messages` (x-api-key, anthropic-version
  2023-06-01, adaptive thinking + `output_config.effort`); `openai` → POST
  `{base}/v1/chat/completions` (Bearer, `max_tokens`, `reasoning_effort`, tools +
  `tool_choice: auto`); `openai_responses` → POST `{base}/v1/responses` (reuses
  `AutoCua.llm_provider.responses.send`, `max_output_tokens`, `reasoning.effort`, flat tools).
- Base URL helper does not double `/v1` when the user already typed `/v1`; malformed URLs
  rejected by `_valid_base_url` (found during backend test: `http://host:portftp://nope` passed).
- Model list discovered from `GET {base}/v1/models` (120s cache); if the API has no model list,
  `Name` is used as the model id (form has no model field, matching the image).
- No Rust rebuild: `_install_custom_providers()` wraps `llm_manager.build_provider`/
  `resolve_model_info` module attributes after `_bind_llm_manager`; `_META_PROVIDERS` replaced
  with `MetaProviders` so custom `provider_meta` (anthropic thinking+tool_use replay) works.
- Auto fallback = `FallbackProvider` wrapper: primary fails → try other custom providers with
  keys first, then built-in providers with keys (first non-hidden MODEL_MAPPINGS model, skips
  ollama); converts tool dialects; raises the primary error if all fail. Toggle in Settings
  (`#autoFallbackToggle`), `/api/fallback` GET/POST. Default ON.
- UI verification done in the Freebuff preview browser against the real app server + mock API;
  screenshots via `preview_debug screenshot` (preview panel caps image width ~550px, so the form
  was shot at a 580px viewport to show all fields; settings list shot at 720/580px).
- BUG-003 fixed with CSS only: `.custom-api-overlay` z-index 60 → 250 (above Settings 100,
  Vertex 200); static CSS, no bundle rebuild needed.
- BUG-004: launch prompt toast "Please set the provider in Settings" now guarded by
  `launchRestoreDone` so it shows only on first restore (not after saving a custom provider).
- Test data isolated in `%TEMP%/autocua-ui-test` (launch with `AutoCua_DATA_DIR` + 
  `AUTOCUA_API_TOKEN=uitesttoken123`, page opened at `/?token=uitesttoken123`); temp dir and
  background servers removed after the test.
- Settings 2.0: Soul Management and Skills Management are two separate nav items/panes (user asked for clear separation), each inside a colour-coded `.soul-card` (purple = soul/persona, teal = skills/app guides) with its own list + editor. Both loaders still run when Settings opens.
- Fixed providers = `catalog.FIXED_ORDER` [openai, anthropic, google, groq, nvidia]; NVIDIA is served through the custom OpenAI-compatible path with fixed base `https://integrate.api.nvidia.com`; legacy provider key rows/routes removed from Settings (search-service keys stay — they are web search, not LLM).
- Model selection stored in `AutoCua_data/selected_models.json` per provider; empty/absent selection = show all models; reset deletes it.
- Reset endpoint requires `{confirm: true}`; clears fixed + legacy + custom keys in the env file, deletes every child of `data_root` (souls, skills incl. removed-defaults and overrides, custom providers, selection, chats, RAG settings), clears caches. Default soul prompt is restored from `AutoCua/default_souls/<plat>/system_prompt.md`.
- `main.py` only chdirs to repo root, loads `.env`, calls `run_agent(ui=True)`; `autocua.py` left unchanged.
- Model fetch is live-only (2026-12-31): built-in table fallback and placeholder custom-model fallback removed from `catalog.fetch_models`; no key or failed call returns an empty list + error. `/api/providers` no longer lists models for keyless providers; home model drop-up shows only providers that returned live models (grouped by provider header).
- SpecStream / Sofya / SearchApi search-service key rows removed from the app's surface (`search_services()` returns [], `key_names()` = fixed 5 only, UI component removed); Rust search code untouched.
- Model Selection = one list grouped by provider category with a single global tick-all at top; Save writes each provider's ticked models (unticking a whole provider clears its filter → all models show). Fetch window has ✕ at top-right; Other API form has its own ✕.
- MCP stays loopback-only (`127.0.0.1:27322/mcp`) with per-install Bearer token in `WinGent_data/mcp_config.json`; stdio mode relies on mcp SDK's stdio fd claim and lazy WinGent imports so Rust fd-1 output cannot corrupt JSON-RPC.
- Remote Direct mode binds one port for TLS 1.2 + plain HTTP (peek `0x16`), default 7444, with automatic fallback when Windows refuses the port; the bound port is persisted so QR/share URL/firewall stay consistent. Tailscale mode serves loopback `127.0.0.1:27323` via `tailscale serve --bg --https=7443` and validates `X-Forwarded-For` Tailnet IPs while rejecting Funnel.
- WebRTC host uses aiortc + PyAV VP8 video (requested fps capped at 30), silent/optional-loopback audio track, reliable `input` + unordered `mouse` data channels; input opcodes 0x01..0x09 injected via SendInput; clipboard text pushed as 0x12 frames plus HTTP `/api/clipboard`; uploads sanitized per path component with Downloads/Desktop/folder/clipboard destinations.
- Virtual Display creation returns graceful 412 `vdd-not-installed` unless `C:\VirtualDisplayDriver` exists; Tailscale/NoState and non-admin firewall sync return clear non-fatal notes.

## 2026-12-31 — Soul, skills, effort, selection, MCP
- Active soul is the system prompt (not task prefix) for computer agent; read-only Rust agents (browser/coder) get soul+skills prepended to task.
- Skills catalog in prompt: name + first description line, each <=120 chars, total <=3000 chars, <=60 skills.
- Custom providers: Thinking menu levels `off/low/medium/high/max` and per-run runtime effort override; fixed providers get fallback effort levels only for reasoning-capable model families.
- Model display name ("Naam") removed; model id is the label. Provider dropdown section removed from AI Agents settings.
- Deleting a chat stops its active run and tombstones its id so a late save cannot recreate old task memory.
- Browser-agent "AutoCue" text: old unpacked extension copy under `C:\Users\rishu\.AutoCua\AutoCuaBridge` was stale branding from earlier runs; current runtime stages to `C:\Users\rishu\.WinGent\WinGentBridge` (manifest version_name 0.4.0, name WinGent). Overwrote the old folder contents too so either path only shows WinGent; Chrome's stale Secure Preferences entry for the old path is harmless because browser runs pass `--disable-extensions-except=<staged WinGentBridge>`. Live browser run confirmed extension card + side panel say WinGent, no AutoCue.
- 2026-12-31: Chrome extensions missing after a browser run — chosen fix: after the run ends, close the WinGent-taken Chrome (WM_ENDSESSION, saves tabs) and relaunch `chrome.exe --restore-last-session` with no extension switches (`WinGent/utils/chrome_restore.py`), instead of editing bridge.rs launch flags (Rust rebuild, Chrome profile still has no persistent WinGentBridge install). Alternatives rejected: CDP `Extensions.loadUnpacked` (works only on a non-default profile; Chrome 136+ blocks the debug port on the default one), writing unpacked entries into Chrome `Secure Preferences` (needs Chrome's MAC). Note: other extensions are still hidden while the run is active.
- 2026-12-31: Add-models search hides rows instead of re-rendering the list, so ticked boxes (also of hidden rows) stay ticked across searches and Save.
- 2026-12-31: Sub-agents: `spawn_agents` only has `researcher-web` available in this session; code work ran directly in parallel tool batches.

- 2026-12-31 late: Telegram "new chat me <kaam>" is handled by an explicit-prefix parser (`_parse_new_chat_task`, phrases: new chat / naya chat / fresh conversation / नए चैट में ...) that clears history, strips the marker and starts a new chat immediately; plain follow-ups keep the existing Continue/Fresh question. Both ready-phase and queued/follow-up `_run_agent` paths share the rule.
- 2026-12-31 late: Chrome restore proof waits for MV3 extension renderer processes (may be 0 while service workers are suspended) and excludes Chrome's bundled "Google Docs Offline" component; toolbar screenshot + Secure Preferences are the stronger proof.
- 2026-12-31 late: Telegram bot token must never reach app logs; `httpx` (which logs request URLs containing the token) and `httpcore` loggers are set to WARNING when the bot starts. Evidence logs were scrubbed and the app relaunched with its live log outside the repo, copied in token-free as `live-full-app-6.log`.
- 2026-12-31 late: Restore hooks are needed in every non-headless browser run path: UI `run_agent`, `run_parallel_web_agents`, and terminal `agent_launcher.run_agent` (added this round). Headless runs unchanged.

- 2026-12-31 late (design challenge): Closing the user's Chrome and relaunching with `--restore-last-session` after every browser run is NOT the best design — it is a working happy-path fallback with real risks (two full browser exits per run; incognito/forms state lost; session-restore dependency; extensions hidden during run; WM_ENDSESSION can be ignored and restore gives up, proven live as BUG-027). Preferred order: (1) load WinGentBridge once as a persistent unpacked extension in the person's normal Chrome (profile already lists it at location=8) so runs attach/wake and never quit/restart Chrome; (2) run browser tasks in a dedicated WinGent Chrome profile (`--user-data-dir`) so the user's Chrome is untouched and extensions stay visible; (3) keep close+restore only as a hardened fallback (retry/fallback close, profile-aware relaunch, try/finally in parallel, non-daemon restore). Tradeoffs: (1) one-time manual install + Chrome developer-mode warning + depends on Chrome policy; (2) separate profile has no user logins/tabs; (3) keeps logins/tabs but two restarts per run and fragility.
- 2026-12-31 late: Audit findings BUG-027..031 are NOTED only, not fixed this turn (user asked audit + findings + review). BUG-025 tabs timeout not reproduced in 2 live cycles; no code change.
- 2026-12-31: Chrome mode decision updated — normal Chrome persistent WinGentBridge attach is primary (`take_chrome(None)` waits/wakes only, never quits user Chrome); if extension is not active/blocked by policy, fall back to dedicated `browser_profile_dir("wingent")` profile side by side. `browser_profile` keeps attach-or-restart-same-profile. Mid-run loss while attached relaunches dedicated fallback, never user's Chrome.
- 2026-12-31: `chrome_restore.py` keeps named `--user-data-dir` from the taken Chrome's cmdline and relaunches with `--no-first-run --no-default-browser-check --restore-last-session`; close escalation retries WM_ENDSESSION 3× (8s), then WM_CLOSE, then graceful taskkill, then taskkill /F /T. Parallel `run_parallel_web_agents` restore hook moved into outer `try/finally` (headful only).
- 2026-12-31: Normal Chrome on this machine has WinGentBridge in Secure Preferences but wake URL is blocked/not loaded, so live attach intends to use the dedicated fallback until user loads `C:\Users\rishu\.WinGent\WinGentBridge` once via chrome://extensions → Load unpacked. Live proof recorded attach-attempt→fallback 12/12, immediate restore fixes 8/8, parallel failure+success restore 14/14, Telegram fixes 8/8.
- 2027-01-01: BUG-032 restore→next-run race fixed on the quit side in Rust `bridge.rs` Windows `quit_chrome_on` (retry `chrome_on` + `WM_ENDSESSION` ~9 s while profile locked, then graceful `taskkill /PID`, then `taskkill /F /T /PID`; returns true once `profile_locked_by_live_chrome` is false), matching Python `chrome_restore.py` escalation. Rejected alternatives: making restore wait for the relaunched window (UI restore runs in daemon thread; next run can still start while restored Chrome starts) and direct force kill first (WM_ENDSESSION keeps tabs/session; force kill only as last resort). Never targets the default-profile Chrome because `chrome_on(dir)` matches the profile folder's Chrome_MessageWindow.

## 2026-12-31 night — Edge dedicated browser, no Chrome touching
- Extension-mode runs now use Microsoft Edge when installed (`find_extension_browser`) on WinGent's own profile `browser_profiles/wingent-edge/chrome`, with WinGentBridge staged. Normal Chrome is attach-only (never launched, woken, quit when closed/without extension). Restore closes dedicated profiles without relaunching; only legacy/named non-WinGent profiles get --restore-last-session relaunch. Custom model add/rename/delete removed everywhere; Fetch Models bar is search-only.

- 2027-01-01: Extension source and runtime are one folder `WinGent/extension/` (project root `extension/` removed; original `WinGent/browser/connector/WinGentBridge/` removed). In a checkout staging rewrites only generated files in place (`manifest.json`, `background.<hash>.js`, `.fingerprint`; gitignored); compiled builds stage `WinGent/extension` -> `~/.WinGent/extension`. Glow and cover assets live in the extension folder so there are no sibling reads. Browser settings show only live-validated data from the extension hello/idle port; no guessed Edge/profile rows.

## 2027-01-01 — Extension consolidation + folder comparison
- Project folders `WinGent/` (code + single extension source) and `WinGent_data/` (runtime data: chats, browser profiles, configs, logs, skills/souls, locks) have different jobs; not merged.
- Extension audit: old runtime copies `~/.WinGent/WinGentBridge` (30 files) and legacy `~/.AutoCua/AutoCuaBridge` (30 files) had no unique file/feature missing from `WinGent/extension`; new adds alarms permission + MV3 alarm wake/hello handshake, updated glow CSS, manifest template, fresh stamped worker. Removed both stale copies + stale locks; removed temp comparison extraction. Fixed `WinGent/extension/agents.html` favicon from missing `logo.png` to existing `icon.png`; restaged (`stage_bridge()` -> manifest 2027.101.747.59924, worker background.d427b11ded3b.js, fingerprint d427b11d..., 32 files, config bridge port 36323). Old git path `WinGent/browser/connector/WinGentBridge/*` remains deleted in working tree (not committed); only real extension folder is `WinGent/extension`.
