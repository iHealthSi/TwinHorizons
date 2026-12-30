"""Spine models (2danimation/) and the title screens, for the viewer's catalog.

Keys: a Spine bundle 2danimation/girlNN_2daXXX.u is "girlNN/2daXXX"; a title screen is "title/<name>".

Names come from the game tables:
  * girl/SpineSuit.txt (dress-up skins): GirlId + ModelId -> girlNN_2da<ModelId> (or l2d<ModelId>, a Live2D skin;
    catalog.names handles those). 13-DRESS-AUDIT.md section 4 names this link [INFER]; the bundle names match.
  * item/charactercard.txt L2dCardId "girlNN_S3xxx": the moving card art. The card prefab
    (l2dcard/girlNN_s3xxx_prefab.u) depends only on its background picture l2dbg/bg_l2d_girlNN3xxx; the moving part
    is the Spine bundle girlNN_2da3xxx (measured 2026-12-11: no l2d/girlNN/l2d3xxx.u exists for these cards).
  * girl1002_2da01..03: the girls of the login titles (component ShowConcertModel, suit = the number), as placed by
    the title screen layout table.

Title screens as the phone build shows them (the layout table, login prefab UI_Login: reference canvas
1280 x 720 matched by height, Spine RectTransform at (-15.5, -106.76) with ShowConcertModel.Scale 133 and the
SkeletonData scale 0.01, logo ImgLogo 848 x 292 at (-317, 222)). The frame is the 19.5:9 screen of the Galaxy S24+
(1560 x 720 canvas units). Background pictures cover the frame. The logo's end size 0.68 was measured on a phone.
Not drawn: the sky title's cherry petals (particle systems of the prefab).
"""
import json
import os
import re

import catalog

SPINE_FILE = re.compile(r"^(girl\d+)_(2da[0-9a-z_]+)\.u$", re.I)
FRAME = (1560.0, 720.0)
TITLE_VERSION = 6   # bump when a title's layout changes: cached titles are made again
# UI_Login.prefab CanvasScaler: reference 1280 x 720, match height (m_MatchWidthOrHeight 1). On every phone the
# login canvas is 720 high and 720 x (screen width / height) wide; centre-anchored parts (logo, girls) keep their
# offsets, pictures "stretch" (fill the canvas) or "cover" (fill it, keep their shape) refit in web/screen.js.
# Default: the Galaxy S24+ (2340 x 1080) -> FRAME.
CANVAS_H = 720.0
WIDE = 16 / 9       # UI_Login:BackgroundAdapter: on a wider screen the picture grows by (screen shape) / (16 / 9)
LOGO = {"sprite": "login_bg_title_Mul", "bundle": "ui_tx/ui_login.u", "size": (848.0, 292.0), "scale": 0.68}
SPINE_RECT = (-15.5, -106.76)
TITLES = {
    "hall": {"name": "Hall", "hall": True, "logo": (-17.85, -36.0)},
    "sky": {"name": "Sky", "texture": "bg/bg_login04_png.u", "suit": 2, "animation": "Mgirl01_stand",
            "logo": (-317.0, 222.0),
            # UI_Login PnlBGEffect/eftParent4: cherry petals, light rays and haze (unity_particles.py)
            "effects": ("ui/ui_login_prefab.u", "eftParent4")},
    "snow": {"name": "Snow", "texture": "bg/bg_login03_png.u", "suit": 1, "animation": "idle",
             "position": (-50.5, -42.5), "logo": (300.0, 212.0),
             # layout table: Irene's bones lifted so her feet stand on the snow (file units, absolute)
             "bones": {"ailin_zx": 1483.21, "ailin_50": 1103.13, "ailin_55": 1119.71}},
    "shards": {"name": "Shards", "texture": "bg/bg_login05_png.u", "suit": 3, "animation": "Mgirl09_stand",
               "scale": 83.0, "position": (0.0, 0.0), "logo": (300.0, 212.0)},
}
# hall title: Image1 (bg_login1) stretched over the screen; Image2 (bg_login2, the girls): the prefab rect (bottom
# centre anchor, (-23, 358), 2279 x 1080) carries a scale the converted prefab does not hold, so the place is measured
# on a phone screenshot (2026-12-11, scale and offset search,
# correlation 0.93): centre (-23, 4), size 1529 x 765 in canvas units.
HALL = [("bg/bg_login1_png.u", "bg1.png", "stretch", None), ("bg/bg_login2_png.u", "bg2.png", "rect", (-23.0, 364.0, 1529.0, 765.0))]


