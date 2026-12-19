"""Unity particle systems (Shuriken) of a prefab -> particles.json + textures, for the page's particle player
(web/particles.js).

The Sky title (UI_Login, PnlBGEffect/eftParent4) drifts cherry petals, light rays and haze over and behind its girl.
This module reads those ParticleSystem objects from the prefab bundle: the transform of each system relative to a named
root (canvas units, y up), the modules the player runs (initial, shape, emission, velocity, limit velocity, size, rotation
and colour over lifetime, texture sheet, trails), the renderer (billboard or stretched) and its material (texture, tint,
blend).
Curves keep their Hermite keys; gradients their colour and alpha keys. Units: the UI camera shows 10 world units over
the 720-unit canvas height (orthographic size 5, camera.u), so one world unit is 72 canvas units (WORLD).

Usage:  python unity_particles.py <bundles> ui/ui_login_prefab.u eftParent4 <out_dir>
"""
import json
import math
import os
import sys

WORLD = 72.0          # canvas units per world unit (720 / (2 * orthographic size 5))
VERSION = 3


def curve(mm):
    """MinMaxCurve -> {"m": state, "s": scalar, "n": minScalar, "c": max keys, "d": min keys}; keys [t, v, in, out]."""
    def keys(c):
        return [[round(k["time"], 5), round(k["value"], 5), _slope(k["inSlope"]), _slope(k["outSlope"])]
                for k in (c or {}).get("m_Curve", [])]
    out = {"m": mm.get("minMaxState", 0), "s": round(mm.get("scalar", 0.0), 6), "n": round(mm.get("minScalar", 0.0), 6)}
    if out["m"] in (1, 2):
        out["c"] = keys(mm.get("maxCurve"))
        if out["m"] == 2:
            out["d"] = keys(mm.get("minCurve"))
    return out


def _slope(v):
    return 0.0 if v is None or math.isinf(v) or math.isnan(v) else round(v, 5)


def gradient(g):
    """MinMaxGradient -> {"m": state, "a": maxColor, "b": minColor, "g": max gradient, "h": min gradient}."""
    def col(c):
        return [round(c[k], 4) for k in "rgba"]

    def grad(gr):
        nc, na = gr.get("m_NumColorKeys", 0), gr.get("m_NumAlphaKeys", 0)
        return {"c": [[round(gr["ctime%d" % i] / 65535.0, 4)] + col(gr["key%d" % i])[:3] for i in range(nc)],
                "a": [[round(gr["atime%d" % i] / 65535.0, 4), round(gr["key%d" % i]["a"], 4)] for i in range(na)],
                "fixed": gr.get("m_Mode", 0) == 1}
    out = {"m": g.get("minMaxState", 0), "a": col(g["maxColor"]), "b": col(g["minColor"])}
    if out["m"] in (1, 3, 4):
        out["g"] = grad(g["maxGradient"])
    if out["m"] == 3:
        out["h"] = grad(g["minGradient"])
    return out


def _quat_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def _quat_rot(q, v):
    x, y, z, w = q
    vx, vy, vz = v
    tx, ty, tz = 2 * (y * vz - z * vy), 2 * (z * vx - x * vz), 2 * (x * vy - y * vx)
    return (vx + w * tx + (y * tz - z * ty), vy + w * ty + (z * tx - x * tz), vz + w * tz + (x * ty - y * tx))


def _euler_quat(e):
    """Unity euler degrees (applied z, x, y) -> quaternion."""
    def axis(ax, deg):
        h = math.radians(deg) / 2
        s = math.sin(h)
        return (s * ax[0], s * ax[1], s * ax[2], math.cos(h))
    q = axis((0, 1, 0), e["y"])
    q = _quat_mul(q, axis((1, 0, 0), e["x"]))
    return _quat_mul(q, axis((0, 0, 1), e["z"]))


def _world(chain):
    """Compose [(pos, rot, scale) leaf..root] -> (position, rotation, lossy scale) in the root's space."""
    pos, rot, scl = (0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0)
    for lp, lr, ls in reversed(chain):
        # child of the current frame: p' = pos + rot * (scl * lp)
        sp = (scl[0] * lp[0], scl[1] * lp[1], scl[2] * lp[2])
        r = _quat_rot(rot, sp)
        pos = (pos[0] + r[0], pos[1] + r[1], pos[2] + r[2])
        rot = _quat_mul(rot, lr)
        scl = (scl[0] * ls[0], scl[1] * ls[1], scl[2] * ls[2])
    return pos, rot, scl


