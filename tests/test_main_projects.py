import json
from pathlib import Path

from claude_quote_extractor import main


def _write_session(proj_dir: Path):
    proj_dir.mkdir(parents=True, exist_ok=True)
    records = [
        {
            "type": "user",
            "uuid": "u-001",
            "sessionId": "abcd1234",
            "timestamp": "2025-01-15T01:23:11Z",
            "message": {
                "role": "user",
                "content": (
                    "I'd rather you not summarize what you just did at the end of "
                    "every response — I can read the diff. Just say what's left."
                ),
            },
        },
        {
            "type": "user",
            "uuid": "u-005",
            "sessionId": "abcd1234",
            "timestamp": "2025-01-15T02:02:08Z",
            "message": {
                "role": "user",
                "content": (
                    "For this repo, please default to integration tests against a "
                    "real database — mocked tests have masked migration bugs for us before."
                ),
            },
        },
    ]
    with open(proj_dir / "session.jsonl", "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _run_args(tmp_path, projects, output, state):
    return [
        "--source", "projects",
        "--project-dir", str(projects),
        "--output", str(output),
        "--state", str(state),
        "--tz-offset", "9",
        "--tz-label", "JST",
    ]


def test_incremental_first_run_appends_entries(tmp_path):
    projects = tmp_path / "projects"
    _write_session(projects / "p1")
    output = tmp_path / "quotes.md"
    output.write_text("# quotes db\n", encoding="utf-8")
    state = tmp_path / "state.json"

    rc = main(_run_args(tmp_path, projects, output, state))
    assert rc == 0
    assert state.exists()

    md = output.read_text(encoding="utf-8")
    assert "I'd rather you not summarize" in md
    assert "integration tests against a real database" in md

    s = json.loads(state.read_text(encoding="utf-8"))
    assert set(s["seen_uuids"]) == {"u-001", "u-005"}


def test_incremental_second_run_skips_seen_uuids(tmp_path, capsys):
    projects = tmp_path / "projects"
    _write_session(projects / "p1")
    output = tmp_path / "quotes.md"
    output.write_text("# quotes db\n", encoding="utf-8")
    state = tmp_path / "state.json"

    argv = _run_args(tmp_path, projects, output, state)
    assert main(argv) == 0
    capsys.readouterr()  # discard first-run output

    md_after_first = output.read_text(encoding="utf-8")

    rc2 = main(argv)
    assert rc2 == 0
    out = capsys.readouterr().out
    assert "nothing new to append" in out

    # Output markdown unchanged on second run
    assert output.read_text(encoding="utf-8") == md_after_first

    # State preserved across runs
    s = json.loads(state.read_text(encoding="utf-8"))
    assert set(s["seen_uuids"]) == {"u-001", "u-005"}


def test_main_run_leaves_no_state_tmp_file(tmp_path):
    projects = tmp_path / "projects"
    _write_session(projects / "p1")
    output = tmp_path / "quotes.md"
    output.write_text("# quotes db\n", encoding="utf-8")
    state = tmp_path / "state.json"

    assert main(_run_args(tmp_path, projects, output, state)) == 0
    assert not (tmp_path / "state.json.tmp").exists()


def test_main_dry_run_does_not_touch_db_or_state(tmp_path, capsys):
    projects = tmp_path / "projects"
    _write_session(projects / "p1")
    output = tmp_path / "quotes.md"
    initial = "# quotes db\n"
    output.write_text(initial, encoding="utf-8")
    state = tmp_path / "state.json"

    argv = _run_args(tmp_path, projects, output, state) + ["--dry-run"]
    assert main(argv) == 0
    out = capsys.readouterr().out
    assert "dry-run" in out

    assert output.read_text(encoding="utf-8") == initial
    assert not state.exists()
