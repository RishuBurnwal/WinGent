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
