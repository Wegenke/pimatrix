#!/usr/bin/env python3
"""Persistent matrix daemon — the single long-lived process that owns the panel.

Builds the matrix once and runs forever, rendering the current content in a loop while a
background thread decodes the next one, so every change is seamless (no black gap). The
matrix-api server holds this process's stdin and feeds it newline-delimited JSON commands.

Commands (one JSON object per line on stdin):
  {"cmd": "show", "src": "<http(s) url | local file path>", "fit": "fit"|"fill"}
                                                              display an image/gif; optional
                                                              per-request fit overrides global
  {"cmd": "blank"}                                            clear to black (stay running)
  {"cmd": "brightness", "value": 1-max}                       set brightness live (capped at
                                                              config matrix.max_brightness)
  {"cmd": "flip", "value": true|false}                        horizontal mirror on/off
  {"cmd": "speed", "value": 25-400}                           playback speed % (gifs + scroll)
  {"cmd": "fit", "value": "fill"|"fit"}                        image scaling: fill (crop) / fit
  {"cmd": "message", "text": "...", "scroll": false, ...}     render text (see render_message)
  {"cmd": "ping"}                                             log a heartbeat (no-op)

  "show" and "message" may carry "id": the daemon then writes one result line to stdout,
      @ack {"id": <id>, "ok": true|false, "message": "..."}
  so the API can tell the dashboard whether the image actually loaded. "show" may also
  carry "badge": "<text>" to stamp a small label in the top-left corner (e.g. "NO GIF").

Usage: sudo .venv/bin/python3 scripts/matrix_daemon.py [single|quad] [--no-boot]   (default layout: config.json)

Design notes:
- One matrix, built once. Layout (single/quad) is fixed for the daemon's lifetime — the
  physical rig doesn't change at runtime, so neither does the matrix.
- `show` is generic: the server resolves Pokemon ids etc. to a URL and sends that here.
- Live brightness uses the binding's runtime `matrix.brightness` property; flip is applied
  in software (Image.FLIP_LEFT_RIGHT) so it composes with any mapper set in config.
"""
import sys
import json
import time
import threading
import socket
from PIL import Image
import matrix_core as mc
import boot_screen
import pixel_font

_ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
LAYOUT = _ARGS[0] if _ARGS else mc.CONFIG.get("layout", "single")
SKIP_BOOT = "--no-boot" in sys.argv   # the API passes this when restarting a crashed daemon

matrix, SIZE = mc.build_matrix(LAYOUT)
BLACK = Image.new("RGB", SIZE, (0, 0, 0))

_lock = threading.Lock()
_state = {
    "req_id": 0,            # bumped on each "show"
    "req_src": None,        # latest show source
    "req_fit": None,        # per-show fit override ("fit"|"fill"); None = use global "fit"
    "req_ack": None,        # API request id to report the result to (None = don't report)
    "req_badge": None,      # optional corner label for this show
    "pending": None,        # (frames, durations, meta) staged for the render loop
    "flip": False,          # desired horizontal flip
    "pending_brightness": None,
    "blank": False,
    "speed": 1.0,           # playback rate multiplier (gif timing + scroll frame rate)
    "fit": "fill",          # image scaling: "fill" (cover + crop) or "fit" (letterbox)
    "last_content_cmd": "show",  # "show" | "message" | "blank" (for live re-fit)
}


def _ack(req_id, ok, message):
    """Report a request's result to the API (one JSON line on stdout)."""
    if req_id is None:
        return
    print("@ack " + json.dumps({"id": req_id, "ok": bool(ok), "message": message}), flush=True)


def _decode(src, mode=None):
    """Turn a URL or local path into (frames, durations). Raises mc.DisplayError.

    `mode` overrides the scaling for this decode; None falls back to the global "fit" state.
    """
    if mode is None:
        mode = _state["fit"]
    if src.startswith("http://") or src.startswith("https://"):
        return mc.load_frames(mc.download(src), SIZE, mode=mode)
    return mc.load_frames(src, SIZE, mode=mode)  # local file path


def _try_decode(src, mode=None):
    """_decode, but returns (result, error_message) instead of raising."""
    try:
        return _decode(src, mode), None
    except mc.DisplayError as e:
        return None, str(e)
    except Exception as e:  # unexpected: log it, keep the daemon alive
        return None, f"Couldn't display that ({e.__class__.__name__}: {e})"


