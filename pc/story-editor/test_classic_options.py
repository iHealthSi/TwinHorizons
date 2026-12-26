"""Tests of the classic client options of the story editor: --classic, the files in its folder, and the game folder.

No real game data is needed. Run: python -I test_classic_options.py
"""
import argparse
import json
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import story_editor as se  # noqa: E402

TEXT = {"units": {"classic.a": {"zh": "你好", "file": "talk/a"}, "classic.b": {"zh": "……", "file": "talk/a", "noTranslate": True},
                  "classic.c": {"zh": "再见", "file": "talk/a", "dev": True}},
        "scenes": {"classic/talk/a": {"keys": ["classic.a", "classic.b"], "sections": [
            {"name": "s", "steps": [{"t": "note", "x": "music Prefab/Music/Story_X_1_sound.prefab"},
                                    {"t": "note", "x": "music -1"},
                                    {"t": "img", "op": "load", "n": "bg", "p": "classic/bg/b1", "full": True},
                                    {"t": "msg", "k": "classic.a"}]}]}},
        "nav": [{"part": "Main story", "title": "Talk", "scenes": [{"id": "classic/talk/a", "label": "a"}]}],
        "apk": {"name": "classic.apk"}}


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def base_data():
    return {"scenes": {"m/1": {"keys": [], "sections": []}}, "texts": {"k": ["x"]}, "source": {}, "nav": {"main": [], "events": [], "unlisted": [], "phone": []}}


class ClassicCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.saved = (se.WORK, dict(se.CFG), dict(se.AUDIO.bad), se.AUDIO_DIR, se.CORE_FILE)
        se.set_work(os.path.join(self.dir, "work"))
        self.folder = os.path.join(self.dir, "classic")

    def tearDown(self):
        se.WORK, se.AUDIO_DIR, se.CORE_FILE = self.saved[0], self.saved[3], self.saved[4]
        se.CFG.clear()
        se.CFG.update(self.saved[1])
        se.AUDIO.bad.clear()
        se.AUDIO.bad.update(self.saved[2])
        self.tmp.cleanup()


