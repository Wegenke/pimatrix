#!/usr/bin/env python3
"""Display any image or GIF from an internet URL on the 2x2 quad (128x128).

Usage (from the project folder): sudo .venv/bin/python3 scripts/show_url_quad.py <http(s)-image-or-gif-url>

PIL sniffs the format from the bytes, so the URL needs no file extension and both
animated (GIF/animated WEBP) and static (PNG/JPG/...) images work.
"""
import sys
import matrix_core as mc

LAYOUT = 'quad'

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: sudo .venv/bin/python3 scripts/show_url_quad.py <http(s)-image-or-gif-url>")
        sys.exit(1)

    matrix, size = mc.build_matrix(LAYOUT)
    frames, durations = mc.load_frames(mc.fetch_image(sys.argv[1]), size)
    print(f"Displaying {len(frames)} frame(s) from {sys.argv[1]}")
    try:
        mc.render(matrix, frames, durations)
    except KeyboardInterrupt:
        print("Stopped.")
