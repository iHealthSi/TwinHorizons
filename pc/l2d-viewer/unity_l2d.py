"""A game Live2D bundle -> a standard Cubism model folder.

    python unity_l2d.py <bundle.u> <out dir>

A card bundle (<game data>/l2d/girlNN/l2d<suit>.u) holds the Unity side of a Cubism model:
  * CubismMoc MonoBehaviour      -> the raw .moc3 bytes in a byte[]
  * Texture2D texture_00..       -> the atlas pages
  * CubismPhysicsController      -> the physics rig (written as physics3.json)
  * AnimationClip x N            -> Unity curves on CubismParameter.Value / CubismPart.Opacity (motion3.json each)
  * AnimatorController           -> the state machine that picks the clips (animator.json)

Output (all standard Cubism 3+ files, so any Live2D viewer can load them):
  <name>.moc3, textures/texture_00.png, <name>.physics3.json, motions/<clip>.motion3.json,
  <name>.model3.json, animator.json, extract.json (counts, warnings).

How the clips are decoded: Unity stores released clips as a StreamedClip (per key a cubic polynomial
f(x) = a x^3 + b x^2 + c x + d, x = time since the key), a DenseClip (samples) and a ConstantClip. Each cubic is
written as one exact Bezier segment (control values at 1/3 and 2/3 of the segment, which is exact for a cubic in a
linear time base). Binding: genericBindings[i] -> curve i in the order streamed, dense, constant; path = CRC32 of
the GameObject path under the model root ("Parameters/PARAM_ANGLE_X"), attribute = CRC32("Value") for a parameter,
CRC32("Opacity") for a part.

Field layouts come from the game's own scripts (class names and fields of the 0.1.3 APK's IL2CPP metadata,
Live2D/Cubism/Framework/Physics/*.cs): note the two bools (Active, Inited) after each sub-rig's Normalization,
a game addition to the Cubism SDK.

Needs UnityPy.
"""
import json
import math
import os
import struct
import sys
import zlib

import UnityPy

ATTR_VALUE = zlib.crc32(b"Value")
ATTR_OPACITY = zlib.crc32(b"Opacity")
STOP_KEY_TOL = 1e-5  # seconds; key and stop times are float32 (resolution ~5e-7 s at 10 s)
EXTRACTOR_VERSION = 8  # bump when the output changes: cached models are extracted again (4: end step on every
# clip, withdrawn; 5: end step only on clips that do not loop, dense curve start; 7: base bodies borrow clips,
# base_models.py; 8: curves in target order)

# The Cubism framework reads a motion's curves as one run of Model curves, then one run of Parameter curves, then
# one run of PartOpacity curves, and each run stops at the first curve of another type (cubismmotion.ts
# doUpdateParameters, the loops at lines 453, 474 and 620). Unity's binding order mixes them (916 of 1238 cached
# clips had Parameter curves after PartOpacity ones, e.g. Mgirl16_stand: 20 Parameter, 20 PartOpacity, 126
# Parameter), so the live viewer skipped those curves; the export path applies every curve and was not affected.
TARGET_ORDER = {"Model": 0, "Parameter": 1, "PartOpacity": 2}


class NoModelError(ValueError):
    """The bundle holds no usable Live2D model (no CubismMoc, or one that is not moc3). An ordinary exception, so a
    caller's `except Exception` records it and goes on (SystemExit here stopped the bulk unpack thread for good)."""


def sort_curves(curves):
    """In place, stable: Model, Parameter, PartOpacity (the order the framework reads)."""
    curves.sort(key=lambda c: TARGET_ORDER.get(c["Target"], 3))
    return curves
COMPONENT = {0: "X", 1: "Y", 2: "Angle"}