class Folder(ClassicCase):
    def test_no_folder_hides_the_tab(self):
        se.configure_classic(None)
        self.assertIsNone(se.CFG["classic"])
        self.assertEqual(se.attach_classic(base_data())["nav"]["classic"], [])
        self.assertNotIn("classic", se.unpack_kinds())

    def test_folder_without_text_hides_the_tab(self):
        os.makedirs(self.folder)
        se.configure_classic(self.folder)
        self.assertIsNone(se.CFG["classic"])
        self.assertIsNone(se.CFG["classic_art"])

    def test_text_alone_is_enough(self):
        write_json(os.path.join(self.folder, "text.json"), TEXT)
        se.configure_classic(self.folder)
        data = se.attach_classic(base_data())
        self.assertEqual(len(data["nav"]["classic"]), 1)
        self.assertEqual(data["texts"]["classic.a"], ["你好"])
        self.assertIn("classic/talk/a", data["scenes"])
        self.assertEqual(data["scenes"]["classic/talk/a"]["kind"], "cutscene")
        self.assertEqual(data["classicApk"], "classic.apk")
        self.assertEqual(se.Store(data).info("classic.a")["tag"], "untranslated")

    def test_english_and_official_english(self):
        write_json(os.path.join(self.folder, "text.json"), TEXT)
        write_json(os.path.join(self.folder, "translation-en.json"), {"items": {"你好": "Hello", "再见": "Bye"}})
        write_json(os.path.join(self.folder, "official-en.json"), {"items": {"再见": "Goodbye"}})
        se.configure_classic(self.folder)
        data = se.attach_classic(base_data())
        store = se.Store(data)
        self.assertEqual((store.info("classic.a")["text"], store.info("classic.a")["tag"]), ("Hello", "machine"))
        self.assertEqual((store.info("classic.c")["text"], store.info("classic.c")["tag"]), ("Goodbye", "original"))
        self.assertEqual(store.info("classic.b")["tag"], "original")          # nothing to translate
        self.assertEqual(store.info("classic.a")["source"], "你好")
        saved = store.save("classic.a", "Hi there")
        self.assertEqual((saved["tag"], saved["edited"]), ("human", True))
        self.assertIn("classic.a", se.Store(se.attach_classic(base_data())).edits)

    def test_stamps_follow_the_files(self):
        write_json(os.path.join(self.folder, "text.json"), TEXT)
        se.configure_classic(self.folder)
        first = se.classic_stamps()
        write_json(os.path.join(self.folder, "translation-en.json"), {"items": {}})
        self.assertNotEqual(se.classic_stamps(), first)

    def test_edits_of_classic_lines_are_counted_apart(self):
        write_json(os.path.join(self.folder, "text.json"), TEXT)
        se.configure_classic(self.folder)
        data = se.attach_classic(base_data())
        data.update(stamps=[], sources=[], official=[])
        store = se.Store(data)
        store.save("classic.a", "Hi")
        store.save("k", "y")
        nav = se.nav_payload(store)
        self.assertEqual((nav["edits"], nav["classicEdits"]), (1, 1))
        self.assertEqual(nav["classicApk"], "classic.apk")

    def test_old_prefix_names_are_renamed(self):
        old = json.loads(json.dumps(TEXT).replace("classic", "abc1"))
        old["scenes"]["abc1/talk/a"]["sections"][0]["steps"].append(
            {"t": "img", "op": "load", "n": "n1", "g1": ["npc1", "smile"]})
        write_json(os.path.join(self.folder, "text.json"), old)
        se.configure_classic(self.folder)
        data = se.attach_classic(base_data())
        self.assertIn("classic.a", data["texts"])
        self.assertIn("classic/talk/a", data["scenes"])
        steps = data["scenes"]["classic/talk/a"]["sections"][0]["steps"]
        self.assertEqual(steps[2]["p"], "classic/bg/b1")
        self.assertEqual(steps[-1]["classic"], ["npc1", "smile"])
        self.assertEqual(data["nav"]["classic"][0]["scenes"][0]["id"], "classic/talk/a")

    def test_attach_replaces_the_earlier_classic_data(self):
        write_json(os.path.join(self.folder, "text.json"), TEXT)
        se.configure_classic(self.folder)
        data = se.attach_classic(base_data())
        se.configure_classic(None)
        data = se.attach_classic(data)
        self.assertNotIn("classic.a", data["texts"])
        self.assertNotIn("classic/talk/a", data["scenes"])
        self.assertIn("k", data["texts"])


class Art(ClassicCase):
    def setUp(self):
        super().setUp()
        write_json(os.path.join(self.folder, "text.json"), TEXT)
        art = os.path.join(self.folder, "art")
        os.makedirs(os.path.join(art, "bg"))
        with open(os.path.join(art, "bg", "b1.jpg"), "wb") as f:
            f.write(b"jpg")
        pose = os.path.join(art, "l2d", "npc1")
        write_json(os.path.join(pose, "info.json"), {"textures": 1})
        write_json(os.path.join(pose, "base.json"), {"canvas": [10, 10], "meshes": {}})
        write_json(os.path.join(pose, "pose", "_default.json"), {"draws": []})
        write_json(os.path.join(pose, "pose", "smile.json"), {"draws": [1]})
        se.configure_classic(self.folder)

    def test_picture(self):
        f, ctype = se.game_image("classic/bg/b1")
        self.assertTrue(f.endswith("b1.jpg"))
        self.assertEqual(ctype, "image/jpeg")
        self.assertIsNone(se.game_image("classic/bg/none"))
        self.assertIsNone(se.classic_file("../text.json"))

    def test_pose_and_default_pose(self):
        self.assertEqual(se.classic_pose("npc1", "smile")["exp"], "smile")
        out = se.classic_pose("npc1", "angry")
        self.assertEqual((out["exp"], out["pose"]), ("", {"draws": []}))
        self.assertIsNone(se.classic_pose("npc2", ""))
        self.assertIsNone(se.classic_pose("../x", ""))

    def test_no_art_folder_gives_nothing(self):
        os.rename(os.path.join(self.folder, "art"), os.path.join(self.folder, "art-gone"))
        self.assertIsNone(se.game_image("classic/bg/b1"))
        self.assertIsNone(se.classic_pose("npc1", ""))


