# CLAUDE.md — Project context for AI coding agents

## What this project does
claude-quote-extractor harvests user-typed utterances from local Claude
session transcripts (Claude Code project JSONL logs and Claude Desktop
local-agent-mode audit logs) into an append-only markdown quote database.
Single-purpose CLI, standard library only, no network access, local files only.

## Architecture in 30 seconds
- Inputs:
  - Source A: `~/.claude/projects/**/*.jsonl` (Claude Code transcripts)
  - Source B: `local_<uuid>/audit.jsonl` + companion metadata (Claude Desktop local-agent mode)
- Core: parse → filter (system-injected user messages / trivial utterances / length) → emit user-typed messages, grouped by date and session.
- State: `.claude_quote_state.json` records already-emitted message UUIDs. This is the source of truth for incremental dedup; re-runs only append new utterances.
- Output: append-only markdown DB (Source B also splits by month).
- State writes are atomic (tmp → `os.replace`). Keep it that way.

## Commands
- Run tests: `pytest` (32 tests must stay green)
- Lint: `ruff check .`
- Try it: see `examples/sample_input.jsonl` and `examples/sample_output.md` (synthetic data, identical to README)

## Invariants (do not break)
1. Privacy: never commit real conversation data. Tests and examples use synthetic data only.
2. Output markdown is append-only; never rewrite or reorder existing entries.
3. `save_state` stays atomic (tmp + `os.replace`). No partial writes to the state file.
4. No new runtime dependencies without discussion in an Issue first (standard library only is a feature).
5. Python 3.8+ supported (per `pyproject.toml`); CI matrix runs 3.10 / 3.11 / 3.12.

## Contribution flow
Issue (Design) → PR (Implementation) → checklist in `CONTRIBUTING.md` (Verification).
Small, focused PRs preferred. CI must be green before merge.

## Roadmap
See GitHub Issues for planned enhancements.
