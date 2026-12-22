#!/usr/bin/env python3
"""Shared helpers for the LED-matrix display scripts and the matrix daemon.

Centralizes config loading, matrix setup (single panel or 2x2 quad), image/GIF frame
loading (scale + center), network fetching, playback, and the text engine, so the
single- and quad-panel entry scripts stay thin wrappers.

All paths are relative to the project folder (the parent of scripts/), and settings
come from config.json (or config.example.json until install.sh creates config.json).
"""
import json
import sys
import time
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image, ImageSequence, ImageDraw, ImageFont

# === Paths & config ===
SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPTS_DIR.parent
CONFIG_PATH = PROJECT_ROOT / "config.json"
EXAMPLE_CONFIG_PATH = PROJECT_ROOT / "config.example.json"

# Pillow 9.1+ has Image.Resampling; older Pillow only has the Image.* constants.
try:
    NEAREST = Image.Resampling.NEAREST
    LANCZOS = Image.Resampling.LANCZOS
except AttributeError:
    NEAREST = Image.NEAREST
    LANCZOS = Image.LANCZOS

DEFAULT_BRIGHTNESS = 40
DEFAULT_MAX_BRIGHTNESS = 90
REQUEST_TIMEOUT = 20      # seconds
MIN_FRAME_DELAY = 0.02    # some GIFs declare 0 ms frames, which would spin the CPU


def die(message, code=1):
    print(f"Error: {message}", file=sys.stderr)
    sys.exit(code)


def load_config():
    """Read config.json, or config.example.json if config.json doesn't exist yet."""
    path = CONFIG_PATH if CONFIG_PATH.exists() else EXAMPLE_CONFIG_PATH
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        die(f"No config found. Copy config.example.json to config.json in {PROJECT_ROOT}")
    except json.JSONDecodeError as e:
        die(f"{path.name} is not valid JSON: {e}")


CONFIG = load_config()


def resolve_path(p):
    """Absolute paths stay as-is; relative ones are under the project folder."""
    path = Path(p).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


def config_path(key, default):
    """A folder/file from config["paths"], resolved."""
    return resolve_path(CONFIG.get("paths", {}).get(key, default))


GIFS_DIR = config_path("gifs_dir", "gifs")
MEDIA_DIR = config_path("media_dir", "media")
FONT_PATH = str(config_path("font_path", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))


def list_gifs():
    """All .gif files in the gifs folder, sorted by name."""
    if not GIFS_DIR.is_dir():
        return []
    return sorted(p for p in GIFS_DIR.iterdir() if p.suffix.lower() == ".gif")


def max_brightness():
    m = CONFIG.get("matrix", {})
    return max(1, min(100, int(m.get("max_brightness", DEFAULT_MAX_BRIGHTNESS))))


def clamp_brightness(value):
    """Clamp to 1..max_brightness. Returns None for non-numbers."""
    try:
        v = int(value)
    except (TypeError, ValueError):
        return None
    return max(1, min(max_brightness(), v))


# === Matrix setup ===
# How the panels are wired is described panel by panel, in wiring order (panel 1 is the one
# the Pi plugs into), as "<corner>:<arrow>". The arrow is the direction the arrow on that
# panel points in `panel_check.py --chain`, i.e. where the panel's own top edge is. From that
# we build the LED library's "Remap" mapper, which places each panel individually, so any
# 2x2 wiring works (U, Z, sideways...). Corners are as seen from the FRONT (LED side).
CORNERS = {"TL": (0, 0), "TR": (1, 0), "BL": (0, 1), "BR": (1, 1)}
ARROWS = {"up": "n", "down": "s", "right": "e", "left": "w"}

