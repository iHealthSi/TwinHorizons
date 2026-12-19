"""Tests of game_audio.AudioIndex and game_audio.decode with temporary folders and stand-in tools (no game files,
no vgmstream, no ffmpeg needed).

Run: python -I test_game_audio_files.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import game_audio as ga  # noqa: E402

FAKE_VGM = r'''
import os, sys
a = sys.argv[1:]
out, inp = a[a.index("-o") + 1], a[-1]
data = open(inp, "rb").read()
open(out, "wb").write(b"WAV:" + os.path.splitext(inp)[1].encode() + b":" + data)
open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "vgm-out.txt"), "w").write(out)
'''
FAKE_FF = r'''
import os, sys
a = sys.argv[1:]
wav, out = a[a.index("-i") + 1], a[-1]
assert a[:2] == ["-y", "-loglevel"], a
assert "libvorbis" in a, a
open(out, "wb").write(b"OGG:" + open(wav, "rb").read())
open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ff-out.txt"), "w").write(out)
'''
FAIL = 'import sys; sys.stderr.write("x" * 600 + "boom"); sys.exit(3)\n'
SILENT = 'import sys; sys.exit(0)\n'


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


class Index(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        aa = os.path.join(self.d, "AutoAudio", "Android")
        write(os.path.join(aa, "New_Music.bnk"), b"loose")
        write(os.path.join(aa, "123.wem"), b"w123")
        write(os.path.join(aa, "English(US)", "456.wem"), b"sub")
        write(os.path.join(aa, "notes.txt"), b"x")
        self.a = os.path.join(self.d, "wwisedata", "a.u")
        self.b = os.path.join(self.d, "wwisedata", "english(us)", "b.u")
        write(self.a, b"")
        write(self.b, b"")
        write(os.path.join(self.d, "wwisedata", "c.txt"), b"")
        self.calls = []
        fake = {
            self.norm(self.a): {"New_Music.bnk": b"bundle", "UI_Music.bnk": b"ui-a", "789.wem": b"w789"},
            self.norm(self.b): {"UI_Music.bnk": b"ui-b", "456.wem": b"w456b"},
        }

        def load(path):
            self.calls.append(self.norm(path))
            return fake[self.norm(path)]

        self.ix = ga.AudioIndex(self.d, load_bundle=load)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def norm(self, p):
        return os.path.normcase(os.path.abspath(p))

    def test_loose_first_without_bundles(self):
        self.assertEqual(self.ix.bank("new_music"), b"loose")
        self.assertEqual(self.ix.wem(123), b"w123")
        self.assertEqual(self.calls, [])

    def test_bundles_once_in_order(self):
        self.assertEqual(self.ix.bank("UI_MUSIC"), b"ui-a")
        self.assertEqual(self.calls, [self.norm(self.a), self.norm(self.b), self.norm(self.a)])   # scan, then the asset
        self.assertEqual(self.ix.wem(456), b"w456b")
        self.assertEqual(self.ix.wem(789), b"w789")
        self.assertIsNone(self.ix.bank("Nope"))
        self.assertIsNone(self.ix.wem(1))
        self.assertEqual(self.calls.count(self.norm(self.a)), 3)   # one scan, then one read per asset taken
        self.assertEqual(self.calls.count(self.norm(self.b)), 2)

    def test_payloads_not_kept_after_scan(self):
        """The scan keeps names and bundle paths only; payload bytes are not held by the index."""
        self.assertIsNone(self.ix.bank("Nope"))
        self.assertEqual(self.ix._cache, {})
        self.assertEqual(sorted(self.ix._where), ["456.wem", "789.wem", "new_music.bnk", "ui_music.bnk"])
        self.assertTrue(all(isinstance(v[0], str) for v in self.ix._where.values()))

    def test_cache_bounded_and_repeat_is_cached(self):
        n = 40
        fake = {"b%d.wem" % i: b"x%d" % i for i in range(n)}
        calls = []

        def load(path):
            calls.append(path)
            return fake

        ix = ga.AudioIndex(self.d, load_bundle=load)
        for i in range(n):
            self.assertEqual(ix.wem("b%d" % i), b"x%d" % i)
        self.assertLessEqual(len(ix._cache), ga.AudioIndex.CACHE_MAX)
        before = len(calls)
        self.assertEqual(ix.wem("b%d" % (n - 1)), b"x%d" % (n - 1))
        self.assertEqual(len(calls), before)

    def test_threads(self):
        out, errs = [], []

        def work():
            try:
                out.append((self.ix.bank("ui_music"), self.ix.wem(789)))
            except Exception as e:
                errs.append(e)

        ts = [threading.Thread(target=work) for _ in range(8)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(errs, [])
        self.assertEqual(out, [(b"ui-a", b"w789")] * 8)

    def test_loose_read_on_demand(self):
        """The loose folder holds ~380 MB: the index keeps names, and reads a file only when it is asked for."""
        self.assertEqual(self.ix.wem(123), b"w123")
        write(os.path.join(self.d, "AutoAudio", "Android", "123.wem"), b"new")
        self.assertEqual(self.ix.wem(123), b"new")

    def test_broken_bundle_skipped(self):
        def load(path):
            self.calls.append(self.norm(path))
            if self.norm(path) == self.norm(self.a):
                raise ValueError("broken")
            return {"UI_Music.bnk": b"ui-b"}
        ix = ga.AudioIndex(self.d, load_bundle=load)
        self.assertEqual(ix.bank("ui_music"), b"ui-b")
        self.assertEqual(len(ix.errors), 1)
        self.assertIsNone(ix.bank("nope"))
        self.assertEqual(self.calls, [self.norm(self.a), self.norm(self.b), self.norm(self.b)])

    def test_missing_folders(self):
        e = tempfile.mkdtemp()
        try:
            ix = ga.AudioIndex(e, load_bundle=lambda p: {})
            self.assertIsNone(ix.bank("x"))
            self.assertIsNone(ix.wem(1))
        finally:
            shutil.rmtree(e, ignore_errors=True)


class Decode(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.tools = {}
        for name, src in (("vgm", FAKE_VGM), ("ff", FAKE_FF), ("fail", FAIL), ("silent", SILENT)):
            p = os.path.join(self.d, name + ".py")
            with open(p, "w", encoding="utf-8") as f:
                f.write(src)
            self.tools[name] = [sys.executable, "-I", p]

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def left(self, base):
        return sorted(e for e in (".wem", ".fsb", ".wav", ".ogg", ".part.wav", ".part.ogg")
                      if os.path.exists(base + e))

    def tool_out(self, name):
        with open(os.path.join(self.d, name)) as f:
            return f.read()

    def test_wav(self):
        base = os.path.join(self.d, "sub", "x")
        out = ga.decode(b"abc", base, self.tools["vgm"])
        self.assertEqual(out, base + ".wav")
        self.assertEqual(open(out, "rb").read(), b"WAV:.wem:abc")
        self.assertEqual(self.left(base), [".wav"])

    def test_ogg_with_ffmpeg(self):
        base = os.path.join(self.d, "x")
        out = ga.decode(b"abc", base, self.tools["vgm"], ffmpeg=self.tools["ff"])
        self.assertEqual(out, base + ".ogg")
        self.assertEqual(open(out, "rb").read(), b"OGG:WAV:.wem:abc")
        self.assertEqual(self.left(base), [".ogg"])

    def test_final_name_only_when_complete(self):
        """A reader serves base.wav or base.ogg as soon as it exists: the tools write other names."""
        base = os.path.join(self.d, "w")
        ga.decode(b"abc", base, self.tools["vgm"], ffmpeg=self.tools["ff"])
        self.assertRegex(self.tool_out("vgm-out.txt"), r"\.part-\d+-\d+-\d+\.wav$")
        self.assertTrue(self.tool_out("vgm-out.txt").startswith(base + ".part-"))
        self.assertRegex(self.tool_out("ff-out.txt"), r"\.part-\d+-\d+-\d+\.ogg$")
        first = self.tool_out("vgm-out.txt")
        ga.decode(b"abc", base, self.tools["vgm"])
        self.assertRegex(self.tool_out("vgm-out.txt"), r"\.part-\d+-\d+-\d+\.wav$")
        self.assertNotEqual(self.tool_out("vgm-out.txt"), first)
        self.assertEqual(self.left(base), [".wav"])
        self.assertEqual([f for f in os.listdir(self.d) if ".part" in f], [])

    def test_timeout(self):
        base = os.path.join(self.d, "to")
        seen = []

        def boom(cmd, **kw):
            seen.append(kw)
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))

        with mock.patch.object(ga.subprocess, "run", boom):
            with self.assertRaises(RuntimeError) as cm:
                ga.decode(b"abc", base, self.tools["vgm"], ffmpeg=self.tools["ff"])
        self.assertIn("60 seconds", str(cm.exception))
        self.assertEqual(seen[0]["timeout"], 60)
        self.assertEqual(self.left(base), [])
        self.assertEqual([f for f in os.listdir(self.d) if ".part" in f], [])

    def test_every_run_has_a_timeout(self):
        base = os.path.join(self.d, "tm")
        real, seen = subprocess.run, []

        def spy(cmd, **kw):
            seen.append(kw.get("timeout"))
            return real(cmd, **kw)

        with mock.patch.object(ga.subprocess, "run", spy):
            ga.decode(b"abc", base, self.tools["vgm"], ffmpeg=self.tools["ff"])
        self.assertEqual(seen, [60, 60])

    def test_other_extension(self):
        base = os.path.join(self.d, "y")
        out = ga.decode(b"fsb", base, self.tools["vgm"], ext=".fsb")
        self.assertEqual(open(out, "rb").read(), b"WAV:.fsb:fsb")
        self.assertEqual(self.left(base), [".wav"])

    def test_vgmstream_fails(self):
        base = os.path.join(self.d, "z")
        with self.assertRaises(RuntimeError) as cm:
            ga.decode(b"abc", base, self.tools["fail"])
        self.assertIn("boom", str(cm.exception))
        self.assertLessEqual(len(str(cm.exception)), 700)
        self.assertEqual(self.left(base), [])

    def test_vgmstream_writes_nothing(self):
        base = os.path.join(self.d, "s")
        with self.assertRaises(RuntimeError):
            ga.decode(b"abc", base, self.tools["silent"])
        self.assertEqual(self.left(base), [])

    def test_ffmpeg_fails(self):
        base = os.path.join(self.d, "f")
        with self.assertRaises(RuntimeError) as cm:
            ga.decode(b"abc", base, self.tools["vgm"], ffmpeg=self.tools["fail"])
        self.assertIn("boom", str(cm.exception))
        self.assertEqual(self.left(base), [])

    def test_stale_output_not_taken(self):
        base = os.path.join(self.d, "old")
        for e in (".ogg", ".wav"):
            write(base + e, b"OLD")
        with self.assertRaises(RuntimeError):
            ga.decode(b"abc", base, self.tools["vgm"], ffmpeg=self.tools["silent"])
        self.assertEqual(self.left(base), [])
        with self.assertRaises(RuntimeError):
            ga.decode(b"abc", base, self.tools["silent"])
        self.assertEqual(self.left(base), [])

    def test_missing_program(self):
        base = os.path.join(self.d, "m")
        with self.assertRaises(RuntimeError):
            ga.decode(b"abc", base, os.path.join(self.d, "no-such-program.exe"))
        self.assertEqual(self.left(base), [])

    def test_bad_input_cleaned(self):
        base = os.path.join(self.d, "str")
        with self.assertRaises(TypeError):
            ga.decode("abc", base, self.tools["vgm"])
        self.assertEqual(self.left(base), [])

    def test_string_command(self):
        exe = os.path.join(self.d, "vgm.cmd" if os.name == "nt" else "vgm.sh")
        with open(exe, "w", encoding="utf-8") as f:
            if os.name == "nt":
                f.write('@"%s" -I "%s" %%*\n' % (sys.executable, os.path.join(self.d, "vgm.py")))
            else:
                f.write('#!/bin/sh\nexec "%s" -I "%s" "$@"\n' % (sys.executable, os.path.join(self.d, "vgm.py")))
        os.chmod(exe, 0o755)
        base = os.path.join(self.d, "t")
        out = ga.decode(b"q", base, exe)
        self.assertEqual(open(out, "rb").read(), b"WAV:.wem:q")


if __name__ == "__main__":
    unittest.main()
