"""Tests for save_gui.py: no phone, no game data. Run: py -3.10 -I test_save_gui.py"""
import json, shutil, socket, sys, tempfile, threading, unittest, urllib.error, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import save_gui as gui  # noqa: E402
import save_edit as se  # noqa: E402

SAVE = {'players': {'a1': {'name': 'Test', 'level': 3, 'money': [{'id': 2, 'count': 50}]}}, 'updatedAt': 'x'}


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class Base(unittest.TestCase):
    names_content = None  # None: no names file

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        names = root / 'names.json'
        if cls.names_content is not None:
            names.write_text(json.dumps(cls.names_content), encoding='utf8')
        app = gui.App('adb-that-does-not-exist', None, root / 'saves', names)
        cls.port = free_port()
        cls.server = ThreadingHTTPServer(('127.0.0.1', cls.port), gui.make_handler(app, cls.port))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def call(self, path, body=None):
        req = urllib.request.Request('http://127.0.0.1:%d%s' % (self.port, path))
        if body is not None:
            req.data = json.dumps(body).encode('utf8')
            req.add_header('X-TH-GUI', '1')
            req.add_header('Content-Type', 'application/json')
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def jcall(self, path, body=None):
        code, data, _ = self.call(path, body)
        return code, json.loads(data)


class WithoutNames(Base):
    def test_main_page(self):
        code, data, _ = self.call('/')
        self.assertEqual(code, 200)
        self.assertIn(b'Twin Horizons', data)

    def test_no_phone_does_not_crash(self):
        code, j = self.jcall('/api/phone')
        self.assertEqual(code, 200)
        self.assertFalse(j['connected'])
        self.assertIn('error', j)

    def test_add_download_round_trip(self):
        text = json.dumps(SAVE)
        code, j = self.jcall('/api/upload', {'filename': 'my save.json', 'label': 'mine', 'content': text})
        self.assertEqual(code, 200)
        rows = self.jcall('/api/backups')[1]
        self.assertIn(j['name'], [r['name'] for r in rows])
        self.assertTrue(rows[0]['headline'].startswith('Lv 3'))
        code, data, headers = self.call('/api/download?name=' + j['name'])
        self.assertEqual(code, 200)
        self.assertEqual(data, text.encode('utf8'))
        self.assertIn('attachment', headers['Content-Disposition'])
        folder = Path(self.tmp.name) / 'saves' / j['name']
        self.assertTrue((folder / 'state.json').is_file() and (folder / 'info.json').is_file())
        self.assertEqual(self.jcall('/api/backup/summary?name=' + j['name'])[0], 200)

    def test_refuses_non_json(self):
        for content in ('not json at all', '[1, 2]', '"text"'):
            code, j = self.jcall('/api/upload', {'filename': 'x.json', 'content': content})
            self.assertEqual(code, 400, content)
            self.assertIn('error', j)

    def test_missing_names_does_not_crash(self):
        name = self.jcall('/api/upload', {'filename': 'e.json', 'content': json.dumps(SAVE)})[1]['name']
        self.assertFalse(self.jcall('/api/info')[1]['names'])
        code, j = self.jcall('/api/edit/load?name=' + name)
        self.assertEqual(code, 500)
        self.assertTrue(j['error'].startswith('NAMES:'))
        self.assertIn('PC pack', j['error'])
        self.assertEqual(self.jcall('/api/backup/summary?name=' + name)[0], 200)

    def test_post_needs_header(self):
        req = urllib.request.Request('http://127.0.0.1:%d/api/upload' % self.port, data=b'{}')
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=20)
        self.assertEqual(cm.exception.code, 403)

    def test_cross_site_fetch_refused(self):
        for site, code in (('cross-site', 403), ('same-site', 403), ('same-origin', 200), ('none', 200)):
            req = urllib.request.Request('http://127.0.0.1:%d/api/info' % self.port, headers={'Sec-Fetch-Site': site})
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    got = r.status
            except urllib.error.HTTPError as e:
                got = e.code
            self.assertEqual(got, code, site)