# The 2danimation bundles that hold a Unity sprite rig (SpriteRenderers skinned to bones, Animators), not a Spine
# skeleton: scan() finds exactly these four (2026-12-11). unity_rig.py reads them, web/rig-model.js plays them.
RIGS = {"girl03/2da3022": "2danimation/girl03_2da3022.u", "girl10/2da80011": "2danimation/girl10_2da80011.u",
        "girl14/2da3008": "2danimation/girl14_2da3008.u", "title/oldlogin": "2danimation/bglogin02_2da.u"}
RIG_TITLE = "City (old title)"
# the picture the game would put on a rig's empty root SpriteRenderer: UI_Login.lua (commented block) sets
# BG/bg_login02.png on Login_Effect, whose renderer is 19.2 x 14.4 units (m_Size; 1920 x 1440 at 100 px per unit)
RIG_BACKDROPS = {"title/oldlogin": ("bg/bg_login02_png.u", "Login_Effect", (19.2, 14.4))}
# The old title as a title screen (our layout: the game never placed it on the login canvas). The backdrop covers
# the canvas (4:3 picture: on wider screens it fills the width and is cut at the top and bottom); the cut keeps the
# girls' heads RIG_HEADROOM canvas units under the top edge. The game logo sits in the upper left corner.
RIG_TITLES = {"title/oldlogin": {"cover": (1920.0, 1440.0), "headroom": 36.0, "logo_margin": (28.0, 20.0)}}


def logo_image(x, y, anchor=None):
    """The game logo (UI_Login ImgLogo picture) at canvas x, y (centre); anchor [ax, ay] (-0.5..0.5 of the frame)
    makes x, y offsets from that point of the frame, kept on every screen shape."""
    w, h = LOGO["size"][0] * LOGO["scale"], LOGO["size"][1] * LOGO["scale"]
    im = {"file": "logo.png", "x": x, "y": y, "w": w, "h": h, "layer": "logo"}
    if anchor:
        im["anchor"] = list(anchor)
    return im


def rig_title_scene(bundles, key, out_dir):
    """scene.json of a rig shown as a title (RIG_TITLES): frame, the logo in the upper left corner, the cover fit.
    Returns the scene, or None when the key is no rig title."""
    t = RIG_TITLES.get(key)
    if not t:
        return None
    import unity_spine
    front = []
    lp = picture_bundle(bundles, LOGO["bundle"])
    if lp:
        try:
            unity_spine.picture(lp, os.path.join(out_dir, "logo.png"), LOGO["sprite"])
            w, h = LOGO["size"][0] * LOGO["scale"], LOGO["size"][1] * LOGO["scale"]
            mx, my = t["logo_margin"]
            front.append(logo_image(mx + w / 2, -(my + h / 2), (-0.5, 0.5)))
        except FileNotFoundError:
            pass
    scene = {"frame": list(FRAME), "back": [], "front": front,
             "rigFit": {"cover": list(t["cover"]), "headroom": t["headroom"]}}
    with open(os.path.join(out_dir, "scene.json"), "w", encoding="utf-8") as f:
        json.dump(scene, f, indent=1)
    return scene


def is_rig_key(key):
    return key in RIGS


def is_spine_key(key):
    return bool(re.match(r"^girl\d+/2da", key or "")) and key not in RIGS


def is_title_key(key):
    return bool(re.match(r"^title/[a-z]+$", key or "")) and key.split("/")[1] in TITLES and key not in RIGS


def bundle_path(bundles, key):
    """2danimation bundle of a Spine key, in the first root that has it."""
    girl, suit = key.split("/")
    for b in catalog.roots_of(bundles):
        p = os.path.join(b, "2danimation", "%s_%s.u" % (girl, suit))
        if os.path.isfile(p):
            return p
    return None


def picture_bundle(bundles, rel):
    for b in catalog.roots_of(bundles):
        p = os.path.join(b, *rel.split("/"))
        if os.path.isfile(p):
            return p
    return None


