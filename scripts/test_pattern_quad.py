#!/usr/bin/env python3
"""2x2 quad wiring/orientation test (128x128).

Each quadrant gets its own color, a label with the position it SHOULD appear in, and a
white stripe along its TOP edge. On a correctly configured build you'll see:

    +-----------+-----------+
    |  TL yellow|  TR green |      white stripes at the top of every quadrant,
    +-----------+-----------+      labels readable (not upside down or mirrored)
    |  BL blue  |  BR red   |
    +-----------+-----------+

If quadrants are swapped, upside down or mirrored, adjust "orientation" in config.json
(mirror: "H"/"V", rotate: 0/90/180/270) and run this again.

Usage (from the project folder): sudo .venv/bin/python3 scripts/test_pattern_quad.py
"""
import time
from PIL import Image, ImageDraw
import matrix_core as mc

matrix, (W, H) = mc.build_matrix("quad")
img = Image.new("RGB", (W, H), "black")
draw = ImageDraw.Draw(img)
font = mc._load_font(14)

qw, qh = W // 2, H // 2
quadrants = [
    ((0, 0), (255, 255, 0), "TL"),
    ((qw, 0), (0, 255, 0), "TR"),
    ((0, qh), (0, 0, 255), "BL"),
    ((qw, qh), (255, 0, 0), "BR"),
]
for (ox, oy), color, label in quadrants:
    draw.rectangle((ox, oy, ox + qw - 1, oy + qh - 1), fill=color)
    draw.rectangle((ox, oy, ox + qw - 1, oy + 5), fill=(255, 255, 255))  # top edge
    draw.text((ox + 6, oy + 12), label, fill=(0, 0, 0), font=font)

try:
    print(f"Showing 2x2 test pattern ({W}x{H}). Ctrl+C to exit.")
    matrix.SetImage(img)
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    print("Exiting.")
