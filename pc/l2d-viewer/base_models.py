"""Base bodies: the l2d00 model of each girl (girl01-girl16).

No game table names them and no screen shows them; the outfits are built on them [INFER: same parameter names,
and an outfit's rig holds every base parameter for 15 of 16 girls]. Their only clip, Mgirl<NN>_stand, is a short
clip that jerks the hand between poses (girl04: 1.0 s; the outfits' stand clips run 2.0 s), and they have no
reaction clips, so the viewer had nothing to play for the idle sequence or a touch.

This module holds the measurements; the fixes themselves are patches (patching.py, PATCHES.md):
patches/base_body_clips.py, patches/skin_tone.py and patches/base_body_blush.py.

A Live2D clip drives parameters and parts by name, so the clips of another model of the same girl play on the
base body where the names match. The base-body-clips patch gives the base body the clips of the girl's
best-matching outfit model:

  * donor: among the models of the same girl with at least MIN_CLIPS screen clips (controller *_ui_full), those
    whose prefab parameters cover the base parameters within COVER_TIE of the best; of these, the one with the
    fewest parameters the base lacks (the rig closest to the base), then the fewest extra parts, then the most
    clips, then the lowest model id. (girl09: l2d04 covers 0.89 with 1 extra parameter, l2d12 0.90 with 10, and
    l2d12's stand clip holds a notebook, PARAM_HAND_L_BOOK1 = 1);
  * a curve for a parameter or part the base body lacks is dropped;
  * a parameter or part a borrowed clip leaves alone keeps the value of the base body's own stand clip at time 0
    where that differs from the prefab start value (girl09: her own clip shows her bra through parameters her
    donor's clips never set; with the prefab start values it is gone);
  * the base body's own clip of the same name is kept as <name>_own (a copy in the patch's folder).

Skin tone: girl11 (Lida)'s base texture is painted with light skin, her outfits with tan skin (Lab mean of the
skin-hue pixels: base 89.6/7.8/13.3; swimsuit l2d08 78.1/13.4/18.6, casual l2d01 78.6/12.4/17.0, cheongsam l2d12
75.3/14.0/18.6; girl04 for comparison: base 91.3/6.2/13.0, swimsuit 91.1/6.3/13.0). The girl's outfit skin is the
median over her models with MIN_CLIPS clips (outfit_skin). When it differs from the base skin by more than SKIN_DE,
the skin-tone patch writes a recoloured copy of each texture into its folder; the original textures stay as they
are. The recolour maps the Lab mean and spread of the base's skin-hue pixels onto the outfit skin, blended by a soft
mask.
"""
import glob
import json
import os
import re

MIN_CLIPS = 10
COVER_TIE = 0.01   # about one parameter of a base rig (80-146 parameters)
OWN_SUFFIX = "_own"


def is_base(suit):
    return suit == "l2d00"


def rig(bundle):
    """Prefab parameter and part ids, and the clip count of the *_ui_full controller."""
    sv = bundle.start_values()
    ui = set()
    for o in bundle.objs:
        if o.type.name == "AnimatorController":
            tt = o.read_typetree()
            if tt["m_Name"].lower().endswith("_ui_full"):
                ui.update(p["m_PathID"] for p in tt["m_AnimationClips"])
    return set(sv["Parameters"]), set(sv["Parts"]), len(ui)


def model_num(name):
    m = re.match(r"l2d(\d+)$", name)
    return int(m.group(1)) if m else 10 ** 9


def choose_donor(girl_dir, base_params, base_parts, skin=False):
    """(donor bundle name, score rows of every candidate). None when no model of the girl has MIN_CLIPS clips.
    skin: also the skin stats of the textures of each candidate with MIN_CLIPS clips (row "skin")."""
    import unity_l2d   # needs UnityPy; imported here so that patch discovery works without it
    rows = []
    for f in sorted(glob.glob(os.path.join(girl_dir, "l2d*.u"))):
        name = os.path.basename(f)[:-2]
        if is_base(name):
            continue
        b = unity_l2d.Bundle(f)
        P, Q, n = rig(b)
        rows.append({"model": name, "paramCover": round(len(base_params & P) / max(1, len(base_params)), 4),
                     "paramExtra": len(P - base_params), "partExtra": len(Q - base_parts), "uiClips": n})
        if skin and n >= MIN_CLIPS:
            rows[-1]["skin"] = skin_stats([d.image for _, d in b.textures()])
    rows.sort(key=lambda r: (-r["paramCover"], r["paramExtra"], r["partExtra"], -r["uiClips"], model_num(r["model"])))
    return pick(rows), rows


