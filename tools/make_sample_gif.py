#!/usr/bin/env python3
"""Generate gifs/sample_rainbow.gif: a license-free 64x64 test animation.

Usage: python3 tools/make_sample_gif.py [--out PATH] [--size 64] [--frames 32]
"""
import argparse
import colorsys
import math
from pathlib import Path

from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def make_frames(size: int, count: int):
    frames = []
    c = size / 2
    for i in range(count):
        t = i / count
        img = Image.new("RGB", (size, size), (0, 0, 0))
        draw = ImageDraw.Draw(img)
        # Rainbow rings expanding outward
        for r in range(size // 2, 0, -3):
            hue = (r / (size / 2) - t) % 1.0
            rgb = tuple(int(v * 255) for v in colorsys.hsv_to_rgb(hue, 1, 1))
            draw.ellipse((c - r, c - r, c + r, c + r), outline=rgb, width=2)
        # A white dot orbiting the center
        a = 2 * math.pi * t
        x, y = c + (size / 3) * math.cos(a), c + (size / 3) * math.sin(a)
        draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=(255, 255, 255))
        frames.append(img)
    return frames


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(PROJECT_ROOT / "gifs" / "sample_rainbow.gif"))
    ap.add_argument("--size", type=int, default=64)
    ap.add_argument("--frames", type=int, default=32)
    args = ap.parse_args()

    frames = make_frames(args.size, args.frames)
    frames[0].save(args.out, save_all=True, append_images=frames[1:],
                   duration=60, loop=0, optimize=True)
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
