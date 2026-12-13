"""Unity sprite rigs (2D Animation SpriteSkin) -> rig.json + texture pages, for the page's rig player (web/rig.js).

Four bundles of 2danimation/ hold no Spine skeleton but a Unity scene: GameObjects with SpriteRenderers whose
sprite meshes are skinned to bone transforms (UnityEngine.Experimental.U2D.Animation.SpriteSkin), and Animators that
move the bones (bglogin02_2da: an old title, girl03_2da3022, girl10_2da80011, girl14_2da3008).

Read here, all from the bundle:
  * transforms: parent, local position / rotation / scale, active flag;
  * SpriteRenderer: sprite, colour, sorting layer and order, flips;
  * SpriteSkin (a script without typetree): after the 32-byte MonoBehaviour head, m_RootBone (PPtr),
    m_BoneTransforms (count + PPtrs), one transform per sprite bone, then 24 bytes of bounds;
  * Sprite mesh (m_RD.m_VertexData): stream 0 positions (float3), stream 1 uv (float2), stream 2 blend weights
    (float4) + blend indices (int4); m_IndexBuffer (uint16); m_Bindpose (4x4 per sprite bone);
  * AnimatorController -> the default state's clip; AnimationClip: Transform bindings (attribute 1 position,
    2 rotation, 3 scale, 4 euler angles), path = CRC32 of the path under the Animator; curves streamed (cubic per key:
    ((a x + b) x + c) x + d, x = time since the key) or constant.

Usage:  python unity_rig.py <bundle.u> <out_dir>
"""
import json
import math
import os
import struct
import sys
import zlib

VERSION = 5   # 5: a stub bundle takes its sprites from its dependencies; a backdrop without its root gets one
ATTR_SIZE = {1: 3, 2: 4, 3: 3, 4: 3}       # Transform binding attribute -> curve count
ATTR_NAME = {1: "pos", 2: "rot", 3: "scale", 4: "euler"}


class NotRig(ValueError):
    pass


def _f(v):
    return round(float(v), 6) if math.isfinite(v) else (-1e9 if v < 0 else 1e9)


def _streamed(sc):
    """Per curve: [[time, a, b, c, d], ...] of a StreamedClip."""
    n = int(sc["curveCount"])
    raw = struct.pack("<%dI" % len(sc["data"]), *sc["data"])
    keys = [[] for _ in range(n)]
    pos = 0
    while pos + 8 <= len(raw):
        t, cnt = struct.unpack_from("<fI", raw, pos)
        pos += 8
        for _ in range(cnt):
            idx, a, b, c, d = struct.unpack_from("<iffff", raw, pos)
            pos += 20
            if 0 <= idx < n:
                keys[idx].append([_f(t), _f(a), _f(b), _f(c), _f(d)])
    return keys


def clip_curves(tt):
    """AnimationClip typetree -> {"duration", "loop", "bindings": [{"path": crc, "attr": name, "c": [curve...]}]};
    a curve is {"k": [[t, a, b, c, d], ...]} (streamed) or {"v": value} (constant), times from the clip start."""
    mc = tt["m_MuscleClip"]
    clip = mc["m_Clip"]["data"]
    start, stop = float(mc["m_StartTime"]), float(mc["m_StopTime"])
    keys = _streamed(clip["m_StreamedClip"])
    n_stream = len(keys)
    dense = clip["m_DenseClip"]
    n_dense = int(dense["m_CurveCount"])
    const = clip["m_ConstantClip"]["data"]

    def curve(i):
        if i < n_stream:
            ks = [[k[0] - start if abs(k[0]) < 1e8 else k[0]] + k[1:] for k in keys[i]]
            return {"k": ks}
        if i < n_stream + n_dense:          # no rig clip has dense curves; sample them as constant steps
            rate = float(dense["m_SampleRate"]) or 30.0
            fr = int(dense["m_FrameCount"])
            col = i - n_stream
            ks = [[float(dense["m_BeginTime"]) + f / rate - start, 0, 0, 0, dense["m_SampleArray"][f * n_dense + col]]
                  for f in range(fr)]
            return {"k": ks}
        j = i - n_stream - n_dense
        return {"v": _f(const[j]) if j < len(const) else 0.0}

    out, ci = [], 0
    for g in tt["m_ClipBindingConstant"]["genericBindings"]:
        cls = g.get("typeID", g.get("classID"))
        if g.get("isPPtrCurve"):
            ci += 1
            continue
        size = ATTR_SIZE.get(g["attribute"], 1) if cls == 4 else 1
        if cls == 4 and g["attribute"] in ATTR_NAME:
            out.append({"path": g["path"], "attr": ATTR_NAME[g["attribute"]], "c": [curve(ci + k) for k in range(size)]})
        ci += size
    return {"duration": round(stop - start, 6), "loop": bool(mc.get("m_LoopTime")), "bindings": out}


