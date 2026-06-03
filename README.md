# claude-quote-extractor

**Personal preference memory for AI assistants — stop repeating yourself.**

Most people get tired of telling an AI the same thing over and over: their tone, their preferences, their workflow, the things they hate. This tool harvests your own past utterances from local Claude session transcripts and turns them into a personal values / preferences corpus you can feed back to the AI as context (system prompt, `CLAUDE.md`, retrieval, etc.). The assistant no longer needs to be told the same things twice.

It is small, local, and append-only. It reads files you already have on disk.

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
git clone https://github.com/<your-user>/claude-quote-extractor.git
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

## Privacy

All processing is local. The tool only reads files already on your machine, only writes to the paths you specify, and makes no network requests. Nothing is sent to any third party — including Anthropic.

The output is your own words. Treat the resulting markdown file as you would a personal journal: don't commit it to a public repo unless you want to.

## License

MIT. See [LICENSE](LICENSE).
