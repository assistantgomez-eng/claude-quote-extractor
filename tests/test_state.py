import json

import pytest

from claude_quote_extractor import load_state, save_state


def test_load_state_returns_defaults_when_missing(tmp_path):
    state = load_state(str(tmp_path / "no_such_file.json"))
    assert state == {"seen_uuids": [], "last_run_iso": None, "last_max_ts": None}


def test_load_state_recovers_from_corrupt_json(tmp_path):
    p = tmp_path / "state.json"
    p.write_text("{ not valid json", encoding="utf-8")
    state = load_state(str(p))
    assert state["seen_uuids"] == []
    assert state["last_run_iso"] is None


def test_save_state_writes_file_and_removes_tmp(tmp_path):
    p = tmp_path / "state.json"
    state = {
        "seen_uuids": ["u-1", "u-2"],
        "last_run_iso": "2025-01-15 10:23 JST",
        "last_max_ts": "2025-01-15T01:23:11Z",
    }
    save_state(str(p), state)
    assert p.exists()
    assert not (tmp_path / "state.json.tmp").exists()
    loaded = json.loads(p.read_text(encoding="utf-8"))
    assert loaded == state


def test_save_state_creates_parent_directory(tmp_path):
    p = tmp_path / "nested" / "dir" / "state.json"
    save_state(str(p), {"seen_uuids": []})
    assert p.exists()


def test_save_state_cleans_tmp_on_serialize_failure(tmp_path, monkeypatch):
    p = tmp_path / "state.json"

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr("json.dump", boom)
    with pytest.raises(RuntimeError):
        save_state(str(p), {"seen_uuids": []})

    assert not (tmp_path / "state.json.tmp").exists()
    assert not p.exists()