# Common single-cable 2x2 wirings: (description, corners in wiring order). Each row's
# panels get their arrows from the direction the data runs along that row (see
# panels_from_path).
QUAD_PRESETS = [
    ("U, cable starts bottom-left  (BL > BR > TR > TL)", "BL BR TR TL"),
    ("U, cable starts top-left     (TL > TR > BR > BL)", "TL TR BR BL"),
    ("U, cable starts top-right    (TR > TL > BL > BR)", "TR TL BL BR"),
    ("U, cable starts bottom-right (BR > BL > TL > TR)", "BR BL TL TR"),
    ("Z, cable starts top-left     (TL > TR > BL > BR)", "TL TR BL BR"),
    ("Z, cable starts bottom-left  (BL > BR > TL > TR)", "BL BR TL TR"),
]
DEFAULT_QUAD_PANELS = "TR:up TL:up BL:down BR:down"


def panels_from_path(path):
    """'BL BR TR TL' -> 'BL:down BR:down TR:up TL:up'.

    Data enters a panel on the side that is on the RIGHT when the panel is the right way
    up (seen from the front). So a row the data crosses left-to-right has its panels upside
    down as far as the library is concerned, whatever the printing on the back says.
    Panels 1+2 share a row, as do 3+4.
    """
    corners = path.upper().split()
    out = []
    for a, b in ((0, 1), (2, 3)):
        ca, cb = CORNERS[corners[a]], CORNERS[corners[b]]
        arrow = "down" if cb[0] > ca[0] else "up"
        out += [f"{corners[a]}:{arrow}", f"{corners[b]}:{arrow}"]
    return " ".join(out)


def parse_panels(text, count):
    """'BL:down BR:down TR:up TL:up' (or with spaces/commas instead of ':') ->
    [("BL", "down"), ...]. Raises ValueError with a readable message."""
    words = text.replace(",", " ").replace(":", " ").split()
    if len(words) != 2 * count:
        raise ValueError(f"expected {count} panel(s) as <corner>:<arrow>, got {text!r}")
    panels = []
    for i in range(0, len(words), 2):
        corner, arrow = words[i].upper(), words[i + 1].lower()
        if corner not in CORNERS:
            raise ValueError(f"unknown corner {words[i]!r} (use TL, TR, BL or BR)")
        if arrow not in ARROWS:
            raise ValueError(f"unknown arrow {words[i + 1]!r} (use up, down, left or right)")
        panels.append((corner, arrow))
    if len({c for c, _ in panels}) != len(panels):
        raise ValueError("each corner can only be used once")
    return panels


def remap_config(panels, pw, ph):
    """[(corner, arrow), ...] in wiring order -> library 'Remap:...' string."""
    sideways = any(a in ("left", "right") for _, a in panels)
    if sideways and pw != ph and len(panels) > 1:
        die("Sideways panels (arrow left/right) need square panels in a 2x2.")
    if len(panels) == 1:
        w, h = (ph, pw) if sideways else (pw, ph)
        return f"Remap:{w},{h}|0,0{ARROWS[panels[0][1]]}"
    tiles = [f"{CORNERS[c][0] * pw},{CORNERS[c][1] * ph}{ARROWS[a]}" for c, a in panels]
    return f"Remap:{2 * pw},{2 * ph}|" + "|".join(tiles)


def panel_wiring(layout, panels=None):
    """(chain_length, parallel, mapper string) for a layout, from config (or `panels`)."""
    m = CONFIG.get("matrix", {})
    pw, ph = int(m.get("panel_cols", 64)), int(m.get("panel_rows", 64))
    if layout == "quad":
        q = CONFIG.get("quad", {})
        custom = q.get("custom", {}) or {}
        if panels is None and custom.get("pixel_mapper_config"):
            # Advanced: any library mapper string, with your own chain/parallel.
            return (int(custom.get("chain_length", 4)), int(custom.get("parallel", 1)),
                    custom["pixel_mapper_config"])
        text, count = panels or q.get("panels") or DEFAULT_QUAD_PANELS, 4
    else:
        text, count = panels or (CONFIG.get("single", {}) or {}).get("panel", "up"), 1
        if ":" not in text and len(text.split()) == 1:
            text = f"TL:{text}"          # single panel: just the arrow
    try:
        parsed = parse_panels(text, count)
    except ValueError as e:
        die(f"Panel wiring in config.json: {e}")
    mapper = remap_config(parsed, pw, ph)
    # An upright single panel needs no mapper at all.
    if mapper == f"Remap:{pw},{ph}|0,0n":
        mapper = ""
    return (4 if layout == "quad" else 1), 1, mapper


