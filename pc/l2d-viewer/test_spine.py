"""Spine models and title screens of the viewer: keys, names from the tables, atlas pages, the page's Spine player
(test_spine_js.mjs under Node) and, with TH_GAME, a real bundle and a real title.

    python -m unittest discover -p "test_*.py"
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import catalog          # noqa: E402
import spine_catalog    # noqa: E402

DATA = os.path.join(os.environ["TH_GAME"], "data") if os.environ.get("TH_GAME") else ""


def write_table(path, header, rows, types=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\t".join(types or ["STR"] * len(header)) + "\n")
        f.write("\t".join(["note"] * len(header)) + "\n")
        f.write("\t".join(header) + "\n")
        for r in rows:
            f.write("\t".join(str(r.get(h, "")) for h in header) + "\n")


class Keys(unittest.TestCase):
    def test_rig_keys(self):
        import l2d_viewer
        self.assertEqual(l2d_viewer.key_format("girl14/2da3008"), "rig")
        self.assertEqual(l2d_viewer.key_format("title/oldlogin"), "rig")
        self.assertEqual(l2d_viewer.key_format("girl14/2da01"), "spine")
        self.assertFalse(spine_catalog.is_spine_key("girl03/2da3022"))

    def test_spine_and_title_keys(self):
        for k in ("girl01/2da5001", "girl1002/2da01", "girl1001/2daqiqiu", "title/snow", "girl04/l2d01"):
            self.assertTrue(catalog.valid_key(k), k)
        for k in ("girl01/2da5001/..", "../girl01/2da5001", "title/Snow", "title/a/b", "girl01\\2da01", "bglogin02/2da"):
            self.assertFalse(catalog.valid_key(k), k)
        self.assertTrue(spine_catalog.is_spine_key("girl09/2da7001"))
        self.assertFalse(spine_catalog.is_spine_key("girl09/l2d7001"))
        self.assertTrue(spine_catalog.is_title_key("title/hall"))
        self.assertFalse(spine_catalog.is_title_key("title/nope"))


class Atlas(unittest.TestCase):
    def test_pages(self):
        import unity_spine
        text = "\na.png\nsize: 4,4\nformat: RGBA8888\nr1\n  rotate: false\n  xy: 0, 0\n\nb.png\nsize: 4,4\nr2\n  xy: 1, 1\n"
        self.assertEqual(unity_spine.atlas_pages(text), ["a.png", "b.png"])


class Names(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        L = {"_GirlInfo.9.GirlName": "Shi Wuxia", "_GirlInfo.16.GirlName": "Yui",
             "item.SuitItem08": "Sekhmet's Embrace · Yui", "item.SuitItem09": "Time Weaver · Shi Wuxia",
             "ui.SuitItem08": "Sekhmet's Embrace", "ui.SuitItem09": "Time Weaver",
             "item.cc_card22": "Birthday - Shi Wuxia", "cloth22": "Birthday"}
        with open(os.path.join(self.t, "lang.json"), "w", encoding="utf-8") as f:
            json.dump(L, f)
        write_table(os.path.join(self.t, "girl", "girlinfo.txt"), ["GirlId", "GirlCode"], [{"GirlId": 9}, {"GirlId": 16}])
        # the game's own rows: SuitItem08 and 09 swapped in ClothName, right in ModelName (girl/SpineSuit.txt)
        write_table(os.path.join(self.t, "girl", "spinesuit.txt"), ["GirlId", "Nul", "SuitId", "ModelId", "ClothName", "ModelName"], [
            {"GirlId": 9, "ModelId": 5001, "ClothName": "item.SuitItem08", "ModelName": "ui.SuitItem09"},
            {"GirlId": 16, "ModelId": 7001, "ClothName": "item.SuitItem09", "ModelName": "ui.SuitItem08"}])
        write_table(os.path.join(self.t, "item", "charactercard.txt"),
                    ["Genre", "Detail", "Particular", "Level", "DescriptionIndex", "ClothName", "L2dCardId", "ModelId"], [
                        {"Genre": 1, "Detail": 9, "Particular": 22, "Level": 4, "DescriptionIndex": "cc_card22",
                         "ClothName": "cloth22", "L2dCardId": "Girl09_S3022", "ModelId": 22}])
        catalog._cache.clear()

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)
        catalog._cache.clear()

    def test_skin_names_use_model_name(self):
        nm = spine_catalog.names(self.t)
        self.assertEqual(nm["girl09/2da5001"]["name"], "Time Weaver")
        self.assertEqual(nm["girl16/2da7001"]["name"], "Sekhmet's Embrace")
        self.assertEqual(nm["girl09/2da5001"]["kind"], "Dress-up skin")

    def test_moving_card_and_titles(self):
        nm = spine_catalog.names(self.t)
        self.assertEqual(nm["girl09/2da3022"]["kind"], "Animated card")
        self.assertEqual(nm["girl09/2da3022"]["card"], "1-9-22-4")
        self.assertEqual(nm["girl1002/2da01"]["kind"], "Title animation")

    def test_live2d_skin_wins_over_hidden_skin_card(self):
        # Particular 71 rows are hidden skin cards titled "Official Dress - Rococo" for every girl
        write_table(os.path.join(self.t, "item", "charactercard.txt"),
                    ["Genre", "Detail", "Particular", "Level", "DescriptionIndex", "ClothName", "L2dCardId", "ModelId"], [
                        {"Genre": 1, "Detail": 16, "Particular": 71, "Level": 4, "DescriptionIndex": "cc_official",
                         "ClothName": "item.SuitItem09", "ModelId": 7001}])
        catalog._cache.clear()
        nm = catalog.names(self.t)
        self.assertEqual(nm["girl16/l2d7001"]["kind"], "Dress-up skin")
        self.assertEqual(nm["girl16/l2d7001"]["name"], "Sekhmet's Embrace")


class Player(unittest.TestCase):
    def test_spine_js(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not on PATH")
        p = subprocess.run([node, os.path.join(HERE, "test_spine_js.mjs")], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("SPINE JS OK", p.stdout)


@unittest.skipUnless(DATA and os.path.isdir(os.path.join(DATA, "2danimation")), "set TH_GAME for the real data")
class RealData(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.out, ignore_errors=True)

    def test_scan_leaves_out_sprite_rigs(self):
        keys = {g + "/" + s for g, s, _ in spine_catalog.scan(DATA, self.out)}
        self.assertIn("girl1002/2da01", keys)
        self.assertNotIn("girl03/2da3022", keys)      # a Unity sprite rig, no Spine skeleton
        self.assertTrue(os.path.isfile(os.path.join(self.out, "spine-index.json")))

    def test_extract_title_girls(self):
        import unity_spine
        rep = unity_spine.extract(os.path.join(DATA, "2danimation", "girl1002_2da01.u"), os.path.join(self.out, "m"))
        self.assertTrue(rep["spine"].startswith("3.8"))
        self.assertIn("idle", rep["animations"])
        self.assertEqual(rep["warnings"], [])
        for p in rep["pages"]:
            self.assertTrue(os.path.isfile(os.path.join(self.out, "m", p)))
        with open(os.path.join(self.out, "m", rep["skeleton"]), encoding="utf-8-sig") as f:
            j = json.load(f)
        self.assertIn("ailin_zx", {b["name"] for b in j["bones"]})   # the bone the layout table lifts

    def test_not_spine(self):
        import unity_spine
        with self.assertRaises(unity_spine.NotSpine):
            unity_spine.extract(os.path.join(DATA, "2danimation", "girl03_2da3022.u"), os.path.join(self.out, "x"))

    def test_poyi_extra_page(self):
        """A torn-clothes skin's other picture is in the bundle but is not an atlas page."""
        import unity_spine
        out = os.path.join(self.out, "poyi")
        rep = unity_spine.extract(os.path.join(DATA, "2danimation", "girl10_2da7001.u"), out,
                                  extra_pages=["girl10_2da7001_1.png"])
        self.assertEqual(rep["extraPages"], ["girl10_2da7001_1.png"])
        self.assertNotIn("girl10_2da7001_1.png", rep["pages"])
        self.assertTrue(os.path.isfile(os.path.join(out, "girl10_2da7001_1.png")))

    def test_title_scene(self):
        rep = spine_catalog.extract_title(DATA, "snow", self.out)
        sc = rep["scene"]
        self.assertEqual(sc["frame"], [1560.0, 720.0])
        self.assertEqual(sc["spine"]["key"], "girl1002/2da01")
        self.assertAlmostEqual(sc["spine"]["scale"], 1.33)
        self.assertEqual([im["file"] for im in sc["back"]], ["bg.png"])
        bg = sc["back"][0]
        # 1900 x 1425 measured on the phone (2340 x 1080): the cover size times (19.5 / 9) / (16 / 9)
        self.assertAlmostEqual(bg["w"], 1901.25)
        self.assertAlmostEqual(bg["h"], 1425.9375)
        self.assertTrue(os.path.isfile(os.path.join(self.out, "logo.png")))

    def test_sprite_rig(self):
        import unity_rig
        rep = unity_rig.extract(os.path.join(DATA, "2danimation", "girl14_2da3008.u"), self.out)
        self.assertEqual((rep["type"], rep["renderers"], rep["skinned"], rep["animators"]), ("rig", 36, 34, 1))
        with open(os.path.join(self.out, "rig.json"), encoding="utf-8") as f:
            rig = json.load(f)
        self.assertEqual(rig["clips"][0]["duration"], 2.0)
        self.assertTrue(all(t >= 0 for t in rig["animators"][0]["targets"]))
        sp = rig["sprites"][0]
        uv = sp["uv"]
        self.assertTrue(all(0 <= u <= 1 for u in uv) and max(uv) > 0)      # made from the positions (no uv stream)
        self.assertEqual(len(sp["w"]), 2 * len(sp["v"]))                  # 4 weights per vertex (x, y each)
        self.assertTrue(os.path.isfile(os.path.join(self.out, "page-0.png")))
        with self.assertRaises(unity_rig.NotRig):
            unity_rig.extract(os.path.join(DATA, "2danimation", "girl1002_2da01.u"), os.path.join(self.out, "no"))

    def test_old_title_rig(self):
        import unity_rig
        bd = spine_catalog.RIG_BACKDROPS["title/oldlogin"]
        rep = unity_rig.extract(os.path.join(DATA, *spine_catalog.RIGS["title/oldlogin"].split("/")), self.out,
                                (os.path.join(DATA, *bd[0].split("/")),) + bd[1:])
        self.assertTrue(rep["backdrop"])
        self.assertGreater(rep["renderers"], 60)                # the four girls (sprites from first_other.u in this build)
        with open(os.path.join(self.out, "rig.json"), encoding="utf-8") as f:
            rig = json.load(f)
        r0 = rig["renderers"][0]
        self.assertEqual((rig["nodes"][r0["node"]]["name"], r0["order"]), ("Login_Effect", 0))     # the backdrop, behind
        self.assertTrue(all(os.path.isfile(os.path.join(self.out, p)) for p in rig["pages"]))
        # all five title screens are listed
        titles = [r["key"] for r in spine_catalog.models(DATA, self.out, "", {}) if r["girl"] == "title"]
        self.assertEqual(sorted(titles), ["title/hall", "title/oldlogin", "title/shards", "title/sky", "title/snow"])
        self.assertTrue(os.path.isfile(os.path.join(self.out, "backdrop.png")))
        sc = spine_catalog.rig_title_scene(DATA, "title/oldlogin", self.out)
        self.assertEqual(sc["frame"], [1560.0, 720.0])
        logo = sc["front"][0]
        self.assertEqual(logo["anchor"], [-0.5, 0.5])                  # upper left corner, on every screen shape
        self.assertTrue(logo["x"] > 0 and logo["y"] < 0)
        self.assertTrue(os.path.isfile(os.path.join(self.out, "logo.png")))
        self.assertIsNone(spine_catalog.rig_title_scene(DATA, "girl14/2da3008", self.out))

    def test_sky_particles(self):
        import unity_particles
        rep = unity_particles.extract(DATA, "ui/ui_login_prefab.u", "eftParent4", self.out)
        names = [s["name"] for s in rep["systems"]]
        self.assertEqual(len(names), 26)
        self.assertEqual(sum(n.startswith("yinghua_big") for n in names), 9)      # the cherry petals
        petal = next(s for s in rep["systems"] if s["name"] == "yinghua_big (8)")
        self.assertEqual(petal["scaling"], 2)
        self.assertAlmostEqual(petal["mods"]["limit"]["mag"]["s"], 2.0)
        self.assertEqual(petal["render"]["blend"], "add")
        self.assertEqual((petal["render"]["tint"], petal["render"]["gain"]), ([1, 1, 1, 1], 1))   # its shader has no tint
        flare = next(s for s in rep["systems"] if s["name"] == "E_wb_spot06 (11)")
        self.assertEqual((flare["render"]["tint"], flare["render"]["gain"]), ([1, 1, 1, 1], 2))   # 2 * _TintColor
        for s in rep["systems"]:
            self.assertTrue(os.path.isfile(os.path.join(self.out, s["render"]["tex"])))
        self.assertEqual({s["group"] for s in rep["systems"]}, {"front", "back"})

    def test_card_pictures(self):
        one = spine_catalog.card_pictures(DATA, "girl01/2da3005")
        self.assertEqual([(p[0], p[5]) for p in one], [("l2dbg/bg_l2d_girl013005_png.u", False)])
        self.assertEqual(one[0][3:5], (1080.0, 1920.0))
        # the room behind, the props over the Spine (Top, Canvas sorting order 15)
        two = spine_catalog.card_pictures(DATA, "girl04/2da3022")
        self.assertEqual([(p[0], p[5]) for p in two], [("l2dbg/bg_l2d_girl0430222_png.u", False),
                                                       ("l2dbg/bg_l2d_girl0430221_png.u", True)])
        # over pictures by sorting order: the boy on the bicycle (5) under the chain guard (9), which is a small one
        three = spine_catalog.card_pictures(DATA, "girl09/2da3022")
        self.assertEqual([p[6] for p in three], [0, 5, 9])
        self.assertLess(three[2][3], 1080)
        self.assertEqual(spine_catalog.card_pictures(DATA, "girl1002/2da01"), [])

    def test_list_arrangement(self):
        # English names, merged characters, sections, sketches under their girl, props, no title-girl duplicates
        import game_data
        tables = game_data.materialize(DATA, os.path.join(self.out, "tables"))
        c = catalog.build(DATA, self.out, tables)
        g = {x["girl"]: x for x in c["girls"]}
        self.assertEqual(g["girl101"]["name"], "Kiriko")                 # BoyName, not the code "tongzi"
        self.assertNotIn("girl117", g)                                   # Cecilia is shown with Allocer
        self.assertEqual(g["girl113"]["count"], 2)
        self.assertEqual({x["section"] for x in c["girls"] if x["girl"] in ("girl27", "girl201")}, {"custom"})
        self.assertEqual(g["title"]["section"], "title")
        self.assertEqual(g["props"]["section"], "props")
        m = {x["key"]: x for x in c["models"]}
        import oath_stars
        lab = oath_stars.label(tables)
        self.assertTrue(lab.endswith(" stars"))
        self.assertEqual((m["girl304/2da09"]["group"], m["girl304/2da09"]["name"]), ("girl09", lab))
        # all 16 core girls have one star picture: a Spine model (7 girls) or a still (the other 9)
        stars = {x["group"] for x in c["models"] if x["name"] == lab and x["kind"] == lab}
        self.assertEqual(stars, {"girl%02d" % i for i in range(1, 17)})
        self.assertEqual(m["girl13/stars"]["format"], "image")
        self.assertNotIn("girl09/stars", m)                              # girl 9 keeps her Spine model
        self.assertEqual(m["girl301/2da01"]["group"], "props")
        self.assertFalse(any(k.startswith("girl1002/") for k in m))       # each title screen shows them
        self.assertNotIn("girl118", g)                                   # Final Backup is Yui
        self.assertEqual((m["girl118/l2d01"]["group"], m["girl118/l2d01"]["name"]), ("girl16", "Final Backup"))

    def test_story_scenes_count_as_used(self):
        # the story scripts (com.u) load models through helpers: "call load_lielajin (2, ...)" = girl108/l2d02, the
        # end of chapter 5 (masterstroke_51202)
        import usage
        r = usage.story_refs(DATA)
        self.assertIn(2, r.get(108, ()))
        self.assertIn(2, r.get(107, ()))
        self.assertIn(80011, r.get(2, ()))
        self.assertIn(501701, r.get(7, ()))

    def test_live2d_skin_backdrop(self):
        # the suit table gives Live2D skins a background prefab too (GirlConfig:SetSpineBg): Eksistere's EX City
        import game_data
        tables = game_data.materialize(DATA, os.path.join(self.out, "tables"))
        self.assertEqual(spine_catalog.suit_bg_prefab(tables, "girl12/l2d7002"), "SpineBg/Girl12_2da7002")
        self.assertIsNone(spine_catalog.suit_bg_prefab(tables, "girl12/2da7001"))      # no background in the game
        d = os.path.join(self.out, "bd")
        os.makedirs(d)
        sc = spine_catalog.extract_live2d_backdrop(DATA, "girl12/l2d7002", d, "SpineBg/Girl12_2da7002")
        self.assertEqual(len(sc["back"]), 1)
        im = sc["back"][0]
        self.assertAlmostEqual(im["w"], 0.997, places=2)          # model units: the model canvas is 1 x 1.17
        self.assertTrue(os.path.isfile(os.path.join(d, im["file"])))

    def test_skin_world_unit(self):
        # particles with local scaling are sized in world units (10 = the screen's height); the game shows the model at
        # the scale of live2d/ui_pos.txt, so one world unit is 1 / scale of a model unit
        import game_data
        tables = game_data.materialize(DATA, os.path.join(self.out, "tables"))
        self.assertEqual(spine_catalog.suit_screen_scale(tables, "girl06/l2d7001"), 12.0)
        self.assertEqual(spine_catalog.suit_screen_scale(tables, "girl10/2da7001"), 0.35)
        self.assertEqual(spine_catalog.suit_screen_scale(tables, "girl10/2da9999"), 1.0)       # no row
        self.assertEqual(spine_catalog.suit_screen_scale(None, "girl06/l2d7001"), 1.0)
        d = os.path.join(self.out, "fw")
        os.makedirs(d)
        sc = spine_catalog.extract_live2d_backdrop(DATA, "girl06/l2d7001", d, "SpineBg/Girl06_2da7001", 12.0)
        with open(os.path.join(d, *sc["particles"].split("/")), encoding="utf-8") as f:
            rep = json.load(f)
        self.assertAlmostEqual(rep["world"], 1 / 12)
        trails = [s["trail"] for s in rep["systems"] if "trail" in s]      # the rockets' sparks
        self.assertEqual(len(trails), 6)
        for t in trails:
            self.assertEqual((t["ratio"], t["life"]["s"], t["sizeW"], t["inherit"], t["over"]["m"], t["gain"], t["blend"]),
                             (1.0, 0.2, True, False, 0, 2, "add"))
            self.assertTrue(os.path.isfile(os.path.join(d, os.path.dirname(sc["particles"]), t["tex"])))

    def test_spine_skin_touches(self):
        # a dress-up skin reacts to touch from the same tables as Live2D: own rows only, regions x100 (skeleton units)
        import game_data
        tables = game_data.materialize(DATA, os.path.join(self.out, "tables"))
        clips = ["Mgirl02_heilian", "Mgirl02_motou", "Mgirl02_stand"]
        b = catalog.behaviour("girl02/2da3017", {"motions": clips}, None, tables, spine=True)
        body = next(a for a in b["actions"] if a["action"] == "touchotherpine3017")
        self.assertEqual(body["release"][0][0]["clip"], "Mgirl02_heilian")
        self.assertTrue(all(-700 < v < 600 for v in body["region"]))     # inside the skeleton box
        self.assertEqual(b["look"], [])
        # the title girls (2da01) are not skins: no rows
        t = catalog.behaviour("girl201/2da01", {"motions": ["stand"]}, None, tables, spine=True)
        self.assertEqual(t["actions"], [])

    def test_skin_background(self):
        # the rain skin: one picture behind her, Bg (x 1.2, scale 0.175) / BackCard (17.9, 216 x 108 at 0.6), x100
        root, pics = spine_catalog.skin_background(DATA, "girl02/2da3017")
        self.assertEqual(root, "Girl02_2da3017")
        self.assertEqual([p[0] for p in pics], ["bg/bg_main_nurse02_png.u"])
        x, y, w, h = pics[0][2:]
        self.assertAlmostEqual(w, 2268.0, delta=1)
        self.assertAlmostEqual(h, 1134.0, delta=1)
        self.assertAlmostEqual(x, 433.25, delta=1)
        # two pictures in tree order: BackCard (10 under the Spine) first, BackCard2 (3 under it) second
        _, two = spine_catalog.skin_background(DATA, "girl06/2da7001")
        self.assertEqual([p[0] for p in two], ["l2dbg/bg_spine_girl067001_2_png.u", "l2dbg/bg_spine_girl067001_1_png.u"])
        self.assertIsNone(spine_catalog.skin_background(DATA, "girl02/2da5001"))   # no BgPrefab: no background in game
        self.assertEqual(spine_catalog._skin_group(["rain", "E_girl02_card3017", "BackEff", "Bg", "Girl02_2da3017"]), "back")
        self.assertEqual(spine_catalog._skin_group(["XX (7)", "e_girl05_2da7001_scale", "FrontEff", "Bg", "Girl05_2da7001"]), "front")

    def test_card_layout(self):
        x, y, s, src = spine_catalog.card_layout("girl08/2da3022", 1900)
        self.assertTrue(src.startswith("measured"))
        self.assertAlmostEqual(s, 1.0, delta=0.05)
        self.assertEqual(spine_catalog.card_layout("girl99/2da3999", 1000), (0.0, 0.0, spine_catalog.HALF_BOARD, "rule [INFER]"))
        self.assertEqual(spine_catalog.card_layout("girl99/2da3999", 1800)[2], 1.0)