def pick(rows):
    """The donor from candidate rows {model, paramCover, paramExtra, partExtra, uiClips} (rule: module doc)."""
    ok = [r for r in rows if r["uiClips"] >= MIN_CLIPS]
    if not ok:
        return None
    top = max(r["paramCover"] for r in ok)
    near = [r for r in ok if r["paramCover"] >= top - COVER_TIE - 1e-9]
    return min(near, key=lambda r: (r["paramExtra"], r["partExtra"], -r["uiClips"], model_num(r["model"])))["model"]


# ---------------------------------------------------------------------------------------------- skin tone
# CIE76 difference of the skin means that makes a recoloured variant. Measured 2026-11-29 against the outfit
# median: girl11 13.8; the other 15 girls 0.2-5.1 (outfit textures read 1-4 L darker, clothes in the hue range)
SKIN_DE = 8.0
SKIN_HUE = (8, 40)        # degrees
SKIN_SAT = (0.08, 0.65)
SKIN_VAL = 0.35


def _lab_transform(to_lab):
    from PIL import ImageCms
    srgb, lab = ImageCms.createProfile("sRGB"), ImageCms.createProfile("LAB")
    if to_lab:
        return ImageCms.buildTransformFromOpenProfiles(srgb, lab, "RGB", "LAB")
    return ImageCms.buildTransformFromOpenProfiles(lab, srgb, "LAB", "RGB")


# The recolour weighs each texel by its Lab distance to the base skin mean, in units of the base skin spread
# (floored): full weight within one spread, none from three. Skin edges and highlights, also semi-transparent
# ones, take the new tone (a hue-and-alpha mask left them light: pale rings around eyes, nose and mouth), while
# colours far from skin keep theirs (a loose hue mask had tinted the silver hair, the blush and brown pieces,
# review 2026-11-29). The spread scale is limited to SKIN_K so far texels are not pushed hard.
SKIN_SD_FLOOR = (12.0, 4.0, 4.0)   # L, a, b
SKIN_K = (0.85, 1.2)


def skin_mask(img):
    """255 where an opaque texel has a skin hue (SKIN_HUE, SKIN_SAT, SKIN_VAL), else 0: the texels measured."""
    from PIL import ImageChops
    h, s, v = img.convert("RGB").convert("HSV").split()

    def band(b, lo, hi):
        return b.point(lambda x: 255 if lo <= x <= hi else 0)

    m = band(h, int(SKIN_HUE[0] / 360 * 255), int(SKIN_HUE[1] / 360 * 255))
    for b, lo, hi in ((s, int(SKIN_SAT[0] * 255), int(SKIN_SAT[1] * 255)), (v, int(SKIN_VAL * 255), 255),
                      (img.getchannel("A"), 251, 255)):
        m = ImageChops.multiply(m, band(b, lo, hi))
    return m


def skin_weight(img, src):
    """0..255 per texel: how far the recolour applies (see SKIN_SD_FLOOR)."""
    from PIL import ImageChops, ImageCms
    lab = ImageCms.applyTransform(img.convert("RGB"), _lab_transform(True))
    terms = []
    for i, band in enumerate(lab.split()):
        s, mu = max(src["spread"][i], SKIN_SD_FLOOR[i]), src["mean"][i]
        lut = []
        for x in range(256):
            v = x * 100 / 255 if i == 0 else _signed(x)
            lut.append(round(min(((v - mu) / s) ** 2, 9.0) / 9 * 85))     # each term 0..85 = 0..9 spreads^2
        terms.append(band.point(lut))
    total = ImageChops.add(ImageChops.add(terms[0], terms[1]), terms[2])  # 0..255 = d^2 0..27
    w = []
    for x in range(256):
        d2 = x / 85 * 9
        w.append(round(255 * (1.0 if d2 <= 1 else max(0.0, 1 - (d2 - 1) / 8))))
    return total.point(w)


def _signed(x):        # PIL "LAB" (ImageCms): a and b stored as 0..255 with 128 = 0 (skin, a > 0, reads 130-145)
    return x - 128