def orientation_mappers(o):
    """config["orientation"] -> library mapper strings, e.g. ["Mirror:V", "Rotate:90"].

    Applied after the panel wiring, to turn the whole finished picture (e.g. a display
    hung sideways). Wiring itself is handled by single.panel / quad.panels.
    """
    out = []
    mirror = str(o.get("mirror", "") or "").upper()
    if mirror:
        if mirror not in ("H", "V"):
            die(f'orientation.mirror must be "", "H" or "V", not "{o.get("mirror")}"')
        out.append(f"Mirror:{mirror}")
    try:
        rotate = int(o.get("rotate", 0) or 0)
    except (TypeError, ValueError):
        rotate = -1
    if rotate not in (0, 90, 180, 270):
        die(f"orientation.rotate must be 0, 90, 180 or 270, not {o.get('rotate')}")
    if rotate:
        out.append(f"Rotate:{rotate}")
    return out


def build_matrix(layout=None, brightness=None, orientation=None, raw=False, panels=None):
    """Return (matrix, (width, height)) for 'single' or 'quad' (default: config "layout").

    orientation: overrides config "orientation" (panel_check.py tries candidates with it).
    raw: no pixel mappers at all, just the chain as the library sees it, with the panel the
         Pi plugs into at the RIGHT end (used to find out how the panels are wired).
    panels: overrides the panel wiring from config (panel_setup.py tries answers with it).
    """
    try:
        from rgbmatrix import RGBMatrix, RGBMatrixOptions
    except ImportError:
        die("The 'rgbmatrix' module isn't installed. Run install.sh on the Raspberry Pi.")

    layout = layout or CONFIG.get("layout", "single")
    if layout not in ("single", "quad"):
        die(f"Unknown layout {layout!r}; expected 'single' or 'quad'")

    m = CONFIG.get("matrix", {})
    options = RGBMatrixOptions()
    options.rows = int(m.get("panel_rows", 64))
    options.cols = int(m.get("panel_cols", 64))
    options.hardware_mapping = m.get("hardware_mapping", "regular")
    options.gpio_slowdown = int(m.get("gpio_slowdown", 2))
    options.pwm_bits = int(m.get("pwm_bits", 11))
    options.brightness = clamp_brightness(
        brightness if brightness is not None else m.get("brightness", DEFAULT_BRIGHTNESS))
    # The library normally drops root after setup. The daemon runs for days and reads
    # gifs/ and media/ on demand, so by default it keeps root (see README).
    options.drop_privileges = bool(m.get("drop_privileges", False))

    chain, parallel, mapper = panel_wiring(layout, panels)
    options.chain_length = chain
    options.parallel = parallel
    if orientation is None:
        orientation = CONFIG.get("orientation", {})
    options.pixel_mapper_config = "" if raw else ";".join(
        part for part in [mapper, *orientation_mappers(orientation)] if part)

    matrix = RGBMatrix(options=options)
    # The library reports the canvas size after pixel mappers are applied.
    return matrix, (matrix.width, matrix.height)


# === Downloads (with limits) ===
class DisplayError(Exception):
    """A problem worth showing to the user (bad link, too big, not an image...)."""


def limit(key, default):
    """A number from config["limits"]."""
    try:
        return type(default)(CONFIG.get("limits", {}).get(key, default))
    except (TypeError, ValueError):
        return default


