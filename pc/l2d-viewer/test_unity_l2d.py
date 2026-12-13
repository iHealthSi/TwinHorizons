"""Decoder checks: synthetic clips (no game data needed), real game clips (TH_GAME), and a comparison with an
independent extraction of the same model (L2D_REFERENCE).

L2D_REFERENCE is the folder of girl04/l2d00 in a public Live2D collection extracted with another tool (it holds
l2d00.u.moc3, l2d00.u.physics3.json and motions/). Our decode of <TH_GAME>/data/l2d/girl04/l2d00.u must give the
same moc3, the same physics rig and the same clip values at the keys. (Between keys the two differ on purpose: the
game's clips ease between keys, the collection's copy is linear there.)

    TH_GAME=<game folder> [L2D_REFERENCE=<folder>] python -m unittest test_unity_l2d.py
"""
import json
import math
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

DATA = os.path.join(os.environ["TH_GAME"], "data") if os.environ.get("TH_GAME") else ""
BUNDLE = os.path.join(DATA, "l2d", "girl04", "l2d00.u") if DATA else ""
TRUTH = os.environ.get("L2D_REFERENCE", "")


def _json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def seg_value(s, t):
    """motion3 value at time t, used only at key times (no interpolation needed there)."""
    px, py, i = s[0], s[1], 2
    if t <= px + 1e-9:
        return py
    while i < len(s):
        typ = s[i]
        n = 7 if typ == 1 else 3
        x, y = s[i + n - 2], s[i + n - 1]
        if abs(t - x) < 1e-6:
            return y
        i += n
    return None


def key_times(s):
    out, i = [s[0]], 2
    while i < len(s):
        n = 7 if s[i] == 1 else 3
        out.append(s[i + n - 2])
        i += n
    return out


@unittest.skipUnless(BUNDLE and TRUTH and os.path.isfile(BUNDLE) and os.path.isdir(TRUTH),
                     "TH_GAME or L2D_REFERENCE not set")
class DecodeMatchesReference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import unity_l2d
        cls.tmp = tempfile.TemporaryDirectory()
        cls.rep = unity_l2d.extract(BUNDLE, cls.tmp.name)
        cls.out = cls.tmp.name

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_moc3_unscrambled_identical(self):
        # The bundle's moc3 is scrambled (CubismMoc.encrypt); unscrambled it equals the clean reference byte for byte.
        self.assertTrue(self.rep["mocEncrypted"])
        with open(os.path.join(self.out, "l2d00.moc3"), "rb") as a, open(os.path.join(TRUTH, "l2d00.u.moc3"), "rb") as b:
            self.assertEqual(a.read(), b.read())

    def test_unscramble_is_self_inverse(self):
        import unity_l2d
        data = bytes(range(256)) * 200
        self.assertEqual(unity_l2d.unscramble_moc(unity_l2d.unscramble_moc(data)), data)
        self.assertNotEqual(unity_l2d.unscramble_moc(data), data)

    def test_physics_rig_identical(self):
        ours = _json(os.path.join(self.out, "l2d00.physics3.json"))["PhysicsSettings"]
        ref = _json(os.path.join(TRUTH, "l2d00.u.physics3.json"))["PhysicsSettings"]
        self.assertEqual(len(ours), len(ref))
        for a, b in zip(ours, ref):
            self.assertEqual([i["Source"]["Id"] for i in a["Input"]], [i["Source"]["Id"] for i in b["Input"]])
            for x, y in zip(a["Input"], b["Input"]):
                self.assertAlmostEqual(x["Weight"], y["Weight"], places=4)
                self.assertEqual((x["Type"], x["Reflect"]), (y["Type"], y["Reflect"]))
            for x, y in zip(a["Output"], b["Output"]):
                self.assertEqual((x["Destination"]["Id"], x["VertexIndex"], x["Type"]),
                                 (y["Destination"]["Id"], y["VertexIndex"], y["Type"]))
                self.assertAlmostEqual(x["Weight"], y["Weight"], places=4)
                self.assertAlmostEqual(x["Scale"], y["Scale"], places=4)
            self.assertEqual(len(a["Vertices"]), len(b["Vertices"]))
            for x, y in zip(a["Vertices"], b["Vertices"]):
                for k in ("Mobility", "Delay", "Acceleration", "Radius"):
                    self.assertAlmostEqual(x[k], y[k], places=4)
            for q in ("Position", "Angle"):
                for k in ("Minimum", "Default", "Maximum"):
                    self.assertAlmostEqual(a["Normalization"][q][k], b["Normalization"][q][k], places=4)

    def test_stand_clip_matches_at_keys(self):
        ours = _json(os.path.join(self.out, "motions", "Mgirl04_stand.motion3.json"))
        ref = _json(os.path.join(TRUTH, "motions", "Mgirl04_stand.motion3.json"))
        self.assertAlmostEqual(ours["Meta"]["Duration"], ref["Meta"]["Duration"], places=4)
        mine = {(c["Target"], c["Id"]): c["Segments"] for c in ours["Curves"]}
        checked = 0
        for c in ref["Curves"]:
            if c["Target"] != "Parameter":
                continue
            s = mine.get(("Parameter", c["Id"]))
            self.assertIsNotNone(s, c["Id"])
            for t in key_times(c["Segments"]):
                want = seg_value(c["Segments"], t)
                got = seg_value(s, t)
                if got is None:      # our key grid can be finer; evaluate our curve there
                    import importlib
                    got = _eval(s, t)
                self.assertTrue(math.isclose(got, want, abs_tol=2e-3), "%s at %.3f: %s vs %s" % (c["Id"], t, got, want))
                checked += 1
        self.assertGreater(checked, 100)


