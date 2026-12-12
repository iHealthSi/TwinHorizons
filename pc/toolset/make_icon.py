"""Draws the toolset icon: a wrench and a screwdriver crossed on a rounded dark tile. Our own drawing, no source image.

    python -I make_icon.py [--out app.ico] [--png preview.png]

Needs Pillow. The icon is in git (app.ico); run this only to change it.
"""
import argparse
import math
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
SIZES = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]
S = 1024                      # drawn large, then scaled down per size
TILE, STEEL, EDGE, HANDLE, GRIP = (44, 52, 72), (214, 222, 232), (120, 132, 150), (232, 120, 48), (176, 78, 24)


def rotated(points, angle, center):
    c, s = math.cos(angle), math.sin(angle)
    return [(center[0] + x * c - y * s, center[1] + x * s + y * c) for x, y in points]


def wrench(d, angle):
    """An open-end wrench along the x axis, centred on the tile, then turned by angle."""
    mid = (S / 2, S / 2)
    shaft = [(-300, -46), (250, -46), (250, 46), (-300, 46)]
    d.polygon(rotated(shaft, angle, mid), fill=STEEL, outline=EDGE, width=10)
    # the head: a disc with a slot cut out of it
    hx, hy = rotated([(320, 0)], angle, mid)[0]
    d.ellipse((hx - 150, hy - 150, hx + 150, hy + 150), fill=STEEL, outline=EDGE, width=10)
    slot = [(300, -62), (520, -62), (520, 62), (300, 62)]
    d.polygon(rotated(slot, angle, mid), fill=TILE)
    tx, ty = rotated([(-310, 0)], angle, mid)[0]
    d.ellipse((tx - 78, ty - 78, tx + 78, ty + 78), fill=STEEL, outline=EDGE, width=10)
    hx2, hy2 = rotated([(-310, 0)], angle, mid)[0]
    d.ellipse((hx2 - 30, hy2 - 30, hx2 + 30, hy2 + 30), fill=TILE)


def screwdriver(d, angle):
    mid = (S / 2, S / 2)
    blade = [(-40, -22), (330, -22), (360, -8), (360, 8), (330, 22), (-40, 22)]
    d.polygon(rotated(blade, angle, mid), fill=STEEL, outline=EDGE, width=8)
    handle = [(-400, -70), (-60, -70), (-30, -40), (-30, 40), (-60, 70), (-400, 70)]
    d.polygon(rotated(handle, angle, mid), fill=HANDLE, outline=GRIP, width=10)
    for x in (-340, -260, -180):
        d.line(rotated([(x, -46), (x, 46)], angle, mid), fill=GRIP, width=18)


def draw():
    im = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((24, 24, S - 24, S - 24), radius=200, fill=TILE)
    screwdriver(d, math.radians(-45))
    wrench(d, math.radians(45 + 180))
    return im


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out', type=Path, default=HERE / 'app.ico')
    ap.add_argument('--png', type=Path)
    a = ap.parse_args(argv)
    im = draw()
    im.resize((256, 256), Image.LANCZOS).save(a.out, sizes=[(s, s) for s in SIZES])
    if a.png:
        im.resize((256, 256), Image.LANCZOS).save(a.png)
    print('icon: %s' % a.out)


if __name__ == '__main__':
    main()
