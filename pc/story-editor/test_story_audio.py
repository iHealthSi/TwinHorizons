"""Tests of the story editor's music and sound cues (no game files needed).

Run: python -I test_story_audio.py
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import story_editor as se  # noqa: E402


class NoTexts:
    def key_tokens(self, cmd):
        return []


def steps(script):
    return [st for sec in se.parse_scene(script, {}, NoTexts()) for st in sec["steps"]]


class Cues(unittest.TestCase):
    def test_music_and_sound(self):
        self.assertEqual(steps("play music 5013\nplay sound 2104\n"),
                         [{"t": "bgm", "id": "5013"}, {"t": "sfx", "id": "2104"}])

    def test_stops(self):
        self.assertEqual(steps("set music stop\nsetmusic stop\nset sound stop rain 1\nplay music stop\n"),
                         [{"t": "bgm", "id": ""}, {"t": "bgm", "id": ""}, {"t": "sfx", "id": ""}, {"t": "bgm", "id": ""}])

    def test_voices_skipped(self):
        self.assertEqual(steps("play live2dvoice a 12\nplay voice 7\n"), [])

    def test_set_music_without_stop_is_not_a_cue(self):
        self.assertEqual(steps("set music volume 0.5\n"), [])


class ClassicCues(unittest.TestCase):
    def test_prefab(self):
        st = se.classic_audio_step({"t": "note", "x": "music Prefab/Music/Story_ThinkSuspense_602_sound.prefab"})
        self.assertEqual(st, {"t": "bgm", "id": "classic:prefab/music/story_thinksuspense_602_sound",
                              "label": "Prefab/Music/Story_ThinkSuspense_602_sound.prefab"})
        self.assertTrue(se.AUDIO_KEY.match(st["id"]))

    def test_silence(self):
        self.assertEqual(se.classic_audio_step({"t": "note", "x": "music -1"}), {"t": "bgm", "id": ""})

    def test_other_notes_kept(self):
        st = {"t": "note", "x": "video intro"}
        self.assertIs(se.classic_audio_step(st), st)


class Keys(unittest.TestCase):
    def test_key_pattern(self):
        for ok in ("1", "123456789", "classic:prefab/music/a_b", "classic:prefab/other/event/rain"):
            self.assertTrue(se.AUDIO_KEY.match(ok), ok)
        for bad in ("", "1234567890", "classic:../x", "classic:prefab/Music/A", "classic:prefab/a.b", "x1", "1 2"):
            self.assertFalse(se.AUDIO_KEY.match(bad), bad)

    def test_cache_names(self):
        self.assertEqual(os.path.basename(se.audio_base("5013", True)), "m5013")
        self.assertEqual(os.path.basename(se.audio_base("5013", False)), "s5013")
        self.assertEqual(os.path.basename(se.audio_base("classic:prefab/music/x", True)), "classic-prefab~music~x")
        self.assertEqual(os.path.dirname(se.audio_base("classic:prefab/music/x", True)), se.AUDIO_DIR)

    def test_bad_key_refused(self):
        with self.assertRaises(LookupError):
            se.AudioLibrary().file("../../x", True)


class Tools(unittest.TestCase):
    def setUp(self):
        self.saved = dict(se.CFG)

    def tearDown(self):
        se.CFG.clear()
        se.CFG.update(self.saved)

    def test_flags_win(self):
        se.CFG.update(vgmstream="C:/v/vgmstream-cli.exe", ffmpeg="C:/f/ffmpeg.exe")
        self.assertEqual(se.audio_tools(), ("C:/v/vgmstream-cli.exe", "C:/f/ffmpeg.exe"))

    def test_ffmpeg_off(self):
        se.CFG.update(vgmstream="v", ffmpeg="off")
        self.assertEqual(se.audio_tools(), ("v", None))

    def test_missing_tool_reported(self):
        with tempfile.TemporaryDirectory() as d:
            saved_work, saved_which = se.WORK, se.shutil.which
            se.WORK, se.shutil.which = d, lambda name: None
            try:
                se.CFG.update(vgmstream=None, ffmpeg=None)
                self.assertEqual(se.audio_tools(), (None, None))
                st = se.audio_status()
                self.assertFalse(st["ok"])
                self.assertIn("start.py", st["why"])
            finally:
                se.WORK, se.shutil.which = saved_work, saved_which


if __name__ == "__main__":
    unittest.main()
