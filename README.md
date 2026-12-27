# claude-quote-extractor

[![CI](https://github.com/assistantgomez-eng/claude-quote-extractor/actions/workflows/ci.yml/badge.svg)](https://github.com/assistantgomez-eng/claude-quote-extractor/actions/workflows/ci.yml)

**Personal preference memory for AI assistants — stop repeating yourself.**

*Not affiliated with Anthropic. This is an unofficial community tool.*

Most people get tired of telling an AI the same thing over and over: their tone, their preferences, their workflow, the things they hate. This tool harvests your own past utterances from local Claude session transcripts and turns them into a personal values / preferences corpus you can feed back to the AI as context (system prompt, `CLAUDE.md`, retrieval, etc.). The assistant no longer needs to be told the same things twice.

It is small, local, and append-only. It reads files you already have on disk.

## Example: before / after

**Before** — a few lines from `~/.claude/projects/.../<session-id>.jsonl` (illustrative; synthetic):

```jsonl
{"type":"user","uuid":"a1b2","sessionId":"abcd1234-...","timestamp":"2025-01-15T01:23:11Z","message":{"role":"user","content":"I'd rather you not summarize what you just did at the end of every response — I can read the diff. Just say what's left."}}
{"type":"user","uuid":"c3d4","sessionId":"abcd1234-...","timestamp":"2025-01-15T01:25:42Z","message":{"role":"user","content":"<system-reminder>Tool call denied by user.</system-reminder>"}}
{"type":"user","uuid":"e5f6","sessionId":"abcd1234-...","timestamp":"2025-01-15T02:02:08Z","message":{"role":"user","content":"For this repo, please default to integration tests against a real database — mocked tests have masked migration bugs for us before."}}
```

**After** — appended to `my_quotes.md`:

```markdown
### 2025-01-15
#### session abcd1234...
- [10:23 JST]
  > I'd rather you not summarize what you just did at the end of every response — I can read the diff. Just say what's left.
- [11:02 JST]
  > For this repo, please default to integration tests against a real database — mocked tests have masked migration bugs for us before.
```

The middle entry is dropped on purpose: it begins with `<system-reminder>` and is treated as system noise rather than something you typed.

> The same synthetic input and output are also available as runnable example files: see [`examples/sample_input.jsonl`](examples/sample_input.jsonl) and [`examples/sample_output.md`](examples/sample_output.md).

## Features

- **Source A — Claude Code transcripts**: walks `~/.claude/projects/**/*.jsonl` and extracts user-role messages, grouped by date and session.
- **Source B — Claude Desktop local-agent-mode audit logs** *(novel)*: parses `local_<uuid>/audit.jsonl` session files with their companion metadata JSON, including session title and `isArchived`.
- **Noise filtering**: drops system-injected `user`-type messages (tool results, `<system-reminder>`, hooks, `<bash-input>`, `<uploaded_files>`, `<scheduled-task>`, etc.) so only things you actually typed survive.
- **Trivial-utterance filtering**: configurable presets for English and Japanese (`ok`, `thanks`, `はい`, `了解` …). Disable with `--no-trivial-filter`.
- **Length filter**: East-Asian-width-weighted character count so mixed JP/EN content is judged fairly (default minimum 40).
- **UUID-based incremental runs**: a small state file (`.claude_quote_state.json`) records which messages have already been emitted; re-running only appends new ones.
- **Cross-session deduplication** *(local-agent source)*: identical text posted across multiple sessions is kept once with a `(same text posted across N sessions)` note.
- **Monthly splits** *(local-agent source)*: output is written per month (`<user>_quotes_pastlog_YYYYMM.md`) to keep files browsable.
- **Append-only output**: existing markdown files are never rewritten, only appended to.
- **Dry-run mode**: preview stats, kept samples, and excluded samples without touching anything.

## Requirements

- Python 3.8+
- Standard library only — no third-party dependencies.

## Installation

```bash
git clone https://github.com/assistantgomez-eng/claude-quote-extractor.git
cd claude-quote-extractor
```

That's it. The script runs directly.

## Usage

### 1. Dry run (preview only, no files written)

Inspect what would be extracted from your Claude Code transcripts:

```bash
python claude_quote_extractor.py --dry-run --limit-sessions 20
```

Prints counts (raw / kept / excluded by system noise / trivial / short) and a few kept samples.

### 2. Append to a markdown database (Claude Code transcripts)

```bash
touch my_quotes.md
python claude_quote_extractor.py \
  --output my_quotes.md \
  --user-name myname
```

Scans `~/.claude/projects/**/*.jsonl`, filters, and appends a new dated section to `my_quotes.md`. The output file must exist beforehand.

> The output markdown contains your own past utterances and is inherently personal — adding it (and any per-month split files) to `.gitignore` is recommended. See [Privacy & Data Handling](#privacy--data-handling) below.

### Optional redaction

Add `--redact` to either source to mask common email addresses, phone numbers, HTTP(S) and www links, and tokens with recognizable prefixes (such as `sk-` or `ghp_`) or JWT structure. For example, `Email team@example.org` becomes `Email [redacted-email]`. Other markers are `[redacted-phone]`, `[redacted-url]` and `[redacted-token]`.

The flag covers new quotes and session titles. It hides console samples, including dry-run previews, because a truncated sample can cut an address in half. Filtering and deduplication still use the original text.

Review the result before sharing. Patterns can miss sensitive text or mask ordinary numbers. Names, file paths and session identifiers can still identify you. To export older quotes with redaction, use a fresh output file or directory and a separate `--state` file. Existing entries stay unchanged.

### 3. Incremental run

Just run the same command again. The state file (default `./.claude_quote_state.json`) remembers which message UUIDs have already been emitted, so only new utterances are appended:

```bash
python claude_quote_extractor.py --output my_quotes.md --user-name myname
```

### Optional: Claude Desktop local-agent-mode audit logs

If you also use Claude Desktop's local-agent mode and want to harvest those sessions, point the tool at the root directory containing `local_<uuid>/audit.jsonl` and a per-month output directory:

```bash
# Dry run first
python claude_quote_extractor.py \
  --source local-agent \
  --cowork-root ~/path/to/local-agent-sessions

# Apply: write per-month files and update state
python claude_quote_extractor.py \
  --source local-agent \
  --cowork-root ~/path/to/local-agent-sessions \
  --past-log-dir ./past_logs \
  --user-name myname \
  --apply
```

Without `--apply`, the local-agent path always runs in dry-run mode.

### Useful flags

| Flag | Purpose |
| --- | --- |
| `--min-length N` | Minimum length (EA-width-weighted) to keep. Default `40`. |
| `--trivial-lang ja` | Add a language preset for trivial-utterance filtering. Repeatable. Default `en`. |
| `--no-trivial-filter` | Disable trivial filtering entirely. |
| `--tz-offset 9 --tz-label JST` | Timezone for date/time rendering. Defaults to JST. |
| `--limit-sessions N` | Only scan the N most recently modified sessions (smoke tests). |
| `--state PATH` | Where to keep the incremental dedup state file. |

Run `python claude_quote_extractor.py --help` for the full list.

## How it works

1. Walk the configured source directories and collect `*.jsonl` session files.
2. For each file, stream every line and keep only entries where `type == "user"` and the message content is a plain string (array content is almost always tool results).
3. Strip out anything that starts with a known system marker (`<system-reminder>`, `<bash-input>`, `<uploaded_files>`, `Caveat:`, …).
4. Drop trivial utterances by language preset and short utterances by EA-width-weighted length.
5. Deduplicate by `uuid` against the state file, and (for the local-agent source) collapse cross-session text duplicates.
6. Render grouped by date and session into markdown and append.
7. Update the state file with the newly seen UUIDs.

## Stability / Limitations

- **Unofficial, undocumented input formats.** Both `~/.claude/projects/**/*.jsonl` (Claude Code transcripts) and `local_<uuid>/audit.jsonl` + its sibling metadata JSON (Claude Desktop local-agent mode) are internal artifacts produced by Anthropic's clients. They are **not part of any public API and carry no compatibility guarantee** — fields can be renamed, restructured, or removed in any future Claude update without notice. Treat the parser here as best-effort against a moving target.
- **Safe-skip on format mismatch.** When the tool encounters lines or files whose shape it doesn't recognise, it silently skips them rather than crashing. As a consequence, a perfectly successful run can legitimately finish with **"0 entries extracted"** if the upstream format has shifted. If a fresh run produces nothing new on a directory you know has new sessions, suspect a format change before assuming there is nothing to extract.

## Privacy & Data Handling

All processing is local and append-only. Concretely:

- **What it reads**: only local transcript files already on your machine — `~/.claude/projects/**/*.jsonl` and, optionally, `local_<uuid>/audit.jsonl` files under a directory you point it at. Nothing else is opened.
- **What it writes**: only the markdown output file(s) at the path you specify and a small state file (default `./.claude_quote_state.json`). Existing markdown is never rewritten, only appended to.
- **What it does not send**: zero network requests. No telemetry, no analytics, no remote calls — not to Anthropic, not to any third party.

The output is your own words. Treat the resulting markdown file as you would a personal journal: don't commit it to a public repo unless you want to.

## License

MIT. See [LICENSE](LICENSE).