class Reader:
    """Little-endian reader for Unity's serialized MonoBehaviour data (no type tree in these bundles)."""

    def __init__(self, data):
        self.b, self.p = data, 0

    def i32(self):
        v = struct.unpack_from("<i", self.b, self.p)[0]
        self.p += 4
        return v

    def f32(self):
        v = struct.unpack_from("<f", self.b, self.p)[0]
        self.p += 4
        return v

    def i64(self):
        v = struct.unpack_from("<q", self.b, self.p)[0]
        self.p += 8
        return v

    def align(self):
        self.p = (self.p + 3) & ~3

    def boolean(self):
        v = self.b[self.p]
        self.p += 1
        self.align()
        return bool(v)

    def string(self):
        n = self.i32()
        v = self.b[self.p:self.p + n].decode("utf-8")
        self.p += n
        self.align()
        return v

    def bytes_(self):
        n = self.i32()
        v = self.b[self.p:self.p + n]
        self.p += n
        self.align()
        return v

    def pptr(self):
        return self.i32(), self.i64()

    def v2(self):
        return {"X": self.f32(), "Y": self.f32()}

    def header(self):
        """MonoBehaviour base fields: m_GameObject, m_Enabled, m_Script, m_Name."""
        self.pptr()
        self.boolean()
        script = self.pptr()
        name = self.string()
        return script, name


MOC_SWAP_START, MOC_SWAP_STEP, MOC_SWAP_DIST = 4082, 8154, 4072


def unscramble_moc(data):
    """Undo the game's moc3 scrambling (a self-inverse swap of single bytes; see Bundle.moc3)."""
    a = bytearray(data)
    p = MOC_SWAP_START
    while p + MOC_SWAP_DIST < len(a):
        a[p], a[p + MOC_SWAP_DIST] = a[p + MOC_SWAP_DIST], a[p]
        p += MOC_SWAP_STEP
    return bytes(a)


def r6(v):
    """Rounded float for JSON (6 significant digits after the point is below one pixel of any parameter)."""
    if v is None or not math.isfinite(v):
        return 0.0
    return round(float(v), 6)


