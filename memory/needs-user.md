# NEEDS USER — AutoCua

## 1. ponytail install (blocked: not available from this agent)
Run these yourself in Claude Code (two separate prompts, in order):
1. `/plugin marketplace add DietrichGebert/ponytail`
2. `/plugin install ponytail@ponytail`

## 2. Runtime setup — DONE (2026-12-31)
`setup_windows.bat` ran successfully after one retry; venv + deps + Rust + agent_native.pyd
built; standalone app launches (evidence in memory/evidence/). No action needed.

## 3. Clarify "image wala option remove kar dena" — RESOLVED (2026-12-31)
User confirmed the "image wala option" meant the Image input toggle in the attached custom-API
form. The custom "Other API" form was built WITHOUT any Image input option (and custom
providers never send screenshots). Evidence: `memory/evidence/other-api-form-filled.png`
(`imageFields: 0` in DOM check). No action needed.

## 4. Master development prompt scope
Dual-mode (Standalone / Hermes MCP) prompt: audit phase done in project-audit/; implementation
phases not started yet. Say "go" to start Phase 2+.

## 5. Optional follow-ups (not blocking)
- `graphify-out/graph.json` is stale for the new `AutoCua/llm_provider/custom/` files; refresh
  with `graphify extract . --code-only` when convenient.
- BUG-004's toast fix (`launchRestoreDone`) was checked with `node --check` only; a fresh UI
  save after the fix was not repeated (provider was re-added via API for the agent run).

## 6. Settings 2.0 notes for user
- Soul/skills split verified by screenshots (`memory/evidence/settings2-soul.png`, `settings2-skills.png`). Model fetch for fixed providers without a key shows the built-in model table (status says "built-in list · Add the API key first"); live API fetch could only be exercised with the mock custom provider (real keys not available in test).
- BUG-007 (reset while a run is still finishing can leave that run's chat/recording folder behind) is NOTED, low priority — tell me if you want it fixed.
- `graphify-out/graph.json` still predates `AutoCua/llm_provider/catalog.py`, `AutoCua/souls.py`, `AutoCua/default_souls/`, `main.py` — refresh when convenient.

## 7. Model fetch live-only — test limits
- Fixed providers (OpenAI etc.) live fetch success path was verified only with the mock Other API (real keys not available). With a fake fixed key the app now shows the real 401 error and an empty list (no fake models) — that part was verified live.

## Resolved — 2026-12-31 task batch (restart + live verification)
- WinGent restarted with the rebuilt `agent_native.pyd` and new Python/UI; live API/UI checks passed (`memory/evidence/live_soul_test.txt`, `live_fetch_models_test.txt`, `live_browser_autocue_test.txt`, screenshots `live-settings-ai-agents.png`, `live-fetch-models-dialog.png`).
- "autocue" text in the browser agent screen: root cause was the old unpacked extension copy at `C:\Users\rishu\.AutoCua\AutoCuaBridge` still carrying old AutoCua branding; overwritten with WinGentBridge files. Live browser-mode run loaded `WinGent 0.4.0` from `C:\Users\rishu\.WinGent\WinGentBridge`; side panel shows `WinGent` + `Message WinGent…` + `Made To Do !`, no AutoCue/AutoCua. Screenshot `memory/evidence/live-browser-agent-sidepanel.png`.
- Test chats created during live tests were deleted (`/api/chats` count 0). No pending user action for these fixes.

## 8. Chrome extensions fix — LIVE VERIFIED (2026-12-31)
- App restarted with the `WinGent/utils/chrome_restore.py` hook. Live browser run confirmed: after the run ends, the WinGent-taken Chrome closes and a normal Chrome starts with `--restore-last-session` — extensions and tabs are back (`memory/evidence/live_chrome_restore_run.txt` 12/12 ALL_OK; app log `memory/evidence/live-full-app-2.log`).
- During an active browser run the other extensions are still hidden until the run ends.
- Optional better fix (not done): load `C:\Users\rishu\.WinGent\WinGentBridge` once as an unpacked extension in chrome://extensions (Developer mode) — then browser runs attach without hiding other extensions at all.
- Telegram live test sent real test messages to the owner chat (message ids 31–34, incl. a QR photo). Proof: `memory/evidence/live_telegram_test.txt` 10/10 ALL_OK.
