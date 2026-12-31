# TOOLS STATUS — AutoCua
Date: 2026-12-30 · Platform: Windows 11 (Git Bash) · Python 3.15.0 · Node v24.22.0

| Tool | Present before? | Action | Verified working command | Raw verify output | Hooks reviewed | Problems |
|---|---|---|---|---|---|---|
| graphify | Yes 0.9.67 | Upgraded via `uv tool upgrade graphifyy`; refreshed claude/agents/windows skills | `graphify --version` | `graphify 0.9.139` | none installed (no hooks enabled; did not run `hook install`) | before upgrade: skill 0.9.93 newer than package |
| graphify graph | No graphify-out | `graphify extract . --code-only` then `graphify cluster-only . --no-label` | see verified-commands.md | 14491 nodes, 41454 edges, 361 communities; graph.json 17.4 MB; GRAPH_REPORT.md + graph.html written | n/a | code-only: 130 non-code files skipped (94 docs, 36 images), 7 unclassified extensions |
| uv | Yes 0.11.17 | none | `uv --version` | `uv 0.11.17` | n/a | none |
| pipx | Yes 1.13.0 | none | `pipx --version` | `1.13.0` | n/a | none |
| node | Yes v24.22.0 | none | `node --version` | `v24.22.0` | n/a | needed for ponytail hooks |
| ponytail | No | NOT installed — needs Claude Code plugin slash commands / Codex plugin commands, not available in this agent | n/a | n/a | n/a | logged in needs-user.md |

## Hooks note
- Did NOT run `graphify hook install` or `graphify claude install` (those write hooks/CLAUDE.md
  sections). CLAUDE.md/AGENTS.md/GEMINI.md are owned by the project-brain bootstrap.
- Existing `~/.claude/settings.json` only has a SessionStart jcode hotkey-notify hook (pre-existing,
  not ours, not touched).
