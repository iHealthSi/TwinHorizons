"""Base body blush like her outfits.

A base body (l2d00) is shown on no screen of the game, so its art was never finished in places. Yui's (girl16)
cheek blush, the Multiply drawables D_PSD_634 and D_PSD_635, is a pair of hard ovals with a speckled rim; in all of
her outfits the same drawables, at the same place in the same atlas layout, hold soft blobs. Drawn as Multiply,
the ovals show as two dotted circles on her cheeks.

The patch compares every Multiply drawable of the base body with the same drawable (same id, texture and UV box)
in the girl's other models. When the base pixels differ from the outfit pixels by more than BLUSH_DIFF while the
outfits agree with each other, it copies the outfit pixels into a copy of the base texture, inside the drawable's
triangles only. The original textures stay untouched. Numbers: base_models.py, "base body blush".
"""
import json
import os

import base_models

ID = "base-body-blush"
TITLE = "Base body blush like her outfits"
DESCRIPTION = ("When a Multiply layer of the base body (a blush) holds different art from the same layer in all "
               "the girl's outfits (Yui's dotted cheek circles), use the outfits' art. The original textures stay "
               "untouched.")
ORDER = 30
DEFAULT = True
VERSION = 1


def applies(key):
    return base_models.is_base(key.split("/")[1])


def apply(ctx):
    from PIL import Image
    import moc3
    with open(ctx.original(ctx.rep["model3"]), encoding="utf-8") as f:
        moc_rel = json.load(f)["FileReferences"]["Moc"]
    with open(ctx.original(moc_rel), "rb") as f:
        meshes = moc3.read(f.read())
    tex = ctx.rep["textures"]
    imgs = []
    for t in tex:
        with Image.open(ctx.original(t)) as im:
            imgs.append(im.convert("RGBA"))
    fixes, details = base_models.blush_fixes(meshes, imgs, base_models.girl_models(ctx))
    if not fixes:
        return {"applied": False, "reason": "every Multiply layer matches the outfits (largest difference %s, limit %g)"
                % (details["largest"], base_models.BLUSH_DIFF), "details": details}
    out = {}
    for i, img in enumerate(imgs):
        mine = [f for f in fixes if f["texture"] == i]
        if not mine:
            continue
        for f in mine:
            img.paste(f["pixels"], f["box"][:2], f["mask"])
        name = "textures/" + os.path.basename(tex[i])
        img.save(ctx.path(name))
        out[str(i)] = ctx.rel(name)
    return {"applied": True, "textures": out, "details": details}
