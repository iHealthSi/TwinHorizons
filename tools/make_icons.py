"""Make Android launcher icons (mipmap PNGs) from one picture, keeping its pixels' colors.

The picture is centered on a transparent square canvas and scaled to each density. Its ICC profile, if any, is kept.
Usage: python make_icons.py PICTURE RES_DIR [--name ic_launcher]
"""
import argparse
from pathlib import Path

from PIL import Image

SIZES = {'mdpi': 48, 'hdpi': 72, 'xhdpi': 96, 'xxhdpi': 144, 'xxxhdpi': 192}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('picture')
    ap.add_argument('res')
    ap.add_argument('--name', default='ic_launcher')
    a = ap.parse_args()
    src = Image.open(a.picture)
    icc = src.info.get('icc_profile')
    src = src.convert('RGBA')
    side = max(src.size)
    square = Image.new('RGBA', (side, side), (0, 0, 0, 0))
    square.paste(src, ((side - src.width) // 2, (side - src.height) // 2))
    for density, size in SIZES.items():
        out = Path(a.res) / f'mipmap-{density}' / f'{a.name}.png'
        out.parent.mkdir(parents=True, exist_ok=True)
        icon = square.resize((size, size), Image.LANCZOS)
        icon.save(out, optimize=True, **({'icc_profile': icc} if icc else {}))
        print(out, size)


if __name__ == '__main__':
    main()
