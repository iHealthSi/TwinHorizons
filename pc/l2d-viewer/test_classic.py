"""Tests of classic.py with made-up tables and bytes (no game file): python test_classic.py"""
import argparse
import io
import json
import lzma
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import catalog  # noqa: E402
import classic  # noqa: E402

BAND = "[1,15]"


def wrapped(data):
    filt = [{"id": lzma.FILTER_LZMA1, "dict_size": 1 << 20, "lc": 3, "lp": 0, "pb": 2}]
    return bytes([3 + 9 * (0 + 5 * 2)]) + struct.pack("<IQ", 1 << 20, len(data)) + lzma.compress(data, lzma.FORMAT_RAW, filters=filt)


def tables():
    def act(action, region, loop):
        return {"name": "anna", "action": action, "region": region, BAND: loop, "[16,25]": "other"}
    return {"actions": [act("ui_main_loop", "", "idle"), act("touch_face", "D_PSD.face", "face"),
                        act("ui_coffee_touch_head", "[0, 100, 0, 50]", "head"), act("touch_head", "[10, 90, 5, 40]", "head"),
                        act("touch_other", "[0, 9, 0, 9]", "head"), act("touch_nose", "D_PSD.nose", "missing")],
            "loops": [{"key": "idle", "action1": "Mstand", "action2": "Lpool", "action3": "Mgone"},
                      {"key": "Lpool", "action1": "Ma,300", "action2": "Mb,700"},
                      {"key": "face", "action1": "Ma"}, {"key": "head", "action1": "Mb,2", "action4": "Ma,1"}]}


REP = {"canvas": [100, 200], "stand": "Mstand", "clips": {"Mstand": {}, "Ma": {}, "Mb": {}}}


class Keys(unittest.TestCase):
    def test_keys(self):
        self.assertTrue(classic.is_key("classic/anna") and catalog.valid_key("classic/anna"))
        for bad in ("classic/", "classic/../x", "classic/Anna", "classic/anna/x", "girl01/l2d01", None):
            self.assertFalse(classic.is_key(bad), bad)
        self.assertEqual(classic.plain("..\\a/b/../m?x.moc"), "m_x.moc")
        self.assertEqual(classic.plain(".."), "file")


class Bundles(unittest.TestCase):
    def test_unwrap(self):
        data = b"UnityFS" + bytes(range(256)) * 9
        self.assertEqual(classic.unwrap(wrapped(data)), data)
        self.assertEqual(classic.unwrap(data), data)
        for bad in (b"", b"\xff" * 40, wrapped(data)[:60]):
            with self.assertRaises((ValueError, lzma.LZMAError)):
                classic.unwrap(bad)

    def test_motion_seconds(self):
        raw = b"# Live2D Animator Motion Data\r\n$fps=30\r\n\r\n$fadein=0\r\nPARAM_A=0,1,2,\r\nPARAM_B=" + b",".join([b"1"] * 60) + b"\r\n"
        self.assertEqual(classic.motion_seconds(raw), 2.0)


class Behaviour(unittest.TestCase):
    def setUp(self):
        self.b = classic.behaviour("anna", REP, tables())

    def test_idle(self):
        self.assertEqual(self.b["idle"], [[{"clip": "Mstand", "weight": 1}], [{"clip": "Ma", "weight": 300}, {"clip": "Mb", "weight": 700}]])
        self.assertEqual(classic.behaviour("nobody", REP, tables())["idle"], [[{"clip": "Mstand", "weight": 1}]])
        self.assertEqual(classic.behaviour("nobody", REP, {"actions": [], "loops": []})["actions"], [])

    def test_touches(self):
        # only the known zones, the big zone of the other screen last; canvas y goes up here
        self.assertEqual([a["action"] for a in self.b["actions"]], ["touch_face", "touch_head", "ui_coffee_touch_head"])
        self.assertEqual(self.b["actions"][0]["region"], {"drawable": "D_PSD.face"})
        self.assertEqual(self.b["actions"][1]["region"], [10, 90, 160, 195])
        self.assertEqual(self.b["clipInfo"], {"Ma": {"dontBreak": True}, "Mb": {"dontBreak": True}})


class Source(unittest.TestCase):
    def test_no_apk(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.pop("TH_CLASSIC", None)
            try:
                a = argparse.Namespace(classic=None, game=d, cache=d)
                self.assertEqual((classic.find_apk(a), classic.keys(a), classic.catalog_rows(a)), ("", [], []))
                os.makedirs(os.path.join(d, "extra", "classic"))
                apk = os.path.join(d, "extra", "classic", "old.apk")
                with open(apk, "wb") as f:
                    f.write(b"no zip")
                self.assertEqual(classic.find_apk(a), apk)
                self.assertEqual(classic.catalog_rows(a), [])        # a broken APK leaves the rest of the list alone
            finally:
                if old is not None:
                    os.environ["TH_CLASSIC"] = old

    def test_clip_file_names(self):
        with tempfile.TemporaryDirectory() as d:
            m = os.path.join(d, "models", "classic", "anna")
            os.makedirs(m)
            with io.open(os.path.join(m, "extract.json"), "w") as f:
                json.dump({"clips": {}}, f)
            a = argparse.Namespace(classic=None, game=None, cache=d)
            for rel in ("clips/../../x.bin", "clips/a.bin", "extract.json", "clips/7.bin"):
                classic.ensure_clip(a, "classic/anna", rel)            # none of them names a clip: nothing is baked
            self.assertEqual(os.listdir(m), ["extract.json"])

    def test_list_section(self):
        with tempfile.TemporaryDirectory() as d:
            row = {"key": "classic/anna", "girl": "classic", "suit": "anna", "name": "Anna", "kind": "Classic model"}
            cat = catalog.build([d], d, d, [row])
            self.assertEqual([(g["girl"], g["section"], g["count"]) for g in cat["girls"] if g["girl"] == "classic"], [("classic", "classic", 1)])


if __name__ == "__main__":
    unittest.main()