def download(url):
    """Fetch an http(s) URL into bytes, enforcing config "limits". Raises DisplayError.

    - max_download_mb (default 15): checked against Content-Length AND while streaming,
      so servers that don't report (or misreport) the size are caught too.
    - Web pages (text/html) are rejected with a hint, the most common mistake when
      copying a link from a GIF site.
    - Connect timeout 5 s, a stalled read times out after REQUEST_TIMEOUT, and the whole
      download must finish within download_seconds (default 30).
    """
    if not (url.startswith("http://") or url.startswith("https://")):
        raise DisplayError("Only http(s) links are supported.")
    max_bytes = int(limit("max_download_mb", 15.0) * 1024 * 1024)
    deadline = time.monotonic() + limit("download_seconds", 30.0)

    try:
        with requests.get(url, stream=True, timeout=(5, REQUEST_TIMEOUT),
                          headers={"User-Agent": "pimatrix/1.0"}) as res:
            if res.status_code != 200:
                raise DisplayError(f"The server answered HTTP {res.status_code} for that link.")
            ctype = res.headers.get("Content-Type", "").lower()
            if ctype.startswith("text/html"):
                raise DisplayError("That link is a web page, not an image. Right-click the image "
                                   "and choose \"Copy image address\", then use that link.")
            length = res.headers.get("Content-Length")
            if length and length.isdigit() and int(length) > max_bytes:
                raise DisplayError(f"That file is {int(length) / 1048576:.1f} MB; the limit is "
                                   f"{max_bytes / 1048576:.0f} MB (limits.max_download_mb).")
            data = bytearray()
            for chunk in res.iter_content(64 * 1024):
                data.extend(chunk)
                if len(data) > max_bytes:
                    raise DisplayError(f"That file is over the {max_bytes / 1048576:.0f} MB limit "
                                       "(limits.max_download_mb).")
                if time.monotonic() > deadline:
                    raise DisplayError("The download took too long.")
            return bytes(data)
    except requests.Timeout:
        raise DisplayError("The server took too long to respond.")
    except requests.ConnectionError:
        raise DisplayError("Couldn't connect to that site. Check the link and the Pi's internet.")
    except requests.RequestException as e:
        raise DisplayError(f"Couldn't download that link ({e.__class__.__name__}).")


def fetch_image(url):
    """For the standalone scripts: download a URL and return a PIL image, or exit."""
    print(f"Fetching: {url}")
    try:
        return open_image(download(url))
    except DisplayError as e:
        die(str(e))


def open_image(src):
    """Open a path / bytes / PIL image, checking its size against limits.max_source_pixels."""
    if isinstance(src, Image.Image):
        img = src
    else:
        try:
            img = Image.open(BytesIO(src) if isinstance(src, (bytes, bytearray)) else src)
        except Image.DecompressionBombError:
            raise DisplayError("That image is far too large to display.")
        except Exception:
            raise DisplayError("That file isn't an image or GIF the display can read.")
    max_px = limit("max_source_pixels", 16_000_000)
    if img.width * img.height > max_px:
        raise DisplayError(f"That image is {img.width}x{img.height}; the limit is "
                           f"{max_px:,} pixels (limits.max_source_pixels).")
    return img


