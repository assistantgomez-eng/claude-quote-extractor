#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
claude-quote-extractor v1.0.0

Backfill user-role utterances from Claude Code / Claude Desktop transcripts
into a markdown personal-quote database.

- Source A: Claude Code project transcripts (default: ~/.claude/projects/**/*.jsonl)
- Source B (optional): Claude Desktop local-agent-mode session audit logs
- Output: append-only markdown file (non-destructive); incremental via state file

Use case:
    Build a "personal preference memory" for AI assistants by harvesting your own
    past utterances across many sessions. Feed back into a system prompt /
    CLAUDE.md so the assistant no longer needs to be told the same things twice.
"""

from __future__ import annotations

__version__ = "1.0.0"

import argparse
import glob
import hashlib
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

DEFAULT_TZ_OFFSET_HOURS = 9  # JST; override with --tz-offset
DEFAULT_HOME = os.path.expanduser("~")
DEFAULT_PROJECTS_ROOT = os.path.join(DEFAULT_HOME, ".claude", "projects")
DEFAULT_MIN_FULLWIDTH_LEN = 40.0
DEFAULT_DB_SOFT_LIMIT_LINES = 5000
DEFAULT_DB_SOFT_LIMIT_BYTES = 1_000_000

# Trivial-utterance presets. Keys are language tags. Users can add more or
# disable entirely with --no-trivial-filter.
TRIVIAL_PATTERNS_PRESETS: Dict[str, List[str]] = {
    "en": [
        r"^ok[.!?,]?$",
        r"^okay[.!?,]?$",
        r"^yes[.!?,]?$",
        r"^no[.!?,]?$",
        r"^sure[.!?,]?$",
        r"^thanks[.!?,]?$",
        r"^thank you[.!?,]?$",
        r"^continue[.!?,]?$",
        r"^go on[.!?,]?$",
        r"^please[.!?,]?$",
    ],
    "ja": [
        r"^はい[。、!.！]?$",
        r"^OK[。、!.！]?$",
        r"^ok[。、!.！]?$",
        r"^了解[です]?[。、!.！]?$",
        r"^うん[。、!.！]?$",
        r"^ありがとう[ございます]?[。、!.！]?$",
        r"^お願いします[。、!.！]?$",
        r"^続けて[ください]?[。、!.！]?$",
        r"^進めて[ください]?[。、!.！]?$",
        r"^それで[。、!.！]?$",
        r"^よろしく[お願いします]?[。、!.！]?$",
    ],
}

# Markers that indicate a "user"-role message was actually injected by the
# Claude harness (tool results, hooks, system reminders, etc.) rather than
# typed by the human. These are stripped before language filtering.
SYSTEM_PREFIXES_BASE = (
    "<system-reminder>",
    "<task-notification>",
    "<command-message>",
    "<command-name>",
    "<command-stdout>",
    "<bash-input>",
    "<bash-stdout>",
    "<local-command-stdout>",
    "<user-prompt-submit-hook>",
    "<stdout>",
    "<stderr>",
    "Caveat:",
    "[Request interrupted",
)

# Additional markers seen only in Claude Desktop local-agent-mode session
# audit logs. <uploaded_files> = attachment notifications injected as
# type=user; <scheduled-task = autorun trigger injected as type=user.
SYSTEM_PREFIXES_LOCAL_AGENT = (
    "<uploaded_files>",
    "<scheduled-task",
)


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------


def is_system_noise(text: str, extra_prefixes: Tuple[str, ...] = ()) -> bool:
    s = text.lstrip()
    if s.startswith(SYSTEM_PREFIXES_BASE):
        return True
    if extra_prefixes and s.startswith(extra_prefixes):
        return True
    if "tool_use_id:" in s[:80]:
        return True
    return False


def fullwidth_len(s: str) -> float:
    """Count chars weighted by East-Asian width: F/W/A=1.0, else 0.5.

    Whitespace is ignored so the length reflects the actual content.
    """
    n = 0.0
    for ch in s:
        if ch in ("\n", "\r", "\t", " ", "　"):
            continue
        w = unicodedata.east_asian_width(ch)
        if w in ("F", "W", "A"):
            n += 1.0
        else:
            n += 0.5
    return n


def build_trivial_regexes(languages: Iterable[str]) -> List[re.Pattern]:
    patterns: List[str] = []
    for lang in languages:
        patterns.extend(TRIVIAL_PATTERNS_PRESETS.get(lang, []))
    return [re.compile(p, re.IGNORECASE) for p in patterns]


def is_trivial(text: str, regexes: List[re.Pattern]) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    for r in regexes:
        if r.match(stripped):
            return True
    return False


# ---------------------------------------------------------------------------
# State (incremental dedup)
# ---------------------------------------------------------------------------


def load_state(path: str) -> Dict[str, Any]:
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[warn] failed to load state {path}: {e}", file=sys.stderr)
    return {"seen_uuids": [], "last_run_iso": None, "last_max_ts": None}


def save_state(path: str, state: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Source A: Claude Code project transcripts (jsonl)
# ---------------------------------------------------------------------------


def get_session_title(fp: str) -> Optional[str]:
    """Read the first ~50 lines looking for type=ai-title."""
    try:
        with open(fp, encoding="utf-8") as f:
            for i, line in enumerate(f):
                if i > 50:
                    break
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("type") == "ai-title" and d.get("aiTitle"):
                    return d["aiTitle"]
    except Exception:
        pass
    return None


def iter_user_msgs(fp: str) -> Iterator[Dict[str, Any]]:
    """Yield user-role messages from one jsonl session file."""
    try:
        with open(fp, encoding="utf-8") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("type") != "user":
                    continue
                if d.get("isSidechain"):
                    continue
                msg = d.get("message", {})
                content = msg.get("content")
                if not isinstance(content, str):
                    # Array content is almost always tool_result -> system-generated.
                    continue
                yield {
                    "uuid": d.get("uuid"),
                    "timestamp": d.get("timestamp"),
                    "sessionId": d.get("sessionId"),
                    "content": content,
                    "file": fp,
                }
    except Exception as e:
        print(f"[warn] read failed {fp}: {e}", file=sys.stderr)


def collect_projects(
    project_dirs: List[str],
    min_len: float,
    trivial_regexes: List[re.Pattern],
    limit_sessions: Optional[int] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    files: List[str] = []
    for d in project_dirs:
        files.extend(sorted(glob.glob(os.path.join(d, "**", "*.jsonl"), recursive=True)))
    # Newest first so a quick smoke run sees recent sessions.
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    if limit_sessions is not None:
        files = files[:limit_sessions]

    session_titles = {fp: get_session_title(fp) for fp in files}

    results: List[dict] = []
    stats = {
        "n_files": len(files),
        "n_user_raw": 0,
        "n_excluded_system": 0,
        "n_excluded_trivial": 0,
        "n_excluded_short": 0,
        "n_kept": 0,
        "excluded_examples": [],
        "kept_examples": [],
    }

    for fp in files:
        title = session_titles.get(fp)
        for m in iter_user_msgs(fp):
            stats["n_user_raw"] += 1
            stripped = m["content"].strip()
            if is_system_noise(stripped):
                stats["n_excluded_system"] += 1
                if len(stats["excluded_examples"]) < 8:
                    stats["excluded_examples"].append({"reason": "system", "text": stripped[:80]})
                continue
            if is_trivial(stripped, trivial_regexes):
                stats["n_excluded_trivial"] += 1
                if len(stats["excluded_examples"]) < 8:
                    stats["excluded_examples"].append({"reason": "trivial", "text": stripped[:80]})
                continue
            if fullwidth_len(stripped) < min_len:
                stats["n_excluded_short"] += 1
                if len(stats["excluded_examples"]) < 8:
                    stats["excluded_examples"].append({"reason": "short", "text": stripped[:80]})
                continue
            stats["n_kept"] += 1
            m["title"] = title
            results.append(m)
            if len(stats["kept_examples"]) < 6:
                stats["kept_examples"].append({"ts": m["timestamp"], "text": stripped[:120]})

    results.sort(key=lambda r: r["timestamp"] or "")
    return results, stats


# ---------------------------------------------------------------------------
# Source B: Claude Desktop local-agent-mode session audit logs
# ---------------------------------------------------------------------------


def get_session_meta_local_agent(companion_fp: str) -> Dict[str, Any]:
    """Load companion JSON metadata for a local-agent-mode session."""
    meta = {"title": None, "isArchived": None, "lastActivityAt": None}
    try:
        with open(companion_fp, encoding="utf-8") as f:
            d = json.load(f)
        meta["title"] = d.get("title")
        meta["isArchived"] = d.get("isArchived")
        meta["lastActivityAt"] = d.get("lastActivityAt")
    except Exception:
        pass
    return meta


def iter_user_msgs_local_agent(fp: str) -> Iterator[Dict[str, Any]]:
    """Yield user-role messages from a local-agent audit.jsonl, streaming.

    Schema differences from project transcripts:
    - message.role must equal "user"
    - parent_tool_use_id replaces isSidechain as the sub-call indicator
    """
    with open(fp, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("type") != "user":
                continue
            msg = d.get("message") or {}
            if msg.get("role") != "user":
                continue
            if d.get("parent_tool_use_id") is not None:
                continue
            content = msg.get("content")
            if not isinstance(content, str):
                continue
            yield {
                "uuid": d.get("uuid"),
                "timestamp": d.get("_audit_timestamp") or d.get("timestamp"),
                "sessionId": d.get("session_id") or d.get("sessionId"),
                "content": content,
                "file": fp,
            }


def collect_local_agent(
    root: str,
    min_len: float,
    trivial_regexes: List[re.Pattern],
    limit_sessions: Optional[int] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Walk local-agent-mode session directories under `root`.

    Expected layout::

        <root>/
          local_<uuid>/audit.jsonl
          local_<uuid>.json          # companion metadata
    """
    dirs = sorted(glob.glob(os.path.join(root, "local_*/")))
    dirs.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    if limit_sessions is not None:
        dirs = dirs[:limit_sessions]

    results: List[dict] = []
    stats = {
        "n_dirs": len(dirs),
        "n_files_read": 0,
        "n_files_skipped": 0,
        "skipped_examples": [],
        "n_user_raw": 0,
        "n_excluded_system": 0,
        "n_excluded_trivial": 0,
        "n_excluded_short": 0,
        "n_kept": 0,
        "excluded_examples": [],
        "kept_examples": [],
        "kept_per_session": defaultdict(int),
        "session_meta": {},
    }

    for d in dirs:
        fp = os.path.join(d, "audit.jsonl")
        if not os.path.exists(fp):
            stats["n_files_skipped"] += 1
            if len(stats["skipped_examples"]) < 5:
                stats["skipped_examples"].append({"file": fp, "error": "audit.jsonl missing"})
            continue

        sid = os.path.basename(os.path.normpath(d)).replace("local_", "")
        companion_fp = os.path.join(root, f"local_{sid}.json")
        meta = get_session_meta_local_agent(companion_fp)
        stats["session_meta"][sid] = meta

        try:
            stats["n_files_read"] += 1
            for m in iter_user_msgs_local_agent(fp):
                stats["n_user_raw"] += 1
                stripped = m["content"].strip()
                if is_system_noise(stripped, SYSTEM_PREFIXES_LOCAL_AGENT):
                    stats["n_excluded_system"] += 1
                    if len(stats["excluded_examples"]) < 8:
                        stats["excluded_examples"].append({"reason": "system", "text": stripped[:80]})
                    continue
                if is_trivial(stripped, trivial_regexes):
                    stats["n_excluded_trivial"] += 1
                    continue
                if fullwidth_len(stripped) < min_len:
                    stats["n_excluded_short"] += 1
                    continue
                stats["n_kept"] += 1
                m["title"] = meta.get("title")
                m["sessionId"] = m.get("sessionId") or sid
                results.append(m)
                stats["kept_per_session"][m["sessionId"]] += 1
                if len(stats["kept_examples"]) < 60:
                    stats["kept_examples"].append({
                        "ts": m["timestamp"],
                        "sid": m["sessionId"],
                        "title": meta.get("title"),
                        "text": stripped[:240],
                    })
        except Exception as e:
            stats["n_files_skipped"] += 1
            if len(stats["skipped_examples"]) < 5:
                stats["skipped_examples"].append({"file": fp, "error": repr(e)})
            continue

    results.sort(key=lambda r: r["timestamp"] or "")
    return results, stats


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------


