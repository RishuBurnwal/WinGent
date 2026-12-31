# 07 — AI Context (standalone compact summary)

AutoCua is a Python + Rust (PyO3 `agent_native`) computer-use agent. Programmatic entry:
`AutoCua/agent_launcher.py:run_agent(mode, provider, model, task, ...)`. Desktop app:
`autocua.py` → `AutoCua/ui/service.py` Flask backend (76 routes) + webview/Electron React UI.

Agent modes: `"computer use"`, `"browser"`, `"coder"`, `"mobile use, ios"`,
`"mobile use, android"`. Modes route to `AutoCua.<kind>...AgentService`. The whole runtime
(computer/browser/coder/android/ios/llm providers/conversation/vault/image_to_text/ai_browser)
lives in the single Rust crate `AutoCua/` (compiled lazily by `utils/rust.py` on first import).

Providers (13): openrouter, openai, anthropic, google, groq, together, cerebras, requesty, aws,
perplexity, hcompany, inco, ollama. Provider model tables = `AutoCua/llm_provider/<p>/view.rs`
(Rust, `MODEL_MAPPINGS`), loaded via `__init__.py` into `sys.modules` as the old Python names.
Thinking levels: `llm_provider/thinking.json`. Retries/timeout/fallback in `llm_manager.rs`.

API keys: stored in `.env` resolved by `AutoCua/__init__.py` (`env_file()`, `set_env()`).
Settings routes in `ui/service.py`: `/api/providers`, `/api/keys/save|status|delete`,
`/api/last-selection`; key names in `PROVIDER_KEY_MAP`; keyless `ollama`; extras `VERTEX_*`.
Settings UI lives in `ui/script.js` (overlay), `settings.tsx` is only the cog button.

Rules/memory system (single source of truth): `memory/RULES.md`; auto-loaded core pointer in
`CLAUDE.md` / `AGENTS.md` / `GEMINI.md`; project skill `.claude/skills/project-brain/SKILL.md`.
Graph: `graphify-out/` (14491 nodes, 41454 edges, 361 communities; code-only AST, built 2026-12-31).

Key facts for pending work:
- No MCP code exists anywhere (grep `mcp` → none).
- No CLI `--mode standalone|mcp`, no mode manager, no shared execution abstraction, no
  permission manager.
- No custom/other-API provider; no configurable multi-provider auto fallback chain (only
  internal retries/fallback in llm_manager).
- This machine: Python 3.15 global lacks deps (no pywin32/pywinauto/python-dotenv/openai/etc.),
  no venv, no built `agent_native.pyd` → app not runnable yet; run `setup_windows.bat` first.
- Not a git repo → no branches/commits; no existing CLAUDE/AGENTS files before bootstrap.
- Two pending user asks: (1) big dual-mode/Hermes MCP prompt, (2) auto API fallback + "other
  API" in attached-image format + remove "image" option — the image is missing in chat.
- Working rules: evidence gate before edits, reality-check new requests first, manual-test with
  saved proof under `memory/evidence/`, update memory files after every fix.