def load_frames(src, size, mode="fill"):
    """Load frames from a path / PIL image / raw bytes, scaled to `size`.

    Aspect-preserving, NEAREST when enlarging (keeps pixel art crisp) / LANCZOS when
    shrinking. `mode`:
      "fill" (default) -> cover the panel (scale by the LARGER factor) and center-crop
                          the overflow; no black bars, but edges are cropped.
      "fit"            -> fit inside the panel (scale by the smaller factor), centered on
                          black; shows everything, may letterbox/pillarbox.
    Centering with negative offsets crops automatically in the "fill" case. A static image
    yields one frame. Returns (frames, durations) with durations in seconds.
    Raises DisplayError if the file isn't a readable image or breaks a config limit.
    """
    img = open_image(src)
    max_frames = limit("max_frames", 600)

    frames = []
    durations = []
    for i, frame in enumerate(ImageSequence.Iterator(img)):
        if i >= max_frames:
            print(f"Note: only the first {max_frames} frames are shown (limits.max_frames).",
                  flush=True)
            break
        frame = frame.convert("RGBA")
        frame_w, frame_h = frame.size

        scale_w, scale_h = size[0] / frame_w, size[1] / frame_h
        scale = max(scale_w, scale_h) if mode == "fill" else min(scale_w, scale_h)
        new_size = (max(1, int(frame_w * scale)), max(1, int(frame_h * scale)))
        resample = NEAREST if scale >= 1 else LANCZOS
        resized = frame.resize(new_size, resample)

        # Negative offsets (fill: resized > panel) crop the overflow during paste.
        x_offset = (size[0] - resized.width) // 2
        y_offset = (size[1] - resized.height) // 2

        background = Image.new("RGBA", size, (0, 0, 0, 255))
        background.paste(resized, (x_offset, y_offset), resized)

        frames.append(background.convert("RGB"))
        durations.append(max((frame.info.get("duration", 100) or 100) / 1000.0, MIN_FRAME_DELAY))
    return frames, durations


def render(matrix, frames, durations, loops=None):
    """Display frames. loops=None -> forever; an integer -> that many passes.

    A single static frame with loops=None is drawn once and held (idle), rather than
    re-pushed in a busy loop. Does NOT catch KeyboardInterrupt: callers wrap their
    top-level logic so Ctrl-C exits cleanly (and, for multi-GIF loops, breaks out).
    """
    if not frames:
        return

    if len(frames) == 1 and loops is None:
        matrix.SetImage(frames[0])
        while True:
            time.sleep(1)

    if loops is None:
        while True:
            for frame, delay in zip(frames, durations):
                matrix.SetImage(frame)
                time.sleep(delay)
    else:
        for _ in range(loops):
            for frame, delay in zip(frames, durations):
                matrix.SetImage(frame)
                time.sleep(delay)


# === Text / message rendering ===
SCROLL_FRAME_DELAY = 0.04  # seconds per scroll step (~25 fps)
DEFAULT_TEXT_SIZE = 12


def _load_font(font_size):
    try:
        return ImageFont.truetype(FONT_PATH, int(font_size))
    except Exception:
        return ImageFont.load_default()


def _probe():
    return ImageDraw.Draw(Image.new("RGB", (8, 8)))


def _text_width(draw, text, font, stroke_width=0):
    left, _t, right, _b = draw.textbbox((0, 0), text or " ", font=font, stroke_width=stroke_width)
    return right - left


def _stroke(outline, outline_width):
    """draw.text kwargs for an optional outline (no stroke when outline is None)."""
    if outline:
        return {"stroke_width": outline_width, "stroke_fill": outline}
    return {}


def _align_x(width, text_w, align):
    if align == "left":
        return 0
    if align == "right":
        return width - text_w
    return (width - text_w) // 2


def _normalize_items(content, default_color):
    """Accept a string (split on \\n) or a list of strings / dicts -> list of styled items."""
    raw = list(content) if isinstance(content, (list, tuple)) else str(content).split("\n")
    items = []
    for it in raw:
        if isinstance(it, dict):
            items.append({
                "text": str(it.get("text", "")),
                "color": tuple(it.get("color", default_color))[:3],
                "size": it.get("size"),
                "valign": it.get("valign"),  # per-line override: top|middle|bottom
            })
        else:
            items.append({"text": str(it), "color": default_color, "size": None, "valign": None})
    return items or [{"text": " ", "color": default_color, "size": None, "valign": None}]


