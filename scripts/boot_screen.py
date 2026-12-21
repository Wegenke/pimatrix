#!/usr/bin/env python3
"""Boot screen: a retro terminal "boot" animation, then a QR code for the dashboard.

Sequence (played once by matrix_daemon.py when it starts):
  1. Green terminal text types out: MATRIX ONLINE, network status, IP, port.
  2. A QR code linking to http://<pi-ip>:<port>/ is held for `startup.qr_seconds`
     (default 10), with the address written underneath (scrolling if it's too wide).

Text uses a built-in 3x5 pixel font so it stays crisp on a 64x64 panel (scaled 2x on
128x128). If there's no network, it says so and skips the QR code. If the `qrcode`
package isn't installed, the address is shown as text only.

Preview without a Pi (writes an animated GIF you can open on your PC):
    python3 scripts/boot_screen.py --preview boot.gif --size 64 --ip 192.168.1.42
"""
import argparse
import socket
import time

from PIL import Image, ImageDraw

from pixel_font import draw_text, text_width

GREEN = (0, 255, 70)
DIM_GREEN = (0, 120, 35)
QR_LIGHT = (220, 220, 220)   # lit LEDs = the QR's "white"; off LEDs = its "black"
TYPE_DELAY = 0.04            # seconds per typed character
LINE_PAUSE = 0.25            # pause after each line
END_PAUSE = 1.5              # blinking cursor before the QR code
SCROLL_DELAY = 0.05          # seconds per pixel when the address scrolls

# --- Network ----------------------------------------------------------------

