"""Tests of the story editor guards: request checks, the Live2D bad list, atomic files, caches, lang_parse bounds.

No real game data is needed. Run: python -I test_editor_guards.py
"""
import copy
import http.client
import json
import os
import re
import struct
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import story_editor as se  # noqa: E402


def small_data():
    return {
        "set": "s", "stamps": [], "sources": {}, "official": ["EN"], "sourceName": "Chinese",
        "names": {"ui.npcid.5.name": "Mia"}, "namesZh": {},
        "scenes": {"m/1": {"keys": ["a.1", "a.2"], "sections": [{"name": "s", "steps": [{"t": "msg", "sp": "5", "k": "a.1"}]}]},
                   "m/2": {"keys": ["a.2", "a.3"], "sections": []}},
        "texts": {"a.1": ["Hello", "Hello"], "a.2": ["你好", "Hi"], "a.3": [None]},
        "source": {"a.1": "你好", "a.2": "你好"},
        "nav": {"main": [{"ch": 1, "titleKeys": ["a.1"], "stages": [
            {"n": 1, "nameKey": "a.2", "scenes": [{"id": "m/1", "label": "one"}, {"id": "m/2", "label": "two"}]}]}],
            "events": [], "unlisted": [], "phone": []},
    }


class Work(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (se.WORK, dict(se.CFG), se.AUDIO_DIR, se.CORE_FILE, se.Handler.store, dict(se.GROUP_INDEX))
        se.set_work(os.path.join(self.tmp.name, "work"))
        se.CFG["data"] = os.path.join(self.tmp.name, "data")
        os.makedirs(se.CFG["data"])

    def tearDown(self):
        se.WORK, se.AUDIO_DIR, se.CORE_FILE = self.saved[0], self.saved[2], self.saved[3]
        se.CFG.clear()
        se.CFG.update(self.saved[1])
        se.Handler.store = self.saved[4]
        se.GROUP_INDEX.clear()
        se.GROUP_INDEX.update(self.saved[5])
        self.tmp.cleanup()


class Http(Work):
    def setUp(self):
        super().setUp()
        se.Handler.store = se.Store(small_data())
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), se.Handler)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.bad_file = os.path.join(se.WORK, "cache", "l2d-bad.json")

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def call(self, method, path, body=None, headers=None):
        h = {"Host": "127.0.0.1:%d" % self.port}
        h.update(headers or {})
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, raw

    def test_get_l2d_never_writes_the_bad_list(self):
        status, _ = self.call("GET", "/api/l2d?girl=3&clothes=1&avoid=1,2,3")
        self.assertEqual(status, 404)
        self.assertFalse(os.path.exists(self.bad_file))

    def test_avoid_filters_one_request_only(self):
        seen = []
        saved = se.l2d_extract
        se.l2d_extract = lambda girl, use, have: seen.append(use) or None
        try:
            os.makedirs(os.path.join(se.CFG["data"], "l2d", "girl03"))
            for n in (1, 2, 4):
                open(os.path.join(se.CFG["data"], "l2d", "girl03", "l2d%d.u" % n), "wb").close()
            se.l2d_model(3, 1, avoid=(2,))
            self.assertEqual(seen, [1, 4])                 # 2 is skipped in this request ...
            seen.clear()
            se.l2d_model(3, 1)
            self.assertEqual(seen, [1, 2, 4])              # ... and not remembered
        finally:
            se.l2d_extract = saved
        self.assertFalse(os.path.exists(self.bad_file))

    def test_post_bad_saves_atomically(self):
        status, _ = self.call("POST", "/api/l2d/bad", {"girl": 3, "outfit": 2}, {"X-TH-Story": "1"})
        self.assertEqual(status, 200)
        self.assertEqual(self.call("POST", "/api/l2d/bad", {"girl": 3, "outfit": 2}, {"X-TH-Story": "1"})[0], 200)
        with open(self.bad_file, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["keys"], ["3_2"])
        self.assertFalse(os.path.exists(self.bad_file + ".tmp"))
        self.assertIn("3_2", se.l2d_bad())
        for body in ({"girl": "3", "outfit": 2}, {"girl": True, "outfit": 2}, {"girl": 3}):
            self.assertEqual(self.call("POST", "/api/l2d/bad", body, {"X-TH-Story": "1"})[0], 400)

    def test_post_needs_the_story_header(self):
        status, _ = self.call("POST", "/api/save", {"key": "a.1", "text": "x"})
        self.assertEqual(status, 403)
        status, _ = self.call("POST", "/api/l2d/bad", {"girl": 3, "outfit": 2})
        self.assertEqual(status, 403)
        self.assertFalse(os.path.exists(self.bad_file))
        status, raw = self.call("POST", "/api/save", {"key": "a.1", "text": "x"}, {"X-TH-Story": "1"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["text"], "x")

    def test_post_header_value_must_be_one(self):
        self.assertEqual(self.call("POST", "/api/save", {"key": "a.1", "text": "x"}, {"X-TH-Story": "0"})[0], 403)

    def test_sec_fetch_site(self):
        for site, want in (("cross-site", 403), ("same-site", 403), ("same-origin", 200), ("none", 200)):
            self.assertEqual(self.call("GET", "/api/search?q=hello", headers={"Sec-Fetch-Site": site})[0], want, site)
        self.assertEqual(self.call("GET", "/api/search?q=hello")[0], 200)          # no header: a tool, not a browser
        self.assertEqual(self.call("POST", "/api/save", {"key": "a.1", "text": "y"},
                                   {"X-TH-Story": "1", "Sec-Fetch-Site": "cross-site"})[0], 403)

    def test_origin_with_a_wrong_port_is_refused(self):
        self.assertEqual(self.call("GET", "/api/search?q=a", headers={"Origin": "http://127.0.0.1:1"})[0], 403)
        self.assertEqual(self.call("POST", "/api/save", {"key": "a.1", "text": "y"},
                                   {"X-TH-Story": "1", "Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.call("POST", "/api/save", {"key": "a.1", "text": "y"},
                                   {"X-TH-Story": "1", "Origin": "http://127.0.0.1:%d" % self.port})[0], 200)

    def test_page_sends_the_header_on_every_post(self):
        with open(os.path.join(se.HERE, "index.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertEqual(len(re.findall(r'method: ?"POST"', html)), 1)             # one shared helper
        self.assertRegex(html, r'method: "POST", headers: \{[^}]*"X-TH-Story": "1"')


class Lang(unittest.TestCase):
    HEAD = b"\0" * 28 + struct.pack("<i", 4) + b"name"

    def test_roundtrip(self):
        d = se.lang_pack(self.HEAD, ["a", "bb"], ["x", "yy你"])
        head, keys, values = se.lang_parse(d)
        self.assertEqual((head, keys, values), (self.HEAD, ["a", "bb"], ["x", "yy你"]))

    def test_damaged_lengths(self):
        good = se.lang_pack(self.HEAD, ["a"], ["x"])
        pos = len(self.HEAD) + 4                              # the length of the first key
        for n in (-1, 1000, 0x7fffffff, -0x80000000):
            bad = bytearray(good)
            struct.pack_into("<i", bad, pos, n)
            with self.assertRaises(ValueError):
                se.lang_parse(bytes(bad))
        bad = bytearray(good)
        struct.pack_into("<i", bad, len(self.HEAD), 0x10000000)     # an array count that cannot fit
        with self.assertRaises(ValueError):
            se.lang_parse(bytes(bad))
        with self.assertRaises(ValueError):
            se.lang_parse(good[:30])                          # cut inside the header
        with self.assertRaises((ValueError, SystemExit)):
            se.lang_parse(good[:-2])                          # cut inside the last string (the old layout check)


class Files(Work):
    def test_atomic_write(self):
        p = os.path.join(se.WORK, "a", "b.json")
        se.atomic_write(p, b"1")
        se.atomic_write(p, b"22")
        with open(p, "rb") as f:
            self.assertEqual(f.read(), b"22")
        self.assertEqual(os.listdir(os.path.dirname(p)), ["b.json"])

    def test_env_cache_is_bounded_and_keyed_by_mtime(self):
        loads = []
        saved = se.load_env
        se.load_env = lambda data: loads.append(data) or object()
        try:
            paths = []
            for n in range(6):
                p = os.path.join(self.tmp.name, "b%d.u" % n)
                with open(p, "wb") as f:
                    f.write(b"x%d" % n)
                paths.append(p)
            first = se.load_env_file(paths[0])
            self.assertIs(se.load_env_file(paths[0]), first)
            self.assertEqual(len(loads), 1)
            for p in paths[1:]:
                se.load_env_file(p)
            self.assertLessEqual(len(se.ENV_CACHE), se.ENV_CACHE_MAX)
            self.assertIsNot(se.load_env_file(paths[0]), first)     # pushed out: loaded again
            st = os.stat(paths[5])
            os.utime(paths[5], ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
            n = len(loads)
            se.load_env_file(paths[5])
            self.assertEqual(len(loads), n + 1)                     # a changed file is read again
        finally:
            se.load_env = saved
            se.ENV_CACHE.clear()

    def test_export_writes_atomically_from_a_snapshot(self):
        store = se.Store(small_data())
        store.save("a.1", "Edited")
        head = b"\0" * 28 + struct.pack("<i", 4) + b"name"
        raw = se.lang_pack(head, ["a.1"], ["Hello"])

        class Obj:
            d = None

            def get_raw_data(self):
                return self.d or raw

            def set_raw_data(self, d):
                self.d = d

        obj = Obj()

        class Env:
            class file:
                @staticmethod
                def save(packer=None):
                    return b"bundle"
        se_saved = (se.sources_for, se.load_env, se.lang_object, se.read_source, se.source_name)
        calls = []
        se.sources_for = lambda s: {"lang": "x"}
        se.read_source = lambda s: b""
        se.source_name = lambda s: "x"

        def lang_object(env):
            calls.append(env)
            return obj
        se.lang_object = lang_object
        se.load_env = lambda data: Env
        try:
            res = se.export(store, log=lambda *a: None)
        except SystemExit:
            self.fail("export read back differently")
        finally:
            se.sources_for, se.load_env, se.lang_object, se.read_source, se.source_name = se_saved
        self.assertEqual(res["changed"], 1)
        d = os.path.join(se.WORK, "export")
        self.assertEqual(sorted(os.listdir(d)), ["lang.u", "story-edits.json"])
        with open(os.path.join(d, "story-edits.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["edits"][0]["text"], "Edited")

    def test_audio_banks_are_a_bounded_lru(self):
        lib = se.AudioLibrary()
        reads = []

        class Index:
            def bank(self, name):
                reads.append(name)
                return None
        lib.index = Index()
        for n in range(12):
            self.assertIsNone(lib.bank("b%d" % n))
        self.assertEqual(len(lib.banks), se.AudioLibrary.BANKS_KEPT)
        lib.bank("b11")
        self.assertEqual(len(reads), 12)                 # a kept bank is not read again
        lib.bank("b0")
        self.assertEqual(len(reads), 13)                 # an old one is

    def test_group_index_cache_is_atomic_and_locked(self):
        se.GROUP_DIR["zz"] = ["zz.u"]
        try:
            with open(os.path.join(se.CFG["data"], "zz.u"), "wb") as f:
                f.write(b"not a bundle")
            idx = se.group_index("zz")
            self.assertEqual(idx, {})
            cache = os.path.join(se.WORK, "cache", "tex-zz.json")
            self.assertTrue(os.path.exists(cache))
            self.assertFalse(os.path.exists(cache + ".tmp"))
        finally:
            del se.GROUP_DIR["zz"]


    def test_pictures_are_unpacked_bundle_by_bundle(self):
        se.GROUP_DIR["zz"] = ["zz.u"]
        real = se.group_index
        se.group_index = lambda top: {"zz/a.png": ["B.u", "a"], "zz/b.png": ["A.u", "b"], "zz/c.png": ["B.u", "c"]}
        try:
            self.assertEqual(se.picture_bundle("zz/A"), "B.u")
            self.assertEqual(se.picture_bundle("other/x"), "")
            got = sorted(["zz/a", "zz/b", "zz/c", "other/x"], key=lambda p: (se.picture_bundle(p), p))
            self.assertEqual(got, ["other/x", "zz/b", "zz/a", "zz/c"])
        finally:
            se.group_index = real
            del se.GROUP_DIR["zz"]


class CustomTalk(Work):
    """Text written for stage talk that the game has no text for (--stage-texts)."""
    WRITTEN = {"faces": {"Ann": "Npc/icon_n_girl1.png", "Bea": "Npc/icon_n_girl2.png"},
               "story": {"Level1_2_1": {"why": "bridge", "lines": [["Ann", "First."], ["Bea", "Second."]]},
                         "Level1_2_2": {"why": "hint", "lines": [["Bea", "New."]]}},
               "girl": {"Level1_2_3": {"why": "tip", "lines": [["Ann", "Tip."]]},
                        "Level1_2_4": {"why": "tip", "lines": [["Bea", "New tip."]]}}}
    CALLS = {"storyCalls": {"Level1_2_1": ["m"], "Level1_2_2": ["m"], "Level1_2_9": ["m"]},
             "girlCalls": {"Level1_2_3": ["m"], "Level1_2_4": ["m"]}, "storyMissing": ["Level1_2_2", "Level1_2_9"],
             "girlMissing": ["Level1_2_4"], "girlNoText": ["Level1_2_3"]}

    def talk(self, **more):
        rows = [("Level1_2_1", 1, "_StoryMsg.Level1_2_1.1.Content", se.PHONE_NO_FACE)]
        table = "\n".join(["1", "2", "key\tIconPath\tMsg", "Level1_2_3\t%s\tLevel1_2_3.Msg" % se.PHONE_NO_FACE])
        real, se.story_msg_rows = se.story_msg_rows, lambda env, log: rows
        try:
            return se.stage_talk({"language/ignore/girlmsg.txt": table}, None, lambda k: False, {}, calls=self.CALLS,
                                 log=lambda *a: None, **more)
        finally:
            se.story_msg_rows = real

    def test_written_lines_take_the_place_of_the_rows(self):
        groups, stats, texts = self.talk(written=self.WRITTEN)
        got = {s["name"].split(" ")[0]: [(st["k"], st["sp"]) for st in s["steps"]] for s in groups[1, 2]}
        self.assertEqual(got, {
            "Level1_2_1": [("_StoryMsg.Level1_2_1.1.Content", "1"), ("_StoryMsg.Level1_2_1.2.Content", "2")],
            "Level1_2_2": [("_StoryMsg.Level1_2_2.1.Content", "2")],
            "Level1_2_3": [("_GirlMsg.Level1_2_3.Msg", "1")], "Level1_2_4": [("_GirlMsg.Level1_2_4.Msg", "2")],
            "Level1_2_9": [("_StoryMsg.Level1_2_9.1.Content", got["Level1_2_9"][0][1])]})
        self.assertEqual(texts["_StoryMsg.Level1_2_1.2.Content"], ("Second.", "custom", "bridge"))
        self.assertEqual(texts["_StoryMsg.Level1_2_9.1.Content"], (se.PLACEHOLDER % "Level1_2_9", "placeholder"))
        self.assertEqual((stats["custom"], stats["placeholders"], len(texts)), (5, 1, 6))

    def test_without_the_list_the_talk_is_as_before(self):
        _, stats, texts = self.talk()
        self.assertEqual((stats["custom"], stats["placeholders"]), (0, 4))
        self.assertEqual({v[1] for v in texts.values()}, {"placeholder"})

    def test_the_tag_and_an_edit(self):
        data = small_data()
        data["texts"]["a.1"], data["texts"]["a.2"] = ["Written."], [se.PLACEHOLDER % "x"]
        data["phoneTexts"] = {"a.1": ["Written.", "custom", "bridge"]}
        store = se.Store(data)
        self.assertEqual((store.info("a.1")["tag"], store.info("a.1")["why"]), ("custom", "bridge"))
        self.assertEqual((store.info("a.2")["tag"], store.info("a.2")["why"]), ("missing", None))
        self.assertEqual(store.counts(["a.1", "a.2"]), {"custom": 1, "missing": 1})
        self.assertEqual(store.save("a.1", "Better.")["tag"], "human")
        self.assertEqual(store.revert("a.1")["tag"], "custom")


class Caches(Work):
    def test_nav_search_and_scene_equal_after_a_cache_clear(self):
        store = se.Store(small_data())

        def everything(st):
            return (se.nav_payload(st), se.search(st, "hello"), se.search(st, "你好"), se.scene_payload(st, "m/1"),
                    {k: st.info(k) for k in ("a.1", "a.2", "a.3")})
        warm = copy.deepcopy(everything(store))
        again = everything(store)                                       # from the caches
        self.assertEqual(json.dumps(again, sort_keys=True), json.dumps(warm, sort_keys=True))
        store._info.clear()
        store._nav = None
        self.assertEqual(json.dumps(everything(store), sort_keys=True), json.dumps(warm, sort_keys=True))

    def test_edits_drop_the_cache(self):
        store = se.Store(small_data())
        before = se.nav_payload(store)
        self.assertEqual(before["edits"], 0)
        self.assertEqual(store.info("a.1")["tag"], "original")
        store.save("a.1", "Changed")
        self.assertEqual(store.info("a.1")["tag"], "human")
        after = se.nav_payload(store)
        self.assertEqual((after["edits"], after["totals"].get("human")), (1, 1))
        self.assertEqual(se.search(store, "changed")[0]["key"], "a.1")
        store.revert("a.1")
        self.assertEqual(store.info("a.1")["tag"], "original")
        self.assertEqual(se.nav_payload(store)["edits"], 0)
        self.assertEqual(se.nav_payload(store)["totals"], before["totals"])

    def test_nav_payload_is_a_copy(self):
        store = se.Store(small_data())
        p = se.nav_payload(store)
        p["warning"] = "x"
        self.assertNotIn("warning", se.nav_payload(store))

    def test_icon_speaker_matches_the_scan(self):
        def old(icon, contacts, names):
            low = icon.strip().lower()
            head_zh = names["head_zh"]
            zh = head_zh.get(low)
            same = [i for i, n in head_zh.items() if zh and n == zh] or [low]
            for name, head in contacts.values():
                if head and head.lower() in same and name:
                    return name
            return None
        head_zh = {"icon_a.png": "Ann", "icon_a2.png": "Ann", "icon_b.png": "Bo", "icon_c.png": ""}
        contacts = {1: ("", "icon_a.png"), 2: ("nameB", "Icon_B.png"), 3: ("nameA2", "icon_a2.png"), 4: ("nameA", "icon_a.png"),
                    5: ("noface", None), 6: ("nameZ", "icon_z.png")}
        names = {"head_zh": head_zh, "zh_icons": se.zh_icon_map(head_zh), "contact_heads": se.contact_head_map(contacts),
                 "zh_ui": {}, "boss": {}, "npc": {}, "unknown": "Unknown"}
        plain = dict(names, zh_icons=None, contact_heads=None)           # a names dict that has no maps: built in the call
        for icon in ("icon_a.png", "ICON_A2.png", "icon_b.png", "icon_c.png", "icon_z.png", "icon_q.png"):
            want = old(icon, contacts, names)
            for n in (names, plain):
                got = se.icon_speaker(icon, contacts, n)[0]
                self.assertEqual(got, want if want else (n["unknown"]), icon)
        self.assertEqual(se.icon_speaker("icon_a2.png", contacts, names)[0], "nameA2")    # the first contact in table order

    def test_fresh_store_swaps_a_copy(self):
        old = se.Store(small_data())
        old.save("a.1", "Mine")
        se.Handler.store = old
        saved = (se.active_set, se.sources_for, se.classic_stamps)
        se.active_set = lambda: "s"
        se.sources_for = lambda s: {}
        se.classic_stamps = lambda: ["changed"]
        before = json.dumps(old.data, sort_keys=True)
        try:
            new = se.fresh_store(se.Handler)
        finally:
            se.active_set, se.sources_for, se.classic_stamps = saved
        self.assertIsNot(new, old)
        self.assertEqual(json.dumps(old.data, sort_keys=True), before)      # the old store did not change
        for name in ("scenes", "texts", "source", "nav"):
            self.assertIsNot(new.data[name], old.data[name])
        self.assertEqual(new.data["classicStamps"], ["changed"])
        self.assertEqual(new.info("a.1")["text"], "Mine")                  # the edits came along
        self.assertIs(se.Handler.store, new)


if __name__ == "__main__":
    unittest.main()
