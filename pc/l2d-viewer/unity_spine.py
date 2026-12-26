"""Spine bundle (2danimation/<name>.u) -> the standard Spine export files: skeleton .json, .atlas and the page PNGs.

A Spine bundle of the game holds two TextAssets (the skeleton JSON and "<name>.atlas"), one Texture2D per atlas page
(the Texture2D name is the page file name without ".png") and the spine-unity objects that join them. Measured on the
English release data (2026-12-11): 120 of the 124 bundles in 2danimation/ are Spine 3.8 (3.8.72, 3.8.84, 3.8.86), all with
JSON skeletons; the other 4 (bglogin02_2da, girl03_2da3022, girl10_2da80011, girl14_2da3008) hold Unity sprite rigs
(SpriteRenderer + Animator) and no Spine skeleton. Their materials have _StraightAlphaInput 1: the pages are straight
alpha.

Title pictures (bg/bg_login*_png.u) and the logo sprite (ui_tx/ui_login.u) are single images; picture() saves one.
"""
import json
import os

import UnityPy

EXTRACTOR_VERSION = 2   # bump when the output changes: cached Spine models are extracted again


class NotSpine(Exception):
    """The bundle holds no Spine skeleton (a Unity sprite rig, or no animation at all)."""


def _text(d):
    s = d.m_Script
    if isinstance(s, str):
        return s.encode("utf-8", "surrogateescape")
    return bytes(s)


def read(bundle_path):
    """(skeleton bytes, skeleton name, atlas text, {page name: Texture2D}) of a Spine bundle."""
    env = UnityPy.load(bundle_path)
    texts, textures = {}, {}
    for o in env.objects:
        if o.type.name == "TextAsset":
            d = o.read()
            texts[d.m_Name] = _text(d)
        elif o.type.name == "Texture2D":
            d = o.read()
            textures[d.m_Name] = d
    atlases = [n for n in texts if n.endswith(".atlas")]
    skels = [n for n in texts if not n.endswith(".atlas") and texts[n].lstrip()[:1] == b"{"]
    if not atlases or not skels:
        raise NotSpine("no Spine skeleton and atlas in " + os.path.basename(bundle_path))
    return texts[skels[0]], skels[0], texts[atlases[0]].decode("utf-8", "replace"), textures


def atlas_pages(atlas):
    """Page file names of an atlas (libGDX text format: a page starts after an empty line with its file name)."""
    pages, prev_blank = [], True
    for line in atlas.replace("\r\n", "\n").split("\n"):
        s = line.strip()
        if not s:
            prev_blank = True
            continue
        if prev_blank and ":" not in s:
            pages.append(s)
        prev_blank = False
    return pages


def extract(bundle_path, out_dir, extra_pages=()):
    """Write the skeleton, its atlas, the atlas pages and extra_pages (PNG names that the atlas does not name,
    e.g. the torn-clothes picture of a PoYi skin; a bundle may hold a Texture2D that no atlas page uses)."""
    skel, skel_name, atlas, textures = read(bundle_path)
    base = os.path.splitext(os.path.basename(bundle_path))[0]
    os.makedirs(out_dir, exist_ok=True)
    j = json.loads(skel.decode("utf-8-sig"))
    with open(os.path.join(out_dir, base + ".json"), "wb") as f:
        f.write(skel)
    with open(os.path.join(out_dir, base + ".atlas"), "w", encoding="utf-8", newline="\n") as f:
        f.write(atlas.replace("\r\n", "\n"))
    warnings, pages, extras = [], [], []
    by_lower = {k.lower(): v for k, v in textures.items()}
    for page in atlas_pages(atlas):
        stem = os.path.splitext(page)[0]
        tex = textures.get(stem) or by_lower.get(stem.lower())
        if tex is None and len(textures) == 1 and len(atlas_pages(atlas)) == 1:
            tex = next(iter(textures.values()))   # one page, one texture: the names may differ
        if tex is None:
            warnings.append("atlas page %s: no Texture2D %s in the bundle" % (page, stem))
            continue
        tex.image.save(os.path.join(out_dir, page), compress_level=1)
        pages.append(page)
    for page in extra_pages:
        if not page or page in pages or page in extras:
            continue
        stem = os.path.splitext(page)[0]
        tex = textures.get(stem) or by_lower.get(stem.lower())
        if tex is None:
            warnings.append("extra page %s: no Texture2D %s in the bundle" % (page, stem))
            continue
        tex.image.save(os.path.join(out_dir, page), compress_level=1)
        extras.append(page)
    report = {
        "type": "spine",
        "bundle": os.path.abspath(bundle_path).replace("\\", "/"),
        "skeleton": base + ".json",
        "skeletonName": skel_name,
        "atlas": base + ".atlas",
        "pages": pages,
        "extraPages": extras,
        "spine": (j.get("skeleton") or {}).get("spine", ""),
        "size": [(j.get("skeleton") or {}).get("width"), (j.get("skeleton") or {}).get("height")],
        "animations": {n: round(_duration(a), 4) for n, a in (j.get("animations") or {}).items()},
        "skins": [s.get("name") for s in (j.get("skins") or [])] if isinstance(j.get("skins"), list) else
                 list((j.get("skins") or {}).keys()),
        "bones": len(j.get("bones") or []),
        "slots": len(j.get("slots") or []),
        "warnings": warnings,
        "premultipliedAlpha": False,
        "extractorVersion": EXTRACTOR_VERSION,
    }
    with open(os.path.join(out_dir, "extract.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    return report


def _duration(anim):
    """Last key time of an animation (Spine 3.8 JSON: every timeline is a list of keys with "time", default 0)."""
    t = 0.0

    def keys(v):
        nonlocal t
        if isinstance(v, list):
            for k in v:
                if isinstance(k, dict):
                    t = max(t, float(k.get("time", 0) or 0))
        elif isinstance(v, dict):
            for x in v.values():
                keys(x)
    keys(anim)
    return t


def is_spine(bundle_path):
    """True when the bundle holds a Spine skeleton (reads only the TextAsset names)."""
    env = UnityPy.load(bundle_path)
    names = [o.read().m_Name for o in env.objects if o.type.name == "TextAsset"]
    return any(n.endswith(".atlas") for n in names) and len(names) >= 2


def picture(bundle_path, out_png, name=None):
    """Save the Texture2D (or, with name, the Sprite or Texture2D of that name) of a picture bundle as PNG.
    Returns (width, height)."""
    env = UnityPy.load(bundle_path)
    hit = None
    for o in env.objects:
        if o.type.name in ("Sprite", "Texture2D") and (name is None and o.type.name == "Texture2D" or
                                                       name is not None and o.read().m_Name == name):
            hit = o.read()
            if name is None or o.type.name == "Sprite":
                break
    if hit is None:
        raise FileNotFoundError("no picture %s in %s" % (name or "Texture2D", bundle_path))
    img = hit.image
    os.makedirs(os.path.dirname(out_png), exist_ok=True)
    img.save(out_png + ".tmp.png", compress_level=1)
    os.replace(out_png + ".tmp.png", out_png)
    return img.size
