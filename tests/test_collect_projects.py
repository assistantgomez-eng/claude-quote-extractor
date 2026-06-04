import json
from pathlib import Path

import pytest

from claude_quote_extractor import build_trivial_regexes, collect_projects


def _write_jsonl(path: Path, records):
    with open(path, "w", encoding="utf-8") as f:
        for r in records:
            if isinstance(r, str):
                f.write(r + "\n")
            else:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _session_records(sid="abcd1234"):
    """Synthetic session records, extended from examples/sample_input.jsonl format.

    Cases covered (by uuid):
      u-001: normal long English -> kept
      u-002: <system-reminder> wrapped -> excluded (system)
      u-003: trivial "ok" -> excluded (trivial)
      u-004: short "looks good" -> excluded (short)
      u-005: another long English -> kept
      u-006: isSidechain=True -> skipped before filters
      a-001: type=assistant -> skipped before filters
      (corrupt JSONL line) -> safely skipped, no exception
      u-007: long Japanese (EA-width 1.0/char) -> kept
      u-008: array content (tool_result) -> skipped before filters
    """
    return [
        {
            "type": "user",
            "uuid": "u-001",
            "sessionId": sid,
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
            "uuid": "u-002",
            "sessionId": sid,
            "timestamp": "2025-01-15T01:25:42Z",
            "message": {
                "role": "user",
                "content": "<system-reminder>Tool call denied by user.</system-reminder>",
            },
        },
        {
            "type": "user",
            "uuid": "u-003",
            "sessionId": sid,
            "timestamp": "2025-01-15T01:26:00Z",
            "message": {"role": "user", "content": "ok"},
        },
        {
            "type": "user",
            "uuid": "u-004",
            "sessionId": sid,
            "timestamp": "2025-01-15T01:27:00Z",
            "message": {"role": "user", "content": "looks good"},
        },
        {
            "type": "user",
            "uuid": "u-005",
            "sessionId": sid,
            "timestamp": "2025-01-15T02:02:08Z",
            "message": {
                "role": "user",
                "content": (
                    "For this repo, please default to integration tests against a "
                    "real database — mocked tests have masked migration bugs for us before."
                ),
            },
        },
        {
            "type": "user",
            "uuid": "u-006",
            "sessionId": sid,
            "timestamp": "2025-01-15T02:05:00Z",
            "isSidechain": True,
            "message": {
                "role": "user",
                "content": (
                    "Sidechain content from a sub-agent that should never appear "
                    "in the personal-quote output even though it is long enough."
                ),
            },
        },
        {
            "type": "assistant",
            "uuid": "a-001",
            "sessionId": sid,
            "timestamp": "2025-01-15T02:06:00Z",
            "message": {"role": "assistant", "content": "Acknowledged, will do."},
        },
        "THIS LINE IS NOT VALID JSON {corrupt: true,",
        {
            "type": "user",
            "uuid": "u-007",
            "sessionId": sid,
            "timestamp": "2025-01-15T02:10:00Z",
            "message": {
                "role": "user",
                "content": (
                    "日本語のメッセージで読者に伝えたい好みや方針を述べる長文サンプル。"
                    "最後にもう少しだけ言葉を足しておきます。"
                ),
            },
        },
        {
            "type": "user",
            "uuid": "u-008",
            "sessionId": sid,
            "timestamp": "2025-01-15T02:15:00Z",
            "message": {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": "x", "content": "tool output"}
                ],
            },
        },
    ]


@pytest.fixture
def projects_dir(tmp_path):
    proj = tmp_path / "projects" / "demo-project"
    proj.mkdir(parents=True)
    _write_jsonl(proj / "session.jsonl", _session_records())
    return tmp_path / "projects"


@pytest.fixture
def regexes():
    return build_trivial_regexes(["en", "ja"])


def test_collect_keeps_only_substantive_user_messages(projects_dir, regexes):
    entries, stats = collect_projects([str(projects_dir)], min_len=40.0, trivial_regexes=regexes)
    kept_uuids = {e["uuid"] for e in entries}
    assert kept_uuids == {"u-001", "u-005", "u-007"}
    assert stats["n_kept"] == 3
    assert stats["n_files"] == 1


def test_collect_excludes_system_reminder(projects_dir, regexes):
    _, stats = collect_projects([str(projects_dir)], min_len=40.0, trivial_regexes=regexes)
    assert stats["n_excluded_system"] >= 1


def test_collect_excludes_trivial_acks(projects_dir, regexes):
    _, stats = collect_projects([str(projects_dir)], min_len=40.0, trivial_regexes=regexes)
    assert stats["n_excluded_trivial"] >= 1


def test_collect_excludes_short_messages(projects_dir, regexes):
    _, stats = collect_projects([str(projects_dir)], min_len=40.0, trivial_regexes=regexes)
    assert stats["n_excluded_short"] >= 1


def test_collect_safely_skips_corrupt_jsonl_line(projects_dir, regexes):
    # The corrupt line must not raise; kept count is unaffected.
    entries, _ = collect_projects([str(projects_dir)], min_len=40.0, trivial_regexes=regexes)
    assert len(entries) == 3


def test_collect_skips_sidechain_and_non_user_records(projects_dir, regexes):
    entries, _ = collect_projects([str(projects_dir)], min_len=40.0, trivial_regexes=regexes)
    for e in entries:
        assert e["uuid"] not in {"u-006", "a-001", "u-008"}


def test_collect_results_sorted_by_timestamp(projects_dir, regexes):
    entries, _ = collect_projects([str(projects_dir)], min_len=40.0, trivial_regexes=regexes)
    timestamps = [e["timestamp"] for e in entries]
    assert timestamps == sorted(timestamps)


def test_collect_handles_empty_projects_dir(tmp_path, regexes):
    empty = tmp_path / "empty"
    empty.mkdir()
    entries, stats = collect_projects([str(empty)], min_len=40.0, trivial_regexes=regexes)
    assert entries == []
    assert stats["n_files"] == 0
