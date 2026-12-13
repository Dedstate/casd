"""Offline EE-CASD monitor. See README for the verified membership contract."""

import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from uuid import UUID


def require(condition):
    if not condition:
        raise ValueError("invalid input")


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def decode(data):
    return json.loads(data, object_pairs_hook=unique)


def uid(value):
    require(isinstance(value, str))
    identifier = UUID(value)
    require(identifier.int)
    return str(identifier)


def instant(value):
    require(isinstance(value, str))
    date = datetime.fromisoformat(value[:-1] + '+00:00' if value.endswith('Z') else value)
    return date.replace(tzinfo=date.tzinfo or timezone.utc).astimezone(timezone.utc)


def number(value):
    return type(value) is int and value >= 0


# Exact record types only. Never inspect tool arguments or message content.
START = 'event_msg.task_started'
EVENTS = (START, 'event_msg.user_message', 'response_item.function_call',
          'response_item.custom_tool_call')


def event_name(spec):
    return spec.get('event', START)


def validate(config):
    require(isinstance(config, dict) and set(config) == {'monitors', 'interventions'})
    monitors = config['monitors']
    require(isinstance(monitors, dict))
    for version, spec in monitors.items():
        require(re.fullmatch(r'[a-z][a-z0-9-]{0,31}@(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)', version))
        require(isinstance(spec, dict))
        fields = {'minimum', 'active', 'event'}
        if version.startswith('starts@1.'):
            require(event_name(spec) == START)
            if 'event' not in spec:
                fields.remove('event')
        require(set(spec) == fields and event_name(spec) in EVENTS)
        require(number(spec['minimum']) and spec['minimum'] and type(spec['active']) is bool)
    ledger = config['interventions']
    require(isinstance(ledger, list))
    for entry in ledger:
        require(isinstance(entry, dict) and set(entry) == set(
            'id change origin before after conditions prediction method observations confound '
            'status warrant review trial_approved application_approved'.split()))
        require(uid(entry['id']) == entry['id'])
        require(entry['origin'] in monitors)
        for key in ('change', 'before', 'after'):
            value = entry[key]
            require(isinstance(value, str) and ((key != 'change' and value == 'unknown')
                                               or re.fullmatch('[a-f0-9]{64}', value)))
        require(entry['conditions'] == 'project-roots' and entry['method'] == 'descriptive-pre-post')
        require(entry['prediction'] in ('increase', 'decrease', 'unchanged'))
        require(entry['confound'] in ('unknown', 'task-mix', 'model', 'coverage', 'other'))
        require(entry['review'] == 'scope-or-version-change')
        require(all(type(entry[k]) is bool for k in ('trial_approved', 'application_approved')))
        status = entry['status']
        require(status in ('proposed', 'approved', 'observed', 'inconclusive', 'supported', 'rejected'))
        obs = entry['observations']
        require(isinstance(obs, list) and len(obs) == 2)
        for counts in obs:
            require(counts is None or (isinstance(counts, list) and len(counts) == 3
                                       and all(map(number, counts))))
        if status in ('supported', 'rejected'):
            require(all(c and sum(c) for c in obs))
            (m, _, u), (a, _, b) = obs
            n, total = map(sum, obs)
            direction = ('increase' if a*n > (m+u)*total else
                         'decrease' if (a+b)*n < m*total else
                         'unchanged' if not u+b and a*n == m*total else None)
            require(direction and entry['warrant'] == direction)
            require((status == 'supported') == (direction == entry['prediction']))
        else:
            require(entry['warrant'] is None)


