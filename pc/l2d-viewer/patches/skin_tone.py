"""Base body skin tone like the girl's outfits.

Lida (girl 11) has light skin in her base texture and tan skin in all her outfits. This patch measures the skin
of the base texture and the median skin of the girl's outfits (base_models.skin_stats, outfit_skin). When they
differ by more than base_models.SKIN_DE (CIE76), it writes recoloured copies of the textures into the patch folder;
texels far from the skin colour keep their colour. Measured 2026-11-29: only girl11 (deltaE 13.8); the other 15
base bodies 0.2-5.1, so for them the patch reports "not needed".
"""
import os

import base_models

ID = "skin-tone"
TITLE = "Base body skin tone like her outfits"
DESCRIPTION = ("When the base texture's skin differs from the skin of all the girl's outfits (Lida), use "
               "recoloured copies of the textures. The original textures stay untouched.")
ORDER = 20
DEFAULT = True
VERSION = 1


def applies(key):
    return base_models.is_base(key.split("/")[1])


def apply(ctx):
    from PIL import Image
    _, rows = base_models.candidates(ctx)
    tex = ctx.rep["textures"]
    imgs = [Image.open(ctx.original(t)) for t in tex]
    src, dst = base_models.skin_stats(imgs), base_models.outfit_skin(rows)
    if not src or not dst:
        return {"applied": False, "reason": "no skin-hue texels to compare"}
    de = sum((a - b) ** 2 for a, b in zip(src["mean"], dst["mean"])) ** 0.5
    details = {"deltaE": round(de, 2), "limit": base_models.SKIN_DE, "base": src, "outfits": dst,
               "from": "%s (median of %d outfits)" % (ctx.girl, len(dst["outfits"]))}
    if de <= base_models.SKIN_DE:
        return {"applied": False, "reason": "skin matches the outfits (deltaE %.1f, limit %g)" % (de, base_models.SKIN_DE),
                "details": details}
    out = {}
    for i, (t, img) in enumerate(zip(tex, imgs)):
        name = "textures/" + os.path.basename(t)
        base_models.recolour(img, src, dst).save(ctx.path(name))
        out[str(i)] = ctx.rel(name)
    return {"applied": True, "textures": out, "details": details}
