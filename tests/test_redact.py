import json

import pytest

from claude_quote_extractor import main, redact_text


@pytest.mark.parametrize(("text", "expected"), [
    ("Ask a+b@example.org.", "Ask [redacted-email]."),
    ("Call +1 (202) 555-0142", "Call [redacted-phone]"),
    ("Call +44 20 7946 0958", "Call [redacted-phone]"),
    ("See (https://example.org/?u=a@example.org).", "See ([redacted-url])."),
    ("www.example.org/page\nOK", "[redacted-url]\nOK"),
    ("sk-" + "X" * 20, "[redacted-token]"),
    ("ghp_" + "Z" * 24, "[redacted-token]"),
    ("2026-12-27 at 12:00\nversion 1.2.3", "2026-12-27 at 12:00\nversion 1.2.3"),
])
def test_redact_text(text, expected):
    assert redact_text(text) == expected
    assert redact_text(expected) == expected


@pytest.mark.parametrize("source", ["projects", "local-agent"])
@pytest.mark.parametrize("redact", [True, False])
def test_cli_output(tmp_path, capsys, source, redact):
    root = tmp_path / "source"
    folder = root / "local_demo"
    folder.mkdir(parents=True)
    title = "Discuss title@example.org"
    rows = [
        {"type": "ai-title", "aiTitle": title},
        *[
            {
                "type": "user",
                "uuid": uid,
                "sessionId": "demo",
                "timestamp": "2025-01-15T01:23:11Z",
                "message": {"role": "user", "content": f"Please send this fictional example to {uid}@example.org"},
            }
            for uid in ("first", "second")
        ],
    ]
    (folder / "audit.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    (root / "local_demo.json").write_text(json.dumps({"title": title}), encoding="utf-8")
    output = tmp_path / "out"
    output.mkdir()
    args = ["--min-length", "1", "--source", source, "--state", str(tmp_path / "state.json")]
    if source == "projects":
        db = output / "quotes.md"
        db.write_text("# Quotes\n", encoding="utf-8")
        args.extend(["--project-dir", str(root), "--output", str(db)])
    else:
        args.extend(["--cowork-root", str(root), "--past-log-dir", str(output)])
    if redact:
        args.append("--redact")

    assert main([*args, "--dry-run"]) == 0
    preview = capsys.readouterr().out
    assert ("first@example.org" in preview) == (not redact)
    assert main([*args, "--apply"]) == 0
    result = next(output.glob("*.md"))
    text = result.read_text(encoding="utf-8")
    assert text.count("Please send") == 2
    assert ("@example.org" in text) == (not redact)
    assert text.count("[redacted-email]") == (3 if redact else 0)
    assert main([*args, "--apply"]) == 0
    assert result.read_text(encoding="utf-8") == text
