# 06 — Action Plan (P0–P3)

## P0 — unblock testing (needed before any runtime proof/reality check)
- [ ] User approval to run `setup_windows.bat` (installs uv/Rust/venv deps, user-level, no admin)
      or install minimal deps in a venv and build `agent_native` via `utils/rust.py`.
- [ ] Take baseline screenshot of UI Settings overlay (reality check for pending requests).

## P0 — pending master dev prompt (dual-mode; only after user says go)
- [ ] Audit docs requested there: docs/ARCHITECTURE_AUDIT.md, EXISTING_SOUL_ANALYSIS.md,
      COMPONENT_DEPENDENCY_MAP.md, MCP_INTEGRATION_PLAN.md (extend project-audit/07 + these).
- [ ] Mode manager (`standalone` / `mcp`), MCP server (STDIO) v1 tool set, shared execution core,
      permission manager, Hermes config, tests.

## P1 — user's earlier API request (needs image + exact screen)
- [ ] Auto API fallback: configurable ordered provider/model chain with health/retry.
- [ ] "Other API" custom provider option (custom base URL + key + model) in Settings + provider
      layer; match the format in user's image (image missing — needs-user.md).
- [ ] Remove the "image" option (location TBD from screenshot).

## P2 — docs
- [ ] Fix stale `AutoCua/Structure.md` reference (`llm_manager.py` → `llm_manager.rs`).
- [ ] Document every new config option as it is added.

## P3 — code hygiene (out of scope unless touched)
- [ ] Rust 1-file self-cycles (benign, likely macro/attribute artifacts).
- [ ] `ios_connector` import cycle.

Order: P0 setup → P0/P1 code with evidence gate → tests → docs.
