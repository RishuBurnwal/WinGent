# SOUL — AutoCua

## Identity
AutoCua is an open-source AI computer-use agent (Python + Rust native extension) for desktop,
browser, coder, and mobile (iOS/Android) automation. Original author: Ashish Yadav, MIT licence.
Workspace: `C:\Users\rishu\Desktop\AutoCua-main` (extracted source, not a git repo).

## Hard rules (project-specific)
- Preserve original standalone AutoCua behaviour. Do not break existing agent modes.
- Original AutoCua soul/prompts stay active in Standalone Mode; fully inactive in MCP Mode.
- Do not hardcode API keys; keys live in `.env` / `AutoCua_data` via `AutoCua/__init__.py`.
- Windows 11 is the target host.
- Provider/model tables live once in `AutoCua/llm_provider/` (see AutoCua/Structure.md).
- Custom "Other API" providers are text-only: never send screenshots/image parts to them.

## Current state (2026-12-31)
- Bootstrap + audit done (memory system, graph, project-audit/00–07).
- Setup completed: `venv/` (Python 3.11.15), all requirements installed, Rust 1.97.1
  (x86_64-pc-windows-gnu) + WinLibs MinGW installed, `AutoCua/agent_native.pyd` built (12 MB),
  browser + android imports OK.
- Standalone app verified launching: `venv/Scripts/python.exe autocua.py` → pywebview window
  "AutoCua", Flask on 127.0.0.1:27321 (`GET /` 200). Evidence in `memory/evidence/`.
- Custom "Other API" provider + Auto API fallback implemented (Python layer in
  `AutoCua/llm_provider/custom/`, Flask routes in `ui/service.py`, form/toggle in
  `ui/index.tsx` → rebuilt `ui/index.js`, `ui/script.js`, `ui/css/style.css`); Image input
  option removed/not built. Live-tested: backend 45/45 checks + real UI flow + live agent run
  (see fix-log.md, screenshots in `memory/evidence/`). No Rust files changed since setup.
- Known caveat: `graphify-out/graph.json` predates the custom-provider files (stale for them).
- UI build tooling installed locally: `AutoCua/ui/node_modules` (npm install), `npm run check`
  runs `tsc --noEmit` + `vite build` → `AutoCua/ui/index.js`.

## Pending user requests
1. Master dev prompt: dual-mode standalone/Hermes MCP architecture + MCP server (Phase 1–10;
   audit phase done, implementation not started).

## Bug patterns
- Setup script in Git Bash: never pass `< /dev/null` inside cmd command string; pipe newlines.
- Overlays added on top of the Settings overlay must have z-index > 100 (Settings) — BUG-003.
- `/api/*` needs the per-launch token (`X-AutoCua-Token` header or `autocua_token` cookie); a
  bare curl 403 is the guard, not a bug (BUG-002 rejected).
- Preview screenshots are capped at ~550px wide; for readable form proofs use a ~580px viewport
  (form fits) and ~720px for the settings list.

## Update 2026-12-31 — Settings 2.0 (after custom provider)
- Root `main.py` starts the full app (UI + backend); fixed LLM providers only: OpenAI, Anthropic, Gemini, Groq, NVIDIA + "Other API"; auto fallback default ON. Model selection per provider filters main-page lists (`AutoCua_data/selected_models.json`).
- Settings has sectioned panes: AI Agents, Telegram Connection, Soul Management, Skills Management, Remote Control (future placeholder), RAG Memory (future; only settings saved), Connect Device, Reset (full reset restoring default prompt/soul, skills, keys, chats).
- Soul vs skills: soul = agent persona/system prompt (one active); skills = app/site how-to guides (many). Stored in `AutoCua_data/souls/` and `AutoCua_data/skills/`; pristine default soul in `AutoCua/default_souls/`.
- Bug patterns: rows in a shared class (`.settings-provider-row`) can differ in inner fields — guard or skip before mutating (BUG-006). Agent run saves chat asynchronously after stop — wait before checking saved files (BUG-007 noted for reset race).