def local_ip():
    """The Pi's LAN address, or None. (UDP connect sends nothing; it just picks a route.)"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        return None if ip.startswith("127.") else ip
    except OSError:
        return None
    finally:
        s.close()


def wait_for_ip(timeout=10.0, tick=None):
    """Poll for an IP for up to `timeout` seconds; call tick() between tries."""
    deadline = time.monotonic() + timeout
    while True:
        ip = local_ip()
        if ip or time.monotonic() >= deadline:
            return ip
        if tick:
            tick()
        else:
            time.sleep(0.5)


# --- Frames -----------------------------------------------------------------

def _scale_for(size):
    return 2 if min(size) >= 128 else 1


def terminal_lines(ip, port, hostname=None):
    lines = ["> MATRIX ONLINE"]
    if ip:
        lines += ["> NET OK", ip, f"PORT {port}"]
        if hostname and text_width(f"{hostname}.LOCAL") <= 64:
            lines.append(f"{hostname}.LOCAL")
        lines.append("> SCAN QR CODE")
    else:
        lines += ["> NO NETWORK", "CHECK WIFI OR", "ETHERNET"]
    return lines


def terminal_frames(size, lines):
    """Typing animation: one frame per character, then a blinking cursor."""
    w, h = size
    s = _scale_for(size)
    line_h = 7 * s
    margin = 2 * s
    frames, delays = [], []

    def render(n_lines_done, partial, cursor_on):
        img = Image.new("RGB", size, (0, 0, 0))
        d = ImageDraw.Draw(img)
        y = margin
        for line in lines[:n_lines_done]:
            draw_text(d, (margin, y), line, GREEN, s)
            y += line_h
        if partial is not None:
            draw_text(d, (margin, y), partial, GREEN, s)
        if cursor_on:
            cx = margin + (text_width(partial, s) + s if partial else 0)
            d.rectangle((cx, y, cx + 3 * s - 1, y + 5 * s - 1), fill=DIM_GREEN)
        return img

    for i, line in enumerate(lines):
        for j in range(1, len(line) + 1):
            frames.append(render(i, line[:j], True))
            delays.append(TYPE_DELAY)
        delays[-1] += LINE_PAUSE
    # blinking cursor on the next line
    blinks = max(2, int(END_PAUSE / 0.25))
    for k in range(blinks):
        frames.append(render(len(lines), "", k % 2 == 0))
        delays.append(0.25)
    return frames, delays


def _qr_matrix(url):
    try:
        import qrcode
    except ImportError:
        return None
    qr = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_L)
    qr.add_data(url)
    qr.make(fit=True)
    return qr.get_matrix()


def qr_frames(size, url, label, seconds):
    """QR code (biggest that fits) with `label` beneath; the label scrolls if too wide."""
    w, h = size
    s = _scale_for(size)
    text_h = 5 * s
    gap = 2 * s
    modules = _qr_matrix(url)

    if modules is None:  # no qrcode package: big centered text instead
        img = Image.new("RGB", size, (0, 0, 0))
        d = ImageDraw.Draw(img)
        for i, part in enumerate(label.split(":")):
            part = part if i == 0 else ":" + part
            draw_text(d, ((w - text_width(part, s)) // 2, h // 2 - 8 * s + i * 8 * s), part, GREEN, s)
        return [img], [float(seconds)]

    n = len(modules)
    avail = min(w, h - text_h - gap)
    # Pick the quiet zone (lit border) that gives the biggest modules; prefer 2 on ties.
    best = max(((avail // (n + 2 * q), q) for q in (2, 1)), key=lambda t: (t[0], t[1]))
    mod, quiet = best
    if mod < 1:
        mod, quiet = 1, 0
    side = (n + 2 * quiet) * mod
    block_h = side + gap + text_h
    ox = (w - side) // 2
    oy = max(0, (h - block_h) // 2)

    base = Image.new("RGB", size, (0, 0, 0))
    d = ImageDraw.Draw(base)
    d.rectangle((ox, oy, ox + side - 1, oy + side - 1), fill=QR_LIGHT)
    for r, row in enumerate(modules):
        for c, dark in enumerate(row):
            if dark:
                x = ox + (c + quiet) * mod
                y = oy + (r + quiet) * mod
                d.rectangle((x, y, x + mod - 1, y + mod - 1), fill=(0, 0, 0))
    text_y = oy + side + gap

    tw = text_width(label, s)
    if tw <= w:
        img = base.copy()
        draw_text(ImageDraw.Draw(img), ((w - tw) // 2, text_y), label, GREEN, s)
        return [img], [float(seconds)]

    # Marquee: scroll the label under the QR code for `seconds`.
    gap_px = 16 * s
    period = tw + gap_px
    frames, delays = [], []
    steps = max(1, int(seconds / SCROLL_DELAY))
    for i in range(steps):
        img = base.copy()
        dd = ImageDraw.Draw(img)
        off = i % period
        for start in (-off, -off + period):
            draw_text(dd, (start, text_y), label, GREEN, s)
        frames.append(img)
        delays.append(SCROLL_DELAY)
    return frames, delays


def build(size, ip, port, hostname=None, qr_seconds=10):
    """All boot-screen frames for a given address (no hardware needed)."""
    frames, delays = terminal_frames(size, terminal_lines(ip, port, hostname))
    if ip:
        f2, d2 = qr_frames(size, f"http://{ip}:{port}/", f"{ip}:{port}", qr_seconds)
        frames += f2
        delays += d2
    return frames, delays


def waiting_frame(size, on):
    """'> BOOTING' with a blinking cursor, shown while waiting for the network."""
    s = _scale_for(size)
    img = Image.new("RGB", size, (0, 0, 0))
    d = ImageDraw.Draw(img)
    draw_text(d, (2 * s, 2 * s), "> BOOTING", GREEN, s)
    if on:
        cx = 2 * s + text_width("> BOOTING", s) + 2 * s
        d.rectangle((cx, 2 * s, cx + 3 * s - 1, 2 * s + 5 * s - 1), fill=DIM_GREEN)
    return img


# --- Preview ----------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Preview the boot screen as a GIF.")
    ap.add_argument("--preview", required=True, help="output .gif path")
    ap.add_argument("--size", type=int, default=64, help="64 (single) or 128 (quad)")
    ap.add_argument("--ip", default=None, help="IP to show (default: this machine's)")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--hostname", default=None)
    ap.add_argument("--no-network", action="store_true")
    args = ap.parse_args()

    ip = None if args.no_network else (args.ip or local_ip())
    frames, delays = build((args.size, args.size), ip, args.port, args.hostname)
    frames[0].save(args.preview, save_all=True, append_images=frames[1:],
                   duration=[int(d * 1000) for d in delays], loop=0)
    print(f"Wrote {args.preview} ({len(frames)} frames, {sum(delays):.1f}s)")


if __name__ == "__main__":
    main()
