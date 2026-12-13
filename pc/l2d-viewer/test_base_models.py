"""Base bodies (l2d00): the donor rule, and the base-body-clips and skin-tone patches on three real girls.

    TH_GAME=<game folder> python -m unittest test_base_models.py

The real-data tests need the game folder (TH_GAME, with l2d/ and setting.u); without it they are skipped.
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import base_models  # noqa: E402
import patching  # noqa: E402
import unity_l2d  # noqa: E402

DATA = os.path.join(os.environ["TH_GAME"], "data") if os.environ.get("TH_GAME") else ""
L2D = os.path.join(DATA, "l2d") if DATA else ""


def row(model, cover, extra, parts=0, clips=15):
    return {"model": model, "paramCover": cover, "paramExtra": extra, "partExtra": parts, "uiClips": clips}


class PickRule(unittest.TestCase):
    def test_full_cover_wins_over_a_close_rig_with_fewer_clips(self):
        # girl12 (2026-11-29): l2d07 covers every base parameter; l2d03 misses 2 of 127 but has fewer extras
        self.assertEqual(base_models.pick([row("l2d07", 1.0, 6, clips=17), row("l2d03", 0.9843, 3, clips=10)]),
                         "l2d07")

    def test_one_parameter_less_is_a_tie_then_the_closest_rig_wins(self):
        # girl09: l2d12 covers 100 of 111, l2d04 99 of 111 with 1 extra parameter instead of 10
        self.assertEqual(base_models.pick([row("l2d12", 0.9009, 10, clips=17), row("l2d04", 0.8919, 1, clips=16)]),
                         "l2d04")

    def test_too_few_clips_never_donate(self):
        self.assertEqual(base_models.pick([row("l2d05", 1.0, 0, clips=1), row("l2d08", 1.0, 6)]), "l2d08")
        self.assertIsNone(base_models.pick([row("l2d05", 1.0, 0, clips=9)]))


def extract_base(girl, tmp, choices=None):
    """Extract a base body and apply the patches (defaults: both on). Returns (folder, borrowed, composed record,
    start values)."""
    out = os.path.join(tmp, girl)
    bundle = os.path.join(L2D, girl, "l2d00.u")
    unity_l2d.extract(bundle, out)
    rep = patching.sync(out, girl + "/l2d00", bundle, choices or {})
    with open(os.path.join(out, "start.json"), encoding="utf-8") as f:
        start = json.load(f)
    return out, rep.get("borrowed"), rep, start


def skin_state(out):
    """The skin-tone patch's result for a model folder."""
    return patching.load_state(out)["skin-tone"]


def original(out):
    with open(os.path.join(out, "extract.json"), encoding="utf-8") as f:
        return json.load(f)


def motion(out, rep, name):
    with open(os.path.join(out, rep["motions"][name]["file"]), encoding="utf-8") as f:
        return json.load(f)


@unittest.skipUnless(L2D and all(os.path.isdir(os.path.join(L2D, g)) for g in ("girl04", "girl09", "girl11")),
                     "TH_GAME (game folder) not set or incomplete")
