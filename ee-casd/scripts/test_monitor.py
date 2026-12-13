"""Synthetic end-to-end checks. Never use the caller's log roots or state."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from uuid import UUID

SCRIPT = Path(__file__).resolve().parent / 'monitor.py'
SCAN = SCRIPT.parents[2] / 'casd/scripts/scan_codex.py'
V = 'starts@1.0.0'


def key(i):
    return str(UUID(int=i))


def event(name):
    return json.dumps(dict(type='event_msg', payload=dict(type=name))) + '\n'


PAIR = event('task_started') + event('task_complete')


class Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.project = self.home/'project'
        self.logs = self.home/'logs'
        self.project.mkdir()
        self.logs.mkdir()
        self.env = {'HOME': str(self.home), 'CODEX_HOME': str(self.home/'empty')}
        self.config = dict(monitors={V: dict(minimum=2, active=True)}, interventions=[])
        self.mapping = self.home/'roots'
        self.mapping.write_text(json.dumps({key(i): key(i) for i in range(1, 21)}))
        self.flags = ['--project', self.project, '--logs', self.logs, '--before', '2026-03-01']
        self.root = self.write(1)

    def write(self, i, body=PAIR, **kwargs):
        meta = dict(id=key(i), cwd=str(self.project), timestamp='2026-02-20', source='cli')
        meta.update(kwargs)
        path = self.logs/f'rollout-{i}.jsonl'
        path.write_text(json.dumps(dict(type='session_meta', payload=meta))+'\n'+body)
        return path

    def cli(self, *args, script=SCRIPT, fail=False):
        result = subprocess.run([sys.executable, '-I', script, *self.flags, *args],
                                cwd=self.project, env=self.env, capture_output=True, text=True)
        self.assertNotIn('SECRET', result.stdout+result.stderr)
        self.assertEqual(result.returncode != 0, fail, result.stderr)
        if not fail:
            return json.loads(result.stdout)

    def approve(self, fail=False):
        path = self.home/'proposal'
        path.write_text(json.dumps(self.config))
        return self.cli('--approve-config', path, fail=fail)

    def report(self, *args):
        return self.cli('--verified-roots', self.mapping, *args)

    def test_A01_baseline_alone(self):
        standalone = shutil.copy(SCAN, self.home)
        self.write(1, (json.dumps(dict(type='response_item', payload=dict(
            type='function_call', name='test', arguments='SECRET')))+'\n')*2)
        row, = self.cli(script=standalone)['threads']
        self.assertEqual(row['repeated_inputs'], {'test': 1})
        self.assertEqual(row['repeated_input_lines'], {'test': [2, 3]})

    def test_A02_offline(self):
        self.approve()
        guard = self.home/'offline.py'
        guard.write_text('''import runpy, sys
def deny(event, args):
    if event.startswith(('socket.', 'subprocess.', 'os.system', 'os.exec', 'os.spawn')):
        raise AssertionError(event)
sys.addaudithook(deny)
sys.argv.pop(0)
runpy.run_path(sys.argv[0], run_name="__main__")
''')
        result = subprocess.run([sys.executable, '-I', guard, SCRIPT, *self.flags,
                                 '--verified-roots', self.mapping], env=self.env,
                                cwd=self.project, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)['measurements'][V]['z'], 1)

    def test_A03_recompute(self):
        self.approve()

        def check(starts, *args):
            for version, obs in self.report(*args)['measurements'].items():
                minimum = self.config['monitors'][version]['minimum']
                expected = [sum(x >= minimum for x in starts), sum(x < minimum for x in starts),
                            0, len(starts)]
                self.assertEqual([obs[k] for k in ('m','z','u','N')], expected)
        check([1])
        with self.root.open('a') as f:
            f.write(PAIR)
        check([2])
        self.write(1, PAIR*3)
        self.write(2)
        check([3,1])
        self.config['monitors']['starts@1.1.0'] = dict(minimum=4, active=True)
        self.approve()
        check([3,1])
        self.root.unlink()
        check([1])
        check([], '--since', '2026-02-21')
        self.config['monitors'][V]['minimum'] = 3
        self.approve(fail=True)

    def test_A03_A07_successive_audits(self):
        # The proposal alone cannot change an approved monitor set.
        self.approve()
        first = 'call-volume@1.0.0'
        revised = 'call-volume@2.0.0'
        monitors = self.config['monitors']
        monitors[first] = dict(event='response_item.function_call', minimum=1, active=True)
        (self.home/'proposal').write_text(json.dumps(self.config))
        self.assertEqual(list(self.report()['measurements']), [V])
        self.approve()
        call = json.dumps(dict(type='response_item', payload=dict(type='function_call'))) + '\n'
        start, end = event('task_started'), event('task_complete')
        self.write(1, start + call + end)
        self.write(2, PAIR*3)
        self.write(3, start + call)
        expected = {V: ['nonmatch','match','unknown'], first: ['match','nonmatch','unknown']}

        def check():
            observed = self.report()['measurements']
            self.assertEqual(set(observed), set(expected))
            for version, outcomes in expected.items():
                rows = observed[version]
                self.assertEqual([rows['members'][key(i)]['observation'] for i in (1,2,3)], outcomes)
                m, z, u = [outcomes.count(k) for k in ('match','nonmatch','unknown')]
                self.assertEqual([rows[k] for k in ('m','z','u','N')], [m,z,u,3])
                self.assertEqual(rows['missing_data_bounds'], [m/3,(m+u)/3])

        check()
        monitors[first]['event'] = 'event_msg.user_message'
        self.approve(fail=True)
        check()
        monitors[first]['event'] = 'response_item.function_call'
        monitors[revised] = dict(monitors[first], minimum=2)
        self.approve()
        expected[revised] = ['nonmatch','nonmatch','unknown']
        check()
        self.write(1, start + call*2 + end)
        expected[revised][0] = 'match'
        check()
        monitors[first]['active'] = False
        self.approve()
        del expected[first]
        check()
        self.assertEqual(self.cli('--show-config'), self.config)
        del monitors[first]
        self.approve(fail=True)
        check()

    def test_A04_incomplete_observations(self):
        self.approve()
        self.write(1, '')
        self.write(2, event('task_complete'))
        self.write(3, PAIR + event('turn_aborted'))
        self.write(4, event('task_started') + PAIR)
        self.write(5, PAIR.replace('task_started"', 'task_started", "turn_id":"a"'))
        self.write(6, PAIR + '{"type":"response_item","payload":{}}\n')
        rows = self.report()['measurements'][V]
        self.assertEqual((rows['N'], rows['u'], rows['missing_data_bounds']), (6,6,[0,1]))

    def test_A05_lineage_and_task_namespace(self):
        self.approve()
        self.write(2, forked_from_id=key(1))
        self.write(3, retry_of=key(2))
        self.write(4, parent_thread_id=key(3), parent_id=key(1))
        self.write(5, parent_thread_id=key(4))
        self.write(6, PAIR*5)
        self.mapping.write_text(json.dumps({key(i): key(i+10) for i in range(1,6)} |
                                           {key(6): key(1)}))
        rows = self.report('--exclude',key(1))['measurements'][V]
        self.assertEqual(rows['members'], {key(1):dict(thread=key(6), observation='match')})
        self.assertEqual(rows['N'], 1)
        threads = self.cli('--exclude',key(1), script=SCAN)['threads']
        self.assertEqual([t['id'] for t in threads], [key(6)])

    def test_A04_missing(self):
        self.approve()
        self.write(2, event('task_started'))
        self.write(3, PAIR*2)
        report = self.report()
        self.assertEqual(set(report['attribution'].values()), {'unknown'})
        obs = report['measurements'][V]
        self.assertEqual((obs['m'],obs['z'],obs['u'],obs['N']), (1,1,1,3))
        self.assertEqual(obs['missing_data_bounds'], [1/3,2/3])
        self.assertIsNone(self.cli()['measurements'][V]['missing_data_bounds'])

    def test_A05_scope(self):
        self.approve()
        original = self.report()
        for scoped in (True, False):
            self.write(1, creator_account_id=str(scoped), creator_user_id=str(scoped), account_scoped=scoped)
            self.assertEqual(self.report(), original)
            self.assertEqual(self.cli(script=SCAN)['coverage']['eligible_threads'], 1)
        shutil.copy(self.root, self.logs/'rollout-neutral.jsonl')
        self.write(1)
        self.assertEqual(self.report()['measurements'], original['measurements'])
        self.write(2, cwd='/elsewhere')
        self.write(3, cwd=None)
        self.write(4)
        self.write(5, parent_thread_id=key(4))
        self.write(6, source={'subagent': {'thread_spawn': {'parent_thread_id': key(5)}}})
        self.write(7, thread_source='subagent')
        self.write(8, parent_thread_id=key(98))
        self.write(9, json.dumps(dict(type='turn_context', payload={'cwd':'/other'})))
        self.write(10)
        self.write(11)
        self.write(99)
        self.write(12, 'broken')
        self.write(13).rename(self.home/'foreign')
        (self.logs/'rollout-link.jsonl').symlink_to(self.home/'foreign')
        shutil.copy(self.root, self.logs/'rollout-copy.jsonl')
        mapping = json.loads(self.mapping.read_text())
        mapping[key(11)] = key(10)
        self.mapping.write_text(json.dumps(mapping))
        self.assertEqual(self.report('--exclude',key(4))['measurements'], original['measurements'])
        self.env['CODEX_THREAD_ID'] = key(4)
        self.assertEqual(self.report()['measurements'], original['measurements'])
        scan = self.cli(script=SCAN)
        self.assertEqual(scan['coverage']['excluded_family_files'], 3)
        self.assertEqual(scan['coverage']['unresolved_lineage'], 2)
        link = self.home/'linked'
        link.symlink_to(self.logs)
        self.cli('--logs', link, fail=True)
        self.write(1, PAIR*2)
        self.assertEqual(self.report()['measurements'][V]['N'], 0)

    def test_A06_privacy(self):
        from monitor import open_snapshot, stamp
        snapshot = stamp(self.root.lstat())
        with self.assertRaises(ValueError):
            with open_snapshot(self.root, snapshot):
                self.write(1, PAIR*2)
        marker = self.home/'executed'
        payload = dict(type='function_call', name='SECRET', arguments=f'touch {marker}')
        self.write(1, PAIR+json.dumps(dict(type='response_item', payload=payload)))
        self.approve()
        self.assertEqual(self.report()['measurements'][V]['N'], 1)
        self.config['monitors'][V]['code'] = f'touch {marker}'
        self.approve(fail=True)
        self.config['monitors'][V].pop('code')
        self.config['monitors']['unsafe@1.0.0'] = dict(event='SECRET', minimum=1, active=True)
        self.approve(fail=True)
        self.assertFalse(marker.exists())
        state, = (self.home/'.ee-casd').glob('*/state.json')
        self.assertNotIn('SECRET', state.read_text())
        self.assertEqual(state.stat().st_mode & 0o777, 0o600)
        fd = os.open(state.parent, os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.cli(fail=True)
        finally:
            os.close(fd)
        state.write_text('{')
        self.approve(fail=True)

    def test_A07_approval(self):
        self.cli(fail=True)
        self.config['monitors'][V]['active'] = False
        self.approve()
        self.assertFalse(self.report()['measurements'])
        for flag in ('--trial', '--apply', '--activate'):
            self.cli(flag, fail=True)
        self.assertFalse(list(self.project.iterdir()))
        self.assertTrue(self.cli(script=SCAN)['threads'])

    def test_A09_ledger(self):
        entry = dict(id=key(1), change='a'*64, origin=V, before='unknown', after='unknown',
                     conditions='project-roots', prediction='decrease', method='descriptive-pre-post',
                     observations=[[1,1,0],[1,1,0]], confound='unknown', status='rejected',
                     warrant='unchanged', review='scope-or-version-change', trial_approved=False,
                     application_approved=False)
        self.config['interventions'].append(entry)
        self.approve()
        self.config['interventions'].append(dict(entry, status='inconclusive', warrant=None,
                                                 observations=[None,None]))
        self.approve()
        self.assertEqual(self.cli('--show-config'), self.config)
        self.config['interventions'].append(dict(entry, status='supported'))
        self.approve(fail=True)
        self.config['interventions'][-1] = dict(entry, status='supported', warrant='decrease',
                                                observations=[[1,0,1],[0,1,1]])
        self.approve(fail=True)
        self.config['interventions'][-1]['observations'] = [[2,0,0],[0,1,1]]
        self.approve()
        self.assertEqual(self.cli('--show-config'), self.config)
        self.config['interventions'].clear()
        self.approve(fail=True)

    def test_A10_report(self):
        self.approve()
        self.write(1, PAIR*2)
        report = self.report()
        row = report['measurements'][V]
        self.assertEqual((row['event'], row['minimum']), ('event_msg.task_started', 2))
        self.assertEqual((row['N'], row['missing_data_bounds']), (1, [1,1]))
        self.assertEqual(row['members'][key(1)]['thread'], key(1))
        self.assertEqual(report['measurements'][V]['members'][key(1)]['observation'], 'match')
        self.assertNotRegex(json.dumps(report), 'success|friction|causal')


if __name__ == '__main__':
    unittest.main()