def scan(bundles, cache):
    """(girl, suit, path) of every Spine bundle (sprite rigs left out). Whether a bundle holds a skeleton is read
    once and kept in <cache>/spine-index.json by file name, size and time (about 1.3 s for all 124 bundles)."""
    idx_path = os.path.join(cache, "spine-index.json")
    try:
        with open(idx_path, encoding="utf-8") as fh:
            idx = json.load(fh)
    except (OSError, ValueError):
        idx = {}
    changed, seen, out = False, set(), []
    for b in catalog.roots_of(bundles):
        d = os.path.join(b, "2danimation")
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            m = SPINE_FILE.match(f)
            if not m or (m.group(1), m.group(2)) in seen:
                continue
            p = os.path.join(d, f)
            st = os.stat(p)
            sig = "%d:%d" % (st.st_size, int(st.st_mtime))
            ent = idx.get(p)
            if not ent or ent.get("sig") != sig:
                import unity_spine
                try:
                    ok = unity_spine.is_spine(p)
                except Exception:
                    ok = False
                idx[p] = ent = {"sig": sig, "spine": ok}
                changed = True
            if ent["spine"]:
                seen.add((m.group(1), m.group(2)))
                out.append((m.group(1).lower(), m.group(2).lower(), p))
    if changed:
        os.makedirs(cache, exist_ok=True)
        with open(idx_path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(idx, fh, indent=0)
        os.replace(idx_path + ".tmp", idx_path)
    out.sort(key=lambda r: (catalog.girl_id(r[0]), r[1]))
    return out


def names(tables):
    """{key: {name, kind, card, outfit}} for Spine keys, from SpineSuit and the card table."""
    L = catalog.lang(catalog.find_ci(tables, "lang.json"))
    out = {}
    for r in catalog.read_table(catalog.find_ci(tables, "girl/spinesuit.txt"), must="GirlId"):
        try:
            g, mid = int(r["GirlId"]), int(r["ModelId"])
        except (KeyError, ValueError):
            continue
        # ModelName ("ui.SuitItemNN") is the skin's short name; ClothName swaps SuitItem08 and 09 (catalog.names)
        out.setdefault("girl%02d/2da%d" % (g, mid), {
            "name": L.get(r.get("ModelName", ""), "") or L.get(r.get("ClothName", ""), "") or r.get("Nul", ""),
            "outfit": L.get(r.get("ClothName", ""), ""), "kind": "Dress-up skin", "suit": r.get("SuitId", "")})
    for r in catalog.read_table(catalog.find_ci(tables, "item/charactercard.txt"), must="ModelId"):
        lc = re.match(r"girl(\d+)_S(3\d+)$", r.get("L2dCardId", ""), re.I)
        if r.get("Genre") != "1" or not lc:
            continue
        key = "girl%02d/2da%s" % (int(lc.group(1)), lc.group(2))
        prev = out.get(key)
        lvl = int(r.get("Level") or 0)
        if prev and prev.get("kind") == "Animated card" and prev.get("_lvl", -1) >= lvl:
            continue
        out[key] = {"name": L.get("item." + r.get("DescriptionIndex", ""), "") or L.get(r.get("ClothName", ""), ""),
                    "outfit": L.get(r.get("ClothName", ""), ""), "kind": "Animated card",
                    "card": "%s-%s-%s-%s" % (r["Genre"], r["Detail"], r["Particular"], r["Level"]), "_lvl": lvl}
    for n, t in TITLES.items():
        if "suit" in t:
            out["girl1002/2da%02d" % t["suit"]] = {"name": "Title girls (%s)" % t["name"], "kind": "Title animation"}
    for v in out.values():
        v.pop("_lvl", None)
    return out


def rig_bundle(bundles, key):
    """Path of a sprite rig's bundle (RIGS), or None when the game folder lacks it. A bundle without sprites (the
    old title in this game build) takes them from its dependencies (unity_rig.extract)."""
    return picture_bundle(bundles, RIGS[key])


def card_by_particular(tables):
    """{(girl, particular): (card title, outfit, card id)} of the highest level card row: names a 2da3xxx bundle that
    no L2dCardId names (3xxx -> card xxx, the bundle naming of the moving card art) [INFER]."""
    L = catalog.lang(catalog.find_ci(tables, "lang.json"))
    out = {}
    for r in catalog.read_table(catalog.find_ci(tables, "item/charactercard.txt"), must="ModelId"):
        if r.get("Genre") != "1":
            continue
        try:
            k, lvl = (int(r["Detail"]), int(r["Particular"])), int(r.get("Level") or 0)
        except (KeyError, ValueError):
            continue
        if k not in out or out[k][3] < lvl:
            out[k] = (L.get("item." + r.get("DescriptionIndex", ""), ""), L.get(r.get("ClothName", ""), ""),
                      "%s-%s-%s-%s" % (r["Genre"], r["Detail"], r["Particular"], r["Level"]), lvl)
    return out


def models(bundles, cache, tables, girl_names):
    """Catalog rows of the Spine models and the title screens (same fields as catalog.build's rows)."""
    nm = names(tables)
    byp = card_by_particular(tables)
    rows = []
    rigs = [(k.split("/")[0], k.split("/")[1], rig_bundle(bundles, k)) for k in RIGS if not k.startswith("title/")]
    for girl, suit, path in scan(bundles, cache) + [r for r in rigs if r[2]]:
        key = girl + "/" + suit
        info = dict(nm.get(key, {}))
        num = re.match(r"2da(\d+)$", suit)
        if not info and num and 3000 <= int(num.group(1)) < 4000:
            c = byp.get((catalog.girl_id(girl), int(num.group(1)) - 3000))
            if c:
                info = {"name": c[0] or c[1], "outfit": c[1], "kind": "Animated card", "card": c[2]}
        gname = girl_names.get(girl, {}).get("name", girl)
        name = info.get("name") or ("Sprites %s" if key in RIGS else "Spine %s") % suit[3:]
        if info.get("kind") == "Animated card":
            short = catalog.outfit_name(name, gname, girl_names.get(girl, {}).get("nick", ""))
            name = short if short != name else (info.get("outfit") or name)
        rows.append({
            "key": key, "girl": girl, "suit": suit, "modelId": int(num.group(1)) if num else -1, "girlName": gname,
            "name": name.replace("\u200b", ""), "outfit": info.get("outfit", ""),
            "kind": info.get("kind") or ("Sprite rig" if key in RIGS else "Spine"),
            "card": info.get("card", ""), "bytes": os.path.getsize(path), "format": "rig" if key in RIGS else "spine",
            "extracted": os.path.isfile(os.path.join(cache, "models", key, "extract.json")),
            "thumb": os.path.isfile(os.path.join(cache, "thumbs", key + ".png")),
        })
    titles = [(n, t["name"], "title") for n, t in TITLES.items()]
    titles += [(k.split("/")[1], RIG_TITLE, "rig") for k in RIGS if k.startswith("title/") and rig_bundle(bundles, k)]
    for n, title, fmt in titles:
        key = "title/" + n
        rows.append({"key": key, "girl": "title", "suit": n, "modelId": -1, "girlName": "Title screens",
                     "name": title, "outfit": "", "kind": "Title screen", "card": "", "bytes": 0, "format": fmt,
                     "extracted": os.path.isfile(os.path.join(cache, "models", key, "extract.json")),
                     "thumb": os.path.isfile(os.path.join(cache, "thumbs", key + ".png"))})
    return rows


# ------------------------------------------------------------------------------------------------ titles
def extract_title(bundles, name, out_dir):
    """Pictures of one title (background, logo) into out_dir, with extract.json describing the scene."""
    import unity_spine
    t = TITLES[name]
    os.makedirs(out_dir, exist_ok=True)
    fw, fh = FRAME
    images = []
    if t.get("hall"):
        for rel, fn, how, rect in HALL:
            p = picture_bundle(bundles, rel)
            if not p:
                continue
            w, h = unity_spine.picture(p, os.path.join(out_dir, fn))
            if how == "stretch":
                images.append({"file": fn, "x": 0, "y": 0, "w": fw, "h": fh, "fit": "stretch"})
            else:   # anchored at the bottom centre; rect = anchoredPosition x, y and size
                x, y, rw, rh = rect
                images.append({"file": fn, "x": x, "y": -fh / 2 + y, "w": rw, "h": rh})
    else:
        p = picture_bundle(bundles, t["texture"])
        if p:
            w, h = unity_spine.picture(p, os.path.join(out_dir, "bg.png"))
            k = max(fw / w, fh / h)                      # cover the screen, keep the picture's shape
            k *= max(1.0, fw / fh / WIDE)
            images.append({"file": "bg.png", "x": 0, "y": 0, "w": w * k, "h": h * k, "fit": "cover", "src": [w, h],
                           "wide": WIDE})
    front = []
    lp = picture_bundle(bundles, LOGO["bundle"])
    if lp:
        try:
            unity_spine.picture(lp, os.path.join(out_dir, "logo.png"), LOGO["sprite"])
            x, y = t["logo"]
            front.append({"file": "logo.png", "x": x, "y": y, "w": LOGO["size"][0] * LOGO["scale"],
                          "h": LOGO["size"][1] * LOGO["scale"], "layer": "logo"})
        except FileNotFoundError:
            pass
    scene = {"frame": [fw, fh], "back": images, "front": front}
    if t.get("effects"):
        rel, root = t["effects"]
        pb = picture_bundle(bundles, rel)
        if pb:
            import unity_particles
            rep = unity_particles.extract(pb[: -len(rel)].rstrip("/\\"), rel, root, out_dir)
            if rep["systems"]:
                scene["particles"] = "particles.json"
    if "suit" in t:
        px, py = t.get("position", SPINE_RECT)
        scene["spine"] = {"key": "girl1002/2da%02d" % t["suit"], "x": px, "y": py,
                          "scale": t.get("scale", 133.0) * 0.01, "animation": t["animation"],
                          "bones": t.get("bones", {})}
    rep = {"type": "title", "name": t["name"], "scene": scene, "extractorVersion": TITLE_VERSION}
    with open(os.path.join(out_dir, "extract.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    return rep


# ------------------------------------------------------------------------------------------------ animated cards
# An animated card shows its Spine over the card's background picture (l2dbg/), as the card prefab
# (l2dcard/girlNN_s3xxx_prefab.u) does: ImgCard, the background, is stretched over the 1080 x 1920 card. The game places
# the Spine in C# (Live2DMgr.ShowCard). Some cards stack more pictures over the Spine (Top, Girl, Che, MT,
# "ImgCard (1)": a Canvas with override sorting, or a sibling named Top): card_pictures reads them in that order. Here the place comes from card_layouts.json (fit_cards.py: each Spine's first
# frame fitted into the card's static art, cardbig/girlNN_cardXX). The clear fits (offset under 120, score 0.88 or more)
# all have scale 1 (skeleton drawn in card units) or 1.9424 (skeleton drawn on a 556 x 988 board, 1080 / 556); a fit
# that is not clear gives way to that rule: 1.9424 for a skeleton less than 1350 high, else 1, at the card centre [INFER].
CARD = (1080.0, 1920.0)
HALF_BOARD = 1080.0 / 556.0
CARD_VERSION = 6   # bump when card scenes change: card.json is made again


def card_layouts():
    def load():
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "card_layouts.json"), encoding="utf-8") as f:
                return json.load(f).get("cards", {})
        except (OSError, ValueError):
            return {}
    return catalog.cached(("card_layouts",), load)


def _card_prefab_pictures(bundles, prefab):
    """[(l2dbg bundle, x, y, w, h, front, order)] of a card prefab's root children, in card units (y up, centre 0).
    The UI Image scripts carry no typetree: m_Sprite is the PPtr at byte 68 of the 96-byte Image data."""
    import struct
    import UnityPy
    env = UnityPy.load(prefab)
    objs = {o.path_id: o for o in env.objects}
    first = next(iter(objs.values()))
    ext = [e.path.lower() for e in first.assets_file.externals]
    deps = []
    for o in env.objects:
        if o.type.name == "AssetBundle":
            deps = [d for d in o.read().m_Dependencies if d.startswith("l2dbg/")]
    cabs = {}
    for dep in deps:
        path = picture_bundle(bundles, dep)
        if not path:
            continue
        for f in UnityPy.load(path).files.values():
            for inner in getattr(f, "files", {}):
                cabs["archive:/%s/%s" % (inner.lower(), inner.lower())] = dep
    root = None
    for o in env.objects:
        if o.type.name == "RectTransform":
            t = o.read_typetree()
            if t["m_Father"]["m_PathID"] == 0:
                root = t
    rows = []
    for ch in (root or {}).get("m_Children", []):
        to = objs.get(ch["m_PathID"])
        if not to or to.type.name != "RectTransform":
            continue
        t = to.read_typetree()
        go = objs[t["m_GameObject"]["m_PathID"]].read_typetree()
        if not go["m_IsActive"]:
            continue
        sprite, canvas = None, None
        for c in go["m_Component"]:
            co = objs.get(c["component"]["m_PathID"])
            if not co:
                continue
            if co.type.name == "Canvas":
                ct = co.read_typetree()
                if ct.get("m_OverrideSorting"):
                    canvas = ct.get("m_SortingOrder", 0)
            elif co.type.name == "MonoBehaviour" and sprite is None:
                b = co.get_raw_data()
                if len(b) >= 80:
                    fid, pid = struct.unpack_from("<iq", b, 68)
                    if pid and 1 <= fid <= len(ext) and ext[fid - 1] in cabs:
                        sprite = cabs[ext[fid - 1]]
        if sprite:
            s = t["m_LocalScale"]["x"]
            rows.append({"bundle": sprite, "name": go["m_Name"], "canvas": canvas,
                         "x": t["m_AnchoredPosition"]["x"], "y": t["m_AnchoredPosition"]["y"],
                         "w": t["m_SizeDelta"]["x"] * s, "h": t["m_SizeDelta"]["y"] * s, "s": s})
    base = next((r for r in rows if r["name"].startswith("ImgCard") and r["canvas"] is None), None)
    if not base:
        return []
    k = CARD[0] / base["w"]
    out = []
    for r in rows:
        front = r is not base
        out.append((r["bundle"], round((r["x"] - base["x"]) * k, 2), round((r["y"] - base["y"]) * k, 2),
                    round(r["w"] * k, 2), round(r["h"] * k, 2), front, r["canvas"] or 0))
    return out


def card_pictures(bundles, key):
    """The pictures of an animated card: [(l2dbg bundle, x, y, w, h, front, order)], the background first, then the
    pictures over the Spine by sorting order; [] when the card has none."""
    girl, suit = key.split("/")
    num = suit[3:]
    if not re.match(r"3\d{3}$", num):
        return []
    pref = picture_bundle(bundles, "l2dcard/%s_s%s_prefab.u" % (girl, num))
    if pref:
        try:
            pics = _card_prefab_pictures(bundles, pref)
        except Exception:
            pics = []
        if pics:
            back = [p for p in pics if not p[5]]
            front = sorted((p for p in pics if p[5]), key=lambda p: p[6])
            return back + front
    nn = int(num) - 3000
    for name in ("bg_l2d_%s%s_png.u" % (girl, num), "bg_l2d_%scard%02d_png.u" % (girl, nn), "bg_l2d_%s%02d_png.u" % (girl, nn)):
        if picture_bundle(bundles, "l2dbg/" + name):
            return [("l2dbg/" + name, 0.0, 0.0, CARD[0], CARD[1], False, 0)]
    return []


def card_background(bundles, key):
    """The l2dbg bundle of an animated card's background picture, or None."""
    pics = card_pictures(bundles, key)
    return pics[0][0] if pics else None


def card_layout(key, skeleton_height):
    """(x, y, scale, source) of the Spine on the card."""
    f = card_layouts().get(key)
    if f and abs(f["x"]) < 120 and abs(f["y"]) < 120 and f["score"] >= 0.88:
        return f["x"], f["y"], f["scale"], "measured (score %.2f)" % f["score"]
    return 0.0, 0.0, (HALF_BOARD if (skeleton_height or 0) < 1350 else 1.0), "rule [INFER]"


def extract_card_scene(bundles, key, model_dir):
    """Write card.json and its pictures (card-bg.png, card-over-N.png) into the Spine model's folder when the card has
    a background; returns the scene or None."""
    import unity_spine
    pics = card_pictures(bundles, key)
    if not pics:
        return None
    with open(os.path.join(model_dir, "extract.json"), encoding="utf-8") as f:
        rep = json.load(f)
    back, front, n = [], [], 0
    for bundle, x, y, w, h, is_front, _order in pics:
        name = "card-bg.png" if not back and not is_front else "card-over-%d.png" % n
        if name != "card-bg.png":
            n += 1
        unity_spine.picture(picture_bundle(bundles, bundle), os.path.join(model_dir, name))
        (front if is_front else back).append({"file": name, "x": x, "y": y, "w": w, "h": h, "source": bundle})
    x, y, s, src = card_layout(key, (rep.get("size") or [0, 0])[1])
    scene = {"frame": list(CARD), "back": back, "front": front,
             "spine": {"key": key, "x": x, "y": y, "scale": s, "bones": {}}, "background": back[0]["source"] if back else None,
             "layout": src, "version": CARD_VERSION}
    with open(os.path.join(model_dir, "card.json"), "w", encoding="utf-8") as f:
        json.dump(scene, f, indent=1)
    return scene


# ------------------------------------------------------------------------------------------------ dress-up skin backgrounds
# A dress-up skin (girl/SpineSuit.txt) with a BgPrefab "SpineBg/GirlNN_2daXXXX" shows a background prefab of spinebg.u
# behind it (girlconfig.lua GirlConfig:SetSpineBg): the prefab is put under the Spine's own transform at (0, 0), so its
# units are the Spine's world units. Its tree: Bg/BackCard and Bg/BackCard2 (UI Images, sorted 10 and 3 under the
# Spine), Bg/BackEff (effects 5 under the Spine) and Bg/FrontEff (20 over it); some prefabs keep more effects under
# BackCard or Bg. The skeleton is drawn at SkeletonData scale 0.01 (as the titles, SPINE_RECT note), so one prefab unit
# is 100 skeleton units [INFER]. The scene frame is the first BackCard picture.
SKIN_BG_BUNDLE = "spinebg.u"
SKIN_UNIT = 100.0


def _skin_group(names):
    """Particles under a BackEff or BackCard transform, or in a transform named Back, draw behind the Spine."""
    return "back" if any(n in ("BackEff", "Back") or n.startswith("BackCard") for n in names[1:]) else "front"


def suit_bg_prefab(tables, key):
    """The BgPrefab ("SpineBg/Girl12_2da7002") of the girl/spinesuit.txt row whose girl and ModelId match key
    (girlNN/l2dM or girlNN/2daM), or None. The game takes the skin background from this column
    (GirlConfig:SetSpineBg): Live2D skins have one too (Eksistere's EX City, girl12/l2d7002, and the vow skins
    l2dNN5018), and its name may differ from the model's."""
    m = re.match(r"girl(\d+)/(?:l2d|2da)(\d+)$", key)
    path = os.path.join(tables, "girl", "spinesuit.txt") if tables else None
    if not m or not path or not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    head = next((i for i, ln in enumerate(lines[:6]) if ln.startswith("GirlId\t")), None)
    if head is None:
        return None
    cols = lines[head].split("\t")
    for ln in lines[head + 1:]:
        row = dict(zip(cols, ln.split("\t")))
        if (row.get("GirlId", "").strip() == str(int(m.group(1))) and row.get("ModelId", "").strip() == m.group(2)
                and row.get("BgPrefab", "").strip()):
            return row["BgPrefab"].strip()
    return None


def suit_screen_scale(tables, key):
    """The scale the game shows the model at on the home screen: live2d/ui_pos.txt, column ui_main ("scale;x,y"). The
    UI camera shows 10 world units over the screen's height, so one world unit is 1 / scale of a model unit. 1.0
    without a row."""
    m = re.match(r"girl(\d+)/(?:l2d|2da)(\d+)$", key)
    path = os.path.join(tables, "live2d", "ui_pos.txt") if tables else None
    if not m or not path or not os.path.isfile(path):
        return 1.0
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    head = next((i for i, ln in enumerate(lines[:6]) if ln.startswith("girlId\t")), None)
    if head is None:
        return 1.0
    cols = lines[head].split("\t")
    for ln in lines[head + 1:]:
        row = dict(zip(cols, ln.split("\t")))
        if row.get("girlId", "").strip() == str(int(m.group(1))) and row.get("suitId", "").strip() == m.group(2):
            try:
                scale = float(row.get("ui_main", "").split(";")[0])
            except ValueError:
                return 1.0
            return scale if scale > 0 else 1.0
    return 1.0


def skin_background(bundles, key, prefab=None):
    """(root name, [(bundle, sprite name, x, y, w, h)]) of a dress-up skin's background prefab, in skeleton units with
    y up and (0, 0) the Spine's origin; None when the skin has none. Inactive parts are left out. prefab: the
    BgPrefab of the suit table (suit_bg_prefab); without it, the prefab named like the model."""
    import struct
    import UnityPy
    path = picture_bundle(bundles, SKIN_BG_BUNDLE)
    if not path:
        return None
    girl, suit = key.split("/")
    want = ("prefabs/%s.prefab" % prefab.lower() if prefab else "prefabs/spinebg/%s_%s.prefab" % (girl, suit))
    env = UnityPy.load(path)
    objs = {o.path_id: o for o in env.objects}
    root, deps = None, []
    for o in env.objects:
        if o.type.name == "AssetBundle":
            a = o.read()
            deps = [d for d in a.m_Dependencies if d.startswith(("l2dbg/", "bg/"))]
            for k, v in a.m_Container:
                if k.lower().replace(" .prefab", ".prefab").endswith(want):
                    root = v.asset.path_id
    if root is None:
        return None
    ext = [e.path.lower() for e in next(iter(objs.values())).assets_file.externals]
    cabs = {}
    for dep in deps:
        p = picture_bundle(bundles, dep)
        if not p:
            continue
        for f in UnityPy.load(p).files.values():
            for inner in getattr(f, "files", {}):
                cabs["archive:/%s/%s" % (inner.lower(), inner.lower())] = dep

    def sprite_name(dep, pid):
        for o in UnityPy.load(picture_bundle(bundles, dep)).objects:
            if o.path_id == pid and o.type.name == "Sprite":
                return o.read().m_Name
        return None

    def rect(go):
        for c in go["m_Component"]:
            o = objs.get(c["component"]["m_PathID"])
            if o and o.type.name in ("RectTransform", "Transform"):
                return o.read_typetree()

    pics = []

    def walk(go, x, y, s):
        t = rect(go)
        if not go["m_IsActive"] or t is None:
            return
        p = t.get("m_AnchoredPosition") or t["m_LocalPosition"]
        x, y = x + p["x"] * s, y + p["y"] * s
        s = s * t["m_LocalScale"]["x"]
        if go["m_Name"].startswith("BackCard") and t.get("m_SizeDelta"):
            for c in go["m_Component"]:
                co = objs.get(c["component"]["m_PathID"])
                if co and co.type.name == "MonoBehaviour":
                    b = co.get_raw_data()
                    if len(b) < 80:
                        continue
                    fid, pid = struct.unpack_from("<iq", b, 68)     # UI Image m_Sprite (as _card_prefab_pictures)
                    dep = cabs.get(ext[fid - 1]) if pid and 1 <= fid <= len(ext) else None
                    if dep:
                        w, h = t["m_SizeDelta"]["x"] * s, t["m_SizeDelta"]["y"] * s
                        pics.append((dep, sprite_name(dep, pid), x * SKIN_UNIT, y * SKIN_UNIT, w * SKIN_UNIT, h * SKIN_UNIT))
                        break
        for ch in t["m_Children"]:
            walk(objs[objs[ch["m_PathID"]].read_typetree()["m_GameObject"]["m_PathID"]].read_typetree(), x, y, s)

    top = objs[root].read_typetree()
    walk(top, 0.0, 0.0, 1.0)
    return top["m_Name"], pics


def extract_live2d_backdrop(bundles, key, model_dir, prefab, scale=1.0):
    """A Live2D skin's background prefab (suit_bg_prefab): backdrop.json, its pictures (backdrop-N.png) and
    backdrop-particles.json in the model's folder, in model units (Unity units = Cubism units: the prefab hangs under
    the model, GirlConfig:SetSpineBg). scale: suit_screen_scale, for the particles sized in world units. Returns the
    scene or None."""
    import unity_particles
    import unity_spine
    found = skin_background(bundles, key, prefab)
    if not found:
        return None
    root_name, pics = found
    back = []
    for i, (dep, sprite, x, y, w, h) in enumerate(pics):
        name = "backdrop-%d.png" % i
        unity_spine.picture(picture_bundle(bundles, dep), os.path.join(model_dir, name), sprite)
        back.append({"file": name, "x": round(x / SKIN_UNIT, 5), "y": round(y / SKIN_UNIT, 5),
                     "w": round(w / SKIN_UNIT, 5), "h": round(h / SKIN_UNIT, 5), "source": dep})
    scene = {"back": back, "prefab": root_name.strip(), "version": CARD_VERSION}
    sp = picture_bundle(bundles, SKIN_BG_BUNDLE)
    tmp = os.path.join(model_dir, "backdrop-fx")
    prep = unity_particles.extract(sp[: -len(SKIN_BG_BUNDLE)].rstrip("/\\"), SKIN_BG_BUNDLE, root_name, tmp,
                                   unit=1.0, offset=(0.0, 0.0), world=1.0 / scale, group=_skin_group)
    if prep["systems"]:
        scene["particles"] = "backdrop-fx/particles.json"
    if not back and not prep["systems"]:
        return None
    with open(os.path.join(model_dir, "backdrop.json"), "w", encoding="utf-8") as f:
        json.dump(scene, f, indent=1)
    return scene


def extract_skin_scene(bundles, key, model_dir, prefab=None, scale=1.0):
    """Write card.json (same shape as an animated card's), its pictures (card-bg.png, card-back-N.png) and
    particles.json into the Spine model's folder when the dress-up skin has a background prefab; returns the scene or
    None. scale: suit_screen_scale, for the particles sized in world units."""
    import unity_particles
    import unity_spine
    found = skin_background(bundles, key, prefab)
    if not found:
        return None
    root_name, pics = found
    with open(os.path.join(model_dir, "extract.json"), encoding="utf-8") as f:
        rep = json.load(f)
    if pics:
        cx, cy, fw, fh = pics[0][2], pics[0][3], pics[0][4], pics[0][5]
    else:   # effects only: frame the skeleton
        with open(os.path.join(model_dir, rep["skeleton"]), encoding="utf-8") as f:
            sk = json.load(f).get("skeleton", {})
        size = rep.get("size") or [None, None]
        fw, fh = size[0] or 1000.0, size[1] or 1000.0       # a skeleton without width or height: a 1000-unit box
        cx, cy = (sk.get("x") or -fw / 2) + fw / 2, (sk.get("y") or -fh / 2) + fh / 2
    back = []
    for i, (dep, sprite, x, y, w, h) in enumerate(pics):
        name = "card-bg.png" if i == 0 else "card-back-%d.png" % i
        unity_spine.picture(picture_bundle(bundles, dep), os.path.join(model_dir, name), sprite)
        back.append({"file": name, "x": round(x - cx, 2), "y": round(y - cy, 2), "w": round(w, 2), "h": round(h, 2),
                     "source": dep})
    # tree order: BackCard (10 under the Spine) first, then BackCard2 (3 under it) over it
    scene = {"frame": [round(fw, 2), round(fh, 2)], "back": back, "front": [],
             "spine": {"key": key, "x": round(-cx, 2), "y": round(-cy, 2), "scale": 1.0, "bones": {}},
             "background": pics[0][0] if pics else None, "layout": "skin background prefab %s" % root_name.strip(),
             "version": CARD_VERSION}
    sp = picture_bundle(bundles, SKIN_BG_BUNDLE)
    prep = unity_particles.extract(sp[: -len(SKIN_BG_BUNDLE)].rstrip("/\\"), SKIN_BG_BUNDLE, root_name, model_dir,
                                   unit=SKIN_UNIT, offset=(-cx, -cy), world=SKIN_UNIT / scale, group=_skin_group)
    if prep["systems"]:
        scene["particles"] = "particles.json"
    if not back and not prep["systems"]:
        return None
    with open(os.path.join(model_dir, "card.json"), "w", encoding="utf-8") as f:
        json.dump(scene, f, indent=1)
    return scene