def _tz(offset_hours: float) -> timezone:
    return timezone(timedelta(hours=offset_hours))


def format_local(iso_utc: str, tz: timezone, label: str) -> str:
    try:
        s = iso_utc.replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(tz).strftime(f"%Y-%m-%d %H:%M {label}")
    except Exception:
        return iso_utc or "(no-ts)"


def _local_date(iso_utc: Optional[str], tz: timezone) -> str:
    try:
        s = (iso_utc or "").replace("Z", "+00:00")
        return datetime.fromisoformat(s).astimezone(tz).strftime("%Y-%m-%d")
    except Exception:
        return "unknown"


# ---------------------------------------------------------------------------
# Renderers
# ---------------------------------------------------------------------------


def _norm_content(text: str) -> str:
    """Normalize for cross-session duplicate detection."""
    return re.sub(r"\s+", " ", text.strip())


# Match whole URLs before looking for addresses or tokens in their query strings.
_SENSITIVE = re.compile(
    r"(?P<url>\b(?:https?://|www\.)[^\s<>\"']*[^\s<>\"'.,;:!?)\]])"
    r"|(?P<email>(?<![\w.+-])[\w.+-]+@[\w.-]+\.[a-z]{2,}\b)"
    r"|(?P<token>\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)[\w-]{8,}\b"
    r"|\beyJ[\w-]+\.[\w-]+\.[\w-]+\b)"
    r"|(?P<phone>(?<!\w)(?:\+?\d{1,3}[ .-]?)?(?:\(\d{2,4}\)|\d{2,4})[ .-]?\d{3,4}[ .-]?\d{4}(?!\w))",
    re.IGNORECASE,
)


