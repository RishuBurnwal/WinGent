# 04 — Weaknesses & Fixes
BUG-IDs and evidence live in `memory/bugs.md` (none confirmed yet — all findings below are
NOTED / EVIDENCE-PENDING, per RULES §4; no code changed).

| # | Finding | Where (file:line) | Impact | Priority | BUG-ID |
|---|---|---|---|---|---|
| 1 | No MCP server / dual-mode manager; `autocua.py` only launches standalone UI | `autocua.py:1-10`, `AutoCua/agent_launcher.py` | Blocks Hermes integration prompt | P0 (pending user go-ahead) | NOTED, not CONFIRMED |
| 2 | No user-configurable auto API fallback (multi-provider chain) | `AutoCua/llm_provider/llm_manager.rs` (unread in full) | Single provider failure stops standalone run | P1 (pending user request + image) | NOTED |
| 3 | No custom/other API provider (custom base URL/key/model) | `AutoCua/ui/service.py:990` `PROVIDER_KEY_MAP`, provider folders | User cannot add own API endpoint | P1 | NOTED |
| 4 | Machine cannot run app as-is: deps missing, native ext not built, no .venv | `requirements_windows.txt`, `AutoCua/utils/rust.py` | Blocks any runtime verification/screenshot | P0 for testing | NOTED |
| 5 | `Structure.md` mentions `llm_provider/llm_manager.py` which does not exist (it's Rust `llm_manager.rs`) | `AutoCua/Structure.md:15` | Stale doc can mislead edits | P3 | NOTED (doc only) |
| 6 | Python import cycle `ios_connector/ddi.py ↔ session.py` | graph cycles output | Potential init-order fragility | P3 | NOTED |
| 7 | "Image wala option" removal request lacks the referenced image / exact location | n/a | Cannot scope | P2 waiting on user | needs-user.md |

No item is marked CONFIRMED/BROKEN yet because no runtime repro or full code citation was done
for each (RULES §4). Static file:line citations above are starting points for the Evidence Gate.
