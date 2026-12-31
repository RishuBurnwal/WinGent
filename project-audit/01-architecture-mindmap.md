# 01 — Architecture Mindmap
(derived from graphify-out/GRAPH_REPORT.md + memory/visual-map.md)

```
autocua.py
 └─ AutoCua/agent_launcher.py  run_agent()
     ├─ resolve_agent_service(mode)
     │    ├─ computer use → AutoCua.computer.service.AgentService (Rust) + platform controllers
     │    ├─ browser      → AutoCua.browser.agent.AgentService (Rust, CDP)
     │    ├─ coder        → AutoCua.coder.AgentService (Rust)
     │    ├─ mobile ios   → AutoCua.ios.agent... (Python/Rust + ios_connector)
     │    └─ mobile android → AutoCua.android.agent... (Rust + android_connector)
     ├─ utils/chrome.py, utils/wda.py, utils/agent_glow.py, parallel run_* helpers
     └─ AutoCua.llm_provider.llm_manager (Rust module) — provider/model routing + retries

AutoCua/ui/service.py  (Flask desktop backend, 76 routes)
 ├─ settings: /api/providers, /api/keys/save|status|delete, /api/last-selection, /api/vertex/*
 ├─ runs: /api/start-agent, /api/stop-agent, /api/start-coder, /api/shell-exec, /api/stop-agent
 ├─ chats: /api/chats, /api/new-chat; skills: /api/skills; devices: /api/ios/*, /api/android/*
 └─ sqlite/JSON storage under AutoCua_data/ + AutoCua/agent_conversation/

AutoCua/llm_provider/
 ├─ __init__.py: LLM_HTTP_TIMEOUT, out_cap, screenshots(), TLS probe, native module loader
 ├─ <provider>/__init__.py → loads agent_native.<provider>.view (MODEL_MAPPINGS) + .service
 └─ llm_manager.rs / responses.rs (Rust), thinking.json

AutoCua/ (Rust crate → AutoCua.agent_native)
 ├─ computer/ browser/ coder/ android/ ios/ (agents + controllers + tool_registry)
 ├─ windows/ mac/ linux/ (Python controllers + trees; some Rust tools)
 ├─ universal_tool/ (web + shell) · vault/ · memory_compression/ · image_to_text/
 ├─ agent_conversation/ (chats) · ai_browser/ · agent_screen/ · llm_provider/
 └─ build.rs, lib.rs, Cargo.toml

God nodes (graph): ScannerInner(158), debug_exception(126), Id(116), Handle(90),
format_value(90), Obj(88), Cdp(77), ConversationService(65), SResult(62),
UIElementScanner(61), ControllerService(60), PortalInput(59).
Import cycles: 5 (2 Rust 1-file, 2 Rust 2-file, 1 Python ddi.py↔session.py). No blocking Python cycle found.
```
