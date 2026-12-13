"""The patch framework (patching.py) on a small made-up model folder: no game data needed.

    python -m unittest test_patches.py
"""
import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import patching  # noqa: E402

KEY = "girl99/l2d00"

PATCHES = {
    # recolours nothing, but writes a texture copy and a new clip, and replaces the stand clip
    "good.py": '''
        import json, shutil
        ID = "good"
        TITLE = "Good patch"
        DESCRIPTION = "Test patch."
        ORDER = 10
        def applies(key):
            return key.endswith("/l2d00")
        def apply(ctx):
            shutil.copyfile(ctx.original(ctx.rep["textures"][0]), ctx.path("textures/texture_00.png"))
            for clip in ("Mx_stand", "Mx_new"):
                with open(ctx.clip_path(clip), "w") as f:
                    json.dump({"Version": 3, "Meta": {"Duration": 2.0, "Loop": True}, "Curves": []}, f)
            return {"applied": True, "textures": {"0": ctx.rel("textures/texture_00.png")},
                    "motions": {n: {"file": ctx.clip_rel(n), "duration": 2.0, "loop": True} for n in ("Mx_stand", "Mx_new")},
                    "info": {"testInfo": {"from": "good"}}}
    ''',
    "nothing.py": '''
        ID = "nothing"
        TITLE = "Nothing to do"
        DESCRIPTION = "Looks and finds nothing."
        ORDER = 20
        def apply(ctx):
            return {"applied": False, "reason": "nothing to fix", "details": {"measured": 1}}
    ''',
    "boom.py": '''
        ID = "boom"
        TITLE = "Fails"
        DESCRIPTION = "Writes a file, then raises."
        ORDER = 30
        DEFAULT = False
        def apply(ctx):
            with open(ctx.path("half.txt"), "w") as f:
                f.write("x")
            raise RuntimeError("broken on purpose")
    ''',
    "sneaky.py": '''
        ID = "sneaky"
        TITLE = "Writes outside its folder"
        DESCRIPTION = "Points a texture at a file of another patch."
        DEFAULT = False
        def apply(ctx):
            return {"applied": True, "textures": {"0": "patches/good/textures/texture_00.png"}}
    ''',
    "reserved.py": '''
        ID = "reserved"
        TITLE = "Sets a reserved field"
        DESCRIPTION = "info.model3 is reserved."
        DEFAULT = False
        def apply(ctx):
            return {"applied": True, "info": {"model3": "x.model3.json"}}
    ''',
    "badname.py": '''
        import json
        ID = "badname"
        TITLE = "Clip file not named after the clip"
        DESCRIPTION = "The page names a clip after its file."
        DEFAULT = False
        def apply(ctx):
            with open(ctx.path("motions/other.motion3.json"), "w") as f:
                json.dump({}, f)
            return {"applied": True, "motions": {"Mx_stand": {"file": ctx.rel("motions/other.motion3.json"), "duration": 1}}}
    ''',
    "noid.py": '''
        TITLE = "No ID"
        DESCRIPTION = "Broken module."
        def apply(ctx):
            return {"applied": False, "reason": "x"}
    ''',
    "_helper.py": '''
        raise SystemExit("files starting with _ are not patches")
    ''',
}


def make_model(out):
    """A tiny extractor-like model folder: one texture, one stand clip, model3, extract.json, start.json."""
    os.makedirs(os.path.join(out, "textures"))
    os.makedirs(os.path.join(out, "motions"))
    with open(os.path.join(out, "textures", "texture_00.png"), "wb") as f:
        f.write(b"\x89PNG fake texture")
    with open(os.path.join(out, "motions", "Mx_stand.motion3.json"), "w") as f:
        json.dump({"Version": 3, "Meta": {"Duration": 1.0, "Loop": True}, "Curves": []}, f)
    m3 = {"Version": 3, "FileReferences": {"Moc": "l2d00.moc3", "Textures": ["textures/texture_00.png"],
                                           "Motions": {"Idle": [{"File": "motions/Mx_stand.motion3.json"}],
                                                       "All": [{"File": "motions/Mx_stand.motion3.json"}]}}}
    with open(os.path.join(out, "l2d00.model3.json"), "w") as f:
        json.dump(m3, f)
    with open(os.path.join(out, "l2d00.moc3"), "wb") as f:
        f.write(b"MOC3")
    rep = {"model3": "l2d00.model3.json", "textures": ["textures/texture_00.png"],
           "motions": {"Mx_stand": {"file": "motions/Mx_stand.motion3.json", "duration": 1.0, "loop": True}},
           "physicsSettings": 0, "warnings": [], "extractorVersion": 8}
    with open(os.path.join(out, "extract.json"), "w") as f:
        json.dump(rep, f)
    with open(os.path.join(out, "start.json"), "w") as f:
        json.dump({"Parameters": {}, "Parts": {}}, f)
    return os.path.join(out, "l2d00.u")    # the bundle path is only used for girl_dir here


