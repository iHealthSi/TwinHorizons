"""Tests of start.py's vgmstream download (no network: the download is a stand-in).

Run: python -I test_start.py
"""
import builtins
import hashlib
import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import start  # noqa: E402


def zip_of(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return b.getvalue()


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Download(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.saved = (start.WORK, start.CONFIG, start.VGM_DIR, dict(start.VGM_ZIPS), start.urllib.request.urlopen,
                      builtins.input, start.vgm_platform, start.shutil.which)
        start.WORK, start.CONFIG, start.VGM_DIR = d, d / "config.json", d / "vendor" / "vgmstream"
        start.vgm_platform = lambda: "linux"
        start.shutil.which = lambda name: None
        builtins.input = lambda prompt="": "y"
        self.urls = []

    def tearDown(self):
        (start.WORK, start.CONFIG, start.VGM_DIR, zips, start.urllib.request.urlopen, builtins.input,
         start.vgm_platform, start.shutil.which) = self.saved
        start.VGM_ZIPS.clear()
        start.VGM_ZIPS.update(zips)
        self.tmp.cleanup()

    def serve(self, raw):
        def urlopen(url, timeout=None):
            self.urls.append(url)
            return Response(raw)
        start.urllib.request.urlopen = urlopen

    def test_pinned_url(self):
        self.serve(b"x")
        start.offer_vgmstream({})
        self.assertEqual(self.urls, ["https://github.com/vgmstream/vgmstream/releases/download/r2168/vgmstream-linux.zip"])

    def test_wrong_hash_writes_nothing(self):
        self.serve(zip_of({"vgmstream-cli": b"bin"}))
        start.offer_vgmstream({})
        self.assertFalse(start.VGM_DIR.exists())

    def test_right_hash_unpacks(self):
        raw = zip_of({"vgmstream-cli": b"bin", "COPYING": b"isc"})
        start.VGM_ZIPS["linux"] = ("vgmstream-linux.zip", hashlib.sha256(raw).hexdigest())
        self.serve(raw)
        start.offer_vgmstream({})
        self.assertEqual((start.VGM_DIR / "vgmstream-cli").read_bytes(), b"bin")
        self.assertTrue(start.vgm_installed())

    def test_zip_slip_refused(self):
        with self.assertRaises(ValueError):
            start.unzip_into(zip_of({"../evil.txt": b"x"}), start.VGM_DIR)
        self.assertFalse((start.WORK / "vendor" / "evil.txt").exists())

    def test_no_and_remembered(self):
        builtins.input = lambda prompt="": "n"
        self.serve(b"x")
        cfg = {}
        start.offer_vgmstream(cfg)
        self.assertEqual(cfg, {"vgmstream": "no"})
        start.offer_vgmstream(cfg)
        self.assertEqual(self.urls, [])

    def test_installed_not_asked(self):
        start.VGM_DIR.mkdir(parents=True)
        (start.VGM_DIR / "vgmstream-cli.exe").write_bytes(b"")
        builtins.input = lambda prompt="": self.fail("asked")
        start.offer_vgmstream({})


class GameFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.saved = (start.WORK, start.CONFIG, builtins.input)
        start.set_work(self.dir / "work")

    def tearDown(self):
        start.set_work(self.saved[0])
        builtins.input = self.saved[2]
        self.tmp.cleanup()

    def make_data(self, folder):
        folder.mkdir(parents=True)
        for name in start.MARKER_FILES:
            (folder / name).write_bytes(b"")

    def test_game_folder_and_data_folder(self):
        self.make_data(self.dir / "game" / "data")
        self.make_data(self.dir / "plain")
        self.assertEqual(start.game_args(self.dir / "game"), ["--game", str((self.dir / "game").resolve())])
        self.assertEqual(start.game_args(self.dir / "plain"), ["--data", str((self.dir / "plain").resolve())])
        self.assertIsNone(start.game_args(self.dir / "nothing"))

    def test_question_accepts_a_game_folder_and_remembers_it(self):
        self.make_data(self.dir / "game" / "data")
        answers = iter(["", str(self.dir / "wrong"), '"%s"' % (self.dir / "game")])
        builtins.input = lambda prompt="": next(answers)
        cfg = {}
        self.assertEqual(start.ask_game_folder(cfg), ["--game", str((self.dir / "game").resolve())])
        self.assertEqual(start.load_config(), cfg)
        self.assertEqual(start.CONFIG, (self.dir / "work" / "config.json").resolve())

    def test_work_folder_holds_everything(self):
        start.set_work(self.dir / "elsewhere")
        for p in (start.VENV, start.CONFIG, start.CORE, start.FRAMEWORK, start.VGM_DIR):
            self.assertIn((self.dir / "elsewhere").resolve(), p.parents)

    def test_option_value(self):
        self.assertEqual(start.option_value(["--work", "a"], "--work"), "a")
        self.assertEqual(start.option_value(["--work=b"], "--work"), "b")
        self.assertIsNone(start.option_value(["--workx", "c"], "--work"))


class Cubism(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (start.WORK, builtins.input, start.urllib.request.urlopen, start.say)
        start.set_work(Path(self.tmp.name) / "work")
        self.said = []
        start.say = self.said.append
        builtins.input = lambda prompt="": self.fail("asked")
        start.urllib.request.urlopen = lambda *a, **k: self.fail("downloaded")

    def tearDown(self):
        start.set_work(self.saved[0])
        builtins.input, start.urllib.request.urlopen, start.say = self.saved[1:]
        self.tmp.cleanup()

    def test_missing_files_are_explained_never_downloaded(self):
        start.explain_cubism()
        text = "\n".join(self.said)
        self.assertIn("https://www.live2d.com/en/sdk/download/web/", text)
        self.assertIn(str(start.CORE), text)
        self.assertIn("licence", text)
        self.assertIn("https://github.com/Live2D/CubismWebFramework", text)

    def test_files_in_place_say_nothing(self):
        start.CORE.parent.mkdir(parents=True)
        start.CORE.write_bytes(b"")
        start.FRAMEWORK.mkdir()
        (start.FRAMEWORK / "a.js").write_bytes(b"")
        start.explain_cubism()
        self.assertEqual(self.said, [])


if __name__ == "__main__":
    unittest.main()