def redact_text(text: str) -> str:
    """Mask common identifiers without changing message layout."""
    return _SENSITIVE.sub(lambda match: f"[redacted-{match.lastgroup}]", text)


def render_entries(
    entries: List[Dict[str, Any]], tz: timezone, tz_label: str, *, redact: bool = False
) -> str:
    """Render entries grouped by date -> session -> message."""
    by_date_session = defaultdict(lambda: defaultdict(list))
    titles_by_session: Dict[str, Optional[str]] = {}
    for e in entries:
        try:
            s = (e["timestamp"] or "").replace("Z", "+00:00")
            dt = datetime.fromisoformat(s).astimezone(tz)
            date_key = dt.strftime("%Y-%m-%d")
            hm = dt.strftime(f"%H:%M {tz_label}")
        except Exception:
            date_key = "unknown-date"
            hm = "??:??"
        sid = e.get("sessionId") or "unknown-session"
        title = e.get("title")
        titles_by_session[sid] = redact_text(title) if redact and title else title
        text = e["content"].strip()
        by_date_session[date_key][sid].append((hm, redact_text(text) if redact else text, e.get("uuid")))

    lines: List[str] = []
    for date_key in sorted(by_date_session.keys()):
        lines.append(f"### {date_key}")
        for sid, items in by_date_session[date_key].items():
            title = titles_by_session.get(sid)
            head = f"#### session {sid[:8]}..."
            if title:
                head += f" \"{title}\""
            lines.append(head)
            for hm, text, _uuid in items:
                # Multi-line bodies preserved as blockquote so original line
                # breaks survive markdown rendering.
                body = text.replace("\n", "\n  > ")
                lines.append(f"- [{hm}]")
                lines.append(f"  > {body}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_local_agent_section_body(
    entries: List[Dict[str, Any]],
    session_meta: Dict[str, Dict[str, Any]],
    tz: timezone,
    tz_label: str,
) -> str:
    """Render entries grouped per local-agent session for monthly files."""
    by_session: Dict[str, List[dict]] = defaultdict(list)
    for e in entries:
        by_session[e["sessionId"]].append(e)

    session_first_ts: Dict[str, str] = {}
    for sid, es in by_session.items():
        es.sort(key=lambda x: x.get("timestamp") or "")
        session_first_ts[sid] = es[0].get("timestamp") or ""
    ordered_sids = sorted(by_session.keys(), key=lambda s: session_first_ts[s])

    lines: List[str] = []
    for sid in ordered_sids:
        es = by_session[sid]
        meta = session_meta.get(sid, {}) or {}
        title = meta.get("title")
        is_archived = bool(meta.get("isArchived"))
        first_date = _local_date(es[0].get("timestamp"), tz)
        archived_tag = "[archived] " if is_archived else ""
        title_text = f"\"{title}\"" if title else f"(no-title-{sid[:8]})"
        lines.append(f"### [{first_date}] {archived_tag}session {title_text}")

        for e in es:
            try:
                s = (e.get("timestamp") or "").replace("Z", "+00:00")
                dt = datetime.fromisoformat(s).astimezone(tz)
                ed = dt.strftime("%Y-%m-%d")
                hm = dt.strftime(f"%H:%M {tz_label}")
                mdhm = dt.strftime(f"%m-%d %H:%M {tz_label}")
                ts_label = hm if ed == first_date else mdhm
            except Exception:
                ts_label = "??:??"
            body = e["content"].strip().replace("\n", "\n  > ")
            lines.append(f"- [{ts_label}]")
            lines.append(f"  > {body}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Output appenders
# ---------------------------------------------------------------------------


def append_to_db(
    output_file: str,
    new_section_body: str,
    run_label: str,
    user_name: str,
    section_heading: str,
    section_intro: str,
) -> None:
    """Append a "past log" section to the markdown DB, non-destructive."""
    if not os.path.exists(output_file):
        raise FileNotFoundError(f"output DB does not exist: {output_file}")

    with open(output_file, encoding="utf-8") as f:
        current = f.read()

    if section_heading not in current:
        addition = "\n\n---\n\n" + section_heading + "\n\n" + section_intro + "\n"
        addition += f"### run: {run_label} ({user_name})\n\n" + new_section_body + "\n"
    else:
        addition = f"\n### run: {run_label} ({user_name})\n\n" + new_section_body + "\n"

    with open(output_file, "a", encoding="utf-8") as f:
        f.write(addition)


def build_month_header(ym: str, user_name: str) -> str:
    """Header for a newly created monthly past-log file."""
    ym_display = f"{ym[:4]}-{ym[4:]}" if len(ym) == 6 else ym
    return (
        f"# {user_name} quotes | past log {ym_display}\n"
        f"\n"
        f"> Auto-collected by claude-quote-extractor.\n"
        f"\n"
        f"---\n"
    )


def write_or_append_local_agent_per_month(
    past_log_dir: str,
    user_name: str,
    section_heading: str,
    section_intro: str,
    by_month: Dict[str, List[Dict[str, Any]]],
    session_meta: Dict[str, Dict[str, Any]],
    tz: timezone,
    tz_label: str,
) -> Dict[str, str]:
    """Place the local-agent section in per-month files."""
    written: Dict[str, str] = {}
    os.makedirs(past_log_dir, exist_ok=True)
    for ym in sorted(by_month.keys()):
        path = os.path.join(past_log_dir, f"{user_name}_quotes_pastlog_{ym}.md")
        body = render_local_agent_section_body(by_month[ym], session_meta, tz, tz_label)
        section = f"{section_heading}\n\n{section_intro}\n\n{body}"
        if os.path.exists(path):
            with open(path, "a", encoding="utf-8") as f:
                f.write("\n\n---\n\n" + section)
        else:
            header = build_month_header(ym, user_name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(header + "\n" + section)
        written[ym] = path
    return written


# ---------------------------------------------------------------------------
# Apply paths
# ---------------------------------------------------------------------------


def apply_local_agent(
    cowork_root: str,
    state_path: str,
    past_log_dir: str,
    user_name: str,
    min_len: float,
    trivial_regexes: List[re.Pattern],
    tz: timezone,
    tz_label: str,
    limit_sessions: Optional[int] = None,
    redact: bool = False,
) -> Dict[str, Any]:
    """Local-agent source -> monthly files; dedup by uuid and by content."""
    state = load_state(state_path)
    seen_uuids = set(state.get("seen_uuids", []))

    entries, stats = collect_local_agent(cowork_root, min_len, trivial_regexes, limit_sessions)

    n_pre = len(entries)
    entries_uuid_ok = [e for e in entries if e.get("uuid") and e["uuid"] not in seen_uuids]
    n_excluded_uuid = n_pre - len(entries_uuid_ok)

    groups: Dict[Tuple[str, str], List[dict]] = defaultdict(list)
    for e in entries_uuid_ok:
        h = hashlib.sha256(_norm_content(e["content"]).encode("utf-8")).hexdigest()
        d = _local_date(e.get("timestamp"), tz)
        groups[(h, d)].append(e)

    kept: List[dict] = []
    n_excluded_dup_cross = 0
    n_excluded_dup_same = 0
    dup_groups_cross = 0
    dup_groups_same = 0
    for (_h, _d), grp in groups.items():
        grp.sort(key=lambda x: x.get("timestamp") or "")
        first = dict(grp[0])
        if len(grp) > 1:
            n_sessions = len({g.get("sessionId") for g in grp})
            if n_sessions > 1:
                first["content"] = first["content"].rstrip() + f"\n\n(same text posted across {n_sessions} sessions)"
                n_excluded_dup_cross += len(grp) - 1
                dup_groups_cross += 1
            else:
                n_excluded_dup_same += len(grp) - 1
                dup_groups_same += 1
        kept.append(first)

    kept.sort(key=lambda x: x.get("timestamp") or "")

    by_month: Dict[str, List[dict]] = defaultdict(list)
    for e in kept:
        d = _local_date(e.get("timestamp"), tz)
        ym = "unknown" if d == "unknown" else d[:7].replace("-", "")
        by_month[ym].append(e)

    section_heading = f"## local-agent sessions ({user_name})"
    section_intro = (
        "> Collected from Claude Desktop local-agent-mode session audit logs.\n"
        "> Cross-session duplicates kept once with a note `(same text posted across N sessions)`.\n"
    )

    # Mask after grouping so distinct messages never collapse into one.
    session_meta = stats.get("session_meta", {})
    if redact:
        for entry in kept:
            entry["content"] = redact_text(entry["content"])
        session_meta = {
            sid: {**meta, "title": redact_text(meta["title"]) if meta.get("title") else None}
            for sid, meta in session_meta.items()
        }

    written = write_or_append_local_agent_per_month(
        past_log_dir,
        user_name,
        section_heading,
        section_intro,
        by_month,
        session_meta,
        tz,
        tz_label,
    )

    for e in entries_uuid_ok:
        if e.get("uuid"):
            seen_uuids.add(e["uuid"])
    state["seen_uuids"] = sorted(seen_uuids)
    state["last_run_iso"] = datetime.now(tz).strftime(f"%Y-%m-%d %H:%M {tz_label}")
    state["last_max_ts"] = max(
        (e.get("timestamp") or "" for e in entries_uuid_ok),
        default=state.get("last_max_ts"),
    )
    save_state(state_path, state)

    return {
        "n_pre": n_pre,
        "n_excluded_uuid": n_excluded_uuid,
        "n_kept_after_uuid": len(entries_uuid_ok),
        "n_excluded_dup_cross": n_excluded_dup_cross,
        "n_excluded_dup_same": n_excluded_dup_same,
        "n_dup_groups_cross": dup_groups_cross,
        "n_dup_groups_same": dup_groups_same,
        "n_written": len(kept),
        "per_month_counts": {ym: len(es) for ym, es in by_month.items()},
        "written_paths": written,
        "stats": stats,
    }


def warn_if_db_too_big(output_file: str, soft_lines: int, soft_bytes: int, hint_dir: str) -> None:
    try:
        size = os.path.getsize(output_file)
        with open(output_file, encoding="utf-8") as f:
            lines = sum(1 for _ in f)
        if size > soft_bytes or lines > soft_lines:
            print(
                f"[hint] DB exceeds soft limit ({lines} lines / {size} bytes). "
                f"Consider monthly splits under `{hint_dir}/`.",
                file=sys.stderr,
            )
    except Exception:
        pass


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="claude-quote-extractor",
        description=(
            "Extract user-role utterances from Claude transcripts into an "
            "append-only markdown personal-quote database."
        ),
    )
    ap.add_argument(
        "--redact",
        action="store_true",
        help="Mask common emails, phones, URLs and tokens in new quotes and titles. Hide sample previews.",
    )
    ap.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    ap.add_argument(
        "--source",
        choices=["projects", "local-agent"],
        default="projects",
        help=(
            "Where to read from. projects=Claude Code transcripts; "
            "local-agent=Claude Desktop local-agent-mode audit logs."
        ),
    )
    ap.add_argument(
        "--project-dir",
        action="append",
        default=None,
        help=(
            "Project transcript directory (repeatable). "
            f"Default: {DEFAULT_PROJECTS_ROOT} (all subdirs walked)."
        ),
    )
    ap.add_argument(
        "--cowork-root",
        default=None,
        help=(
            "Root for local-agent-mode sessions (containing local_<uuid>/audit.jsonl). "
            "Required when --source=local-agent."
        ),
    )
    ap.add_argument(
        "--output",
        default=None,
        help="Markdown DB file to append to (required for --source=projects --apply).",
    )
    ap.add_argument(
        "--past-log-dir",
        default=None,
        help="Directory for per-month past-log files (used by --source=local-agent --apply).",
    )
    ap.add_argument(
        "--state",
        default=None,
        help="State file path for incremental dedup (default: ./.claude_quote_state.json).",
    )
    ap.add_argument(
        "--user-name",
        default="user",
        help="Label used in section headings and output filenames (default: 'user').",
    )
    ap.add_argument(
        "--min-length",
        type=float,
        default=DEFAULT_MIN_FULLWIDTH_LEN,
        help=(
            "Minimum length (East-Asian-width-weighted; F/W/A=1.0, narrow=0.5) "
            f"to keep an utterance. Default: {DEFAULT_MIN_FULLWIDTH_LEN}."
        ),
    )
    ap.add_argument(
        "--trivial-lang",
        action="append",
        default=None,
        help=(
            "Language tag(s) for trivial-utterance filters (repeatable). "
            f"Available: {', '.join(TRIVIAL_PATTERNS_PRESETS.keys())}. Default: en."
        ),
    )
    ap.add_argument(
        "--no-trivial-filter",
        action="store_true",
        help="Disable the trivial-utterance filter entirely.",
    )
    ap.add_argument(
        "--tz-offset",
        type=float,
        default=DEFAULT_TZ_OFFSET_HOURS,
        help=f"Timezone offset in hours for date headings. Default: {DEFAULT_TZ_OFFSET_HOURS}.",
    )
    ap.add_argument(
        "--tz-label",
        default="JST",
        help="Short label appended to time strings. Default: JST.",
    )
    ap.add_argument(
        "--limit-sessions",
        type=int,
        default=None,
        help="Process at most N most-recent sessions (useful for smoke tests).",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="Print stats and samples without touching the output DB or state.",
    )
    ap.add_argument(
        "--apply",
        action="store_true",
        help="(local-agent only) Actually write per-month files and update state.",
    )
    ap.add_argument(
        "--label",
        default=None,
        help="Optional run label used as the appended section heading.",
    )
    ap.add_argument(
        "--db-soft-limit-lines",
        type=int,
        default=DEFAULT_DB_SOFT_LIMIT_LINES,
        help=f"Warn if DB exceeds this line count. Default: {DEFAULT_DB_SOFT_LIMIT_LINES}.",
    )
    ap.add_argument(
        "--db-soft-limit-bytes",
        type=int,
        default=DEFAULT_DB_SOFT_LIMIT_BYTES,
        help=f"Warn if DB exceeds this byte count. Default: {DEFAULT_DB_SOFT_LIMIT_BYTES}.",
    )
    return ap.parse_args(argv)


def resolve_project_dirs(args_dirs: Optional[List[str]]) -> List[str]:
    if args_dirs:
        return [os.path.expanduser(d) for d in args_dirs]
    return [DEFAULT_PROJECTS_ROOT]


def resolve_state_path(arg_state: Optional[str]) -> str:
    if arg_state:
        return os.path.expanduser(arg_state)
    return os.path.join(os.getcwd(), ".claude_quote_state.json")


def resolve_trivial_regexes(args: argparse.Namespace) -> List[re.Pattern]:
    if args.no_trivial_filter:
        return []
    langs = args.trivial_lang or ["en"]
    return build_trivial_regexes(langs)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    tz = _tz(args.tz_offset)
    tz_label = args.tz_label
    trivial_regexes = resolve_trivial_regexes(args)
    state_path = resolve_state_path(args.state)

    if args.source == "local-agent":
        if not args.cowork_root:
            print("[error] --cowork-root is required for --source=local-agent", file=sys.stderr)
            return 2
        cowork_root = os.path.expanduser(args.cowork_root)

        if not args.apply:
            if not args.dry_run:
                print(
                    "[info] --source=local-agent without --apply defaults to dry-run.",
                    file=sys.stderr,
                )
                args.dry_run = True

            entries, stats = collect_local_agent(
                cowork_root, args.min_length, trivial_regexes, args.limit_sessions
            )

            print("=== claude-quote-extractor --source=local-agent (dry-run) ===")
            print(
                f"dirs: {stats['n_dirs']} / read: {stats['n_files_read']} / "
                f"skipped: {stats['n_files_skipped']}"
            )
            print(
                f"raw users: {stats['n_user_raw']} / kept: {stats['n_kept']} / "
                f"excluded system: {stats['n_excluded_system']} / "
                f"trivial: {stats['n_excluded_trivial']} / "
                f"short: {stats['n_excluded_short']}"
            )
            if args.redact:
                print("[redact] sample previews hidden.")
            else:
                if stats["skipped_examples"]:
                    print()
                    print("[skipped file samples]")
                    for ex in stats["skipped_examples"]:
                        print(f"  - {ex['file']} / {ex['error']}")
                print()
                print("[excluded samples (up to 8)]")
                for ex in stats["excluded_examples"]:
                    print(f"  - ({ex['reason']}) {ex['text']}")
                print()
                print("[kept samples (up to 10)]")
                for ex in stats["kept_examples"][:10]:
                    ts = format_local(ex["ts"], tz, tz_label)
                    title = ex.get("title") or "(no-title)"
                    print(f"  - [{ts}] \"{title}\" {ex['text'][:120]}")
                print()
            print("[dry-run] no files written.")
            return 0

        if not args.past_log_dir:
            print("[error] --past-log-dir is required when --apply is used with local-agent", file=sys.stderr)
            return 2
        past_log_dir = os.path.expanduser(args.past_log_dir)

        result = apply_local_agent(
            cowork_root=cowork_root,
            state_path=state_path,
            past_log_dir=past_log_dir,
            user_name=args.user_name,
            min_len=args.min_length,
            trivial_regexes=trivial_regexes,
            tz=tz,
            tz_label=tz_label,
            limit_sessions=args.limit_sessions,
            redact=args.redact,
        )
        print("=== claude-quote-extractor --source=local-agent --apply ===")
        s = result["stats"]
        print(
            f"dirs: {s['n_dirs']} / read: {s['n_files_read']} / "
            f"skipped: {s['n_files_skipped']}"
        )
        print(
            f"raw users: {s['n_user_raw']} / passed filter: {s['n_kept']} "
            f"(system: {s['n_excluded_system']} / trivial: {s['n_excluded_trivial']} / "
            f"short: {s['n_excluded_short']})"
        )
        print(f"dedup pre: {result['n_pre']}")
        print(f"  - excluded by seen uuid: {result['n_excluded_uuid']}")
        print(
            f"  - excluded cross-session duplicates: {result['n_excluded_dup_cross']} "
            f"(groups: {result['n_dup_groups_cross']})"
        )
        print(
            f"  - excluded same-session retries: {result['n_excluded_dup_same']} "
            f"(groups: {result['n_dup_groups_same']})"
        )
        print(f"  - written entries: {result['n_written']}")
        print()
        print("[per-month counts]")
        for ym, n in sorted(result["per_month_counts"].items()):
            print(f"  - {ym}: {n}")
        print()
        print("[written paths]")
        for ym, p in sorted(result["written_paths"].items()):
            print(f"  - {ym}: {p}")
        n_skipped = s["n_excluded_system"] + s["n_excluded_trivial"] + s["n_excluded_short"]
        print()
        print(f"Extracted: {result['n_written']} quotes ({n_skipped} skipped)")
        return 0

    # --- source=projects ---
    project_dirs = resolve_project_dirs(args.project_dir)
    state = load_state(state_path)
    seen = set(state.get("seen_uuids", []))

    entries, stats = collect_projects(
        project_dirs, args.min_length, trivial_regexes, args.limit_sessions
    )
    new_entries = [e for e in entries if e["uuid"] and e["uuid"] not in seen]

    now_local = datetime.now(tz).strftime(f"%Y-%m-%d %H:%M {tz_label}")
    label = args.label or now_local

    print("=== claude-quote-extractor --source=projects ===")
    print(f"project dirs: {project_dirs}")
    print(f"target files: {stats['n_files']} sessions")
    print(
        f"raw users: {stats['n_user_raw']} / kept: {stats['n_kept']} / "
        f"excluded system: {stats['n_excluded_system']} / "
        f"trivial: {stats['n_excluded_trivial']} / "
        f"short: {stats['n_excluded_short']}"
    )
    print(f"seen uuids: {len(seen)} / new this run: {len(new_entries)}")
    print()
    if args.redact:
        print("[redact] sample previews hidden.")
    else:
        print("[excluded samples (up to 6)]")
        for ex in stats["excluded_examples"][:6]:
            print(f"  - ({ex['reason']}) {ex['text']}")
        print()
        print("[kept samples (up to 6)]")
        for ex in stats["kept_examples"]:
            ts = format_local(ex["ts"], tz, tz_label)
            print(f"  - [{ts}] {ex['text']}")

    if args.dry_run:
        print()
        print("[dry-run] DB append skipped; stats only.")
        return 0

    n_skipped = (
        stats["n_excluded_system"]
        + stats["n_excluded_trivial"]
        + stats["n_excluded_short"]
    )

    if not new_entries:
        print()
        print("nothing new to append (all uuids already seen).")
        print(f"Extracted: 0 quotes ({n_skipped} skipped)")
        return 0

    if not args.output:
        print("[error] --output is required to actually append.", file=sys.stderr)
        return 2
    output_file = os.path.expanduser(args.output)

    body = render_entries(new_entries, tz, tz_label, redact=args.redact)
    section_heading = f"## past log ({args.user_name}, auto-collected)"
    section_intro = (
        "> Auto-collected by claude-quote-extractor. Filters: system/sidechain "
        "noise removed, very short and trivial utterances excluded. "
        "Re-runs append only new entries (dedup by uuid)."
    )
    append_to_db(output_file, body, label, args.user_name, section_heading, section_intro)

    for e in new_entries:
        if e["uuid"]:
            seen.add(e["uuid"])
    state["seen_uuids"] = sorted(seen)
    state["last_run_iso"] = now_local
    max_ts = max((e["timestamp"] or "" for e in new_entries), default=state.get("last_max_ts"))
    state["last_max_ts"] = max_ts
    save_state(state_path, state)

    print()
    print(f"appended {len(new_entries)} entries -> {output_file}")
    warn_if_db_too_big(
        output_file,
        args.db_soft_limit_lines,
        args.db_soft_limit_bytes,
        os.path.dirname(output_file) or ".",
    )
    print(f"Extracted: {len(new_entries)} quotes ({n_skipped} skipped)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