class RealBaseBodies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.g04 = extract_base("girl04", cls.tmp.name)
        cls.g09 = extract_base("girl09", cls.tmp.name)
        cls.g11 = extract_base("girl11", cls.tmp.name)

    def test_skin_patch_only_where_the_skin_differs(self):
        out, borrowed, rep, start = self.g04
        s = skin_state(out)
        self.assertFalse(s["applied"])                                     # same skin as the swimsuit
        self.assertLess(s["details"]["deltaE"], 1.0)
        self.assertFalse(os.path.exists(os.path.join(out, "patches", "skin-tone")))
        self.assertEqual(rep["textures"], original(out)["textures"])
        out, borrowed, rep, start = self.g11
        s = skin_state(out)
        v = s["details"]
        self.assertTrue(s["applied"])
        self.assertGreater(v["deltaE"], 10)
        self.assertLess(v["outfits"]["mean"][0], v["base"]["mean"][0])    # her outfits' skin is darker
        self.assertGreaterEqual(len(v["outfits"]["outfits"]), 10)          # measured over her outfits, not one

    def test_skin_patch_keeps_the_original(self):
        from PIL import Image, ImageChops
        out, borrowed, rep, start = self.g11
        s, orig = skin_state(out), original(out)
        v = s["details"]
        textures = [s["textures"][str(i)] for i in range(len(orig["textures"]))]
        with open(os.path.join(out, orig["model3"]), encoding="utf-8") as f:
            m3 = json.load(f)
        with open(os.path.join(out, rep["model3"]), encoding="utf-8") as f:
            m3p = json.load(f)
        self.assertEqual(m3["FileReferences"]["Textures"], orig["textures"])   # the extractor's model file stays
        self.assertEqual(m3p["FileReferences"]["Textures"], textures)          # the composed one uses the patch
        self.assertEqual(rep["textures"], textures)
        self.assertTrue(all(t.startswith("patches/skin-tone/") for t in textures))
        fresh = os.path.join(self.tmp.name, "girl11-own")
        unity_l2d.extract(os.path.join(L2D, "girl11", "l2d00.u"), fresh)
        for t, ts in zip(orig["textures"], textures):
            with open(os.path.join(out, t), "rb") as a, open(os.path.join(fresh, t), "rb") as b:
                self.assertEqual(a.read(), b.read())                                 # original texture untouched
            orig, skin = Image.open(os.path.join(out, t)), Image.open(os.path.join(out, ts))
            self.assertEqual(orig.size, skin.size)
            self.assertIsNone(ImageChops.difference(orig.getchannel("A"), skin.getchannel("A")).getbbox())
        # the recoloured skin measures closer to her outfits than the original did
        after = base_models.skin_stats([Image.open(os.path.join(out, ts)) for ts in textures])
        de = sum((a - b) ** 2 for a, b in zip(after["mean"], v["outfits"]["mean"])) ** 0.5
        self.assertLess(de, v["deltaE"] / 2, after)

    def test_skin_patch_leaves_other_colours(self):
        # texels far from skin (silver hair, blush, brown pieces: weight 0) keep their colour exactly
        from PIL import Image, ImageChops
        out, borrowed, rep, start = self.g11
        s, orig = skin_state(out), original(out)
        v = s["details"]
        for i, t in enumerate(orig["textures"]):
            ts = s["textures"][str(i)]
            orig, skin = Image.open(os.path.join(out, t)).convert("RGBA"), Image.open(os.path.join(out, ts)).convert("RGBA")
            far = base_models.skin_weight(orig, v["base"]).point(lambda x: 255 if x == 0 else 0)
            far = ImageChops.multiply(far, orig.getchannel("A").point(lambda x: 255 if x else 0))
            r, g, b = ImageChops.difference(orig.convert("RGB"), skin.convert("RGB")).split()
            changed = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda x: 255 if x > 2 else 0)
            self.assertGreater(far.histogram()[255], 100000)                  # plenty of non-skin texels
            self.assertEqual(ImageChops.multiply(far, changed).histogram()[255], 0)

    def test_curves_in_framework_order(self):
        # the framework reads Parameter curves, then PartOpacity curves, and stops at the first one out of order
        for out, borrowed, rep, start in (self.g04, self.g09, self.g11):
            for name in rep["motions"]:
                targets = [c["Target"] for c in motion(out, rep, name)["Curves"]]
                self.assertEqual(targets, sorted(targets, key=unity_l2d.TARGET_ORDER.get), name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_girl04_plays_the_swimsuit_clips(self):
        out, borrowed, rep, start = self.g04
        self.assertEqual(borrowed["from"], "girl04/l2d08")
        self.assertTrue(rep["baseBody"])
        stand, own = rep["motions"]["Mgirl04_stand"], rep["motions"]["Mgirl04_stand_own"]
        self.assertEqual((stand.get("borrowedFrom"), stand["duration"]), ("girl04/l2d08", 2.0))
        self.assertEqual((own.get("borrowedFrom"), own["duration"]), (None, 1.0))   # the base body's test clip
        self.assertGreaterEqual(borrowed["clips"], 15)
        with open(os.path.join(out, rep["model3"]), encoding="utf-8") as f:
            m3 = json.load(f)
        self.assertEqual(m3["FileReferences"]["Motions"]["Idle"],
                         [{"File": "patches/base-body-clips/motions/Mgirl04_stand.motion3.json"}])
        self.assertEqual(len(m3["FileReferences"]["Motions"]["All"]), len(rep["motions"]))

    def test_borrowed_curves_exist_on_the_base_and_counts_add_up(self):
        for out, borrowed, rep, start in (self.g04, self.g09):
            ids = {"Parameter": set(start["Parameters"]), "PartOpacity": set(start["Parts"])}
            for name, mo in rep["motions"].items():
                if not mo.get("borrowedFrom"):
                    continue
                m = motion(out, rep, name)
                self.assertTrue(all(c["Id"] in ids[c["Target"]] for c in m["Curves"]), name)
                self.assertEqual(m["Meta"]["CurveCount"], len(m["Curves"]), name)
                self.assertEqual(m["Meta"]["TotalSegmentCount"],
                                 sum(unity_l2d.Bundle.count_segments(c["Segments"]) for c in m["Curves"]), name)
                self.assertEqual(m["Meta"]["TotalPointCount"],
                                 sum(unity_l2d.Bundle.count_points(c["Segments"]) for c in m["Curves"]), name)

    def test_switching_the_clips_off_shows_the_game_files_and_back(self):
        out, borrowed, rep, start = self.g04
        key, bundle = "girl04/l2d00", os.path.join(L2D, "girl04", "l2d00.u")
        off = patching.sync(out, key, bundle, {key: {"base-body-clips": False}})
        self.assertEqual(off["motions"], original(out)["motions"])
        self.assertNotIn("borrowed", off)
        self.assertFalse(os.path.exists(os.path.join(out, "patches", "base-body-clips")))
        self.assertEqual(off["model3"], original(out)["model3"])       # skin-tone not needed: nothing composed
        on = patching.sync(out, key, bundle, {})
        self.assertEqual(on["motions"], rep["motions"])
        self.assertEqual(on["borrowed"], borrowed)

    def test_girl09_keeps_her_own_look_where_the_donor_is_silent(self):
        out, borrowed, rep, start = self.g09
        self.assertEqual(borrowed["from"], "girl09/l2d04")
        self.assertGreater(borrowed["restCurvesAdded"], 0)
        own = {(c["Target"], c["Id"]): c["Segments"][1] for c in motion(out, rep, "Mgirl09_stand_own")["Curves"]}
        stand = {(c["Target"], c["Id"]): c["Segments"] for c in motion(out, rep, "Mgirl09_stand")["Curves"]}
        for key, v in borrowed["restValues"].items():
            target, cid = key.split(":", 1)
            self.assertAlmostEqual(own[(target, cid)], v, places=5)        # the rest value is the own clip at 0
            self.assertIn((target, cid), stand)                           # and the borrowed stand holds it


@unittest.skipUnless(L2D and os.path.isdir(os.path.join(L2D, "girl04"))
                     and os.path.isfile(os.path.join(DATA, "setting.u")), "TH_GAME (game folder) not set")
class BaseBehaviour(unittest.TestCase):
    def test_base_body_behaves_like_its_donor(self):
        import catalog
        import game_data
        with tempfile.TemporaryDirectory() as tmp:
            tables = game_data.materialize(DATA, os.path.join(tmp, "tables"))
            out, borrowed, rep, start = extract_base("girl04", tmp)
            mine = catalog.behaviour("girl04/l2d00", rep, [], tables)
            donor = dict(rep, borrowed=None)   # the donor's own view of the same clip names
            theirs = catalog.behaviour("girl04/l2d08", donor, [], tables)
        self.assertEqual(mine["idle"], theirs["idle"])
        self.assertEqual([a["action"] for a in mine["actions"]], [a["action"] for a in theirs["actions"]])
        self.assertGreaterEqual(len(mine["actions"]), 5)


if __name__ == "__main__":
    unittest.main()