def settings(project, args):
    base = Path.home() / '.ee-casd'
    folder = base / sha256(os.fsencode(project)).hexdigest()
    for directory in (base, folder):
        require(not directory.resolve().is_relative_to(project))
        skill = Path(__file__).resolve().parents[1]
        checkout = skill.parent if (skill.parent/'.git').exists() else skill
        require(not directory.resolve().is_relative_to(checkout))
        if args.approve_config:
            directory.mkdir(mode=0o700, exist_ok=True)
        info = directory.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077)
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = folder / 'state.json'
        try:
            info = path.lstat()
        except FileNotFoundError:
            require(args.approve_config)
            old = dict(monitors={}, interventions=[])
        else:
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
                    info.st_uid == os.getuid() and not info.st_mode & 0o077)
            old = decode(path.read_bytes())
            validate(old)
        if not args.approve_config:
            return old
        new = decode(args.approve_config.read_bytes())
        validate(new)
        for version, spec in old['monitors'].items():
            revised = new['monitors'][version]
            require(event_name(revised) == event_name(spec) and revised['minimum'] == spec['minimum'])
        require(new['interventions'][:len(old['interventions'])] == old['interventions'])
        with tempfile.NamedTemporaryFile(dir=folder, delete=False, mode='w') as stream:
            json.dump(new, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(stream.name, path)
        os.fsync(fd)
        return new
    finally:
        os.close(fd)


def candidates(roots, coverage):
    files = set()
    for root in roots:
        if not root.is_dir():
            coverage['missing_sources'] += 1
            continue
        for pattern in ('rollout-*.jsonl', '[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]/rollout-*.jsonl'):
            for path in root.glob(pattern):
                if path.resolve() == path and path.is_file():
                    files.add(path)
                else:
                    coverage['unsafe_source'] += 1
    return sorted(files)


def record(line):
    data = decode(line)
    require(isinstance(data, dict) and isinstance(data.get('type'), str)
            and isinstance(data.get('payload'), dict))
    return data['type'], data['payload']


def stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def open_snapshot(path, snapshot, buffering=-1):
    """Pin each directory without following substituted symlinks."""
    directory = os.open(path.anchor, os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, 'rb', buffering=buffering) as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and stamp(info) == snapshot)
        yield stream
        require(stamp(os.fstat(fd)) == snapshot)


def measure(path, snapshot, project):
    require(path.resolve() == path and stamp(path.lstat()) == snapshot)
    # Compare only detector inputs across copies. Creator metadata is irrelevant.
    counts = Counter()
    pending = False
    turn = None
    seen = set()
    known = True
    with open_snapshot(path, snapshot) as stream:
        stream.readline()
        for line in stream:
            kind, data = record(line)
            if kind == 'session_meta' or (kind == 'turn_context' and data.get('cwd') != str(project)):
                raise ValueError
            if kind in ('turn_context', 'compacted'):
                continue
            item = data.get('type')
            if kind not in ('event_msg', 'response_item') or not isinstance(item, str) or not item:
                known = False
                continue
            name = f'{kind}.{item}'
            if name in EVENTS:
                counts[name] += 1
            if name == START:
                turn = data.get('turn_id')
                known &= not pending
                if turn is not None:
                    if not isinstance(turn, str) or not turn or turn in seen:
                        known = False
                    else:
                        seen.add(turn)
                pending = True
            elif name == 'event_msg.task_complete':
                known &= pending and data.get('turn_id') == turn
                pending = False
            elif name == 'event_msg.turn_aborted':
                known = False
    if known and counts[START] and not pending:
        return tuple(sorted(counts.items()))
    return None


def inventory(project, roots, since, before, excluded, verified):
    coverage = Counter()
    snapshots = {}
    groups = defaultdict(list)
    blocked = set(excluded)
    paths = candidates(roots, coverage)
    for path in paths:
        thread = None
        try:
            snapshots[path] = stamp(path.lstat())
            with open_snapshot(path, snapshots[path], buffering=0) as stream:
                kind, meta = record(stream.readline())
            require(kind == 'session_meta')
            thread = uid(meta['id'])
            source = meta.get('source')
            sub = source.get('subagent') if isinstance(source, dict) else None
            related = any(meta.get(k) is not None for k in
                          ('parent_thread_id', 'forked_from_id', 'retry_of', 'parent_id'))
            if meta.get('cwd') != str(project):
                blocked.add(thread)
                coverage['outside_or_unknown_project'] += 1
            elif related or sub is not None or meta.get('thread_source') not in (None, 'user'):
                blocked.add(thread)
                coverage['related_or_unresolved'] += 1
            elif thread not in verified or not (source in ('cli', 'exec', 'vscode') or meta.get('thread_source') == 'user'):
                blocked.add(thread)
                coverage['unverified_root'] += 1
            else:
                started = instant(meta['timestamp'])
                if not since <= started < before:
                    coverage['outside_window'] += 1
                    blocked.add(thread)
                    continue
                groups[verified[thread]].append((thread, path, started))
        except (ValueError, KeyError, OverflowError, OSError):
            if thread:
                blocked.add(thread)
            coverage['invalid_header'] += 1
    excluded_tasks = {verified[t] for t in excluded if t in verified}
    samples = {}
    for task, copies in sorted(groups.items()):
        thread = copies[0][0]
        if task in excluded_tasks or any(t in blocked or t != thread for t, _, _ in copies):
            coverage['excluded_or_ambiguous'] += 1
            continue
        try:
            results = {(date, measure(p, snapshots[p], project)) for _, p, date in copies}
            require(len(results) == 1)
        except (OSError, ValueError):
            coverage['invalid_mixed_or_conflicting'] += 1
            continue
        coverage['duplicate_files'] += len(copies)-1
        samples[task] = (thread, results.pop()[1])
    require(paths == candidates(roots, Counter()))
    require(all(stamp(p.lstat()) == s and p.resolve() == p for p, s in snapshots.items()))
    return samples, coverage


