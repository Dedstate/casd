#!/usr/bin/env python3
"""Inventory scoped Codex rollouts and count tool activity without emitting bodies."""

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BufferedReader
import json
import os
from pathlib import Path
import re
import stat
import sys
from uuid import UUID


TOOL_NAME = re.compile(r"[A-Za-z0-9_.:/-]{1,120}")
DATE_PARTS = ("[0-9][0-9][0-9][0-9]", "[0-9][0-9]", "[0-9][0-9]")
CALL_TYPES = {"function_call": "arguments", "custom_tool_call": "input"}


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("invalid timestamp")
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    try:
        return instant.astimezone(timezone.utc)
    except OverflowError as error:
        raise ValueError("timestamp outside UTC date range") from error


def thread_id(value):
    if not isinstance(value, str):
        return None
    try:
        return str(UUID(value))
    except ValueError:
        return None


def cwd_key(value):
    if not isinstance(value, str) or not Path(value).is_absolute():
        return None
    return os.path.normcase(os.path.normpath(value))


def log_record(line):
    record = json.loads(line.decode("utf-8-sig"))
    if not isinstance(record, dict):
        raise ValueError("invalid record")
    payload = record.get("payload")
    return record.get("type"), payload if isinstance(payload, dict) else {}


def session_identity(meta):
    identity = (meta.get("creator_account_id"), meta.get("creator_user_id"))
    if meta.get("account_scoped") is True and all(
        isinstance(value, str) and value.strip() for value in identity
    ):
        return identity
    return None


def active_identity(paths, active):
    matches = [path for path in paths if path.stem.lower().endswith(f"-{active}")]
    if len(matches) != 1:
        return None
    with matches[0].open("rb", buffering=0) as stream:
        kind, meta = log_record(stream.readline())
    if kind == "session_meta" and thread_id(meta.get("id")) == active:
        return session_identity(meta)
    return None


def read_header(path, project_dirs, identity):
    # Avoid reading ahead into the body before scope has been checked.
    with path.open("rb", buffering=0) as stream:
        stop = os.fstat(stream.fileno()).st_size
        kind, meta = log_record(stream.readline(stop))
    if kind != "session_meta":
        return "unsupported_header", None
    if cwd_key(meta.get("cwd")) not in project_dirs:
        return "outside_project_or_unknown", None
    identifier = thread_id(meta.get("id"))
    if not identifier:
        return "unsupported_header", None
    source = meta.get("source")
    parent = thread_id(meta.get("parent_thread_id"))
    subagent = source.get("subagent") if isinstance(source, dict) else None
    spawn = subagent.get("thread_spawn") if isinstance(subagent, dict) else None
    if not parent and isinstance(spawn, dict):
        parent = thread_id(spawn.get("parent_thread_id"))
    thread_source = meta.get("thread_source")
    if thread_source == "guardian_review":
        role = "review"
    elif parent or thread_source == "subagent" or subagent is not None:
        role = "worker"
    elif thread_source == "user" or source in ("cli", "vscode", "exec"):
        role = "root"
    else:
        role = "unknown"
    header = {"id": identifier, "parent": parent, "role": role}
    reason = None if session_identity(meta) == identity else "outside_account_or_unknown"
    return reason, (header, timestamp(meta.get("timestamp")), stop)


def has_excluded_ancestor(identifier, parents, excluded):
    seen = set()
    while identifier and identifier not in seen:
        if identifier in excluded:
            return True
        seen.add(identifier)
        identifier = parents.get(identifier)
    return False


def inspect_log(path, header, started, stop, project_dirs, identity):
    row = dict(header, started_utc=started.isoformat(), path=str(path),
               turn_starts=0, turn_ends=0, turn_error_markers=0, user_message_lines=[])
    with path.open("rb", buffering=0) as raw, BufferedReader(raw) as stream:
        kind, meta = log_record(raw.readline(stop))
        if (kind != "session_meta" or thread_id(meta.get("id")) != row["id"]
                or cwd_key(meta.get("cwd")) not in project_dirs
                or session_identity(meta) != identity):
            return "changed_header", None
        calls = Counter()
        repeats = Counter()
        first_seen = {}
        examples = {}
        call_ids = set()
        line_number = 1
        while stream.tell() < stop:
            line = stream.readline(stop - stream.tell())
            line_number += 1
            kind, payload = log_record(line)
            if kind in ("session_meta", "turn_context") and cwd_key(payload.get("cwd")) not in project_dirs:
                return "mixed_or_unknown_turn_scope", None
            if kind == "session_meta" and session_identity(payload) != identity:
                return "mixed_or_unknown_identity", None
            item = payload.get("type")
            if kind == "event_msg":
                if item == "task_started":
                    row["turn_starts"] += 1
                elif item == "task_complete":
                    row["turn_ends"] += 1
                    row["turn_error_markers"] += bool(payload.get("error"))
                continue
            if kind != "response_item":
                continue
            if item == "message" and payload.get("role") == "user":
                row["user_message_lines"].append(line_number)
                continue
            if not isinstance(item, str) or item not in CALL_TYPES:
                continue
            name, call_id = payload.get("name"), payload.get("call_id")
            if not isinstance(name, str) or not TOOL_NAME.fullmatch(name):
                name = "(unknown tool)"
            if isinstance(call_id, str) and call_id:
                if call_id in call_ids:
                    continue
                call_ids.add(call_id)
            calls[name] += 1
            arguments = payload.get(CALL_TYPES[item])
            if not isinstance(arguments, str):
                continue
            # Compare exact recorded inputs. Never return inputs or fingerprints.
            fingerprint = sha256(arguments.encode("utf-8", errors="surrogatepass")).digest()
            key = item, name, fingerprint
            if key in first_seen:
                repeats[name] += 1
                examples.setdefault(name, [first_seen[key], line_number])
            else:
                first_seen[key] = line_number

        row.update(tool_calls=dict(calls), repeated_inputs=dict(repeats),
                   repeated_input_lines=examples, records=line_number)
        return "included", row