class _Bundles:
    """Resolve PPtr file ids of one bundle through its dependency bundles (by their CAB names)."""

    def __init__(self, bundles_root, rel):
        import UnityPy
        self.root = bundles_root
        self.env = UnityPy.load(os.path.join(bundles_root, *rel.split("/")))
        self.objs = {o.path_id: o for o in self.env.objects}
        first = next(iter(self.objs.values()))
        self.ext = [e.path.lower() for e in first.assets_file.externals]
        # every bundle the prefab needs, its dependencies' dependencies too (a material's texture sits one further)
        self.deps, seen, todo = {}, {rel}, [self.env]
        while todo:
            env = todo.pop()
            for o in env.objects:
                if o.type.name != "AssetBundle":
                    continue
                for dep in o.read().m_Dependencies:
                    p = os.path.join(bundles_root, *dep.split("/"))
                    if dep in seen or not os.path.isfile(p):
                        continue
                    seen.add(dep)
                    denv = UnityPy.load(p)
                    todo.append(denv)
                    for f in denv.files.values():
                        for inner in getattr(f, "files", {}):
                            self.deps["archive:/%s/%s" % (inner.lower(), inner.lower())] = denv
        self._dep_objs = {}

    def get(self, pptr, env_objs=None, ext=None):
        """(object reader, its objs map, its externals) for a PPtr, or None."""
        fid, pid = pptr["m_FileID"], pptr["m_PathID"]
        objs, ex = env_objs or self.objs, ext if ext is not None else self.ext
        if not pid:
            return None
        if fid == 0:
            o = objs.get(pid)
            return (o, objs, ex) if o else None
        if fid - 1 >= len(ex):
            return None
        env = self.deps.get(ex[fid - 1])
        if env is None:
            return None
        key = id(env)
        if key not in self._dep_objs:
            om = {o.path_id: o for o in env.objects}
            first = next(iter(om.values()))
            self._dep_objs[key] = (om, [e.path.lower() for e in first.assets_file.externals])
        om, dex = self._dep_objs[key]
        o = om.get(pid)
        return (o, om, dex) if o else None


def _material(b, pptr, out_dir, textures):
    """{"tex": file, "tint": rgba, "gain": factor of the tint in the shader, "blend": "add"|"alpha"|"mul",
    "st": [sx, sy, ox, oy]} of a material PPtr."""
    got = b.get(pptr)
    if not got:
        return None
    mo, objs, ext = got
    m = mo.read_typetree()
    shader, known = "", None            # known: the property names the shader has (None: shader not readable)
    sh = b.get(m["m_Shader"], objs, ext)
    if sh:
        try:
            st = sh[0].read_typetree()
            form = st.get("m_ParsedForm") or {}
            shader = form.get("m_Name") or st.get("m_Name", "")
            if form.get("m_PropInfo"):
                known = {p["m_Name"] for p in form["m_PropInfo"]["m_Props"]}
        except Exception:
            shader = ""
    props = m["m_SavedProperties"]

    def pairs(name):
        v = props.get(name, [])
        return [(k, x) for k, x in v] if v and isinstance(v[0], (list, tuple)) else [(e["first"], e["second"]) for e in v]
    tex_file, st = None, [1.0, 1.0, 0.0, 0.0]
    for name, env in pairs("m_TexEnvs"):
        if name == "_MainTex":
            t = b.get(env["m_Texture"], objs, ext)
            if t:
                key = (id(t[1]), t[0].path_id)
                if key not in textures:
                    textures[key] = "ptex-%d.png" % len(textures)
                    t[0].read().image.save(os.path.join(out_dir, textures[key]))
                tex_file = textures[key]
            st = [env["m_Scale"]["x"], env["m_Scale"]["y"], env["m_Offset"]["x"], env["m_Offset"]["y"]]
    tint = None
    for name, c in pairs("m_Colors"):
        if name in ("_TintColor", "_Color") and (known is None or name in known):   # a material keeps old properties
            tint = [round(c[k], 4) for k in "rgba"]
            if name == "_TintColor":
                break
    low, gain = shader.lower(), 1
    blend = "add" if "add" in low else "mul" if "multiply" in low else "alpha"
    # the legacy "Particles/Additive" and "Alpha Blended" shaders double the tint (2 * _TintColor); the Kingsoft
    # copies do the same (their GLES3 code: _TintColor + _TintColor)
    if tint and "particles/" in low and blend in ("add", "alpha") and "premultiply" not in low:
        gain = 2                             # not in tint: the player makes the tint linear first, as the game does
    return {"tex": tex_file, "tint": tint or [1, 1, 1, 1], "gain": gain, "blend": blend, "st": st, "shader": shader}


