#!/usr/bin/env python3
"""Panel check: find out how your panels are wired, then confirm the picture is right.

Two patterns:

  --chain   Numbers each panel in WIRING order, ignoring the layout settings:
            1 is the panel the Pi plugs into, 2 the next one down the cable, and so on.
            The arrow on each panel points to that panel's own top edge, so you can see at
            a glance where the cable starts and which panels are mounted upside down.

  (default) The finished picture, using the panel wiring in config.json:
            one panel: color bars, a white stripe along the TOP, "TOP LEFT" in the corner.
            2x2: four squares labeled TL, TR, BL, BR, each with a white stripe along its top.
            Not right? Run the guided setup: sudo .venv/bin/python3 scripts/panel_setup.py

Usage (from the project folder; stop the service first: sudo systemctl stop matrix-api):
  sudo .venv/bin/python3 scripts/panel_check.py            # finished picture
  sudo .venv/bin/python3 scripts/panel_check.py --chain    # wiring order
Options:
  --layout single|quad        instead of config.json's "layout"
  --panels "BL:down BR:down TR:up TL:up"
                              try a wiring without editing config.json (single: "down")
  --seconds N                 exit after N seconds (default: until Ctrl+C)
  --preview out.png           draw the pattern to an image file (no panels needed)
"""
import argparse
import signal
import sys
import time

from PIL import Image, ImageDraw

import matrix_core as mc
import pixel_font

PANEL_COLORS = [(255, 200, 0), (0, 220, 0), (0, 120, 255), (255, 40, 40),
                (200, 0, 255), (0, 220, 220), (255, 120, 0), (255, 255, 255)]


# === Patterns (pure drawing: no hardware) ===
def chain_image(chain, parallel, pw, ph):
    """The raw chain as the library addresses it. The panel the Pi plugs into is at the
    RIGHT end of the canvas, so panel number k sits at x = (chain - k) * pw."""
    img = Image.new("RGB", (chain * pw, parallel * ph), "black")
    d = ImageDraw.Draw(img)
    font = mc._load_font(max(10, int(ph * 0.55)))
    for p in range(parallel):
        for k in range(chain):
            n = p * chain + k + 1
            color = PANEL_COLORS[(n - 1) % len(PANEL_COLORS)]
            x0, y0 = (chain - 1 - k) * pw, p * ph
            cx = x0 + pw // 2
            d.rectangle((x0, y0, x0 + pw - 1, y0 + ph - 1), outline=color)
            # Arrow pointing at this panel's own top edge.
            head = max(4, pw // 6)
            d.polygon([(cx, y0 + 2), (cx - head, y0 + 2 + head), (cx + head, y0 + 2 + head)],
                      fill=color)
            d.rectangle((cx - max(1, head // 3), y0 + 2 + head,
                         cx + max(1, head // 3), y0 + 2 + 2 * head), fill=color)
            # Big number in the lower part.
            label = str(n)
            left, top, right, bottom = d.textbbox((0, 0), label, font=font)
            tx = cx - (right - left) // 2 - left
            ty = y0 + 2 + 2 * head + (ph - 2 - 2 * head - (bottom - top)) // 2 - top
            d.text((tx, ty), label, fill=color, font=font)
    return img


def corner_image(w, h, layout):
    """The finished picture. Readable labels in the right corners = orientation is right."""
    img = Image.new("RGB", (w, h), "black")
    d = ImageDraw.Draw(img)
    if layout == "quad":
        qw, qh = w // 2, h // 2
        font = mc._load_font(max(8, qh // 3))
        for (ox, oy), color, label in [((0, 0), (255, 255, 0), "TL"), ((qw, 0), (0, 255, 0), "TR"),
                                       ((0, qh), (0, 0, 255), "BL"), ((qw, qh), (255, 0, 0), "BR")]:
            d.rectangle((ox, oy, ox + qw - 1, oy + qh - 1), fill=color)
            d.rectangle((ox, oy, ox + qw - 1, oy + max(3, qh // 12)), fill=(255, 255, 255))
            d.text((ox + qw // 10, oy + qh // 4), label, fill=(0, 0, 0), font=font)
    else:
        bars = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]
        bw = w // len(bars)
        for i, color in enumerate(bars):
            d.rectangle((i * bw, h // 2, (i + 1) * bw - 1, h - 1), fill=color)
        d.rectangle((0, 0, w - 1, max(3, h // 16)), fill=(255, 255, 255))
        scale = max(1, w // 32)
        pixel_font.draw_text(d, (2, h // 8), "TOP", (255, 255, 0), scale=scale)
        pixel_font.draw_text(d, (2, h // 8 + 7 * scale), "LEFT", (0, 255, 255), scale=scale)
    return img


# === Main ===
def parse_args(argv):
    ap = argparse.ArgumentParser(description="Show a wiring or orientation test pattern.")
    ap.add_argument("--chain", action="store_true", help="number the panels in wiring order")
    ap.add_argument("--layout", choices=("single", "quad"))
    ap.add_argument("--panels", help='wiring to try, e.g. "BL:down BR:down TR:up TL:up"')
    ap.add_argument("--seconds", type=float, default=0)
    ap.add_argument("--preview", metavar="FILE", help="save the pattern as an image instead")
    return ap.parse_args(argv)


def chain_shape(layout):
    """(chain, parallel, panel_w, panel_h) for a layout, from config."""
    m = mc.CONFIG.get("matrix", {})
    pw, ph = int(m.get("panel_cols", 64)), int(m.get("panel_rows", 64))
    chain, parallel, _ = mc.panel_wiring(layout)
    return chain, parallel, pw, ph


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    layout = args.layout or mc.CONFIG.get("layout", "single")

    if args.preview:
        chain, parallel, pw, ph = chain_shape(layout)
        if args.chain:
            img = chain_image(chain, parallel, pw, ph)
        else:
            img = corner_image(pw * (2 if layout == "quad" else 1),
                               ph * (2 if layout == "quad" else 1), layout)
        img.save(args.preview)
        print(f"Saved {args.preview} ({img.width}x{img.height})")
        return

    # Exit cleanly on Ctrl+C *and* on kill (the installer stops us that way): a process
    # killed mid-refresh can leave one row of LEDs stuck on.
    def _stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _stop)

    if args.chain:
        chain, parallel, pw, ph = chain_shape(layout)
        matrix, (w, h) = mc.build_matrix(layout, raw=True)
        img = chain_image(chain, parallel, w // chain, h // parallel)
        what = (f"wiring order: {chain * parallel} panel(s). 1 = the panel the Pi plugs into; "
                "arrows point to each panel's top")
    else:
        matrix, (w, h) = mc.build_matrix(layout, panels=args.panels)
        img = corner_image(w, h, layout)
        what = f"{layout} picture ({w}x{h})"

    try:
        matrix.SetImage(img)
        print(f"Showing the {what}. Ctrl+C to exit.", flush=True)
        end = time.monotonic() + args.seconds if args.seconds > 0 else None
        while end is None or time.monotonic() < end:
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        matrix.Clear()


if __name__ == "__main__":
    main()
