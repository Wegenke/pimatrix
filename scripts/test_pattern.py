#!/usr/bin/env python3
"""Single-panel (64x64) test: color bars, a white TOP stripe and a TOP-LEFT label.

Checks that every color channel works, the panel isn't upside down or mirrored, and
the image isn't garbled (if it is, raise "gpio_slowdown" in config.json). Upside down or
mirrored? Set "orientation" in config.json (mirror: "H"/"V", rotate: 0/90/180/270).

Usage (from the project folder): sudo .venv/bin/python3 scripts/test_pattern.py
"""
import time
from PIL import Image, ImageDraw
import matrix_core as mc

matrix, (W, H) = mc.build_matrix("single")
img = Image.new("RGB", (W, H), "black")
draw = ImageDraw.Draw(img)

bars = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]
bw = W // len(bars)
for i, color in enumerate(bars):
    draw.rectangle((i * bw, H // 2, (i + 1) * bw - 1, H - 1), fill=color)
draw.rectangle((0, 0, W - 1, 3), fill=(255, 255, 255))          # top edge
draw.text((2, 8), "TOP", fill=(255, 255, 0), font=mc._load_font(12))
draw.text((2, 22), "LEFT", fill=(0, 255, 255), font=mc._load_font(12))

try:
    print(f"Showing test pattern ({W}x{H}). Ctrl+C to exit.")
    matrix.SetImage(img)
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    print("Exiting.")
