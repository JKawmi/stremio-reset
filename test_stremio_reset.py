"""Offline tests: every request is faked, so no account is touched."""
import builtins
import copy
import json
import os
import tempfile
import unittest
from unittest import mock

import stremio_reset as r

# Two specials, then three released episodes and one unreleased.
VIDEOS = [{'id': f's:1:{n}', 'season': 1, 'episode': n, 'released': '2020' if n < 4 else '2999'} for n in range(1, 5)]
VIDEOS += [{'id': f's:0:{n}', 'season': 0, 'episode': n, 'released': '2020'} for n in (1, 2)]
ALL = {(1, 1), (1, 2), (1, 3)}


def item(name, kind='series', seen=None, times=1, offset=0, removed=False):
    return {'_id': name, 'name': name, 'type': kind, 'removed': removed, 'temp': False, '_mtime': 'x',
            'state': {'timesWatched': times, 'timeOffset': offset, 'duration': 9, 'noNotif': True, 'watched': r.encode(seen, VIDEOS) if seen else None}}


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.puts, self.out, self.simkl = 0, [], None
        self.info = {}
        self.load(*(item(f'tt{i}', 'movie', times=i % 3, offset=5 if i % 5 == 0 else 0, removed=i % 7 == 0) for i in range(1, 131)))
        for p in (mock.patch.object(r, 'DIR', tmp.name), mock.patch.object(r, 'call', self.call),
                  mock.patch.object(r, 'simkl_shows', lambda: self.simkl), mock.patch.object(r, 'show_info', lambda i: self.info.get(i)),
                  mock.patch.object(r.getpass, 'getpass', lambda _: 'key'),
                  mock.patch.object(builtins, 'print', lambda *a: self.out.append(' '.join(map(str, a))))):
            p.start()
            self.addCleanup(p.stop)

    def load(self, *items):
        self.db = {i['_id']: i for i in items}
        self.orig = copy.deepcopy(self.db)

    def call(self, name, body):
        if name == 'datastoreGet':
            return copy.deepcopy(list(self.db.values()))
        self.assertEqual(name, 'datastorePut')
        self.assertLessEqual(len(body['changes']), 50)
        self.puts += 1
        self.db.update({c['_id']: copy.deepcopy(c) for c in body['changes']})
        return {'success': True}

    def run_cmd(self, *args, answer=''):
        with mock.patch.object(builtins, 'input', lambda _: answer):
            r.main(list(args))

    def assert_undone(self):
        strip = lambda d: {k: {**v, '_mtime': 0} for k, v in d.items()}
        self.assertEqual(strip(self.db), strip(self.orig))

    def shows(self):
        self.info = {k: {'status': 'Ended', 'videos': VIDEOS} for k in ('done', 'partial', 'shifted', 'renumbered', 'nomark')}
        self.info['running'] = {'status': 'Continuing', 'videos': VIDEOS}
        self.load(item('done', seen=ALL), item('running', seen=ALL), item('partial', seen={(1, 1)}), item('nomark'), item('offline', seen=ALL),
                  item('shifted', seen={(0, 1), (0, 2), (1, 1)}), item('renumbered', seen={(1, 1)}),
                  item('seen', 'movie'), item('halfway', 'movie', offset=5), item('later', 'movie', times=0),
                  item('gone', 'movie', removed=True), item('channel', 'tv'))

    def test_check_and_wrong_confirmation_change_nothing(self):
        self.run_cmd('check')
        for cmd in ('clean', 'reset', 'empty-library'):
            with self.assertRaises(SystemExit):
                self.run_cmd(cmd, answer='no')
        self.assertEqual((self.db, self.puts, os.listdir(r.DIR)), (self.orig, 0, []))

    def test_reset_and_undo(self):
        self.run_cmd('reset', answer='reset')
        self.assertFalse(any(map(r.dirty, self.db.values())))
        for k, v in self.db.items():
            self.assertEqual((v['removed'], v['state']['duration'], v['state']['noNotif']), (self.orig[k]['removed'], 9, True))
        self.run_cmd('undo', answer='undo')
        self.assertEqual({k: v['state'] for k, v in self.db.items()}, {k: v['state'] for k, v in self.orig.items()})

    def test_empty_library_and_undo(self):
        self.run_cmd('empty-library', answer='empty')
        self.assertTrue(all(v['removed'] and v['state'] == self.orig[k]['state'] for k, v in self.db.items()))
        self.run_cmd('undo', answer='undo')
        self.assert_undone()

    def test_clean_without_simkl(self):
        self.shows()
        self.run_cmd('clean', answer='clean')
        self.assertEqual({k for k, v in self.db.items() if v['removed']}, {'done', 'seen', 'gone'})
        self.assertTrue(all(v['state'] == self.orig[k]['state'] for k, v in self.db.items()))

    def test_clean_corrects_first_then_removes_and_undo(self):
        self.shows()
        self.simkl = {'shifted': ('shifted', ALL), 'renumbered': ('renumbered', {(1, 1), (1, 9)}), 'done': ('done', {(1, 1)}),
                      'nomark': ('nomark', {(1, 2)}), 'offline': ('offline', {(1, 1)}), 'missing': ('missing', ALL)}
        self.run_cmd('clean', answer='clean')
        # 'shifted' is only finished after its correction, and 'done' no longer is.
        self.assertEqual({k for k, v in self.db.items() if v['removed']}, {'shifted', 'seen', 'gone'})
        seen = {k: r.decode(v['state']['watched'], VIDEOS) for k, v in self.db.items()}
        self.assertEqual((seen['shifted'], seen['done'], seen['nomark']), (ALL, {(1, 1)}, {(1, 2)}))
        for k in ('renumbered', 'offline', 'partial', 'running', 'later'):
            self.assertEqual(self.db[k], self.orig[k])
        self.assertIn('Checked: everything is as expected.', self.out)
        self.run_cmd('clean')
        self.assertIn('Already clean.', self.out)
        self.run_cmd('undo', answer='undo')
        self.assert_undone()
        self.run_cmd('undo')
        self.assertIn('Nothing to undo', self.out[-1])

    def test_undo_version_1_backups(self):
        for kind, broken in (('stremio', lambda i: {**i, 'state': {**i['state'], **r.CLEAR}}), ('library', r.out_of_library)):
            path = f'{r.DIR}/{kind}-20200101-000000-000000.json'
            with open(path, 'w') as f:
                json.dump(list(self.orig.values()), f)
            self.db = {k: broken(v) for k, v in copy.deepcopy(self.orig).items()}
            self.run_cmd('undo', path, answer='undo')
            self.assertEqual([(v['removed'], v['state'].get('timesWatched')) for v in self.db.values()],
                             [(v['removed'], v['state']['timesWatched']) for v in self.orig.values()])

    def test_failed_write_is_reported(self):
        with mock.patch.object(r, 'put', lambda *_: None):
            self.run_cmd('reset', answer='reset')
        self.assertIn('NOT as expected', self.out[-1])


if __name__ == '__main__':
    unittest.main()