class Stars(unittest.TestCase):
    def test_keys_and_label(self):
        import l2d_viewer
        import oath_stars
        self.assertEqual(l2d_viewer.key_format("girl13/stars"), "image")
        self.assertTrue(catalog.valid_key("girl13/stars"))
        self.assertFalse(catalog.valid_key("girl13/starsx"))
        self.assertFalse(oath_stars.is_key("girl130/stars"))
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out, True)
        self.assertEqual(oath_stars.label(out), "Oath stars")                  # no text table: the neutral label
        with open(os.path.join(out, "lang.json"), "w", encoding="utf-8") as f:
            json.dump({oath_stars.LABEL_KEY: "Some Mode"}, f)
        self.assertEqual(oath_stars.label(out), "Some Mode stars")
        self.assertEqual(oath_stars.find(out, out), {})                        # no oath scene: no rows

    def test_arrange_uses_the_label(self):
        m = {"key": "girl304/2da07", "kind": "Spine", "name": "Spine 07"}
        self.assertEqual(catalog.arrange(m, {}, "X stars"), "girl07")
        self.assertEqual((m["name"], m["kind"]), ("X stars", "X stars"))


@unittest.skipUnless(DATA and os.path.isfile(os.path.join(DATA, "scenes", "ssc_promise.u")), "set TH_GAME for the real data")
class StarsRealData(unittest.TestCase):
    def test_resolves_all_sixteen(self):
        import oath_stars
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out, True)
        girls = oath_stars.find(DATA, out)
        self.assertEqual(sorted(girls), ["girl%02d" % i for i in range(1, 17)])
        self.assertTrue(all(g["width"] > 0 and g["texture"] for g in girls.values()))
        d = os.path.join(out, "girl13")
        rep = oath_stars.extract(DATA, "girl13/stars", d)
        self.assertEqual((rep["width"], rep["height"]), (girls["girl13"]["width"], girls["girl13"]["height"]))
        self.assertTrue(oath_stars.current(d))
        self.assertEqual(json.load(open(os.path.join(d, "rig.json"), encoding="utf-8"))["renderers"][0]["sprite"], 0)


class Rig(unittest.TestCase):
    def test_hide_prefab_sources(self):
        import unity_rig
        n = lambda name, parent: {"name": name, "parent": parent, "active": True}   # noqa: E731
        nodes = [n("girl2", -1), n("girl2", -1), n("Effect", -1), n("GameObject", 2), n("girl2", 3), n("girl9", -1)]
        self.assertEqual(unity_rig.hide_prefab_sources(nodes), [0, 1])
        self.assertEqual([x["active"] for x in nodes], [False, False, True, True, True, True])


if __name__ == "__main__":
    unittest.main()