FLT_MAX = 3.4028234663852886e38


def _streamed_words(frames):
    """frames: [(time, [(curve, a, b, c, d), ...]), ...] -> the uint32 words of m_StreamedClip.data."""
    import struct
    raw = b""
    for t, keys in frames:
        raw += struct.pack("<fI", t, len(keys))
        for k in keys:
            raw += struct.pack("<iffff", *k)
    return list(struct.unpack("<%dI" % (len(raw) // 4), raw))


def _clip(streamed, n_stream, dense, const, bindings, stop=1.0, loop=False):
    return {
        "m_Name": "synthetic", "m_SampleRate": 30.0,
        "m_MuscleClip": {"m_StartTime": 0.0, "m_StopTime": stop, "m_LoopTime": int(loop), "m_Clip": {"data": {
            "m_StreamedClip": {"curveCount": n_stream, "data": _streamed_words(streamed)},
            "m_DenseClip": dense,
            "m_ConstantClip": {"data": const}}}},
        "m_ClipBindingConstant": {"genericBindings": bindings},
    }


class SyntheticClips(unittest.TestCase):
    """Clip branches the game's bundles never use (scan 2026-11-28 of all 12,768 clips: no DenseClip curve, no
    PPtr binding), and the key exactly at the stop time (946 such jumps in about 300 clips)."""

    @classmethod
    def setUpClass(cls):
        import unity_l2d
        cls.u = unity_l2d
        cls.b = unity_l2d.Bundle.__new__(unity_l2d.Bundle)   # clip_to_motion3 needs no loaded bundle
        cls.paths = {1: "Root/Parameters/ParamA", 2: "Root/Parameters/ParamB", 3: "Root/Parts/PartC",
                     4: "Root/Parts/PartD"}

    def binding(self, path, attr, pptr=False):
        return {"path": path, "attribute": attr, "isPPtrCurve": 1 if pptr else 0}

    def test_dense_constant_and_pptr(self):
        u = self.u
        dense = {"m_CurveCount": 1, "m_SampleRate": 2.0, "m_BeginTime": 0.0, "m_FrameCount": 3,
                 "m_SampleArray": [0.0, 0.5, 1.0]}
        tt = _clip([(-FLT_MAX, [(0, 0, 0, 0, 0.0)])], 1, dense, [0.25],
                   [self.binding(1, u.ATTR_VALUE), self.binding(2, u.ATTR_VALUE), self.binding(3, u.ATTR_OPACITY),
                    self.binding(4, 0, pptr=True)])
        m = self.b.clip_to_motion3(tt, self.paths)
        curves = {c["Id"]: c for c in m["Curves"]}
        self.assertEqual(sorted(curves), ["ParamA", "ParamB", "PartC"])     # the PPtr binding is left out
        self.assertEqual(m["_unknownBindings"], 0)
        self.assertEqual(curves["ParamB"]["Segments"], [0.0, 0.0, 0, 0.5, 0.5, 0, 1.0, 1.0])  # dense: linear samples
        self.assertEqual(curves["PartC"]["Target"], "PartOpacity")
        self.assertEqual(curves["PartC"]["Segments"], [0.0, 0.25, 0, 1.0, 0.25])          # constant
        self.assertEqual(m["Meta"]["CurveCount"], 3)
        self.assertEqual(m["Meta"]["TotalSegmentCount"], 1 + 2 + 1)

    def test_curves_come_out_in_framework_order(self):
        # Unity binds Parameter, PartOpacity, Parameter; the Cubism framework would skip the last Parameter curve
        u = self.u
        tt = _clip([], 0, {"m_CurveCount": 0, "m_SampleRate": 0, "m_BeginTime": 0, "m_FrameCount": 0,
                           "m_SampleArray": []}, [0.1, 0.2, 0.3],
                   [self.binding(1, u.ATTR_VALUE), self.binding(3, u.ATTR_OPACITY), self.binding(2, u.ATTR_VALUE)])
        curves = self.b.clip_to_motion3(tt, self.paths)["Curves"]
        self.assertEqual([(c["Target"], c["Id"]) for c in curves],
                         [("Parameter", "ParamA"), ("Parameter", "ParamB"), ("PartOpacity", "PartC")])
        self.assertEqual([c["Segments"][1] for c in curves], [0.1, 0.3, 0.2])   # each keeps its own data

    def test_dense_starts_late_and_ends_early(self):
        u = self.u
        dense = {"m_CurveCount": 2, "m_SampleRate": 4.0, "m_BeginTime": 0.25, "m_FrameCount": 2,
                 "m_SampleArray": [1.0, 2.0, 3.0, 4.0]}   # frame-major: (col0, col1) per frame
        tt = _clip([], 0, dense, [], [self.binding(1, u.ATTR_VALUE), self.binding(2, u.ATTR_VALUE)])
        curves = {c["Id"]: c["Segments"] for c in self.b.clip_to_motion3(tt, self.paths)["Curves"]}
        # a motion3 curve starts at time 0: flat up to the first sample, flat after the last one
        self.assertEqual(curves["ParamA"], [0.0, 1.0, 0, 0.25, 1.0, 0, 0.5, 3.0, 0, 1.0, 3.0])
        self.assertEqual(curves["ParamB"], [0.0, 2.0, 0, 0.25, 2.0, 0, 0.5, 4.0, 0, 1.0, 4.0])

    def test_dense_samples_outside_the_clip(self):
        # samples before the start and after the stop: the curve takes the interpolated values at 0 and at the end
        s = self.u.Bundle.linear_segments([(-0.5, 0.0), (0.5, 2.0), (1.5, 4.0)], 1.0)
        self.assertEqual(s, [0.0, 1.0, 0, 0.5, 2.0, 0, 1.0, 3.0])

    def stop_key_clip(self, loop):
        # value rises linearly 0 -> 1 over the clip, then the key at the stop time jumps to -1 (as in the cutscene
        # copy of girl04 l2d04 Mgirl04_haixiu_a)
        return _clip([(-FLT_MAX, [(0, 0, 0, 0, 0.0)]), (0.0, [(0, 0, 0, 1.0, 0.0)]), (1.0, [(0, 0, 0, 0, -1.0)])],
                     1, {"m_CurveCount": 0, "m_SampleRate": 0, "m_BeginTime": 0, "m_FrameCount": 0,
                         "m_SampleArray": []}, [], [self.binding(1, self.u.ATTR_VALUE)], loop=loop)

    def test_key_at_stop_ends_a_clip_that_does_not_loop(self):
        s = self.b.clip_to_motion3(self.stop_key_clip(loop=False), self.paths)["Curves"][0]["Segments"]
        self.assertAlmostEqual(_eval(s, 0.5), 0.5, places=5)
        self.assertEqual(s[-3:], [2, 1.0, -1.0])
        self.assertEqual(_eval(s, 1.0 + 1e-9), -1.0)

    def test_key_at_stop_of_a_looping_clip_is_never_shown(self):
        # a looping clip wraps to the start at the stop time: no step at the end, the curve ends on its cubic
        s = self.b.clip_to_motion3(self.stop_key_clip(loop=True), self.paths)["Curves"][0]["Segments"]
        self.assertNotIn(2, _seg_types(s))
        self.assertEqual(s[-2:], [1.0, 1.0])

    def test_key_after_stop_is_not_reached(self):
        # keys at 9.433 s on a clip that stops at 9.430 s (Mgirl04_hengge_a): the curve ends on the previous key's
        # cubic, no jump
        ks = [(-FLT_MAX, 0, 0, 0, 0.0), (0.0, 0, 0, 1.0, 0.0), (1.003, 0, 0, 0, 5.0)]
        s = self.u.Bundle.streamed_segments(ks, 0.0, 1.0)
        self.assertNotIn(2, _seg_types(s))
        self.assertAlmostEqual(s[-1], 1.0, places=5)
        self.assertAlmostEqual(s[-2], 1.0, places=5)


def _seg_types(s):
    out, i = [], 2
    while i < len(s):
        out.append(s[i])
        i += 7 if s[i] == 1 else 3
    return out


GIRL04_L2D04 = os.path.join(DATA, "l2d", "girl04", "l2d04.u") if DATA else ""


@unittest.skipUnless(GIRL04_L2D04 and os.path.isfile(GIRL04_L2D04), "TH_GAME (game folder) not set")
class StopKeyInGameClip(unittest.TestCase):
    def test_looping_haixiu_a_keeps_its_end(self):
        # the cutscene copy of Mgirl04_haixiu_a (object -534643569632388408, controller *_cartoon_full) loops;
        # curves 22 and 23 run to 1 and their keys at the stop time (4.333 s) jump to -1, which the loop never shows
        import unity_l2d
        b = unity_l2d.Bundle(GIRL04_L2D04)
        o = next(o for o in b.objs if o.path_id == -534643569632388408)
        tt = o.read_typetree()
        self.assertTrue(tt["m_MuscleClip"]["m_LoopTime"])
        m = b.clip_to_motion3(tt, b.paths())
        curves = {c["Id"]: c["Segments"] for c in m["Curves"]}
        for pid in ("PARAM_HEAD_SPECIAL1", "PARAM_HEAD_SPECIAL2"):
            self.assertNotEqual(_seg_types(curves[pid])[-1], 2, pid)
            self.assertEqual(curves[pid][-2:], [4.333, 1.0], pid)


GIRL111_L2D999 = os.path.join(DATA, "l2d", "girl111", "l2d999.u") if DATA else ""


@unittest.skipUnless(GIRL111_L2D999 and os.path.isfile(GIRL111_L2D999), "TH_GAME without l2d/girl111/l2d999.u")
class BundleWithoutModel(unittest.TestCase):
    def test_raises_an_ordinary_error(self):
        # 363 bytes: an AssetBundle and a TextAsset "encrypt". SystemExit here ended the bulk unpack thread at model
        # 331 of 344 and left the Settings page on "running" (2026-11-29)
        import unity_l2d
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(unity_l2d.NoModelError) as cm:
                unity_l2d.extract(GIRL111_L2D999, os.path.join(tmp, "out"))
            self.assertIsInstance(cm.exception, Exception)
            self.assertIn("no CubismMoc", str(cm.exception))


def _eval(s, t):
    px, py, i = s[0], s[1], 2
    while i < len(s):
        typ = s[i]
        if typ == 1:
            c1, c2, x, y = s[i + 2], s[i + 4], s[i + 5], s[i + 6]
            if t <= x:
                k = (t - px) / (x - px)
                u = 1 - k
                return u * u * u * py + 3 * u * u * k * c1 + 3 * u * k * k * c2 + k * k * k * y
            px, py, i = x, y, i + 7
        else:
            x, y = s[i + 1], s[i + 2]
            if t <= x:
                return py if typ == 2 else py + (t - px) / (x - px) * (y - py)
            px, py, i = x, y, i + 3
    return py


if __name__ == "__main__":
    unittest.main()