class BackupCache(unittest.TestCase):
    def test_cache_and_find(self):
        with tempfile.TemporaryDirectory() as d:
            store = Path(d) / 'saves'
            for n in ('a', 'b'):
                (store / n).mkdir(parents=True)
                (store / n / 'state.json').write_text(json.dumps(SAVE), encoding='utf8')
            (store / 'b' / 'info.json').write_text(json.dumps({'label': 'lb', 'when': 'w'}), encoding='utf8')
            app = gui.App('adb-that-does-not-exist', None, store, None)
            calls, real = [], gui.st.sha
            gui.st.sha = lambda body: calls.append(1) or real(body)
            try:
                first = app.backups()
                n = len(calls)
                self.assertEqual(n, 2)
                self.assertEqual(app.backups(), first)
                self.assertEqual(len(calls), n)                      # second listing: no read, no hash
                self.assertEqual([r['name'] for r in first], ['b', 'a'])
                self.assertEqual(first[0]['label'], 'lb')
                (store / 'a' / 'state.json').write_text(json.dumps(SAVE) + ' ', encoding='utf8')
                self.assertEqual(app.backups()[1]['bytes'], first[1]['bytes'] + 1)   # changed file: read again
                self.assertEqual(len(calls), n + 1)
                found = app.find('b')
                self.assertEqual(set(found), {'name', 'bytes', 'sha256', 'label', 'path'})
                self.assertEqual(found['sha256'], real((store / 'b' / 'state.json').read_bytes()))
                self.assertEqual(found['path'], store / 'b' / 'state.json')
                for bad in ('..', '.', 'x', '../saves/b', 'a/b', '', 'b\\..\\a'):
                    with self.assertRaises(gui.Failure, msg=bad):
                        app.find(bad)
                (store / 'b - Copy').mkdir()                                     # a copy made by hand in Explorer
                (store / 'b - Copy' / 'state.json').write_text(json.dumps(SAVE), encoding='utf8')
                self.assertIn('b - Copy', [r['name'] for r in app.backups()])
                self.assertEqual(app.find('b - Copy')['name'], 'b - Copy')       # listed, so it opens too
                shutil.rmtree(store / 'b - Copy')
                (store / 'a' / 'state.json').unlink()
                self.assertEqual([r['name'] for r in app.backups()], ['b'])      # a gone: dropped
                self.assertEqual(list(app._meta), ['b'])
            finally:
                gui.st.sha = real


NAMES = {'girls': {'names': {'1': {'name': 'G'}}, 'linkGirlIds': [], 'maxLevel': 10, 'maxMood': 100, 'linkGirlMaxLevel': 10},
         'playerLevel': {'maxLevel': 10, 'expToNext': {}},
         'cards': {'cardSkillMaxLevel': 5, 'maxBreakLevel': 4,
                   'templates': {k: {'name': 'C' + k, 'girl': 'G', 'girlId': 1, 'rarity': 3, 'maxLevelByBreak': [40, 50, 60, 70]}
                                 for k in ('1-1-1-1', '1-1-2-1', '1-1-3-1')}},
         'money': {}, 'costumes': {}, 'stages': {'stageInfo': {}}}


def card_save():
    row = {'guid': 5, 'genre': 1, 'detail': 1, 'particular': 1, 'templateLevel': 1, 'enhanceLevel': 1, 'breakLevel': 0,
           'cardSkillLevels': [1, 1, 1, 1]}
    return {'players': {'a1': {'name': 'T', 'level': 1, 'inventory': [row], 'girls': [{'girlId': 1, 'level': 1}]}}}


class EditValidation(unittest.TestCase):
    def test_bool_is_not_a_number(self):
        for v in (True, False):
            with self.assertRaises(se.EditError):
                se.as_int(v, 0, 5, 'x')
        self.assertEqual(se.as_int(3, 0, 5, 'x'), 3)
        with self.assertRaises(se.EditError):
            se.apply(card_save(), {'player': {'level': True}}, NAMES)

    def test_skills_need_a_full_list(self):
        for bad in ([2, 2], [2] * 5, 'abcd', 3):
            with self.assertRaises(se.EditError, msg=repr(bad)):
                se.apply(card_save(), {'cards': {'5': {'skills': bad}}}, NAMES)
        state, _ = se.apply(card_save(), {'cards': {'5': {'skills': [2, 3, 4, 5]}}}, NAMES)
        self.assertEqual(state['players']['a1']['inventory'][0]['cardSkillLevels'], [2, 3, 4, 5])

    def test_add_cards_duplicates_and_owned(self):
        for keys in (['1-1-2-1', '1-1-2-1'], ['1-1-1-1']):
            with self.assertRaises(se.EditError, msg=repr(keys)):
                se.apply(card_save(), {'addCards': keys}, NAMES)
        state, _ = se.apply(card_save(), {'addCards': ['1-1-2-1', '1-1-3-1']}, NAMES)
        inv = state['players']['a1']['inventory']
        self.assertEqual([i['guid'] for i in inv], [5, 6, 7])
        self.assertEqual(state['players']['a1']['nextItemGuid'], 8)


class WithNames(Base):
    names_content = {'tiny': True}

    def test_names_found_and_bad_names_do_not_crash(self):
        self.assertTrue(self.jcall('/api/info')[1]['names'])
        name = self.jcall('/api/upload', {'filename': 'e.json', 'content': json.dumps(SAVE)})[1]['name']
        code, j = self.jcall('/api/edit/load?name=' + name)
        self.assertIn(code, (200, 500))
        self.assertIn('error' if code == 500 else 'model', j)


if __name__ == '__main__':
    unittest.main()
