# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- `--redact` masks common email addresses, phone numbers, URLs and tokens in new quotes and session titles from both sources. It also hides console samples.
- Test suite (pytest), CI (GitHub Actions), CONTRIBUTING, issue/PR templates, type hints on public functions.

## [1.0.0] - 2026-06-04

Initial public release.

### Added
- Extraction of user-role messages from Claude Code transcripts (`~/.claude/projects/**/*.jsonl`), grouped by date and session.
- Extraction from Claude Desktop local-agent-mode audit logs (`local_<uuid>/audit.jsonl`) with companion metadata JSON, including session title and `isArchived`.
- Noise filtering for system-injected `user`-type messages (tool results, `<system-reminder>`, hooks, `<bash-input>`, `<uploaded_files>`, `<scheduled-task>`, etc.).
- Trivial-utterance filtering with configurable presets for English and Japanese; can be disabled with `--no-trivial-filter`.
- Length filtering using an East-Asian-width-weighted character count, so mixed Japanese/English content is judged fairly (default minimum 40).
- UUID-based incremental runs via a small state file (`.claude_quote_state.json`); re-running only appends new entries.
- Cross-session deduplication for the local-agent source, collapsing identical text with a `(same text posted across N sessions)` note.
- Monthly output splits for the local-agent source (`<user>_quotes_pastlog_YYYYMM.md`).
- Append-only writes; existing markdown files are never rewritten.
- Dry-run mode that prints stats, kept samples, and excluded samples without touching any files.
- MIT License.

[Unreleased]: https://github.com/assistantgomez-eng/claude-quote-extractor/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/assistantgomez-eng/claude-quote-extractor/releases/tag/v1.0.0