class Bundle:
    def __init__(self, path):
        self.path = path
        self.env = UnityPy.load(path)
        self.objs = list(self.env.objects)
        self.scripts = {}
        for o in self.objs:
            if o.type.name == "MonoScript":
                self.scripts[o.path_id] = o.read_typetree()["m_ClassName"]
        self.warnings = []

    def monobehaviours(self, cls):
        for o in self.objs:
            if o.type.name != "MonoBehaviour":
                continue
            r = Reader(o.get_raw_data())
            script, _ = r.header()
            if self.scripts.get(script[1]) == cls:
                yield o, r

    # ---------------------------------------------------------------- hierarchy
    def paths(self):
        """CRC32 of every GameObject path under each root -> path text."""
        tfs, names = {}, {}
        for o in self.objs:
            if o.type.name == "Transform":
                tfs[o.path_id] = o.read_typetree()
            elif o.type.name == "GameObject":
                names[o.path_id] = o.read_typetree()["m_Name"]
        out = {}
        roots = []
        for tid, t in tfs.items():
            if t["m_Father"]["m_PathID"] == 0:
                roots.append(tid)

        def walk(tid, prefix):
            for c in tfs[tid]["m_Children"]:
                cid = c["m_PathID"]
                if cid not in tfs:
                    continue
                p = (prefix + "/" if prefix else "") + names.get(tfs[cid]["m_GameObject"]["m_PathID"], "?")
                out[zlib.crc32(p.encode("utf-8"))] = p
                walk(cid, p)

        for r in roots:
            walk(r, "")
        self.root_names = [names.get(tfs[r]["m_GameObject"]["m_PathID"], "?") for r in roots]
        return out

    # ---------------------------------------------------------------- moc3
    def moc3(self):
        """The moc3 bytes, unscrambled. The game's CubismMoc has a bool `encrypt` after `_bytes` (game script
        Live2D/Cubism/Core/CubismMoc.cs: DoEncrypt). When set, single bytes are swapped: byte p with byte p + 4072
        for every p = 4082 + 8154 k. Measured 2026-11-28: girl04 l2d00 and l2d01 unscrambled this way are byte for
        byte the clean moc3 of an independent extraction (assets/live2d-models). Left scrambled, one value per
        affected drawable is wrong: a texture index of 18 (black eyelid on l2d01), mask counts, UVs, indices."""
        for o, r in self.monobehaviours("CubismMoc"):
            data = r.bytes_()
            if not data.startswith(b"MOC3"):
                raise NoModelError("CubismMoc byte[] does not start with MOC3 in " + self.path)
            encrypted = r.p < len(r.b) and r.boolean()
            self.moc_encrypted = encrypted
            if encrypted:
                data = unscramble_moc(data)
            return data
        raise NoModelError("no CubismMoc in " + self.path)

    # ---------------------------------------------------------------- textures
    def textures(self):
        out = []
        for o in self.objs:
            if o.type.name == "Texture2D":
                d = o.read()
                out.append((d.m_Name, d))
        out.sort(key=lambda t: t[0])
        return out

    # ---------------------------------------------------------------- physics
    def physics(self):
        for o, r in self.monobehaviours("CubismPhysicsController"):
            settings = []
            for _ in range(r.i32()):
                inputs, outputs, verts = [], [], []
                for _ in range(r.i32()):
                    src = r.string()
                    r.v2()            # ScaleOfTranslation (derived at load)
                    r.f32()           # AngleScale (derived at load)
                    weight = r.f32()
                    typ = COMPONENT.get(r.i32(), "X")
                    refl = r.boolean()
                    inputs.append({"Source": {"Target": "Parameter", "Id": src}, "Weight": r6(weight),
                                   "Type": typ, "Reflect": refl})
                for _ in range(r.i32()):
                    dst = r.string()
                    vi = r.i32()
                    ts = r.v2()
                    angle_scale = r.f32()
                    weight = r.f32()
                    typ = COMPONENT.get(r.i32(), "X")
                    refl = r.boolean()
                    scale = angle_scale if typ == "Angle" else (ts["X"] if typ == "X" else ts["Y"])
                    outputs.append({"Destination": {"Target": "Parameter", "Id": dst}, "VertexIndex": vi,
                                    "Scale": r6(scale), "Weight": r6(weight), "Type": typ, "Reflect": refl})
                for _ in range(r.i32()):
                    pos = r.v2()
                    verts.append({"Position": {"X": r6(pos["X"]), "Y": r6(pos["Y"])}, "Mobility": r6(r.f32()),
                                  "Delay": r6(r.f32()), "Acceleration": r6(r.f32()), "Radius": r6(r.f32())})
                pmax, pmin, pdef = r.f32(), r.f32(), r.f32()
                amax, amin, adef = r.f32(), r.f32(), r.f32()
                r.boolean()   # Active (game field)
                r.boolean()   # Inited (game field)
                settings.append({
                    "Id": "PhysicsSetting%d" % (len(settings) + 1),
                    "Input": inputs, "Output": outputs, "Vertices": verts,
                    "Normalization": {"Position": {"Minimum": r6(pmin), "Default": r6(pdef), "Maximum": r6(pmax)},
                                      "Angle": {"Minimum": r6(amin), "Default": r6(adef), "Maximum": r6(amax)}},
                })
            if r.p != len(r.b):
                self.warnings.append("physics: %d of %d bytes read" % (r.p, len(r.b)))
            return {
                "Version": 3,
                "Meta": {
                    "PhysicsSettingCount": len(settings),
                    "TotalInputCount": sum(len(s["Input"]) for s in settings),
                    "TotalOutputCount": sum(len(s["Output"]) for s in settings),
                    "VertexCount": sum(len(s["Vertices"]) for s in settings),
                    "EffectiveForces": {"Gravity": {"X": 0, "Y": -1}, "Wind": {"X": 0, "Y": 0}},
                    "PhysicsDictionary": [{"Id": s["Id"], "Name": s["Output"][0]["Destination"]["Id"]
                                           if s["Output"] else s["Id"]} for s in settings],
                },
                "PhysicsSettings": settings,
            }
        return None

    # ---------------------------------------------------------------- start values
    def start_values(self):
        """CubismParameter.Value and CubismPart.Opacity as saved in the prefab (game scripts: _unmanagedIndex int,
        then Value / Opacity float; CubismParameter also a bool disablePhysics). Unity keeps these as the baseline:
        a parameter no clip animates stays at its prefab value (girl04 l2d01: PARAM_MOUTH_DEFORM_SPECIAL -1, else
        the tongue shows). The moc3 defaults are not the game's start state."""
        names = {}
        for o in self.objs:
            if o.type.name == "GameObject":
                names[o.path_id] = o.read_typetree()["m_Name"]
        params, parts = {}, {}
        for o in self.objs:
            if o.type.name != "MonoBehaviour":
                continue
            r = Reader(o.get_raw_data())
            go = r.pptr()
            r.boolean()
            script = r.pptr()
            r.string()
            cls = self.scripts.get(script[1])
            if cls == "CubismParameter":
                r.i32()
                params[names.get(go[1], "?")] = r6(r.f32())
            elif cls == "CubismPart":
                r.i32()
                parts[names.get(go[1], "?")] = r6(r.f32())
        return {"Parameters": params, "Parts": parts}

    # ---------------------------------------------------------------- clips
    def clips(self, paths):
        # A bundle can hold two clips of one name with different data: one for the screens (controller
        # *_ui_full) and one for cutscenes (*_cartoon_full); 148 of 341 bundles do (review 2026-11-28). The
        # viewer shows the screens, so the clip the ui controller lists wins; else the first one.
        preferred = set()
        for o in self.objs:
            if o.type.name == "AnimatorController":
                tt = o.read_typetree()
                if tt["m_Name"].lower().endswith("_ui_full"):
                    preferred.update(p["m_PathID"] for p in tt["m_AnimationClips"])
        out = {}
        for o in self.objs:
            if o.type.name != "AnimationClip":
                continue
            tt = o.read_typetree()
            name = tt["m_Name"]
            if name in out and (out[name][0] in preferred or o.path_id not in preferred):
                continue
            try:
                out[name] = (o.path_id, self.clip_to_motion3(tt, paths))
            except Exception as e:  # keep going: one bad clip must not stop the model
                self.warnings.append("clip %s: %s" % (name, e))
        return out

    def clip_to_motion3(self, tt, paths):
        mc = tt["m_MuscleClip"]
        clip = mc["m_Clip"]["data"]
        start, stop = float(mc["m_StartTime"]), float(mc["m_StopTime"])
        duration = max(stop - start, 1e-6)
        fps = float(tt["m_SampleRate"]) or 30.0

        # streamed curves: per curve a list of (time, a, b, c, d)
        sc = clip["m_StreamedClip"]
        n_stream = int(sc["curveCount"])
        raw = struct.pack("<%dI" % len(sc["data"]), *sc["data"])
        keys = [[] for _ in range(n_stream)]
        pos = 0
        while pos + 8 <= len(raw):
            t, n = struct.unpack_from("<fI", raw, pos)
            pos += 8
            for _ in range(n):
                idx, a, b, c, d = struct.unpack_from("<iffff", raw, pos)
                pos += 20
                if 0 <= idx < n_stream:
                    keys[idx].append((t, a, b, c, d))

        dense = clip["m_DenseClip"]
        n_dense = int(dense["m_CurveCount"])
        dense_rate = float(dense["m_SampleRate"]) or fps
        dense_begin = float(dense["m_BeginTime"])
        dense_frames = int(dense["m_FrameCount"])
        samples = dense["m_SampleArray"]
        const = clip["m_ConstantClip"]["data"]

        curves = []
        unknown = 0
        for i, g in enumerate(tt["m_ClipBindingConstant"]["genericBindings"]):
            if g.get("isPPtrCurve"):
                continue
            path = paths.get(g["path"])
            if path is None:
                unknown += 1
                continue
            leaf = path.rsplit("/", 1)[-1]
            if g["attribute"] == ATTR_VALUE:
                target = "Parameter"
            elif g["attribute"] == ATTR_OPACITY:
                target = "PartOpacity"
            else:
                unknown += 1
                continue
            if i < n_stream:
                segs = self.streamed_segments(keys[i], start, stop, end_step=not mc.get("m_LoopTime"))
            elif i < n_stream + n_dense:
                col = i - n_stream
                pts = []
                for f in range(dense_frames):
                    pts.append((dense_begin + f / dense_rate - start, samples[f * n_dense + col]))
                segs = self.linear_segments(pts, duration)
            else:
                k = i - n_stream - n_dense
                v = const[k] if k < len(const) else 0.0
                segs = [0.0, r6(v), 0, r6(duration), r6(v)]
            curves.append({"Target": target, "Id": leaf, "Segments": segs})

        sort_curves(curves)
        seg_count = sum(self.count_segments(c["Segments"]) for c in curves)
        point_count = sum(self.count_points(c["Segments"]) for c in curves)
        return {
            "Version": 3,
            "Meta": {"Duration": r6(duration), "Fps": fps, "Loop": bool(mc.get("m_LoopTime")),
                     "AreBeziersRestricted": True, "CurveCount": len(curves),
                     "TotalSegmentCount": seg_count, "TotalPointCount": point_count,
                     "UserDataCount": 0, "TotalUserDataSize": 0},
            "Curves": curves,
            "_unknownBindings": unknown,
        }

    @staticmethod
    def streamed_segments(ks, start, stop, end_step=False):
        """Cubic keys -> motion3 segments, one exact Bezier per key interval. end_step: the clip does not loop,
        so a key at the stop time sets the final value."""
        ks = [k for k in ks if math.isfinite(k[0])] or ks[:1]
        if not ks:
            return [0.0, 0.0, 0, r6(stop - start), 0.0]
        ks.sort(key=lambda k: k[0])

        def ev(k, t):
            x = t - k[0] if math.isfinite(k[0]) else 0.0
            return ((k[1] * x + k[2]) * x + k[3]) * x + k[4]

        def slope(k, t):
            x = t - k[0] if math.isfinite(k[0]) else 0.0
            return (3 * k[1] * x + 2 * k[2]) * x + k[3]

        end = stop
        # key times clipped to [start, stop]
        times = [max(start, min(end, k[0])) for k in ks]
        segs = [0.0, r6(ev(ks[0], times[0]))]
        cur = ev(ks[0], times[0])
        for j, k in enumerate(ks):
            t0 = times[j]
            t1 = times[j + 1] if j + 1 < len(ks) else end
            if t1 <= t0 + 1e-6:
                continue
            h = t1 - t0
            v0 = ev(k, t0)
            if abs(v0 - cur) > 1e-4:  # a jump at the key: stepped to the new value
                segs += [2, r6(t0 - start), r6(v0)]
            v1 = ev(k, t1)
            const = k[1] == 0 and k[2] == 0 and k[3] == 0
            if const:
                segs += [0, r6(t1 - start), r6(v1)]
            else:
                c1 = v0 + slope(k, t0) * h / 3
                c2 = v1 - slope(k, t1) * h / 3
                segs += [1, r6(t0 - start + h / 3), r6(c1), r6(t0 - start + 2 * h / 3), r6(c2), r6(t1 - start), r6(v1)]
            cur = v1
        if len(segs) == 2:
            segs += [0, r6(end - start), segs[1]]
        # A key exactly at the stop time whose value jumps (946 curves in about 300 game clips, scan of
        # 2026-11-28; girl04 l2d04 cutscene copy of Mgirl04_haixiu_a: 1 -> -1 at 4.333 s). [INFER] A looping
        # clip wraps to the start at the stop time, so that key is never shown; all 12,768 game clips have Loop Time
        # set, and 273 of the 306 such jumps in the screen clips go back to the start value. Only a clip that does not
        # loop clamps at the stop time and ends on that key: then the motion3 ends with a step to it. A key after
        # the stop time is never reached (Mgirl04_hengge_a: keys at 9.433 s, stop 9.430 s) and stays out.
        at_stop = [k for k in ks if abs(k[0] - stop) <= STOP_KEY_TOL] if end_step else []
        if at_stop:
            v = ev(at_stop[-1], stop)
            if abs(v - cur) > 1e-4:
                segs += [2, r6(end - start), r6(v)]
        return segs

    @staticmethod
    def linear_segments(pts, duration):
        """Dense samples (time since start, value) -> linear segments over [0, duration]. A motion3 curve starts
        at time 0: flat before the first sample and after the last; samples outside the clip only set the
        interpolated values at 0 and at the end. (No game clip has dense curves: scan of 2026-11-28.)"""
        pts = sorted(pts)
        if not pts:
            return [0.0, 0.0, 0, r6(duration), 0.0]

        def at(t):
            if t <= pts[0][0]:
                return pts[0][1]
            for (ta, va), (tb, vb) in zip(pts, pts[1:]):
                if t <= tb:
                    return va if tb == ta else va + (t - ta) / (tb - ta) * (vb - va)
            return pts[-1][1]

        segs = [0.0, r6(at(0.0))]
        for t, v in pts:
            if 0 < t < duration:
                segs += [0, r6(t), r6(v)]
        return segs + [0, r6(duration), r6(at(duration))]

    @staticmethod
    def count_segments(s):
        n, i = 0, 2
        while i < len(s):
            typ = s[i]
            i += 7 if typ == 1 else 3
            n += 1
        return n

    @classmethod
    def count_points(cls, s):
        n, i = 1, 2
        while i < len(s):
            typ = s[i]
            n += 3 if typ == 1 else 1
            i += 7 if typ == 1 else 3
        return n

    # ---------------------------------------------------------------- animator
    def animators(self, clip_names):
        out = []
        for o in self.objs:
            if o.type.name != "AnimatorController":
                continue
            tt = o.read_typetree()
            tos = {int(k): v for k, v in tt["m_TOS"]}
            clips = [clip_names.get(p["m_PathID"], "?") for p in tt["m_AnimationClips"]]
            c = tt["m_Controller"]
            params = [{"name": tos.get(v["m_ID"], str(v["m_ID"])), "type": v["m_Type"]}
                      for v in c["m_Values"]["data"]["m_ValueArray"]]
            layers = []
            for L in c["m_LayerArray"]:
                d = L["data"]
                sm = c["m_StateMachineArray"][d["m_StateMachineIndex"]]["data"]
                states = []

                def trans(t):
                    td = t["data"]
                    return {"to": td["m_DestinationState"],
                            "conditions": [{"param": tos.get(cc["data"]["m_EventID"], str(cc["data"]["m_EventID"])),
                                            "mode": cc["data"]["m_ConditionMode"],
                                            "threshold": r6(cc["data"]["m_EventThreshold"])}
                                           for cc in td["m_ConditionConstantArray"]],
                            "hasExitTime": bool(td.get("m_HasExitTime")), "exitTime": r6(td.get("m_ExitTime", 0)),
                            "duration": r6(td.get("m_TransitionDuration", 0))}

                for st in sm["m_StateConstantArray"]:
                    s = st["data"]
                    sc = []
                    for bt in s["m_BlendTreeConstantArray"]:
                        for n in bt["data"]["m_NodeArray"]:
                            cid = n["data"]["m_ClipID"]
                            if 0 <= cid < len(clips):
                                sc.append(clips[cid])
                    states.append({"name": tos.get(s["m_NameID"], str(s["m_NameID"])), "clips": sc,
                                   "speed": r6(s["m_Speed"]), "loop": bool(s.get("m_Loop")),
                                   "transitions": [trans(t) for t in s["m_TransitionConstantArray"]]})
                layers.append({"name": tos.get(d["m_Binding"], str(d["m_Binding"])),
                               "defaultState": sm["m_DefaultState"], "states": states,
                               "anyState": [trans(t) for t in sm["m_AnyStateTransitionConstantArray"]]})
            out.append({"name": tt["m_Name"], "parameters": params, "layers": layers, "clips": clips})
        return out


