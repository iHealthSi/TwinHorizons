"""The oath screen's stars: the portrait each of the 16 core girls has in her star (a still picture).

Seven girls have it as a Spine model (girl304/2daNN, listed by spine_catalog). The others are plain textures on a quad
of the oath scene. The scene lists the 16 stars in order (a KeyValueObject, dicParam keys 1..16 = girl number); each
star's quad names a material, the material names its _MainTex, and the texture lives in a shared picture bundle. This
module follows that chain at run time, so it holds no texture names. A girl's still picture is listed as
girlNN/stars (a one-sprite rig: the page's rig player shows it).

The list label is the game's own name of the oath mode (its text table) plus " stars"; FALLBACK_LABEL when the text
has no such key.
"""
import glob
import json
import os
import re

import catalog

SCENE = "scenes/ssc_promise.u"          # the oath scene bundle (relative to a bundle root)
PICTURE_BUNDLES = ("at/mat.u", "at/img*.u")    # where its materials and textures live
LABEL_KEY = "ui.Wwise.VoiceBundle2"      # text key of the oath mode's name
FALLBACK_LABEL = "Oath stars"
SUIT = "stars"
VERSION = 1
_KEY = re.compile(r"^girl(\d{2})/" + SUIT + "$")


def is_key(key):
    return bool(_KEY.match(key or ""))


def label(tables):
    """"<oath mode name> stars" from the game's text table, else FALLBACK_LABEL."""
    try:
        name = catalog.lang(catalog.find_ci(tables, "lang.json")).get(LABEL_KEY, "").strip()
    except (OSError, ValueError, TypeError, AttributeError):
        name = ""
    return name + " stars" if name else FALLBACK_LABEL


def _root_file(bundles, rel):
    for b in catalog.roots_of(bundles):
        p = os.path.join(b, *rel.split("/"))
        if os.path.isfile(p):
            return p
    return None


def _walk(bundles):
    """[(girl number, Texture2D, name of the bundle file that holds it)] from the oath scene; [] without the scene."""
    scene = _root_file(bundles, SCENE)
    if not scene:
        return []
    import UnityPy
    files = [scene]
    for pat in PICTURE_BUNDLES:
        for b in catalog.roots_of(bundles):
            files += sorted(glob.glob(os.path.join(b, *pat.split("/"))))
    env = UnityPy.load(*dict.fromkeys(files))
    dic = holder = None
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        try:
            tt = o.read_typetree()
        except Exception:
            continue
        if "dicParam" in tt:
            dic, holder = tt["dicParam"], o.assets_file
            break
    if not dic:
        return []
    out = []
    for k, v in zip(dic["m_keys"], dic["m_values"]):
        if not str(k).isdigit() or not v.get("o"):
            continue
        tex = _star_texture(holder, v["o"][0]["m_PathID"])
        if tex is not None:
            out.append((int(k), tex, tex.assets_file.name))
    return out


def _star_texture(af, pid):
    """The _MainTex of the first renderer material at or under the scene object pid (its star quad)."""
    seen = set()

    def walk(path_id):
        if path_id in seen or path_id not in af.objects:
            return None
        seen.add(path_id)
        o = af.objects[path_id]
        if o.type.name == "GameObject":
            tr = [c.path_id for c in o.read().m_Components if af.objects[c.path_id].type.name == "Transform"]
            return walk(tr[0]) if tr else None
        t = o.read()
        go = af.objects[t.m_GameObject.path_id].read()
        for c in go.m_Components:
            co = af.objects[c.path_id]
            if co.type.name in ("MeshRenderer", "SkinnedMeshRenderer"):
                for m in co.read().m_Materials:
                    if not m.path_id:
                        continue
                    for key, te in m.read().m_SavedProperties.m_TexEnvs:
                        if key == "_MainTex" and te.m_Texture.path_id:
                            return te.m_Texture.read()
        for ch in t.m_Children:
            r = walk(ch.path_id)
            if r is not None:
                return r
        return None
    return walk(pid)