def default_clip(ctrl):
    """Index into m_AnimationClips of the default state of an AnimatorController's first layer, or None."""
    c = ctrl["m_Controller"]
    clips = ctrl.get("m_AnimationClips") or []
    if not clips:
        return None
    try:
        layer = c["m_LayerArray"][0]["data"]
        sm = c["m_StateMachineArray"][layer["m_StateMachineIndex"]]["data"]
        st = sm["m_StateConstantArray"][sm["m_DefaultState"]]["data"]
        bt = st["m_BlendTreeConstantArray"][0]["data"]
        cid = bt["m_NodeArray"][0]["data"]["m_ClipID"]
        if 0 <= cid < len(clips):
            return cid
    except (KeyError, IndexError, TypeError):
        pass
    return 0


def _mesh(rd):
    """(positions [x, y], uvs [u, v], indices, weights [w0..w3], bones [i0..i3]) of a sprite's render data."""
    vd = rd["m_VertexData"]
    n = int(vd["m_VertexCount"])
    data = vd["m_DataSize"]
    data = bytes(data) if not isinstance(data, bytes) else data
    ch = vd["m_Channels"]
    streams = {}
    for c in ch:
        if c["dimension"]:
            streams.setdefault(c["stream"], []).append(c)
    sizes = {s: max(c["offset"] + c["dimension"] * (4 if c["format"] in (0, 10, 11) else 2 if c["format"] == 1 else 1)
                    for c in cs) for s, cs in streams.items()}
    offs, pos = {}, 0
    for s in sorted(sizes):
        offs[s] = pos
        pos += sizes[s] * n
        pos = (pos + 15) // 16 * 16
    if pos - 16 > len(data) or not ch[0]["dimension"]:
        raise NotRig("sprite vertex data: unexpected layout")

    def read(ci, comps):
        c = ch[ci]
        if not c["dimension"]:
            return None
        s, stride = c["stream"], sizes[c["stream"]]
        fmt = "<%d%s" % (c["dimension"], "i" if c["format"] in (10, 11) else "f")
        return [struct.unpack_from(fmt, data, offs[s] + v * stride + c["offset"])[:comps] for v in range(n)]
    p = read(0, 2)
    uv = read(4, 2)
    w = read(12, 4) if len(ch) > 12 else None
    bi = read(13, 4) if len(ch) > 13 else None
    idx = list(struct.unpack("<%dH" % (len(rd["m_IndexBuffer"]) // 2), bytes(rd["m_IndexBuffer"])))
    return p, uv, idx, w, bi


def hide_prefab_sources(nodes):
    """A root whose name another root holds deeper down is a prefab that the other root places (bglogin02_2da:
    Login_Effect places the four girls lower down, under 2DAnima/GameObject (n)); the bundle carries the loose prefabs
    too. Those loose roots are set inactive, so each girl shows once, where the placing root puts her.
    Returns the hidden root ids."""
    root_of = {}

    def top(i):
        if i not in root_of:
            root_of[i] = i if nodes[i]["parent"] < 0 else top(nodes[i]["parent"])
        return root_of[i]
    placed = {n["name"] for i, n in enumerate(nodes) if n["parent"] >= 0 and top(i) != i}
    hidden = [i for i, n in enumerate(nodes) if n["parent"] < 0 and n["name"] in placed]
    for i in hidden:
        nodes[i]["active"] = False
    return hidden


def add_backdrop(rep, page, node_name, size):
    """A picture on the empty SpriteRenderer of the root node_name, the way the game would set it (UI_Login.lua, the
    commented Login_Effect block: SetRendererSprite(obj, 'BG/bg_login02.png')); size = the renderer's m_Size in
    units, centred, order 0 (behind every girl part: their orders start at 1). Returns True when the root exists."""
    node = next((i for i, n in enumerate(rep["nodes"]) if n["name"] == node_name and n["parent"] < 0), None)
    if node is None:
        # this game build's old title keeps only the girls (their roots at the scene origin, where Login_Effect was):
        # the backdrop gets a root of its own at the origin
        if not rep["nodes"]:
            return False
        rep["nodes"].append({"name": node_name, "parent": -1, "active": True, "p": [0.0, 0.0, 0.0],
                             "q": [0.0, 0.0, 0.0, 1.0], "s": [1.0, 1.0, 1.0]})
        node = len(rep["nodes"]) - 1
    hw, hh = size[0] / 2.0, size[1] / 2.0
    rep["sprites"].append({"name": "backdrop", "page": page, "ppu": 100.0, "v": [-hw, -hh, hw, -hh, hw, hh, -hw, hh],
                           "uv": [0, 0, 1, 0, 1, 1, 0, 1], "i": [0, 1, 2, 0, 2, 3], "w": [], "b": [], "bind": []})
    rep["renderers"].insert(0, {"node": node, "sprite": len(rep["sprites"]) - 1, "enabled": True,
                                "color": [1.0, 1.0, 1.0, 1.0], "layer": 0, "order": 0, "flip": [False, False],
                                "bones": None})
    rep["pages"] = sorted(set(rep["pages"]) | {page})
    return True


def _dependencies(env, bundle):
    """Paths of the bundles a bundle depends on (AssetBundle m_Dependencies, relative to the data folder's top: the
    bundle's folder or one of its parents) that exist."""
    deps = []
    for o in env.objects:
        if o.type.name == "AssetBundle":
            deps = list(o.read().m_Dependencies)
    out = []
    for rel in deps:
        d = os.path.dirname(os.path.abspath(bundle))
        for _ in range(3):
            p = os.path.join(d, *rel.split("/"))
            if os.path.isfile(p):
                out.append(p)
                break
            d = os.path.dirname(d)
    return out


def extract(bundle, out_dir, backdrop=None):
    """backdrop: optional (picture bundle, root node name, (width, height) in units), see add_backdrop."""
    import UnityPy
    env = UnityPy.load(bundle)
    objs = {o.path_id: o for o in env.objects}
    kinds = {}
    for o in env.objects:
        kinds.setdefault(o.type.name, []).append(o)
    if "SpriteRenderer" not in kinds or "Transform" not in kinds:
        raise NotRig("no sprite renderer")
    keep = []
    if "Sprite" not in kinds:
        # the old title in this game build: the scene is here, its sprites, textures and clips are in the bundles it
        # depends on (first_other.u, first_ctrl.u at the data folder's top). Take only those objects from them.
        used = {o.read_typetree()["m_Sprite"]["m_PathID"] for o in kinds["SpriteRenderer"]}
        for dep in _dependencies(env, bundle):
            denv = UnityPy.load(dep)
            keep.append(denv)
            for o in denv.objects:
                n = o.type.name
                if n in ("Texture2D", "AnimationClip", "AnimatorController") or n == "Sprite" and o.path_id in used:
                    objs.setdefault(o.path_id, o)
                    if n == "Sprite":
                        kinds.setdefault("Sprite", []).append(o)
    if "Sprite" not in kinds:
        raise NotRig("the bundle holds no sprites, and the bundles it depends on are missing")
    os.makedirs(out_dir, exist_ok=True)

    # transforms (index = node id) and their GameObjects
    tfs = {o.path_id: o.read_typetree() for o in kinds["Transform"]}
    order, node_of = [], {}

    def visit(pid):
        node_of[pid] = len(order)
        order.append(pid)
        for c in tfs[pid]["m_Children"]:
            if c["m_PathID"] in tfs:
                visit(c["m_PathID"])
    for pid, t in tfs.items():
        if t["m_Father"]["m_PathID"] not in tfs:
            visit(pid)
    gos, comp_of = {}, {}
    nodes = []
    for pid in order:
        t = tfs[pid]
        go = objs[t["m_GameObject"]["m_PathID"]].read_typetree()
        gos[pid] = go
        for c in go["m_Component"]:
            comp_of[c["component"]["m_PathID"]] = pid
        lp, lr, ls = t["m_LocalPosition"], t["m_LocalRotation"], t["m_LocalScale"]
        nodes.append({"name": go["m_Name"], "parent": node_of.get(t["m_Father"]["m_PathID"], -1),
                      "active": bool(go["m_IsActive"]),
                      "p": [_f(lp["x"]), _f(lp["y"]), _f(lp["z"])], "q": [_f(lr[k]) for k in "xyzw"],
                      "s": [_f(ls["x"]), _f(ls["y"]), _f(ls["z"])]})

    # textures and sprites
    pages, sprites, sprite_index, sizes = {}, [], {}, {}
    for o in kinds.get("Sprite", []):
        t = o.read_typetree()
        rd = t["m_RD"]
        tex = rd["texture"]["m_PathID"]
        if tex not in pages:
            pages[tex] = "page-%d.png" % len(pages)
            img = objs[tex].read().image
            sizes[tex] = img.size
            img.save(os.path.join(out_dir, pages[tex]))
        try:
            p, uv, idx, w, bi = _mesh(rd)
        except (NotRig, struct.error, KeyError) as e:
            raise NotRig("sprite %s: %s" % (t["m_Name"], e))
        if not uv or not any(c for xy in uv for c in xy):
            # no uv stream (these rigs): Unity places the mesh on the texture from the vertex positions (units from
            # the pivot), the pixels per unit and the sprite's rect on the page (not rotated: settingsRaw)
            tw, th = sizes[tex]
            tr, rect, pv, ppu = rd["textureRect"], t["m_Rect"], t["m_Pivot"], t["m_PixelsToUnits"]
            ox, oy = rd["textureRectOffset"]["x"], rd["textureRectOffset"]["y"]
            uv = [((tr["x"] + x * ppu + pv["x"] * rect["width"] - ox) / tw,
                   (tr["y"] + y * ppu + pv["y"] * rect["height"] - oy) / th) for x, y in p]
        binds = [[_f(m["e%d%d" % (r, c)]) for r in range(3) for c in range(4)] for m in rd.get("m_Bindpose", [])]
        sprite_index[o.path_id] = len(sprites)
        sprites.append({"name": t["m_Name"], "page": pages[tex], "ppu": t["m_PixelsToUnits"],
                        "v": [_f(x) for xy in p for x in xy], "uv": [_f(x) for xy in uv for x in xy], "i": idx,
                        "w": [_f(x) for q in (w or []) for x in q], "b": [int(x) for q in (bi or []) for x in q],
                        "bind": binds})

    # sprite skins: MonoBehaviour head 32 bytes, then m_RootBone, m_BoneTransforms
    skins = {}
    for o in kinds.get("MonoBehaviour", []):
        b = o.get_raw_data()
        if len(b) < 48:
            continue
        go_pid = struct.unpack_from("<iq", b, 0)[1]
        n = struct.unpack_from("<i", b, 44)[0]
        if n <= 0 or n > 256 or 48 + 12 * n > len(b):       # then 24 bytes of bounds
            continue
        bones = [struct.unpack_from("<iq", b, 48 + 12 * k)[1] for k in range(n)]
        skins[go_pid] = [node_of.get(pid, -1) for pid in bones]

    renderers = []
    for o in kinds["SpriteRenderer"]:
        r = o.read_typetree()
        sp = r["m_Sprite"]["m_PathID"]
        node = comp_of.get(o.path_id)
        if sp not in sprite_index or node is None:
            continue
        col = r["m_Color"]
        go_pid = tfs[node]["m_GameObject"]["m_PathID"]
        renderers.append({"node": node_of[node], "sprite": sprite_index[sp], "enabled": bool(r["m_Enabled"]),
                          "color": [_f(col[k]) for k in "rgba"], "layer": r.get("m_SortingLayer", 0),
                          "order": r["m_SortingOrder"], "flip": [bool(r["m_FlipX"]), bool(r["m_FlipY"])],
                          "bones": skins.get(go_pid)})

    # animators: their node, the default clip; clip paths are CRC32 of the path under the animator node
    clips, clip_index, animators = [], {}, []
    for o in kinds.get("Animator", []):
        a = o.read_typetree()
        node = comp_of.get(o.path_id)
        ctrl = objs.get(a["m_Controller"]["m_PathID"])
        if node is None or ctrl is None or not a.get("m_Enabled", 1):
            continue
        ct = ctrl.read_typetree()
        ci = default_clip(ct)
        if ci is None:
            continue
        cp = ct["m_AnimationClips"][ci]["m_PathID"]
        if cp not in clip_index:
            co = objs.get(cp)
            if co is None:
                continue
            tt = co.read_typetree()
            c = clip_curves(tt)
            c["name"] = tt["m_Name"]
            clip_index[cp] = len(clips)
            clips.append(c)
        # paths under this animator
        root = node_of[node]
        paths = {0: root}

        def walk(i, prefix):
            for j, nd in enumerate(nodes):
                if nd["parent"] == i:
                    path = prefix + nd["name"] if not prefix else prefix + "/" + nd["name"]
                    paths.setdefault(zlib.crc32(path.encode("utf-8")), j)
                    walk(j, path)
        walk(root, "")
        targets = [paths.get(bd["path"], -1) for bd in clips[clip_index[cp]]["bindings"]]
        animators.append({"node": root, "clip": clip_index[cp], "targets": targets})

    hidden = hide_prefab_sources(nodes)
    rep = {"type": "rig", "version": VERSION, "nodes": nodes, "sprites": sprites, "renderers": renderers,
           "clips": clips, "animators": animators, "pages": sorted(pages.values()),
           "warnings": ["%d clip bindings without a target" % sum(t < 0 for a in animators for t in a["targets"])]
           if any(t < 0 for a in animators for t in a["targets"]) else []}
    has_backdrop = False
    if backdrop:
        import unity_spine
        pic, name, size = backdrop
        unity_spine.picture(pic, os.path.join(out_dir, "backdrop.png"))
        has_backdrop = add_backdrop(rep, "backdrop.png", name, size)
    with open(os.path.join(out_dir, "rig.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, separators=(",", ":"))
    durations = sorted({c["duration"] for c in clips})
    summary = {"type": "rig", "extractorVersion": VERSION, "rig": "rig.json", "nodes": len(nodes),
               "renderers": len(renderers), "skinned": sum(1 for r in renderers if r["bones"]),
               "animators": len(animators), "clips": len(clips),
               "animations": {"loop": max(durations) if durations else 0}, "pages": rep["pages"],
               "hiddenPrefabRoots": len(hidden), "backdrop": has_backdrop,
               "warnings": rep["warnings"]}
    with open(os.path.join(out_dir, "extract.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
    return summary


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(json.dumps(extract(sys.argv[1], sys.argv[2]), indent=1))