def plain_path(path, mode_check):
    try:
        info = path.lstat()
    except OSError:
        return False
    attributes = getattr(info, "st_file_attributes", 0)
    return mode_check(info.st_mode) and not (attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def candidate_logs(roots):
    paths = set()
    for root in roots:
        directories = [root]
        for pattern in DATE_PARTS:
            directories = [path for directory in directories for path in directory.glob(pattern)
                           if plain_path(path, stat.S_ISDIR)]
        for directory in [root, *directories]:
            paths.update(path for path in directory.glob("rollout-*.jsonl")
                         if plain_path(path, stat.S_ISREG))
    return sorted(paths)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Run from an active Codex thread. Its local rollout establishes account and user scope.",
    )
    parser.add_argument("--project", action="append", type=Path, required=True,
                        help="Exact permitted project working directory. Repeat for known checkout paths.")
    parser.add_argument("--logs", action="append", type=Path,
                        help="Log directory, flat or YYYY/MM/DD. Defaults to Codex sessions and archives.")
    parser.add_argument("--since", type=timestamp, help="Inclusive session start in ISO format (UTC default).")
    parser.add_argument("--before", type=timestamp, help="Exclusive session start in ISO format (UTC default).")
    parser.add_argument("--exclude", action="append", default=[], help="Thread UUID to exclude, with descendants.")
    args = parser.parse_args()
    before = args.before or datetime.now(timezone.utc)
    try:
        since = args.since or before - timedelta(days=30)
    except OverflowError:
        parser.error("--before requires an explicit --since near the minimum date")
    if since >= before:
        parser.error("--since must precede --before")
    project_dirs = {cwd_key(str(path.resolve())) for path in args.project}
    if not all(path.is_dir() for path in args.project):
        parser.error("each --project must be a directory")
    if any(not thread_id(value) for value in args.exclude):
        parser.error("--exclude requires a thread UUID")
    excluded = {thread_id(value) for value in args.exclude}
    active = thread_id(os.environ.get("CODEX_THREAD_ID"))
    if not active:
        parser.error("a valid CODEX_THREAD_ID is required to verify account scope")
    excluded.add(active)
    codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    codex_roots = [codex / "sessions", codex / "archived_sessions"]
    roots = [path.resolve() for path in (args.logs or codex_roots)]
    if args.logs and not all(path.is_dir() for path in roots):
        parser.error("each --logs must be a directory")
    try:
        identity = active_identity(candidate_logs(codex_roots), active)
    except (OSError, RuntimeError, ValueError):
        identity = None
    if identity is None:
        parser.error("cannot verify the active Codex account and user from local session metadata")

    status = Counter()
    logs = []
    parents = {}
    for path in candidate_logs(roots):
        try:
            reason, log = read_header(path, project_dirs, identity)
        except (OSError, RuntimeError, ValueError):
            status["unreadable_or_malformed"] += 1
            continue
        if log is None:
            status[reason] += 1
            continue
        header, started, stop = log
        identifier = header["id"]
        if identifier in parents and parents[identifier] != header["parent"]:
            excluded.add(identifier)
            status["conflicting_parent_metadata"] += 1
        # A header can connect an excluded family even when its body is ineligible.
        parents[identifier] = header["parent"]
        if reason:
            status[reason] += 1
            continue
        logs.append((path, header, started, stop))

    rows = {}
    for path, header, started, stop in logs:
        if has_excluded_ancestor(header["id"], parents, excluded):
            status["excluded_family_files"] += 1
            continue
        if not since <= started < before:
            status["outside_window"] += 1
            continue
        try:
            reason, row = inspect_log(path, header, started, stop, project_dirs, identity)
        except (OSError, RuntimeError, ValueError):
            status["unreadable_or_malformed"] += 1
            continue
        status[reason] += 1
        if row is None:
            continue
        previous = rows.get(row["id"])
        if previous is not None:
            status["duplicate_thread_files"] += 1
        if previous is None or row["records"] > previous["records"]:
            rows[row["id"]] = row

    result = sorted(rows.values(),
                    key=lambda row: (row["started_utc"], row["id"]), reverse=True)
    status["eligible_threads"] = len(result)
    status["available_log_roots"] = sum(path.is_dir() for path in roots)
    print(json.dumps({"since_utc": since.isoformat(), "before_utc": before.isoformat(),
                      "coverage": dict(status), "threads": result}, indent=2))


if __name__ == "__main__":
    sys.exit(main())