def evaluate(samples, spec):
    minimum = spec['minimum']
    event = event_name(spec)
    members = {}
    for task, (thread, counts) in samples.items():
        outcome = 'unknown'
        if counts is not None:
            outcome = 'match' if dict(counts).get(event, 0) >= minimum else 'nonmatch'
        members[task] = dict(thread=thread, observation=outcome)
    counts = Counter(row['observation'] for row in members.values())
    m, z, u = (counts[k] for k in ('match', 'nonmatch', 'unknown'))
    n = len(samples)
    return dict(event=event, minimum=minimum, m=m, z=z, u=u, N=n, members=members,
                missing_data_bounds=[m/n, (m+u)/n] if n else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--project', type=Path, default=Path.cwd())
    parser.add_argument('--logs', type=Path, action='append')
    parser.add_argument('--since')
    parser.add_argument('--before')
    parser.add_argument('--exclude', action='append', default=[])
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--approve-config', type=Path, help='Explicitly approve and replace local settings only')
    action.add_argument('--show-config', action='store_true')
    action.add_argument('--verified-roots', type=Path, help='JSON map of primary thread UUID to independent task UUID')
    args = parser.parse_args()
    project = args.project.resolve(strict=True)
    require(project.is_dir())
    config = settings(project, args)
    if args.approve_config or args.show_config:
        print(json.dumps(config, indent=2))
        return
    before = instant(args.before) if args.before else datetime.now(timezone.utc)
    since = instant(args.since) if args.since else before - timedelta(days=30)
    require(since < before)
    excluded = set(map(uid, args.exclude))
    if os.getenv('CODEX_THREAD_ID'):
        try:
            excluded.add(uid(os.environ['CODEX_THREAD_ID']))
        except ValueError:
            print('Invalid active thread ID. Supply explicit audit exclusions.', file=sys.stderr)
    mapping = decode(args.verified_roots.read_bytes()) if args.verified_roots else {}
    require(isinstance(mapping, dict))
    verified = {uid(k): uid(v) for k, v in mapping.items()}
    require(len(verified) == len(mapping))
    home = Path(os.getenv('CODEX_HOME') or Path.home()/'.codex')
    roots = [p.absolute() for p in (args.logs or [home/'sessions', home/'archived_sessions'])]
    require(all(p.resolve() == Path(os.path.normpath(p)) for p in roots))
    roots = [p.resolve() for p in roots]
    samples, coverage = inventory(project, roots, since, before, excluded, verified)
    coverage['verified_tasks_without_sample'] = len(set(verified.values()) - samples.keys())
    results = {v: evaluate(samples, s) for v, s in config['monitors'].items() if s['active']}
    print(json.dumps(dict(since=since.isoformat(), before=before.isoformat(), coverage=coverage,
                          attribution=dict(harness='unknown', model='unknown', task_family='unknown'),
                          detector='primary rollout event count >= minimum; paired events v1',
                          measurements=results), indent=2))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, OverflowError, RecursionError):
        raise SystemExit('Invalid or unavailable configuration, scope or snapshot. Check permissions, lock and inputs.')
