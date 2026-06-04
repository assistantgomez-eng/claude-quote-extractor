# Contributing

Thanks for taking the time. This is a small, single-file utility — contributions stay small on purpose.

## Dev setup

```bash
git clone https://github.com/assistantgomez-eng/claude-quote-extractor.git
cd claude-quote-extractor
python -m pip install -e .
python -m pip install pytest ruff
pytest
```

- [ ] `pytest` reports all tests passing locally.
- [ ] You are on Python 3.8 or newer (3.10+ recommended; CI runs 3.10 / 3.11 / 3.12).

## Pull request checklist

Before opening a PR, please confirm:

- [ ] Tests added or updated for the behavior you changed.
- [ ] `pytest` passes locally on at least one supported Python version.
- [ ] `ruff check .` passes (no new lint findings).
- [ ] `CHANGELOG.md` has an entry under an `Unreleased` heading describing the user-visible change.
- [ ] If you touched the parser for `~/.claude/projects/**/*.jsonl` or `local_<uuid>/audit.jsonl`, you reviewed the fixtures under `tests/` and updated any that no longer reflect the format you parse.
- [ ] No real personal data, API keys, or third-party identifiers were committed — fixtures should stay synthetic.

## Code style

This project is intentionally minimal. Please keep it that way:

- [ ] **Single file.** All runtime code lives in `claude_quote_extractor.py`. Don't split it into a package or add modules unless there's a concrete reason that can't be solved otherwise.
- [ ] **Standard library only.** No new runtime dependencies. `pytest` and `ruff` are dev-only and stay that way.
- [ ] **Avoid premature structure.** No new classes, frameworks, plugin systems, or abstractions added "just in case." Three similar lines beat a premature abstraction.
- [ ] Match the surrounding style (line length 120, ruff defaults). Don't reformat unrelated code in the same PR.