def _trail(b, T, materials, out_dir, textures):
    """The trail module with its material (the renderer's second one), or None. The player draws one ribbon behind each
    particle with the texture stretched along it, in one colour; the game's prefabs use no other kind (ribbons between
    particles, tiled textures and a gradient along the trail are left out)."""
    if not T.get("enabled") or T.get("mode", 0) != 0 or T.get("textureMode", 0) != 0 or len(materials) < 2:
        return None
    mat = _material(b, materials[1], out_dir, textures)
    if not mat or not mat["tex"]:
        return None
    return {"ratio": T["ratio"], "life": curve(T["lifetime"]), "width": curve(T["widthOverTrail"]),
            "color": gradient(T["colorOverLifetime"]), "over": gradient(T["colorOverTrail"]),
            "sizeW": bool(T["sizeAffectsWidth"]), "inherit": bool(T["inheritParticleColor"]), **mat}


def extract(bundles_root, rel, root_name, out_dir, unit=1.0, offset=(0.0, 0.0), world=WORLD, group=None):
    """Write <out_dir>/particles.json (+ ptex-N.png) for the particle systems under the transform named root_name.
    unit: scene units per root unit; offset: the scene place of the root (scene units); world: scene units per Unity
    world unit; group(names): "back" or "front" from the transform names, leaf first (default: the parent's name).
    Returns the report: {"version", "world", "systems": [...]}."""
    os.makedirs(out_dir, exist_ok=True)
    b = _Bundles(bundles_root, rel)
    tf = {}
    for o in b.env.objects:
        if o.type.name in ("Transform", "RectTransform"):
            t = o.read_typetree()
            go = b.objs[t["m_GameObject"]["m_PathID"]].read_typetree()
            tf[o.path_id] = (go, t)
    textures, systems = {}, []
    for o in b.env.objects:
        if o.type.name != "ParticleSystem":
            continue
        p = o.read_typetree()
        go = b.objs[p["m_GameObject"]["m_PathID"]].read_typetree()
        comps = {}
        for c in go["m_Component"]:
            co = b.objs.get(c["component"]["m_PathID"])
            if co:
                comps[co.type.name] = co
        tr = comps.get("Transform") or comps.get("RectTransform")
        chain, names, active, pid = [], [], True, tr.path_id
        while pid in tf:
            g, t = tf[pid]
            names.append(g["m_Name"])
            if g["m_Name"] == root_name:
                break
            active = active and bool(g["m_IsActive"])
            lp, lr, ls = t["m_LocalPosition"], t["m_LocalRotation"], t["m_LocalScale"]
            chain.append(((lp["x"], lp["y"], lp["z"]), (lr["x"], lr["y"], lr["z"], lr["w"]), (ls["x"], ls["y"], ls["z"])))
            pid = t["m_Father"]["m_PathID"]
        if not names or names[-1] != root_name or not active:
            continue
        pos, rot, scl = _world(chain)
        pos = (pos[0] * unit + offset[0], pos[1] * unit + offset[1], pos[2] * unit)
        scl = tuple(v * unit for v in scl)
        own = chain[0][2]
        rend = comps.get("ParticleSystemRenderer")
        if not rend:
            continue
        r = rend.read_typetree()
        if not r.get("m_Enabled", 1):
            continue
        mats = [m for m in r.get("m_Materials", []) if m["m_PathID"]]
        mat = _material(b, mats[0], out_dir, textures) if mats else None
        if not mat or not mat["tex"]:
            continue
        I, S, E = p["InitialModule"], p["ShapeModule"], p["EmissionModule"]
        sysrep = {
            "name": go["m_Name"], "group": group(names) if group else (names[1] if len(names) > 2 else ""), "order": r.get("m_SortingOrder", 0),
            "pos": [round(v, 3) for v in pos], "rot": [round(v, 6) for v in rot], "scale": [round(v, 5) for v in scl],
            "ownScale": [round(v, 5) for v in own], "scaling": p.get("scalingMode", 0), "space": p.get("moveWithTransform", 0),
            "duration": p["lengthInSec"], "loop": bool(p["looping"]), "prewarm": bool(p["prewarm"]),
            "delay": curve(p["startDelay"]) if isinstance(p["startDelay"], dict) else {"m": 0, "s": p["startDelay"], "n": 0},
            "speed": p["simulationSpeed"], "seed": p.get("randomSeed", 0),
            "init": {"life": curve(I["startLifetime"]), "speed": curve(I["startSpeed"]), "size": curve(I["startSize"]),
                     "sizeY": curve(I["startSizeY"]), "size3D": bool(I.get("size3D")), "rot": curve(I["startRotation"]),
                     "flip": I.get("randomizeRotationDirection", 0.0), "color": gradient(I["startColor"]),
                     "gravity": curve(I["gravityModifier"]), "max": I["maxNumParticles"]},
            "shape": {"on": bool(S["enabled"]), "type": S["type"], "angle": S["angle"], "radius": S["radius"]["value"],
                      "thick": S.get("radiusThickness", 1.0), "arc": S["arc"]["value"], "length": S.get("length", 0),
                      "pos": [S["m_Position"][k] for k in "xyz"], "rot": [S["m_Rotation"][k] for k in "xyz"],
                      "scale": [S["m_Scale"][k] for k in "xyz"], "randDir": S.get("randomDirectionAmount", 0.0),
                      "sphDir": S.get("sphericalDirectionAmount", 0.0)},
            "rate": curve(E["rateOverTime"]) if E["enabled"] else {"m": 0, "s": 0, "n": 0},
            "bursts": [{"t": x["time"], "n": curve(x["countCurve"]), "cycles": x.get("cycleCount", 1),
                        "every": x.get("repeatInterval", 0.01), "p": x.get("probability", 1.0)}
                       for x in (E.get("m_Bursts") or [])] if E["enabled"] else [],
            "render": {"mode": r.get("m_RenderMode", 0), "len": r.get("m_LengthScale", 2.0),
                       "vel": r.get("m_VelocityScale", 0.0), "align": r.get("m_RenderAlignment", 0),
                       "maxSize": r.get("m_MaxParticleSize", 0.5), **mat},
        }
        mods = {}
        V = p["VelocityModule"]
        if V["enabled"]:
            mods["vel"] = {"x": curve(V["x"]), "y": curve(V["y"]), "z": curve(V["z"]), "world": bool(V["inWorldSpace"]),
                           "mod": curve(V["speedModifier"]) if "speedModifier" in V else {"m": 0, "s": 1, "n": 1}}
        L = p["ClampVelocityModule"]
        if L["enabled"]:
            mods["limit"] = {"mag": curve(L["magnitude"]), "dampen": L["dampen"], "sep": bool(L["separateAxis"]),
                             "drag": curve(L["drag"]) if "drag" in L else {"m": 0, "s": 0, "n": 0}}
        Z = p["SizeModule"]
        if Z["enabled"]:
            mods["size"] = {"x": curve(Z["curve"]), "y": curve(Z["y"]), "sep": bool(Z["separateAxes"])}
        R = p["RotationModule"]
        if R["enabled"]:
            mods["rot"] = curve(R["curve"])
        C = p["ColorModule"]
        if C["enabled"]:
            mods["color"] = gradient(C["gradient"])
        U = p["UVModule"]
        if U["enabled"]:
            mods["sheet"] = {"x": U["tilesX"], "y": U["tilesY"], "type": U.get("animationType", 0),
                             "row": U.get("rowIndex", 0), "randomRow": bool(U.get("randomRow", True)),
                             "frame": curve(U["frameOverTime"]), "start": curve(U["startFrame"]) if "startFrame" in U else None,
                             "cycles": U.get("cycles", 1)}
        F = p["ForceModule"]
        if F["enabled"]:
            mods["force"] = {"x": curve(F["x"]), "y": curve(F["y"]), "z": curve(F["z"]), "world": bool(F["inWorldSpace"])}
        sysrep["mods"] = mods
        trail = _trail(b, p.get("TrailModule") or {}, r.get("m_Materials", []), out_dir, textures)
        if trail:
            sysrep["trail"] = trail
        systems.append(sysrep)
    rep = {"version": VERSION, "world": world, "root": root_name, "systems": systems}
    with open(os.path.join(out_dir, "particles.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=None, separators=(",", ":"))
    return rep


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    rep = extract(*sys.argv[1:])
    for s in rep["systems"]:
        print(s["name"], s["group"], s["render"]["shader"], s["render"]["blend"], s["render"]["tex"], s["render"]["tint"],
              [round(v) for v in s["pos"]], s["scale"])
