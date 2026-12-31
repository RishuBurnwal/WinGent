# 05 — Broken Wiring Report
Verified by grep/graph on 2026-12-30.

- Settings cog: `AutoCua/ui/settings/settings.tsx` only emits `'open-settings'`; the settings
  overlay + provider/key data loaders live in `AutoCua/ui/script.js` (comment at top of
  settings.tsx confirms). Not broken — just different file than expected.
- Provider key map is duplicated conceptually between `ui/service.py PROVIDER_KEY_MAP` and
  provider folders (Rust `view.rs`). Adding a provider needs edits in both places.
- `AutoCua/llm_provider/__init__.py` imports `AutoCua.agent_native` at import time, which calls
  `ensure_built()` (`utils/rust.py`). So any Python import of `llm_provider` triggers a Rust
  build in a checkout — expected, but means simple scripts need the Rust toolchain.
- `autocua.py` has no CLI args / mode flag; `run_agent` has no `mode=` operating-mode switch
  (its `mode` arg is agent mode: computer/browser/coder/mobile). The master prompt's
  `python main.py --mode standalone|mcp` does not exist yet.
- `model_list.txt` and `thinking.json` list only the 13 built-in providers; no custom provider.
- No dead-wired buttons found yet (UI not run; needs runtime check once env is set up).