def skin_stats(images):
    """(L, a, b) mean and spread of the skin-hue texels of the images, in CIE units, and the texel count."""
    from PIL import ImageCms
    to_lab = _lab_transform(True)
    acc = [[0.0, 0.0] for _ in range(3)]
    n = 0
    for img in images:
        img = img.convert("RGBA")
        m = skin_mask(img)
        lab = ImageCms.applyTransform(img.convert("RGB"), to_lab)
        hist_m = m.histogram()
        cnt = hist_m[255]
        if not cnt:
            continue
        for i, band in enumerate(lab.split()):
            h = band.histogram(m)
            for x, c in enumerate(h):
                v = x * 100 / 255 if i == 0 else _signed(x)
                acc[i][0] += v * c
                acc[i][1] += v * v * c
        n += cnt
    if not n:
        return None
    mean = [s / n for s, _ in acc]
    sd = [max(1e-3, (q / n - mu * mu) ** 0.5) for (_, q), mu in zip(acc, mean)]
    return {"mean": [round(v, 2) for v in mean], "spread": [round(v, 2) for v in sd], "texels": n}


def recolour(img, src, dst):
    """img with its skin texels moved from the src skin stats to the dst ones (Lab mean, spread scaled within
    SKIN_K), blended by skin_weight; alpha unchanged."""
    from PIL import Image, ImageCms
    img = img.convert("RGBA")
    lab = ImageCms.applyTransform(img.convert("RGB"), _lab_transform(True))
    luts = []
    for i in range(3):
        k = min(SKIN_K[1], max(SKIN_K[0], dst["spread"][i] / src["spread"][i]))
        lut = []
        for x in range(256):
            v = x * 100 / 255 if i == 0 else _signed(x)
            w = (v - src["mean"][i]) * k + dst["mean"][i]
            if i == 0:
                lut.append(max(0, min(255, round(w * 255 / 100))))
            else:
                lut.append(max(0, min(255, round(w) + 128)))
        luts.append(lut)
    moved = Image.merge("LAB", [b.point(t) for b, t in zip(lab.split(), luts)])
    rgb = ImageCms.applyTransform(moved, _lab_transform(False))
    out = Image.composite(rgb, img.convert("RGB"), skin_weight(img, src))
    out.putalpha(img.getchannel("A"))
    return out


