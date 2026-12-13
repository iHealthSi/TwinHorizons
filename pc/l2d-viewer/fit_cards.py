"""Measure where an animated card's Spine sits on its card: fit a render of the Spine's first frame into the card's
static art (cardbig/girlNN_cardXX, 1080 x 1920, the same illustration with its background).

The game places the Spine in C# (Live2DMgr.ShowCard, offsets from Live2D/ui_l2dcard_adapter.txt), which this tool
does not read. The background picture of the card prefab (ImgCard, 1080 x 1920) is stretched over the whole card,
so the Spine's place on the card is all the card scene needs. Output: card_layouts.json next to this file, one row
per card: skeleton x, y (card units, centre origin, y up), scale, and the fit score.

Run (needs numpy and Pillow; the renders come from the page, see the README section "Animated cards"):
    python fit_cards.py --renders <dir with zzr*.png> --dump <dump.json> --data <game data>
"""
import argparse
import json
import os
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

CARD = (1080, 1920)


def card_art(data, girl, num):
    import unity_spine
    p = os.path.join(data, "cardbig", "%s_card%02d_png.u" % (girl, num))
    if not os.path.isfile(p):
        return None
    tmp = os.path.join(HERE, "work", "fit-card.png")
    unity_spine.picture(p, tmp)
    im = Image.open(tmp).convert("RGB")
    im.load()
    os.remove(tmp)
    return im if im.size == CARD else im.resize(CARD)


def ncc_search(art, spr, scales, D):
    """Best (score, scale, (x, y)) of the RGBA sprite spr inside the RGB picture art, at the given scales (sprite px
    -> art px). Scores are alpha-weighted normalised correlation per channel, at D of the art's resolution."""
    A = np.asarray(art.resize((int(art.width * D), int(art.height * D))), dtype=np.float32)
    best = None
    for s in scales:
        w, h = max(4, int(spr.width * s * D)), max(4, int(spr.height * s * D))
        if w > A.shape[1] * 1.6 or h > A.shape[0] * 1.6:
            continue
        t = spr.resize((w, h))
        a = np.asarray(t.split()[-1], dtype=np.float32) / 255
        g = np.asarray(t.convert("RGB"), dtype=np.float32)
        H, W = A.shape[0] + h, A.shape[1] + w
        F = lambda x: np.fft.rfft2(x, (H, W))                         # noqa: E731
        Fa = np.conj(F(a))
        num = sum(np.fft.irfft2(F(A[..., c]) * np.conj(F(g[..., c] * a)), (H, W)) for c in range(3))
        den_a = sum(np.fft.irfft2(F(A[..., c] ** 2) * Fa, (H, W)) for c in range(3)).clip(1e-3)
        den = np.sqrt(den_a) * np.sqrt((g ** 2 * a[..., None]).sum())
        sc = num / den
        # only places where at least 70 % of the sprite lies on the card count (near the edge den goes to 0)
        ov = np.fft.irfft2(F(np.ones(A.shape[:2], dtype=np.float32)) * Fa, (H, W)) / max(a.sum(), 1e-3)
        sc[ov < 0.7] = 0
        i = np.unravel_index(np.argmax(sc), sc.shape)
        if best is None or sc[i] > best[0]:
            dy, dx = i
            dy = dy if dy < A.shape[0] else dy - H
            dx = dx if dx < A.shape[1] else dx - W
            best = (float(sc[i]), float(s), (dx / D, dy / D))
    return best


def fit(row, renders, data):
    girl, suit = row["key"].split("/")
    num = int(suit[3:]) - 3000
    art = card_art(data, girl, num)
    if art is None:
        return None
    im = Image.open(os.path.join(renders, row["file"] + ".png")).convert("RGBA")
    bb = im.getbbox()
    if not bb:
        return None
    spr = im.crop(bb)
    # measured on the clear fits: the skeleton is drawn at 1x or about 1.94x on the card; a tiny template matches
    # anything, so the search stays in 0.7 - 2.5
    coarse = ncc_search(art, spr, np.exp(np.linspace(np.log(0.7), np.log(2.5), 24)), 0.15)
    s0 = coarse[1]
    score, s, (ox, oy) = ncc_search(art, spr, s0 * np.linspace(0.93, 1.07, 15), 0.3)
    v, w, h = row["view"], row["w"], row["h"]
    wpu, hpu = w / (v["x1"] - v["x0"]), h / (v["y1"] - v["y0"])
    bx, by = bb[0], bb[1]
    k = s * wpu
    x = -s * v["x0"] * wpu - s * bx + ox - CARD[0] / 2
    y = CARD[1] / 2 - s * v["y1"] * hpu + s * by - oy
    return {"x": round(float(x), 2), "y": round(float(y), 2), "scale": round(float(k), 5), "score": round(score, 3),
            "art": "cardbig/%s_card%02d_png.u" % (girl, num)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--renders", required=True)
    ap.add_argument("--dump", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default=os.path.join(HERE, "card_layouts.json"))
    a = ap.parse_args()
    rows = json.load(open(a.dump, encoding="utf-8"))
    out = {}
    for r in rows:
        try:
            f = fit(r, a.renders, a.data)
        except Exception as e:      # one card must not stop the rest
            print("FAIL", r["key"], type(e).__name__, e)
            continue
        print(r["key"], f)
        if f:
            out[r["key"]] = f
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump({"note": "fit_cards.py: Spine place on the card, measured on the card's static art", "cards": out},
                  fh, indent=1, sort_keys=True)
    print("FIT OK %d cards -> %s" % (len(out), a.out))


if __name__ == "__main__":
    main()
