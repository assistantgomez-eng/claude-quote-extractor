# Security Policy

## What this tool does and does not do

`claude-quote-extractor` is a small, local, append-only script. Its trust posture is
intentionally narrow:

- **Reads only local files you already have on disk.** Specifically:
  Claude Code session transcripts under `~/.claude/projects/**/*.jsonl`, and,
  optionally, Claude Desktop local-agent-mode session files
  (`local_<uuid>/audit.jsonl` plus the sibling metadata JSON) under a directory
  you pass via `--cowork-root`. Nothing else is opened.
- **Writes only the markdown output file(s) at the path you specify, plus a
  small state file** (default `./.claude_quote_state.json`). Existing markdown
  files are appended to, never rewritten in place.
- **Makes zero network requests.** No telemetry, no analytics, no remote calls
  — not to Anthropic, not to any third party. The script depends only on the
  Python standard library; there are no third-party packages that could phone
  home on import either.

If you observe behavior inconsistent with any of the above, please treat it as
a security issue and report it (see below).

## Stability of input formats (security-adjacent caveat)

This is duplicated from the README's *Stability / Limitations* section on
purpose, because it has direct safety implications for how you should interpret
the tool's output:

Both `~/.claude/projects/**/*.jsonl` (Claude Code transcripts) and
`local_<uuid>/audit.jsonl` + its sibling metadata JSON (Claude Desktop
local-agent mode) are **internal artifacts produced by Anthropic's clients.**
They are **not part of any public API and carry no compatibility guarantee** —
fields can be renamed, restructured, or removed in any future Claude update
without notice. The parser here is best-effort against a moving target.

When the tool encounters lines or files whose shape it doesn't recognise, it
silently skips them rather than crashing. As a consequence, a perfectly
successful run can legitimately finish with **0 entries extracted** if the
upstream format has shifted. The tool prints a one-line `Extracted: N quotes
(M skipped)` summary at the end of every non-dry-run to make this visible.
If a fresh run produces nothing new on a directory you know has new sessions,
suspect a format change before assuming there is nothing to extract.

## Reporting a vulnerability

If you believe you have found a security issue — for example, a way to make
the tool emit a network request, write outside its declared output paths,
escalate privileges, or process attacker-controlled transcript content in an
unsafe way — please report it through one of the following channels:

- **Preferred (private):** open a private vulnerability report via GitHub
  Security Advisories on this repository
  (*Security → Advisories → Report a vulnerability*). This keeps the details
  private until a fix is ready.
- **Alternative (public):** open a regular GitHub Issue prefixed with
  `[security]`. Please use this only for issues that are already public or
  low-sensitivity; otherwise prefer the private channel above.

When reporting, please include:

- The version of `claude-quote-extractor` you tested (`--version`).
- Python version and operating system.
- The exact command line you ran.
- The observed behavior and why you believe it is a security issue.
- A minimal reproduction, if possible.

There are no paid bounties for this project. A note in the changelog crediting
the reporter (or anonymous, if preferred) is offered on request.

## Supported versions

This project is at an early stage. Security fixes will be applied to the
latest released version on `main`. Older tagged versions are not separately
maintained.
