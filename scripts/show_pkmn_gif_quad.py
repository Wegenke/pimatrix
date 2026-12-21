#!/usr/bin/env python3
"""Fetch a Pokemon's animated showdown GIF and display it on the 2x2 quad (128x128).

Usage (from the project folder): sudo .venv/bin/python3 scripts/show_pkmn_gif_quad.py <pokemon-name-or-id | direct-image-url>
"""
import sys
import requests
import matrix_core as mc

LAYOUT = 'quad'


def resolve_gif(pokemon):
    """Return a PIL image for a Pokemon name/id, or a direct http(s) image URL."""
    if pokemon.startswith("http"):
        return mc.fetch_image(pokemon)

    ident = pokemon if pokemon.isdigit() else pokemon.lower()
    url = f"https://pokeapi.co/api/v2/pokemon/{ident}"
    print(f"Fetching: {url}")
    res = requests.get(url, timeout=mc.REQUEST_TIMEOUT)
    if res.status_code != 200:
        print(f"Failed to fetch data for {pokemon}")
        sys.exit(1)

    gif_url = res.json()["sprites"]["other"]["showdown"]["front_default"]
    if not gif_url:
        print("No showdown GIF available.")
        sys.exit(1)

    return mc.fetch_image(gif_url)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: sudo .venv/bin/python3 scripts/show_pkmn_gif_quad.py <pokemon-name-or-id>")
        sys.exit(1)

    matrix, size = mc.build_matrix(LAYOUT)
    frames, durations = mc.load_frames(resolve_gif(sys.argv[1]), size)
    print(f"Playing {sys.argv[1]} — {len(frames)} frames")
    try:
        mc.render(matrix, frames, durations)
    except KeyboardInterrupt:
        print("Stopped.")