def _wrap(draw, text, font, max_w):
    """Greedy word-wrap `text` to fit `max_w` at `font`."""
    out, cur = [], ""
    for word in text.split(" "):
        trial = (cur + " " + word).strip()
        if not cur or _text_width(draw, trial, font) <= max_w:
            cur = trial
        else:
            out.append(cur)
            cur = word
    out.append(cur)
    return out or [""]


def _render_static(items, size, bg, align, wrap, font_size, valign="middle",
                   outline=None, outline_width=2):
    """One static frame: per-line color/size, optional wrap + horizontal align, and a
    vertical placement (top/middle/bottom) that can be set per line — so e.g. line 1 sits
    at the top and line 2 at the bottom. Optional text outline (stroke). Auto-fit when no
    size is given. bg=None -> transparent RGBA overlay (for compositing over a background).
    """
    width, height = size
    draw = _probe()
    sw = outline_width if outline else 0

    def build(base):
        rows = []  # (text, font, color, size, valign)
        for it in items:
            fs = it["size"] or base
            font = _load_font(fs)
            rv = (it.get("valign") or valign or "middle").lower()
            texts = _wrap(draw, it["text"], font, width) if wrap else [it["text"]]
            for t in texts:
                rows.append((t, font, it["color"], fs, rv))
        return rows

    explicit = font_size is not None or any(it["size"] for it in items)
    if explicit:
        rows = build(font_size or DEFAULT_TEXT_SIZE)
    else:
        base = height
        while base > 6:
            rows = build(base)
            total_h = sum(r[3] + 2 for r in rows)
            max_w = max(_text_width(draw, r[0], r[1], sw) for r in rows)
            if total_h <= height and max_w <= width:
                break
            base -= 1

    img = Image.new("RGBA", size, (0, 0, 0, 0)) if bg is None else Image.new("RGB", size, bg)
    d = ImageDraw.Draw(img)
    stroke = _stroke(outline, outline_width)

    def draw_rows(group, start_y):
        y = start_y
        for text, font, color, fs, _v in group:
            x = _align_x(width, _text_width(d, text, font, sw), align)
            d.text((x, y), text, fill=color, font=font, **stroke)
            y += fs + 2

    top = [r for r in rows if r[4] == "top"]
    mid = [r for r in rows if r[4] == "middle"]
    bot = [r for r in rows if r[4] == "bottom"]
    draw_rows(top, 0)
    draw_rows(bot, height - sum(r[3] + 2 for r in bot))
    draw_rows(mid, max(0, (height - sum(r[3] + 2 for r in mid)) // 2))
    return [img], [0.1]


def _scroll_frames(strip, size, vertical, reverse, step):
    """Slice a `size` window across a strip tiled twice, for a seamless loop."""
    width, height = size
    span = strip.height if vertical else strip.width
    tiled_size = (width, strip.height * 2) if vertical else (strip.width * 2, height)
    tiled = Image.new("RGB", tiled_size, (0, 0, 0))
    tiled.paste(strip, (0, 0))
    tiled.paste(strip, (0, strip.height) if vertical else (strip.width, 0))

    frames = []
    for off in range(0, span, max(1, int(step))):
        o = (span - off) if reverse else off
        box = (0, o, width, o + height) if vertical else (o, 0, o + width, height)
        frames.append(tiled.crop(box))
    return frames, [SCROLL_FRAME_DELAY] * len(frames)


def _render_hscroll(items, size, direction, speed, bg, align, font_size, outline=None, outline_width=2):
    width, height = size
    sw = outline_width if outline else 0
    base = font_size or max(6, (height // len(items)) - 2)
    draw = _probe()
    rendered = [(it["text"], _load_font(it["size"] or base), it["color"], it["size"] or base) for it in items]
    line_h = max(r[3] for r in rendered) + 2
    text_w = max((_text_width(draw, r[0], r[1], sw) for r in rendered), default=1)

    strip = Image.new("RGB", (text_w + width, height), bg)  # trailing gap = one panel
    d = ImageDraw.Draw(strip)
    stroke = _stroke(outline, outline_width)
    y0 = max(0, (height - line_h * len(rendered)) // 2)
    for i, (text, font, color, _fs) in enumerate(rendered):
        d.text((_align_x(text_w, _text_width(d, text, font, sw), align), y0 + i * line_h),
               text, fill=color, font=font, **stroke)
    return _scroll_frames(strip, size, vertical=False, reverse=(direction == "right"), step=speed)


def _render_vscroll(items, size, direction, speed, bg, align, font_size, char_per_line,
                    outline=None, outline_width=2):
    width, height = size
    sw = outline_width if outline else 0
    base = font_size or max(6, height // 4)

    rows = []  # (text, font, color, size)
    for it in items:
        fs = it["size"] or base
        font = _load_font(fs)
        if char_per_line:
            for ch in it["text"]:
                rows.append((ch, font, it["color"], fs))
        else:
            rows.append((it["text"], font, it["color"], fs))
    rows = rows or [(" ", _load_font(base), (255, 255, 255), base)]

    strip_h = sum(r[3] + 4 for r in rows) + height  # trailing gap = one panel
    strip = Image.new("RGB", (width, strip_h), bg)
    d = ImageDraw.Draw(strip)
    stroke = _stroke(outline, outline_width)
    y = 0
    for text, font, color, fs in rows:
        d.text((_align_x(width, _text_width(d, text, font, sw), align), y),
               text, fill=color, font=font, **stroke)
        y += fs + 4
    return _scroll_frames(strip, size, vertical=True, reverse=(direction == "down"), step=speed)


def render_message(content, size, scroll=False, direction="left", speed=2,
                   color=(255, 255, 255), bg=(0, 0, 0), align="center", wrap=False,
                   font_size=None, char_per_line=False, valign="middle",
                   outline=None, outline_width=2, over_frames=None, over_durations=None):
    """Render a text message to (frames, durations).

    content: a string (split on \\n) or a list of strings / dicts. Per-line dicts accept
             {text, color, size, valign} (valign = top|middle|bottom for that line).
    scroll=False -> one static frame: per-line styled, optional word-wrap + horizontal
                    align + vertical `valign` (set per line to split top/bottom). Auto-fit
                    when no size is given.
    scroll=True  -> looping scroll frames in `direction` (left/right/up/down). `font_size`
                    is the size knob; `char_per_line` (vertical) puts one character per row.
    outline      -> [r,g,b] text outline (stroke) of `outline_width` px; None = no outline.
    over_frames  -> if given (decoded background frames), the text is composited as a STATIC
                    overlay onto each one (scroll ignored). Defaults to a black outline so
                    the caption stands out on the gif. `over_durations` keeps bg timing.
    """
    items = _normalize_items(content, tuple(color)[:3])
    bg = tuple(bg)[:3]
    direction = (direction or "left").lower()
    align = (align or "center").lower()
    valign = (valign or "middle").lower()
    outline = tuple(outline)[:3] if outline else None

    if over_frames:
        # Default a black outline so the (white) caption pops against the gif.
        ov_outline = outline if outline is not None else (0, 0, 0)
        overlay = _render_static(items, size, None, align, wrap, font_size, valign,
                                 ov_outline, outline_width)[0][0]  # RGBA
        out = []
        for frame in over_frames:
            base = frame.convert("RGBA")
            base.alpha_composite(overlay)
            out.append(base.convert("RGB"))
        return out, (list(over_durations) if over_durations else [0.1] * len(out))

    if not scroll:
        return _render_static(items, size, bg, align, wrap, font_size, valign, outline, outline_width)
    if direction in ("up", "down"):
        return _render_vscroll(items, size, direction, speed, bg, align, font_size,
                               char_per_line, outline, outline_width)
    return _render_hscroll(items, size, direction, speed, bg, align, font_size, outline, outline_width)