class Audio(ClassicCase):
    def test_music_cue_becomes_a_bgm_step(self):
        st = se.classic_audio_step({"t": "note", "x": "music Prefab/Music/Story_ThinkSuspense_602_sound.prefab"})
        self.assertEqual(st, {"t": "bgm", "id": "classic:prefab/music/story_thinksuspense_602_sound",
                              "label": "Prefab/Music/Story_ThinkSuspense_602_sound.prefab"})
        self.assertTrue(se.AUDIO_KEY.match(st["id"]))
        self.assertEqual(se.classic_audio_step({"t": "note", "x": "music -1"}), {"t": "bgm", "id": ""})
        other = {"t": "note", "x": "hello"}
        self.assertIs(se.classic_audio_step(other), other)

    def test_keys_and_cache_names(self):
        for ok in ("1", "123456789", "classic:prefab/music/a_b", "classic:prefab/other/event/rain"):
            self.assertTrue(se.AUDIO_KEY.match(ok), ok)
        for bad in ("", "classic:../x", "classic:prefab/Music/A", "classic:prefab/a.b", "x1"):
            self.assertFalse(se.AUDIO_KEY.match(bad), bad)
        base = se.audio_base("classic:prefab/music/x", True)
        self.assertEqual(os.path.basename(base), "classic-prefab~music~x")
        self.assertEqual(os.path.dirname(base), se.AUDIO_DIR)

    def test_missing_sound_file_is_a_clear_failure(self):
        write_json(os.path.join(self.folder, "text.json"), TEXT)
        se.configure_classic(self.folder)
        se.CFG["vgmstream"] = os.path.join(self.dir, "vgmstream-cli")
        with self.assertRaises(LookupError) as ctx:
            se.AUDIO.file("classic:prefab/music/none", True)
        self.assertIn("no classic client sound", str(ctx.exception))

    def test_scene_assets_leave_classic_pictures_to_the_art_folder(self):
        write_json(os.path.join(self.folder, "text.json"), TEXT)
        se.configure_classic(self.folder)
        store = se.Store(se.attach_classic(base_data()))
        self.assertEqual(se.scene_assets(store)["pictures"], [])
        self.assertIn(("classic:prefab/music/story_x_1_sound", True), se.scene_assets(store)["audio"])


def game_args(**kw):
    a = dict(game=None, data=None, work=None, lang=None, official=None, source=None, archive=None, stage_calls=None, stage_texts=None,
             classic=None, vgmstream=None, ffmpeg=None, l2d_viewer=None, l2d_cache=None)
    a.update(kw)
    return argparse.Namespace(**a)