def safe(name):
    return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in name)


def extract(bundle_path, out_dir):
    b = Bundle(bundle_path)
    base = os.path.splitext(os.path.basename(bundle_path))[0]
    os.makedirs(os.path.join(out_dir, "textures"), exist_ok=True)
    os.makedirs(os.path.join(out_dir, "motions"), exist_ok=True)

    moc = b.moc3()
    with open(os.path.join(out_dir, base + ".moc3"), "wb") as f:
        f.write(moc)

    tex_files = []
    for i, (name, d) in enumerate(b.textures()):
        rel = "textures/texture_%02d.png" % i
        d.image.save(os.path.join(out_dir, rel), compress_level=1)   # a local cache: speed over file size
        tex_files.append(rel)
    if not tex_files:
        b.warnings.append("no Texture2D in the bundle")

    paths = b.paths()
    start = b.start_values()
    with open(os.path.join(out_dir, "start.json"), "w", encoding="utf-8") as f:
        json.dump(start, f, ensure_ascii=False, indent=1)
    phys = b.physics()
    if phys:
        with open(os.path.join(out_dir, base + ".physics3.json"), "w", encoding="utf-8") as f:
            json.dump(phys, f, ensure_ascii=False, indent=1)

    clips = b.clips(paths)
    clip_names = {pid: name for name, (pid, _) in clips.items()}
    motions = {}
    unknown = {}
    for name, (_, m) in sorted(clips.items()):
        u = m.pop("_unknownBindings")
        if u:
            unknown[name] = u
        rel = "motions/%s.motion3.json" % safe(name)
        with open(os.path.join(out_dir, rel), "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, separators=(",", ":"))
        motions[name] = {"file": rel, "duration": m["Meta"]["Duration"], "loop": m["Meta"]["Loop"],
                         "curves": m["Meta"]["CurveCount"]}

    animators = b.animators(clip_names)
    with open(os.path.join(out_dir, "animator.json"), "w", encoding="utf-8") as f:
        json.dump(animators, f, ensure_ascii=False, indent=1)

    stand = sorted(n for n in motions if n.lower().endswith("_stand"))
    model3 = {
        "Version": 3,
        "FileReferences": {
            "Moc": base + ".moc3",
            "Textures": tex_files,
            "Motions": {
                "Idle": [{"File": motions[n]["file"]} for n in stand],
                "All": [{"File": motions[n]["file"]} for n in sorted(motions)],
            },
        },
        "Groups": [],
    }
    if phys:
        model3["FileReferences"]["Physics"] = base + ".physics3.json"
    with open(os.path.join(out_dir, base + ".model3.json"), "w", encoding="utf-8") as f:
        json.dump(model3, f, ensure_ascii=False, indent=1)

    report = {
        "bundle": os.path.abspath(bundle_path).replace("\\", "/"),
        "model3": base + ".model3.json",
        "moc3Bytes": len(moc), "mocVersion": moc[4],
        "textures": tex_files,
        "physicsSettings": phys["Meta"]["PhysicsSettingCount"] if phys else 0,
        "motions": motions,
        "roots": b.root_names,
        "unknownBindings": unknown,
        "warnings": b.warnings,
        "startValues": {"parameters": len(start["Parameters"]), "parts": len(start["Parts"])},
        "mocEncrypted": bool(getattr(b, "moc_encrypted", False)),
        "extractorVersion": EXTRACTOR_VERSION,
    }
    with open(os.path.join(out_dir, "extract.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    return report


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        rep = extract(sys.argv[1], sys.argv[2])
    except NoModelError as e:
        sys.exit("FAIL: %s" % e)
    print("moc3 %d bytes, %d textures, %d physics settings, %d motions, %d warnings"
          % (rep["moc3Bytes"], len(rep["textures"]), rep["physicsSettings"], len(rep["motions"]), len(rep["warnings"])))
    for w in rep["warnings"]:
        print("WARN", w)
