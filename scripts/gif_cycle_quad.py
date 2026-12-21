#!/usr/bin/env python3
"""Cycle through every GIF in gifs/ on the 2x2 quad (128x128).

Usage (from the project folder): sudo .venv/bin/python3 scripts/gif_cycle_quad.py
"""
import matrix_core as mc

LAYOUT = 'quad'
LOOPS_PER_GIF = 3

gif_files = mc.list_gifs()
if not gif_files:
    mc.die(f"No GIFs found in {mc.GIFS_DIR}")
print(f"Found {len(gif_files)} GIF(s): {', '.join(p.name for p in gif_files)}")

matrix, size = mc.build_matrix(LAYOUT)

try:
    while True:
        for gif in gif_files:
            print(f"Playing: {gif.name}")
            try:
                frames, durations = mc.load_frames(gif, size)
            except mc.DisplayError as e:
                print(f"Skipping {gif.name}: {e}")
                continue
            mc.render(matrix, frames, durations, loops=LOOPS_PER_GIF)
except KeyboardInterrupt:
    print("Stopped.")