class GameFolder(ClassicCase):
    def setUp(self):
        super().setUp()
        self.old_env = {k: os.environ.pop(k, None) for k in ("TH_GAME", "TH_STORY_WORK")}
        self.game = os.path.join(self.dir, "game")
        os.makedirs(os.path.join(self.game, "data"))

    def tearDown(self):
        for k, v in self.old_env.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        super().tearDown()

    def add_apk(self):
        with zipfile.ZipFile(os.path.join(self.game, "game.apk"), "w") as z:
            z.writestr("assets/_lang_bundle.bin", b"x")

    def test_defaults_come_from_the_game_folder(self):
        self.add_apk()
        pc = os.path.join(self.game, "extra", "pc")
        os.makedirs(os.path.join(pc, "official"))
        for f in (os.path.join(pc, "official", "lang.u"), os.path.join(pc, "stage-calls.json"), os.path.join(pc, "stage-texts.json")):
            open(f, "wb").close()
        write_json(os.path.join(self.game, "extra", "classic", "text.json"), TEXT)
        se.configure(game_args(game=self.game, work=os.path.join(self.dir, "w")))
        self.assertEqual(se.CFG["data"], os.path.abspath(os.path.join(self.game, "data")))
        self.assertEqual(se.CFG["source"], os.path.abspath(os.path.join(self.game, "game.apk")) + "::assets/_lang_bundle.bin")
        self.assertEqual(se.CFG["official"], [os.path.abspath(os.path.join(pc, "official", "lang.u"))])
        self.assertEqual(se.CFG["calls"], os.path.abspath(os.path.join(pc, "stage-calls.json")))
        self.assertEqual(se.CFG["written"], os.path.abspath(os.path.join(pc, "stage-texts.json")))
        self.assertEqual(se.CFG["classic"], os.path.join(self.game, "extra", "classic", "text.json"))
        self.assertEqual(se.WORK, os.path.abspath(os.path.join(self.dir, "w")))

    def test_game_from_the_environment_and_work_default(self):
        os.environ["TH_GAME"] = self.game
        os.environ["TH_STORY_WORK"] = os.path.join(self.dir, "envwork")
        se.configure(game_args())
        self.assertEqual(se.CFG["data"], os.path.abspath(os.path.join(self.game, "data")))
        self.assertEqual(se.WORK, os.path.abspath(os.path.join(self.dir, "envwork")))
        self.assertEqual(se.CORE_FILE, os.path.join(se.WORK, "vendor", "live2dcubismcore.min.js"))

    def test_missing_optional_parts_degrade(self):
        se.configure(game_args(game=self.game))
        self.assertEqual(se.CFG["official"], [])
        self.assertIsNone(se.CFG["calls"])
        self.assertIsNone(se.CFG["written"])
        self.assertIsNone(se.CFG["classic"])
        self.assertIsNone(se.CFG["source"])

    def test_explicit_flags_win(self):
        self.add_apk()
        mine = os.path.join(self.dir, "mine")
        os.makedirs(mine)
        table = os.path.join(self.dir, "table.u")
        open(table, "wb").close()
        os.makedirs(self.folder)
        se.configure(game_args(game=self.game, data=mine, official=[table], classic=self.folder))
        self.assertEqual(se.CFG["data"], os.path.abspath(mine))
        self.assertEqual(se.CFG["official"], [os.path.abspath(table)])
        self.assertIsNone(se.CFG["classic"])                              # that folder has no text.json

    def test_cubism_files_are_explained_not_fetched(self):
        se.set_work(os.path.join(self.dir, "w"))
        st = se.cubism_status()
        self.assertEqual((st["core"], st["framework"]), (False, False))
        self.assertEqual(st["coreFile"], os.path.join(se.WORK, "vendor", "live2dcubismcore.min.js"))
        self.assertTrue(st["corePage"].startswith("https://www.live2d.com/"))
        os.makedirs(os.path.join(se.WORK, "vendor", "framework"))
        open(se.CORE_FILE, "wb").close()
        open(os.path.join(se.WORK, "vendor", "framework", "a.js"), "wb").close()
        st = se.cubism_status()
        self.assertEqual((st["core"], st["framework"]), (True, True))

    def test_no_game_and_no_data_stops(self):
        with self.assertRaises(SystemExit):
            se.configure(game_args())

    def test_game_folder_must_exist(self):
        with self.assertRaises(SystemExit):
            se.configure(game_args(game=os.path.join(self.dir, "nope")))


if __name__ == "__main__":
    unittest.main()
