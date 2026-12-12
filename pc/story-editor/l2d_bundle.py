"""Live2D bundle -> what the story editor's page needs: moc3, textures, physics, start state, idle clips.

A trimmed copy of ../l2d-viewer/unity_l2d.py (the viewer stays the source of truth, copy
changes of `unscramble_moc`, `start_values`, `physics`, `clips` and the segment code from there). The editor draws a
model the way the game and the viewer do:
  * the moc3 is unscrambled (CubismMoc.encrypt: byte p swapped with byte p + 4072 for p = 4082 + 8154 k),
  * the start state is the prefab's CubismParameter.Value and CubismPart.Opacity, not the moc3 defaults,
  * the idle clip of the game tables (idle_steps, the rules of l2d-viewer/catalog.py behaviour) plays as motion3.
Needs UnityPy.
"""
import json
import math
import re
import struct
import zlib

VERSION = 1   # raise when the output changes: extracted models are made again

ATTR_VALUE = zlib.crc32(b"Value")
ATTR_OPACITY = zlib.crc32(b"Opacity")
STOP_KEY_TOL = 1e-5  # seconds; key and stop times are float32 (resolution ~5e-7 s at 10 s)

# The Cubism framework reads a motion's curves as runs: Model, Parameter, PartOpacity (cubismmotion.ts
# doUpdateParameters); Unity's binding order mixes them, so the curves are sorted here.
TARGET_ORDER = {"Model": 0, "Parameter": 1, "PartOpacity": 2}


COMPONENT = {0: "X", 1: "Y", 2: "Angle"}


class NoModelError(ValueError):
    """The bundle holds no usable Live2D model (no CubismMoc, or one that is not moc3)."""


def sort_curves(curves):
    """In place, stable: Model, Parameter, PartOpacity (the order the framework reads)."""
    curves.sort(key=lambda c: TARGET_ORDER.get(c["Target"], 3))
    return curves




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
    def __init__(self, env, name="bundle"):
        self.path = name
        self.env = env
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
    def clips(self, paths, wanted=None):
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
            if wanted is not None:
                try:
                    if o.peek_name() not in wanted:      # cheap: no full read of clips nobody plays
                        continue
                except Exception:
                    pass
            tt = o.read_typetree()
            name = tt["m_Name"]
            if wanted is not None and name not in wanted:
                continue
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


# ---------------------------------------------------------------- the idle of the game tables
def read_table(text, must):
    """Rows as dicts. The header is the first of the first four lines that has the column `must` (dumps differ)."""
    lines = text.splitlines()
    key_row = next((i for i in range(min(4, len(lines))) if must in lines[i].split("\t")), 0)
    keys = lines[key_row].split("\t")
    out = []
    for ln in lines[key_row + 1:]:
        if ln.strip():
            cells = ln.split("\t")
            out.append({k: (cells[i] if i < len(cells) else "") for i, k in enumerate(keys) if k})
    return out


def idle_steps(girl, outfit, clips, tables):
    """What the game plays as the idle of a model, resolved to clip names of the bundle (the rules of
    l2d-viewer/catalog.py behaviour): action loop_day (else loop_fulltime, lose_focus, ui_shiyue, ui_card) of the
    model's own rows first, then the girl's default rows; its motion cell of the affection band 26..55 is a sequence
    key ('<key>_normal'); each sequence cell is one step, 'A,500;B,500' a weighted pick; motions.txt maps a logical
    name to a clip (the suit row first). Without tables or rows: the model's _stand clip.
    -> [[{"clip", "weight"}, ...], ...]"""
    clips = set(clips)
    stand = next((m for m in sorted(clips) if m.lower().endswith("_stand")), None)
    fallback = [[{"clip": stand, "weight": 1.0}]] if stand else []
    if not tables:
        return fallback
    action = read_table(tables.get("action", ""), "action")
    sequence = {r[0]: r[2:] for r in (ln.split("\t") for ln in tables.get("sequence", "").splitlines()[2:]) if r and r[0]}
    motions = read_table(tables.get("motions", ""), "Motion")
    mot = {}
    for r in motions:
        if r.get("GirlId") != str(girl):
            continue
        sids = [x.strip() for x in (r.get("SuitId") or "").strip().strip("[]").split(",") if x.strip()]
        if sids and str(outfit) not in sids:
            continue
        mot.setdefault(r.get("Name", ""), ([], []))[0 if sids else 1].append(r)

    def clip_of(logical):
        own_rows, default_rows = mot.get(logical, ([], []))
        r = next((x for x in own_rows + default_rows if x.get("Motion") in clips), None)
        return r["Motion"] if r else None

    def steps(seq_key):
        cells = sequence.get(seq_key + "_normal") or sequence.get(seq_key)
        out = []
        for cell in cells or []:
            opts = []
            for part in cell.strip().split(";"):
                nm, _, w = part.partition(",")
                c = clip_of(nm.strip())
                if c:
                    opts.append({"clip": c, "weight": float(w) if w.strip() else 1.0})
            if cell.strip() and opts:
                out.append(opts)
        return out

    def dress_ids(r):
        return [d.strip() for d in (r.get("dressId") or "").strip().strip("[]").split(",") if d.strip()]

    rows = [r for r in action if r.get("id") == str(girl)]
    own = [r for r in rows if str(outfit) in dress_ids(r)]
    own_names = {r.get("action") for r in own}
    default = [r for r in rows if not dress_ids(r) and r.get("action") not in own_names and
               (not r.get("activate") or "ui_main" in r.get("activate") or "ui_coffee" in r.get("activate"))]
    for group in (own, default):
        for a in ["loop_day", "loop_fulltime", "lose_focus", "ui_shiyue", "ui_card"]:
            for r in group:
                if r.get("action") == a:
                    band = r.get("[26,55]") or r.get("[1,15]") or ""
                    st = steps(band.split(",")[0].strip())
                    if st:
                        return st
    return fallback