def _handle_message(cmd):
    """Render a `message` command (optionally composited over a fetched background) and stage it."""
    try:
        over_frames = over_durations = None
        over_src = cmd.get("over")
        note = ""
        if over_src:
            fetched, err = _try_decode(over_src)
            if fetched is None:
                print(f"matrix_daemon: message background failed ({err}); ignoring it", flush=True)
                note = f" (background skipped: {err})"
            else:
                over_frames, over_durations = fetched
        frames, durations = mc.render_message(
            cmd.get("text", cmd.get("lines", "")),
            SIZE,
            scroll=bool(cmd.get("scroll", False)),
            direction=cmd.get("direction", "left"),
            speed=cmd.get("speed", 2),
            color=tuple(cmd.get("color", (255, 255, 255))),
            bg=tuple(cmd.get("bg", (0, 0, 0))),
            align=cmd.get("align", "center"),
            wrap=bool(cmd.get("wrap", False)),
            font_size=cmd.get("font_size"),
            char_per_line=bool(cmd.get("char_per_line", False)),
            valign=cmd.get("valign", "middle"),
            outline=cmd.get("outline"),
            outline_width=cmd.get("outline_width", 2),
            over_frames=over_frames,
            over_durations=over_durations,
        )
        meta = {}
        if cmd.get("hold") is not None:
            meta["hold"] = cmd.get("hold")      # static: revert after N seconds
        if cmd.get("loops") is not None:
            meta["loops"] = cmd.get("loops")    # scroll: revert after N passes
        with _lock:
            _state["pending"] = (frames, durations, meta or None)
        print(f"matrix_daemon: rendered message ({len(frames)} frames)", flush=True)
        _ack(cmd.get("id"), True, "Message displayed" + note)
    except Exception as e:
        print(f"matrix_daemon: message render failed: {e}", flush=True)
        _ack(cmd.get("id"), False, f"Couldn't render that message: {e}")


def _reader():
    """Read newline-delimited JSON commands from stdin and update shared state."""
    while True:
        line = sys.stdin.readline()
        if line == '':  # EOF — server gone; let the process exit
            break
        line = line.strip()
        if not line:
            continue
        try:
            cmd = json.loads(line)
        except json.JSONDecodeError:
            print(f"matrix_daemon: bad command (not JSON): {line}", flush=True)
            continue

        action = cmd.get("cmd")
        if action == "show":
            src = cmd.get("src")
            if src:
                rfit = str(cmd.get("fit", "")).lower()
                with _lock:
                    _state["req_id"] += 1
                    _state["req_src"] = src
                    _state["req_fit"] = rfit if rfit in ("fit", "fill") else None
                    _state["req_ack"] = cmd.get("id")
                    _state["req_badge"] = cmd.get("badge")
                    _state["last_content_cmd"] = "show"
        elif action == "blank":
            with _lock:
                _state["blank"] = True
                _state["last_content_cmd"] = "blank"
        elif action == "brightness":
            b = mc.clamp_brightness(cmd.get("value"))
            if b is not None:
                with _lock:
                    _state["pending_brightness"] = b
        elif action == "flip":
            with _lock:
                _state["flip"] = bool(cmd.get("value"))
        elif action == "speed":
            # value is a percent (100 = normal); rate multiplies frame timing.
            try:
                rate = max(0.25, min(4.0, float(cmd.get("value")) / 100.0))
                with _lock:
                    _state["speed"] = rate
            except (TypeError, ValueError):
                print(f"matrix_daemon: bad speed value: {cmd.get('value')}", flush=True)
        elif action == "fit":
            val = str(cmd.get("value", "")).lower()
            if val in ("fit", "fill"):
                with _lock:
                    _state["fit"] = val
                    # An explicit global fit change wins over any per-show override.
                    _state["req_fit"] = None
                    # Re-fit the current image live, but only if a show is on screen
                    # (don't clobber a message/blank by re-decoding the last show src).
                    if _state["last_content_cmd"] == "show" and _state["req_src"]:
                        _state["req_id"] += 1
                        _state["req_ack"] = None   # a re-fit isn't a new request
            else:
                print(f"matrix_daemon: bad fit value: {cmd.get('value')}", flush=True)
        elif action == "message":
            with _lock:
                _state["last_content_cmd"] = "message"
            # `over` needs a network fetch -> render in a thread so reading isn't blocked.
            if cmd.get("over"):
                threading.Thread(target=_handle_message, args=(cmd,), daemon=True).start()
            else:
                _handle_message(cmd)
        elif action == "ping":
            print("matrix_daemon: pong", flush=True)
        else:
            print(f"matrix_daemon: unknown cmd: {action}", flush=True)


def _decoder():
    """Decode the latest requested source off the render thread; stage it as pending."""
    decoded_id = 0
    while True:
        with _lock:
            rid = _state["req_id"]
            src = _state["req_src"]
            rfit = _state["req_fit"]
            ack = _state["req_ack"]
            badge = _state["req_badge"]
        if rid != decoded_id and src:
            result, err = _try_decode(src, rfit)
            decoded_id = rid
            if result is None:
                print(f"matrix_daemon: decode failed for {src}: {err}", flush=True)
                _ack(ack, False, err)
                continue
            frames, durations = result
            if badge:
                frames = [pixel_font.badge(f, str(badge)) for f in frames]
            with _lock:
                newest = _state["req_id"] == rid
                if newest:
                    _state["pending"] = (frames, durations, None)
            if newest:
                print(f"matrix_daemon: staged {src} ({len(frames)} frames)", flush=True)
                _ack(ack, True, f"Showing ({len(frames)} frame{'s' if len(frames) != 1 else ''})")
            else:
                _ack(ack, True, "Replaced by a newer request")
        else:
            time.sleep(0.05)


