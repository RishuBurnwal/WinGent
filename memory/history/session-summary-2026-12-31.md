# Session summary — WinGent/AutoCua overhaul (2026-12-31)

## 1. Done and verified
- **Settings 2.0 + models**: fixed 5 providers + Other API; live-only model fetch; model fetch window with checkbox list, tick-all, add-model ID, Save selection; per-row "Models" button; search services removed. Proof: `memory/evidence/live_fetch_models_test.txt` 11/11.
- **Add-models search UI (BUG-020/023)**: search box, clear ✕, count, empty state, hidden rows keep ticks; scope label fix (`isCustom` ReferenceError removed). Proof: `live_models_search_ui.txt` ALL_OK (105 live models, `opus` 6/105, tick survives, uppercase search, 0 console errors; screenshot `live-models-search.png`).
- **Soul / skills / reasoning effort**: active soul + skills index go into the acting agent prompt (`WinGent/souls.py`, `ui/service.py`); custom provider runtime effort override (`llm_provider/custom/service.py`, rebuilt `llm_manager.rs`). Proof: `verify_fixes.txt` 40/40, `live_soul_test.txt` 15/15.
- **Chat delete**: stops run, purges folder, adds tombstone. Verified live (404 after delete).
- **MCP**: 60 tools (`WinGent/mcp/feature_tools.py` added), HTTP MCP server on 127.0.0.1:27322 with Bearer auth, sidebar + Settings toggles.
- **Remote Control**: host stack (`WinGent/remote/*`), viewer, native DLL, input/audio proof (`remote_input_audio_test.log`), Telegram `/remote` QR (`telegram_remote_test.log`), system services + Tailscale, activity logs panel.
- **Rebrand / AutoCua text**: binary image assets edited, splash video rebuilt, old runtime extension copy overwritten. Live browser run side panel shows WinGent only (`live-browser-agent-sidepanel.png`).
- **Pywebview shell proof**: real window title WinGent, splash + main UI screenshots (`wingent-pywebview-*.png`), exit code 0.
- **Chrome extensions restore after browser run (BUG-021/024)**: `WinGent/utils/chrome_restore.py` closes WinGent-taken Chrome (WM_ENDSESSION) and relaunches `chrome.exe --restore-last-session` with no extension switches; ctypes signatures fixed; hooks in UI run, parallel web agents, and terminal `run_agent`. Proof: `live_chrome_restore_run.txt` **12/12 ALL_OK**, `live_terminal_browser_hook.txt` **7/7 ALL_OK**, `test_chrome_restore.py` ALL_OK, screenshot `chrome-restored-extensions.png` (toolbar icons; 11 user extensions present, 5 windows restored). First attempt transient failure saved as `live_chrome_restore_run_first_attempt.txt` (BUG-025 noted).
- **Telegram bot (BUG-022)**: custom ("Other API") providers now appear in provider picker; natural-language "new chat me <task>" (`naya chat`, `fresh conversation`, `नए चैट में ...`) clears memory, skips Continue/Fresh question, strips marker and starts a new chat; both ready-phase and queued/follow-up tasks. Proof: `live_telegram_agent_flow.txt` **23/23 ALL_OK** (real Bot API + handler chain + WinGent run with mock provider; provider `custom_253af139` listed, tools/skills auto-called, chat A→chat B, task `screen dekho aur batao`); `live_telegram_test.txt` 10/10 ALL_OK.
- **Token log leak (BUG-026)**: httpx INFO logged Telegram request URLs containing the bot token into app logs; suppressed `httpx`/`httpcore` loggers in Windows Telegram service; scrubbed all 1082 raw token occurrences from 4 evidence logs (`live-full-app-2..5.log`); fresh app log `live-full-app-6.log` has 0 raw token lines and Telegram is connected/polling live.
- **Bug log**: `memory/bugs.md` up to BUG-026; fixes in `memory/fix-log.md`, decisions in `memory/decisions.md`, commands in `memory/verified-commands.md`.

## 2. Running right now
- WinGent app: http://127.0.0.1:27321 (HTTP 200), restarted 2026-12-31 with telegram fix; Telegram connected `RishuAutoCuaBot` + polling live; log `memory/evidence/live-full-app-6.log` (token-free).
- Normal Chrome open with user extensions restored after live runs (do not kill): main pid 22612 `--restore-last-session`, 5 windows, extension processes active.
- Fake AI logger: http://127.0.0.1:8787 (may be down; not needed for current proofs).

## 3. Pending (not in this round)
1. **Full "tod marod" audit** of backend/UI for bugs; append new findings to `memory/bugs.md`.
2. **Ponytail review** of this turn's code: Must fix / Should fix / Nice to have + Verdict.
3. BUG-025 low-priority browser `tabs` 10s timeout flake after a Chrome session restore (not reproduced again).
4. mac/linux Telegram copies: same `_get_available_providers()` / logging pattern exists but was not edited/verified on this Windows machine.

## 4. Key paths
- App entry: `wingent.py`; UI source: `WinGent/ui/index.tsx` + `script.js` (plain JS ships; `index.js` is the built bundle); backend: `WinGent/ui/service.py`; catalog: `WinGent/llm_provider/catalog.py`; souls: `WinGent/souls.py`; MCP: `WinGent/mcp/`; remote: `WinGent/remote/`; browser bridge: `WinGent/browser/connector/`; Chrome restore: `WinGent/utils/chrome_restore.py`.
- Evidence scripts + logs: `memory/evidence/` (`live_chrome_restore_run.py`, `live_terminal_browser_hook.py`, `live_telegram_agent_flow.py`, `live_models_search_ui.py`, `test_chrome_restore.py`).
- Rules: `memory/RULES.md`; plan: `memory/fix-plan.md`; bugs: `memory/bugs.md`.
