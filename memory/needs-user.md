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