def _is_ephemeral(meta):
    return bool(meta and (meta.get("hold") or meta.get("loops")))


def _apply_pending_brightness():
    with _lock:
        pb = _state["pending_brightness"]; _state["pending_brightness"] = None
    if pb is not None:
        matrix.brightness = pb


def _play_boot_screen():
    """Terminal boot animation + dashboard QR code (config "startup"), played once.

    Commands that arrive meanwhile (like the API's startup display) are staged as usual
    and take over as soon as the boot screen finishes.
    """
    cfg = mc.CONFIG.get("startup", {})
    if SKIP_BOOT or cfg.get("boot_screen", True) is False:
        return
    port = mc.CONFIG.get("api", {}).get("port", 8000)
    blink = [True]

    def waiting():
        _apply_pending_brightness()
        matrix.SetImage(boot_screen.waiting_frame(SIZE, blink[0]))
        blink[0] = not blink[0]
        time.sleep(0.5)

    try:
        ip = boot_screen.wait_for_ip(float(cfg.get("network_wait_seconds", 15)), waiting)
        frames, delays = boot_screen.build(SIZE, ip, port, socket.gethostname(),
                                           float(cfg.get("qr_seconds", 10)))
        print(f"matrix_daemon: boot screen (ip={ip or 'none'})", flush=True)
        for frame, delay in zip(frames, delays):
            _apply_pending_brightness()
            matrix.SetImage(frame)
            time.sleep(delay)
    except Exception as e:  # never let the boot screen stop the daemon
        print(f"matrix_daemon: boot screen failed: {e}", flush=True)


def main():
    threading.Thread(target=_reader, daemon=True).start()
    threading.Thread(target=_decoder, daemon=True).start()
    _play_boot_screen()

    current = None        # (frames, durations) currently shown, unflipped
    current_meta = None   # ephemeral info: {hold|loops, deadline?, passes?} or None
    saved = None          # (frames, durations) to revert to when an ephemeral expires
    disp = None           # frames actually pushed (flipped if needed)
    durs = None
    disp_flip = None      # the flip value `disp` was built with

    while True:
        # --- apply control state ---
        with _lock:
            pending = _state["pending"]; _state["pending"] = None
            pb = _state["pending_brightness"]; _state["pending_brightness"] = None
            blank = _state["blank"]; _state["blank"] = False
            flip = _state["flip"]

        if pb is not None:
            matrix.brightness = pb
            disp = None  # re-push current frames so the change is visible immediately
        if blank:
            current = ([BLACK], [0.5]); current_meta = None; saved = None; disp = None
        if pending is not None:
            frames, durations, meta = pending
            if _is_ephemeral(meta):
                # Remember the current non-ephemeral display to revert to later.
                if current is not None and not _is_ephemeral(current_meta):
                    saved = current
                meta = dict(meta)
                if meta.get("hold"):
                    try:
                        meta["deadline"] = time.monotonic() + float(meta["hold"])
                    except (TypeError, ValueError):
                        meta.pop("hold", None)
                if meta.get("loops"):
                    meta["passes"] = 0
                current = (frames, durations); current_meta = meta
            else:
                current = (frames, durations); current_meta = None; saved = None
            disp = None

        if current is None:
            time.sleep(0.05)
            continue

        # (re)build the frames we actually push when content or flip changed
        if disp is None or disp_flip != flip:
            frames, durs = current
            disp = [im.transpose(Image.FLIP_LEFT_RIGHT) for im in frames] if flip else frames
            disp_flip = flip

        # --- render one pass, reacting to new commands / ephemeral expiry ---
        expired = False
        interrupted = False
        for img, delay in zip(disp, durs):
            matrix.SetImage(img)
            rate = _state["speed"] or 1.0   # live playback-speed multiplier
            time.sleep(delay / rate)
            if current_meta and current_meta.get("deadline") and time.monotonic() >= current_meta["deadline"]:
                expired = True
                break
            with _lock:
                if (_state["pending"] is not None or _state["pending_brightness"] is not None
                        or _state["blank"] or _state["flip"] != disp_flip):
                    interrupted = True
                    break

        # Count a completed scroll pass; revert after the requested number of loops.
        if not interrupted and not expired and current_meta and current_meta.get("loops"):
            current_meta["passes"] += 1
            if current_meta["passes"] >= int(current_meta["loops"]):
                expired = True

        if expired:
            current = saved if saved is not None else ([BLACK], [0.5])
            current_meta = None
            saved = None
            disp = None


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("matrix_daemon: stopped.", flush=True)
