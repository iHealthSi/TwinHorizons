"""Base body blush: the moc3 reader, the blush rule (synthetic), and the base-body-blush patch on Yui (girl16).

    TH_GAME=<game folder> python -m unittest test_base_blush.py

The real-data tests need the game folder (TH_GAME, with l2d/); without it they are skipped.
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import base_models  # noqa: E402
import moc3  # noqa: E402

DATA = os.path.join(os.environ["TH_GAME"], "data") if os.environ.get("TH_GAME") else ""
L2D = os.path.join(DATA, "l2d") if DATA else ""


def square_mesh(mid, x0, y0, x1, y1, flags=moc3.BLEND_MULTIPLY):
    return {"id": mid, "flags": flags, "texture": 0, "uvs": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
            "triangles": [(0, 1, 2), (0, 2, 3)]}


def image(fill, ring=None):
    """64x64 RGBA texture: a soft square at 16-48 of colour fill; ring: a hard outline of that colour instead."""
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (64, 64), (255, 255, 255, 0))
    d = ImageDraw.Draw(im)
    if ring:
        d.rectangle((16, 16, 47, 47), outline=ring + (255,), width=4)
    else:
        d.rectangle((16, 16, 47, 47), fill=fill + (120,))
    return im


class BlushRule(unittest.TestCase):
    SOFT = (230, 180, 170)

    def models(self, n, fill=None):
        m = square_mesh("blush", 0.25, 0.25, 0.75, 0.75)
        return {"l2d%02d" % (i + 1): ({"blush": m}, [image(fill or self.SOFT)]) for i in range(n)}

    def test_ring_art_unlike_every_outfit_is_replaced_inside_the_mesh_only(self):
        base = image(None, ring=(200, 120, 60))
        base.putpixel((2, 2), (1, 2, 3, 255))          # a texel outside the mesh stays
        fixes, det = base_models.blush_fixes([square_mesh("blush", 0.25, 0.25, 0.75, 0.75)], [base], self.models(3))
        self.assertEqual([f["id"] for f in fixes], ["blush"])
        f = fixes[0]
        base.paste(f["pixels"], f["box"][:2], f["mask"])
        self.assertEqual(base.getpixel((30, 30)), self.SOFT + (120,))
        self.assertEqual(base.getpixel((2, 2)), (1, 2, 3, 255))
        self.assertGreater(det["largest"], base_models.BLUSH_DIFF)

    def test_base_equal_to_one_outfit_is_left_alone(self):
        models = self.models(2)
        models["l2d09"] = ({"blush": square_mesh("blush", 0.25, 0.25, 0.75, 0.75)}, [image((90, 40, 40))])
        fixes, det = base_models.blush_fixes([square_mesh("blush", 0.25, 0.25, 0.75, 0.75)], [image((90, 40, 40))],
                                             models)
        self.assertEqual(fixes, [])
        self.assertEqual(det["largest"], 0.0)

    def test_normal_layers_and_layers_with_another_uv_box_are_not_compared(self):
        base = image(None, ring=(200, 120, 60))
        normal = square_mesh("blush", 0.25, 0.25, 0.75, 0.75, flags=0)
        self.assertEqual(base_models.blush_fixes([normal], [base], self.models(3))[0], [])
        moved = {"l2d%02d" % i: ({"blush": square_mesh("blush", 0.1, 0.1, 0.6, 0.6)}, [image(self.SOFT)]) for i in range(3)}
        self.assertEqual(base_models.blush_fixes([square_mesh("blush", 0.25, 0.25, 0.75, 0.75)], [base], moved)[0], [])

    def test_one_outfit_is_not_enough_and_disagreeing_outfits_are_skipped(self):
        base = image(None, ring=(200, 120, 60))
        mesh = square_mesh("blush", 0.25, 0.25, 0.75, 0.75)
        self.assertEqual(base_models.blush_fixes([mesh], [base], self.models(1))[0], [])
        mixed = {"a": ({"blush": mesh}, [image(self.SOFT)]), "b": ({"blush": mesh}, [image((20, 20, 200))]),
                 "c": ({"blush": mesh}, [image((20, 200, 20))])}
        fixes, det = base_models.blush_fixes([mesh], [base], mixed)
        self.assertEqual(fixes, [])
        self.assertEqual(det["fixed"][0]["skipped"], "the models disagree")


class Moc3Reader(unittest.TestCase):
    def test_refuses_other_files_and_versions(self):
        with self.assertRaises(moc3.Moc3Error):
            moc3.read(b"NOPE" + bytes(3000))
        with self.assertRaises(moc3.Moc3Error):
            moc3.read(b"MOC3" + bytes([3]) + bytes(3000))

    @unittest.skipUnless(L2D and os.path.isdir(os.path.join(L2D, "girl16")), "needs TH_GAME with l2d/girl16")
    def test_yui_cheek_layers_as_cubism_core_reports_them(self):
        import unity_l2d
        for suit in ("l2d00", "l2d01"):     # moc3 3.0 and 3.3
            meshes = {m["id"]: m for m in moc3.read(unity_l2d.Bundle(os.path.join(L2D, "girl16", suit + ".u")).moc3())}
            m = meshes["D_PSD_634"]
            self.assertEqual(m["flags"], 6)        # multiply + double-sided (Cubism Core constant flags)
            self.assertEqual([round(v, 4) for v in moc3.uv_box(m)], [0.2643, 0.0183, 0.3174, 0.0601])
            self.assertEqual((len(m["uvs"]), len(m["triangles"])), (14, 15))
        self.assertEqual((len(meshes), sum(moc3.is_multiply(x) for x in meshes.values())), (794, 23))


@unittest.skipUnless(L2D and os.path.isdir(os.path.join(L2D, "girl16")), "needs TH_GAME with l2d/girl16")
class YuiPatch(unittest.TestCase):
    def run_patch(self, girl):
        """Extract the base body, apply the default patches; (base-body-blush state, composed record)."""
        import patching
        import unity_l2d
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, girl)
            bundle = os.path.join(L2D, girl, "l2d00.u")
            unity_l2d.extract(bundle, out)
            rec = patching.sync(out, girl + "/l2d00", bundle, {})
            return patching.load_state(out)["base-body-blush"], rec

    def test_yui_cheeks_fixed_and_nothing_else(self):
        st, rec = self.run_patch("girl16")
        self.assertTrue(st["applied"], st.get("reason") or st.get("failed"))
        self.assertEqual(sorted(r["id"] for r in st["details"]["fixed"]), ["D_PSD_634", "D_PSD_635"])
        self.assertEqual(rec["textures"], ["patches/base-body-blush/textures/texture_00.png"])

    def test_a_base_body_with_finished_blush_is_left_alone(self):
        st, _ = self.run_patch("girl04")
        self.assertFalse(st["applied"], st.get("failed"))
        self.assertNotIn("failed", st)


if __name__ == "__main__":
    unittest.main()
