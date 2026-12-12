"""Tests for save_gui.py: no phone, no game data. Run: py -3.10 -I test_save_gui.py"""
import json, socket, sys, tempfile, threading, unittest, urllib.error, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import save_gui as gui  # noqa: E402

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
