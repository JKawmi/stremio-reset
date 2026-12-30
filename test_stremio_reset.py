"""Offline tests: every Stremio request is faked, so no account is touched."""
import builtins, copy, tempfile, unittest
from unittest import mock
import stremio_reset as r


def item(i):
    state = {'lastWatched': None, 'timeWatched': 0, 'timeOffset': 5 if i % 5 == 0 else 0, 'overallTimeWatched': 0,
             'timesWatched': i % 3, 'flaggedWatched': 0, 'duration': 9, 'video_id': None,
             'watched': 'a:1:b' if i % 3 else None, 'noNotif': True}
    return {'_id': f'tt{i}', 'name': f'n{i}', 'type': 'series', 'removed': i % 7 == 0, 'temp': False, '_mtime': 'x', 'state': state}


class ResetTests(unittest.TestCase):
    def setUp(self):
        self.db = {f'tt{i}': item(i) for i in range(1, 131)}
        self.orig = copy.deepcopy(self.db)
        self.puts = 0
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.object(r, 'DIR', tmp.name), mock.patch.object(r, 'call', self.call),
                  mock.patch.object(r.getpass, 'getpass', lambda _: 'key'), mock.patch.object(builtins, 'print')):
            p.start()
            self.addCleanup(p.stop)

    def call(self, name, body):
        if name == 'datastoreGet':
            return copy.deepcopy(list(self.db.values()))
        self.assertEqual(name, 'datastorePut')
        self.assertLessEqual(len(body['changes']), 50)
        self.puts += 1
        self.db.update({c['_id']: copy.deepcopy(c) for c in body['changes']})
        return {'success': True}

    def run_cmd(self, cmd, answer=''):
        with mock.patch.object(builtins, 'input', lambda _: answer):
            r.main(cmd)

    def same(self):
        strip = lambda d: {k: {**v, '_mtime': 0} for k, v in d.items()}
        return strip(self.db) == strip(self.orig)

    def test_check_changes_nothing(self):
        self.run_cmd('check')
        self.assertEqual((self.db, self.puts), (self.orig, 0))

    def test_wrong_confirmation_changes_nothing(self):
        for cmd in ('reset', 'empty-library'):
            with self.assertRaises(SystemExit):
                self.run_cmd(cmd, 'no')
        self.assertEqual((self.db, self.puts), (self.orig, 0))

    def test_reset_and_restore(self):
        self.run_cmd('reset', 'reset')
        self.assertFalse(any(map(r.dirty, self.db.values())))
        for k, v in self.db.items():
            self.assertEqual((v['removed'], v['state']['duration'], v['state']['noNotif']), (self.orig[k]['removed'], 9, True))
        self.run_cmd('restore', 'restore')
        self.assertTrue(self.same())

    def test_empty_and_restore_library(self):
        self.run_cmd('empty-library', 'empty')
        self.assertTrue(all(v['removed'] for v in self.db.values()))
        self.assertTrue(all(v['state'] == self.orig[k]['state'] for k, v in self.db.items()))
        self.run_cmd('restore-library', 'restore')
        self.assertTrue(self.same())


if __name__ == '__main__':
    unittest.main()
