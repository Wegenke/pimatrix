#!/usr/bin/env python3
"""Play a random GIF from gifs/ (or one chosen by index) on the 2x2 quad (128x128).

Usage (from the project folder): sudo .venv/bin/python3 scripts/play_random_gif_quad.py [index]
"""
import random
import sys
import matrix_core as mc

LAYOUT = 'quad'

gif_files = mc.list_gifs()
if not gif_files:
    mc.die(f"No GIFs found in {mc.GIFS_DIR}")
print(f"Found {len(gif_files)} GIF(s): {', '.join(p.name for p in gif_files)}")

if len(sys.argv) > 1:
    try:
        gif_index = int(sys.argv[1])
    except ValueError:
        mc.die("Invalid argument. Please provide a number.")
    if not 0 <= gif_index < len(gif_files):
        mc.die(f"Invalid index {gif_index}. Must be between 0 and {len(gif_files) - 1}.")
else:
    gif_index = random.randrange(len(gif_files))

chosen = gif_files[gif_index]
print(f"Playing: {chosen.name} (index {gif_index})")

matrix, size = mc.build_matrix(LAYOUT)
try:
    frames, durations = mc.load_frames(chosen, size)
except mc.DisplayError as e:
    mc.die(f"{chosen.name}: {e}")
try:
    mc.render(matrix, frames, durations)
except KeyboardInterrupt:
    print("Stopped.")