class Framework(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pdir = os.path.join(self.tmp, "patches")
        os.makedirs(self.pdir)
        for fn, src in PATCHES.items():
            with open(os.path.join(self.pdir, fn), "w") as f:
                f.write(textwrap.dedent(src))
        self.plist, self.errors = patching.discover(self.pdir)
        self.ids = {p.id: p for p in self.plist}
        self.out = os.path.join(self.tmp, "models", "girl99", "l2d00")
        self.bundle = make_model(self.out)
        self.before = patching._hashes(self.out)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sync(self, choices=None, plist=None):
        return patching.sync(self.out, KEY, self.bundle, choices or {}, plist or self.plist)

    def state(self, rec, pid):
        return next(p for p in rec["patches"] if p["id"] == pid)

    def test_discovery_skips_underscore_files_and_reports_broken_ones(self):
        self.assertEqual([p.id for p in self.plist], ["good", "nothing", "boom", "badname", "reserved", "sneaky"])
        self.assertEqual(len(self.errors), 1)
        self.assertIn("noid.py", self.errors[0])

    def test_apply_writes_only_into_its_folder_and_composes(self):
        rec = self.sync()
        self.assertEqual(patching._hashes(self.out), self.before)          # extractor files untouched
        self.assertEqual(rec["model3"], "l2d00.patched.model3.json")
        self.assertEqual(rec["originalModel3"], "l2d00.model3.json")
        self.assertEqual(rec["textures"], ["patches/good/textures/texture_00.png"])
        self.assertEqual(rec["motions"]["Mx_stand"]["file"], "patches/good/motions/Mx_stand.motion3.json")
        self.assertIn("Mx_new", rec["motions"])
        self.assertEqual(rec["testInfo"], {"from": "good"})
        with open(os.path.join(self.out, rec["model3"])) as f:
            m3 = json.load(f)
        self.assertEqual(m3["FileReferences"]["Textures"], rec["textures"])
        self.assertEqual(m3["FileReferences"]["Motions"]["Idle"], [{"File": "patches/good/motions/Mx_stand.motion3.json"}])
        self.assertEqual(len(m3["FileReferences"]["Motions"]["All"]), 2)
        self.assertEqual([(p["id"], p["state"]) for p in rec["patches"]],
                         [("good", "applied"), ("nothing", "not needed"), ("boom", "off"), ("badname", "off"),
                          ("reserved", "off"), ("sneaky", "off")])
        self.assertEqual(self.state(rec, "nothing")["reason"], "nothing to fix")
        self.assertEqual(patching.model_record(self.out), rec)

    def test_revert_is_exact(self):
        self.sync()
        rec = self.sync({KEY: {"good": False}})
        self.assertFalse(os.path.exists(os.path.join(self.out, "patches", "good")))
        self.assertFalse(os.path.exists(os.path.join(self.out, "l2d00.patched.model3.json")))
        self.assertEqual(rec["model3"], "l2d00.model3.json")
        with open(os.path.join(self.out, "extract.json")) as f:
            orig = json.load(f)
        self.assertEqual((rec["textures"], rec["motions"]), (orig["textures"], orig["motions"]))
        self.assertNotIn("testInfo", rec)
        self.assertEqual(self.state(rec, "good")["state"], "off")
        self.assertEqual(patching._hashes(self.out), self.before)

    def test_a_failing_patch_leaves_no_files_and_the_model_still_loads(self):
        rec = self.sync({KEY: {"boom": True}})
        b = self.state(rec, "boom")
        self.assertEqual(b["state"], "failed")
        self.assertIn("broken on purpose", b["reason"])
        self.assertFalse(os.path.exists(os.path.join(self.out, "patches", "boom")))
        self.assertEqual(self.state(rec, "good")["state"], "applied")      # the others still apply

    def test_contract_breaches_fail_the_patch(self):
        for pid, words in (("sneaky", "neither in patches/sneaky/"), ("reserved", "reserved fields model3"),
                           ("badname", "must be named Mx_stand.motion3.json")):
            rec = self.sync({KEY: {pid: True, "good": True}})
            st = self.state(rec, pid)
            self.assertEqual(st["state"], "failed", pid)
            self.assertIn(words, st["reason"], pid)

    def test_only_changed_patches_run_again(self):
        self.sync()
        st = patching.load_state(self.out)
        mark = os.path.join(self.out, "patches", "good", "kept.txt")
        with open(mark, "w") as f:                                          # proves "good" is not run again
            f.write("still here")
        self.sync({KEY: {"boom": True}})
        self.assertTrue(os.path.exists(mark))
        self.ids["good"].version = 2                                       # a new version runs again
        self.sync()
        self.assertFalse(os.path.exists(mark))
        self.assertEqual(patching.load_state(self.out)["good"]["version"], 2)
        self.assertEqual(st["nothing"]["details"], {"measured": 1})

    def test_in_sync(self):
        self.assertFalse(patching.in_sync(self.out, KEY, {}, self.plist))
        self.sync()
        self.assertTrue(patching.in_sync(self.out, KEY, {}, self.plist))
        self.assertFalse(patching.in_sync(self.out, KEY, {KEY: {"good": False}}, self.plist))
        other = os.path.join(self.tmp, "models", "girl99", "l2d05")
        make_model(other)
        self.assertTrue(patching.in_sync(other, "girl99/l2d05", {}, [self.ids["good"]]))   # no patch applies: no files

    def test_check_passes_a_good_patch_and_restores_the_folder(self):
        ok, msg = patching.check(self.ids["good"], KEY, self.out, self.bundle)
        self.assertTrue(ok, msg)
        self.assertIn("1 texture(s), 2 clip(s)", msg)
        self.assertEqual(patching._hashes(self.out), self.before)
        self.assertFalse(os.path.exists(os.path.join(self.out, "patches", "good")))
        ok, msg = patching.check(self.ids["sneaky"], KEY, self.out, self.bundle)
        self.assertFalse(ok)

    def extra(self, name, src):
        """Discover the shared test patches plus one more file."""
        with open(os.path.join(self.pdir, name), "w") as f:
            f.write(textwrap.dedent(src))
        plist, errors = patching.discover(self.pdir)
        return plist, {p.id: p for p in plist}

    def test_a_raising_applies_breaks_no_model(self):
        del patching.RUNTIME_ERRORS[:]
        plist, ids = self.extra("raises.py", '''
            ID = "raises"
            TITLE = "applies() raises"
            DESCRIPTION = "x"
            def applies(key):
                return undefined_name
            def apply(ctx):
                return {"applied": False, "reason": "x"}
        ''')
        rec = self.sync(plist=plist)
        self.assertNotIn("raises", [p["id"] for p in rec["patches"]])
        self.assertEqual(self.state(rec, "good")["state"], "applied")
        self.assertTrue(patching.in_sync(self.out, KEY, {}, plist))
        self.assertTrue(any("applies() raised NameError" in e for e in patching.RUNTIME_ERRORS))
        del patching.RUNTIME_ERRORS[:]

    def test_a_result_that_is_not_json_fails_cleanly(self):
        plist, ids = self.extra("notjson.py", '''
            ID = "notjson"
            TITLE = "Returns a set"
            DESCRIPTION = "x"
            def apply(ctx):
                open(ctx.path("x.txt"), "w").close()
                return {"applied": True, "info": {"s": {1, 2}}}
        ''')
        rec = self.sync(plist=plist)
        st = self.state(rec, "notjson")
        self.assertEqual(st["state"], "failed")
        self.assertIn("plain JSON", st["reason"])
        self.assertFalse(os.path.exists(os.path.join(self.out, "patches", "notjson")))
        self.assertIn("notjson", patching.load_state(self.out))           # stored: not run again on every request
        ok, msg = patching.check(ids["notjson"], KEY, self.out, self.bundle)
        self.assertFalse(ok)
        self.assertIn("plain JSON", msg)

    def test_a_new_patch_shows_up_on_a_composed_model(self):
        self.sync()
        plist, ids = self.extra("later.py", '''
            ID = "later"
            TITLE = "Added later, off by default"
            DESCRIPTION = "x"
            DEFAULT = False
            def apply(ctx):
                return {"applied": False, "reason": "x"}
        ''')
        self.assertFalse(patching.in_sync(self.out, KEY, {}, plist))     # the listing lacks it
        rec = self.sync(plist=plist)
        self.assertEqual(self.state(rec, "later")["state"], "off")
        self.assertTrue(patching.in_sync(self.out, KEY, {}, plist))
        rec = self.sync(plist=self.plist)                                  # and goes again when it is removed
        self.assertNotIn("later", [p["id"] for p in rec["patches"]])

    def test_backslash_paths_are_refused(self):
        plist, ids = self.extra("backslash.py", '''
            import shutil
            ID = "backslash"
            TITLE = "Windows path"
            DESCRIPTION = "x"
            def apply(ctx):
                shutil.copyfile(ctx.original(ctx.rep["textures"][0]), ctx.path("t.png"))
                return {"applied": True, "textures": {"0": "patches/backslash/..\\\\..\\\\outside.png"}}
        ''')
        rec = self.sync({KEY: {"good": False}}, plist=plist)
        st = self.state(rec, "backslash")
        self.assertEqual(st["state"], "failed")
        self.assertIn("forward slashes", st["reason"])

    def test_choices_survive_and_reset(self):
        cache = os.path.join(self.tmp, "cache")
        patching.set_choice(cache, KEY, "good", False)
        patching.set_choice(cache, KEY, "boom", True)
        self.assertEqual(patching.load_choices(cache), {KEY: {"good": False, "boom": True}})
        patching.set_choice(cache, KEY, "good", None)
        patching.set_choice(cache, KEY, "boom", None)
        self.assertEqual(patching.load_choices(cache), {})


class RealPatches(unittest.TestCase):
    def test_the_shipped_patches_load(self):
        plist, errors = patching.discover()
        self.assertEqual(errors, [])
        self.assertEqual([(p.id, p.order) for p in plist], [("base-body-clips", 10), ("skin-tone", 20), ("base-body-blush", 30)])
        for p in plist:
            self.assertTrue(p.applies("girl11/l2d00"))
            self.assertFalse(p.applies("girl11/l2d08"))


if __name__ == "__main__":
    unittest.main()
