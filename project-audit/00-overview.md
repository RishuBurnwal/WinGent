# 00 — Overview
Project: AutoCua 4.2.0 (MIT, Ashish Yadav)
Repo state: extracted source at `C:\Users\rishu\Desktop\AutoCua-main`, NOT a git repo.
Stack: Python 3.10+ (UI backend Flask, platform controllers, launchers) + one Rust PyO3 crate
`AutoCua/` compiled to `AutoCua.agent_native` (computer use, browser, coder, android, ios,
llm providers, conversation, vault, image_to_text, ai_browser, memory compression).
Host target: Windows 11 (also macOS/Linux).

## What it is
- `run_agent(mode, provider, model, task, ...)` in `AutoCua/agent_launcher.py` runs an agent:
  modes `computer use`, `browser`, `coder`, `mobile use, ios`, `mobile use, android`.
- `autocua.py` starts the desktop app (`run_agent(ui=True)` → `AutoCua/ui/service.py` Flask +
  webview/Electron).
- Providers: openrouter, openai, anthropic, google, groq, together, cerebras, requesty, aws,
  perplexity, hcompany, inco, ollama. Model tables live in each provider's Rust `view.rs`.
- API keys live in `.env` (located by `AutoCua/__init__.py`), managed by Settings
  (`/api/keys/save`, `/api/keys/status`).

## Honest coverage
- Graph built: 14491 nodes / 41454 edges / 361 communities (code-only AST).
- Tier-1 files read; UI service and Rust internals indexed, not fully read.
- No runtime test yet: machine lacks deps and built native extension (see 04 & memory/needs-user.md).

## Audit docs
01 architecture mindmap · 02 entry points/endpoints · 03 feature status · 04 weaknesses
(BUG-IDs live in memory/bugs.md) · 05 broken wiring · 06 action plan · 07 AI context.