def outfit_skin(rows):
    """The girl's outfit skin: per channel the median of the skin means and spreads of the candidate rows that
    carry skin stats. One outfit can hold skin-coloured clothes (girl10 l2d01: L 85.5, spread 13.8, against
    91.3 / 8.1 and 90.7 / 9.6 of l2d02 and l2d12); the median leaves it out."""
    st = [r["skin"] for r in rows if r.get("skin")]
    if not st:
        return None

    def med(vals):
        v = sorted(vals)
        return v[len(v) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2

    return {"mean": [round(med([s["mean"][i] for s in st]), 2) for i in range(3)],
            "spread": [round(med([s["spread"][i] for s in st]), 2) for i in range(3)],
            "outfits": {r["model"]: r["skin"]["mean"] for r in rows if r.get("skin")}}


def first_values(motion):
    """{(Target, Id): value at time 0} of a motion3 dict."""
    return {(c["Target"], c["Id"]): c["Segments"][1] for c in motion["Curves"]}


def candidates(ctx):
    """(donor model name or None, score rows with skin stats) for a base body patch context: the girl's other
    models scored by choose_donor. Kept in ctx.shared, so the patches of one sync read the girl's bundles once."""
    k = ("base_models.candidates", ctx.girl_dir, ctx.suit)
    if k not in ctx.shared:
        st = ctx.start
        ctx.shared[k] = choose_donor(ctx.girl_dir, set(st["Parameters"]), set(st["Parts"]), skin=True)
    return ctx.shared[k]


# ---------------------------------------------------------------------------------------------- blush
# A Multiply layer (blush, shading) of the base body whose pixels differ from the same layer in every other model
# of the girl, while those models agree with each other, is unfinished base art: the base-body-blush patch copies
# the outfits' pixels. Same layer = same art-mesh id, texture index and UV box (UV_TOL); the girl's models share
# one atlas layout (girl16: base and l2d01 equal in 67 % of all texels, 2026-12-12).
# Difference = mean over the layer's triangles of the largest premultiplied RGBA channel difference (0-255).
# Measured 2026-12-12 over the 16 base bodies, 118 Multiply layers that have the same layer in another model: the
# difference to the nearest model is 0.0-6.2 for 116 of them (largest: girl16 D_PSD_10 6.2, girl13 D_PSD_40 4.6);
# girl16 D_PSD_634 48.6 and D_PSD_635 50.2 (Yui's cheeks, 5 models each). BLUSH_DIFF sits between the two groups.
UV_TOL = 1e-3
BLUSH_DIFF = 20.0      # a base layer closer than this to any model is left alone
BLUSH_AGREE = 10.0     # the donor must be this close to the median of the other models
BLUSH_MIN_MODELS = 2   # at least this many models with the same layer
MASK_GROW = 2          # texels added around the triangles (linear filtering reads 1 texel past the edge)


def girl_models(ctx):
    """{model name: (art meshes by id, RGBA texture images)} of the girl's other models (not the base body), read
    from their bundles. Kept in ctx.shared. Models whose moc3 this reader does not read are left out."""
    import moc3
    import unity_l2d   # needs UnityPy; imported here so that patch discovery works without it
    k = ("base_models.girl_models", ctx.girl_dir)
    if k not in ctx.shared:
        out = {}
        for f in sorted(glob.glob(os.path.join(ctx.girl_dir, "l2d*.u"))):
            name = os.path.basename(f)[:-2]
            if is_base(name):
                continue
            try:
                b = unity_l2d.Bundle(f)
                meshes = {m["id"]: m for m in moc3.read(b.moc3())}
                out[name] = (meshes, [d.image.convert("RGBA") for _, d in b.textures()])
            except (moc3.Moc3Error, unity_l2d.NoModelError):
                continue
        ctx.shared[k] = out
    return ctx.shared[k]


def mesh_mask(mesh, size):
    """L image of the texture size: 255 on the mesh's triangles grown by MASK_GROW texels."""
    from PIL import Image, ImageDraw, ImageFilter
    w, h = size
    im = Image.new("L", size, 0)
    d = ImageDraw.Draw(im)
    for tri in mesh["triangles"]:
        d.polygon([(mesh["uvs"][k][0] * w, mesh["uvs"][k][1] * h) for k in tri], fill=255)
    return im.filter(ImageFilter.MaxFilter(2 * MASK_GROW + 1)) if MASK_GROW else im


def _premul(im):
    from PIL import Image, ImageChops
    r, g, b, a = im.split()
    return Image.merge("RGBA", [ImageChops.multiply(c, a) for c in (r, g, b)] + [a])


def layer_diff(a, b, mask):
    """Mean over mask of the largest premultiplied RGBA channel difference of two same-size RGBA crops."""
    from PIL import ImageChops, ImageStat
    return max(ImageStat.Stat(ImageChops.difference(_premul(a), _premul(b)), mask).mean)


def blush_fixes(meshes, images, models):
    """(fixes, details). meshes: the base body's art meshes (moc3.read); images: its RGBA textures; models: as
    girl_models. A fix: {id, texture, box (x0, y0, x1, y1), pixels (RGBA crop of the donor), mask (L crop), donor}."""
    import moc3
    fixes, checked, largest = [], [], 0.0
    for mesh in meshes:
        if not moc3.is_multiply(mesh) or mesh["texture"] >= len(images):
            continue
        img = images[mesh["texture"]]
        box = moc3.uv_box(mesh)
        same = []
        for name, (om, oi) in sorted(models.items()):
            x = om.get(mesh["id"])
            if (x and x["texture"] == mesh["texture"] and x["texture"] < len(oi) and oi[x["texture"]].size == img.size
                    and all(abs(p - q) <= UV_TOL for p, q in zip(moc3.uv_box(x), box))):
                same.append((name, oi[x["texture"]]))
        if len(same) < BLUSH_MIN_MODELS:
            continue
        mask = mesh_mask(mesh, img.size)
        bb = mask.getbbox()
        if not bb:
            continue
        m = mask.crop(bb)
        crops = [(n, o.crop(bb)) for n, o in same]
        base = img.crop(bb)
        diffs = {n: round(layer_diff(base, c, m), 1) for n, c in crops}
        nearest = min(diffs.values())
        largest = max(largest, nearest)
        row = {"id": mesh["id"], "models": len(same), "nearest": nearest}
        checked.append(row)
        if nearest <= BLUSH_DIFF:
            continue
        # donor: the model closest to the others (the medoid); it must agree with the median of them
        pair = {n: sorted(layer_diff(c, c2, m) for n2, c2 in crops if n2 != n) for n, c in crops}
        donor = min(pair, key=lambda n: (sum(pair[n]), n))
        agree = pair[donor][len(pair[donor]) // 2]
        row.update({"donor": donor, "agree": round(agree, 1)})
        if agree > BLUSH_AGREE:
            row["skipped"] = "the models disagree"
            continue
        fixes.append({"id": mesh["id"], "texture": mesh["texture"], "box": bb, "pixels": dict(crops)[donor],
                      "mask": m, "donor": donor})
    details = {"largest": round(largest, 1), "limit": BLUSH_DIFF,
               "fixed": [r for r in checked if r["nearest"] > BLUSH_DIFF]}
    return fixes, details