def find(bundles, cache):
    """{girlNN: {"texture", "width", "height", "bundle"}} for every star the scene resolves. Kept in
    <cache>/oath-stars.json by the scene's size and time (the walk opens a dozen bundles, about a second)."""
    scene = _root_file(bundles, SCENE)
    if not scene:
        return {}
    st = os.stat(scene)
    sig = [VERSION, st.st_size, int(st.st_mtime)]
    path = os.path.join(cache, "oath-stars.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("sig") == sig:
            return data["girls"]
    except (OSError, ValueError, KeyError):
        pass
    girls = {"girl%02d" % n: {"texture": t.m_Name, "width": t.m_Width, "height": t.m_Height, "bundle": b}
             for n, t, b in _walk(bundles)}
    try:
        os.makedirs(cache, exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"sig": sig, "girls": girls}, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass
    return girls


def rows(bundles, cache, tables, girl_names, skip=()):
    """Catalog rows of the girls whose star is a still picture (not in skip: those have their Spine model)."""
    lab = label(tables)
    scene = _root_file(bundles, SCENE)
    out = []
    for girl, info in sorted(find(bundles, cache).items()):
        if girl in skip:
            continue
        key = girl + "/" + SUIT
        out.append({"key": key, "girl": girl, "suit": SUIT, "modelId": -1,
                    "girlName": girl_names.get(girl, {}).get("name", girl), "name": lab, "outfit": "", "kind": lab,
                    "card": "", "bytes": os.path.getsize(scene), "format": "image",
                    "extracted": os.path.isfile(os.path.join(cache, "models", key, "extract.json")),
                    "thumb": os.path.isfile(os.path.join(cache, "thumbs", key + ".png"))})
    return out


def current(out):
    try:
        with open(os.path.join(out, "extract.json"), encoding="utf-8") as f:
            return json.load(f).get("extractorVersion") == VERSION and os.path.isfile(os.path.join(out, "page-0.png"))
    except (OSError, ValueError):
        return False


def extract(bundles, key, out_dir):
    """Save the girl's star picture as page-0.png and describe it as a one-sprite rig (rig.json, extract.json)."""
    n = int(_KEY.match(key).group(1))
    hit = next((t for g, t, _ in _walk(bundles) if g == n), None)
    if hit is None:
        raise FileNotFoundError("no star picture for %s" % key)
    os.makedirs(out_dir, exist_ok=True)
    img = hit.image
    img.save(os.path.join(out_dir, "page-0.png"), compress_level=1)
    w, h = img.size
    hw, hh = w / 200.0, h / 200.0                    # Unity units: 100 pixels per unit, centred
    rig = {"type": "rig", "version": 5,
           "nodes": [{"name": hit.m_Name, "parent": -1, "active": True, "p": [0.0, 0.0, 0.0],
                      "q": [0.0, 0.0, 0.0, 1.0], "s": [1.0, 1.0, 1.0]}],
           "sprites": [{"name": hit.m_Name, "page": "page-0.png", "ppu": 100.0,
                        "v": [-hw, -hh, hw, -hh, hw, hh, -hw, hh], "uv": [0, 0, 1, 0, 1, 1, 0, 1],
                        "i": [0, 1, 2, 0, 2, 3], "w": [], "b": [], "bind": []}],
           "renderers": [{"node": 0, "sprite": 0, "enabled": True, "color": [1.0, 1.0, 1.0, 1.0],
                          "flip": [False, False], "bones": None, "layer": 0, "order": 0}],
           "clips": [{"name": "still", "duration": 1.0, "loop": True, "bindings": []}], "animators": [],
           "pages": ["page-0.png"], "warnings": []}
    with open(os.path.join(out_dir, "rig.json"), "w", encoding="utf-8") as f:
        json.dump(rig, f, separators=(",", ":"))
    summary = {"type": "rig", "extractorVersion": VERSION, "rig": "rig.json", "still": True, "width": w, "height": h,
               "nodes": 1, "renderers": 1, "skinned": 0, "animators": 0, "clips": 1, "animations": {"loop": 1.0},
               "pages": ["page-0.png"], "hiddenPrefabRoots": 0, "backdrop": False, "warnings": []}
    with open(os.path.join(out_dir, "extract.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
    return summary
