#!/usr/bin/env python3
"""Guided panel setup: one panel or four, how they're wired, and a check on the panels.

The installer runs this for you. Run it again any time you rewire or rearrange the panels:

    sudo .venv/bin/python3 scripts/panel_setup.py           (from the project folder)

It asks:
  1. One panel or four (2x2)?
  2. For four: which wiring, from a list of common ones (or "not sure").
  3. Then, if the panels are connected, it shows the finished picture and asks if it's
     right. If not, it numbers the panels in wiring order with an arrow to each panel's
     top, you type what you see, and it checks again.
The answers are saved to config.json ("layout", "single.panel", "quad.panels").
"""
import json
import os
import shutil
import subprocess
import sys
import time

import matrix_core as mc

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = os.path.join(HERE, "panel_check.py")
CONFIG_PATH = mc.PROJECT_ROOT / "config.json"
EXAMPLE_PATH = mc.PROJECT_ROOT / "config.example.json"
SERVICE = "matrix-api"


# === Small terminal helpers ===
def say(text=""):
    print(text, flush=True)


def ask(question, default=""):
    try:
        hint = f" [Enter = {default}]" if default else ""
        ans = input(f"  {question}{hint}: ").strip()
    except EOFError:
        ans = ""
    return ans or default


def yes(question, default="y"):
    return ask(f"{question} (y/n)", default).lower().startswith("y")


# === Config ===
def load_config():
    if not CONFIG_PATH.exists():
        shutil.copy(EXAMPLE_PATH, CONFIG_PATH)
        owner = os.stat(mc.PROJECT_ROOT)
        os.chown(CONFIG_PATH, owner.st_uid, owner.st_gid)   # not root's: the user edits it
    with open(CONFIG_PATH) as f:
        return json.load(f)


def save_config(c, layout, panels):
    c["layout"] = layout
    if layout == "quad":
        c.setdefault("quad", {})["panels"] = panels
        custom = c["quad"].get("custom") or {}
        if custom.get("pixel_mapper_config"):
            say("  Note: cleared quad.custom.pixel_mapper_config so the new wiring is used.")
            custom["pixel_mapper_config"] = ""
    else:
        c.setdefault("single", {})["panel"] = panels
    with open(CONFIG_PATH, "w") as f:    # rewrite in place: keeps the file's owner
        json.dump(c, f, indent=2)
        f.write("\n")
    say(f"  Saved to {CONFIG_PATH}")


# === Panels ===
class Shower:
    """Runs panel_check.py in the background to light the panels; one pattern at a time."""

    def __init__(self, layout):
        self.layout = layout
        self.proc = None

    def show(self, *args):
        self.stop()
        cmd = [sys.executable, CHECK, "--layout", self.layout, *args]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                     text=True)
        time.sleep(1.5)                       # give it time to start (or fail)
        if self.proc.poll() is not None:
            err = (self.proc.stderr.read() or "").strip()
            self.proc = None
            raise RuntimeError(err or "the panel check stopped unexpectedly")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None


def free_the_panels():
    """Unload onboard audio and pause the service. Returns True if the service was running."""
    with open("/proc/modules") as f:
        audio_loaded = any(line.startswith("snd_bcm2835 ") for line in f)
    if audio_loaded:
        say("  Unloading onboard audio (the LED library won't run while it's loaded)...")
        if subprocess.run(["modprobe", "-r", "snd_bcm2835"]).returncode != 0:
            raise RuntimeError("Couldn't unload onboard audio. Reboot, then run this again:\n"
                               "  sudo .venv/bin/python3 scripts/panel_setup.py")
    running = subprocess.run(["systemctl", "is-active", "--quiet", SERVICE]).returncode == 0
    if running:
        say("  Pausing the matrix-api service while we use the panels...")
        subprocess.run(["systemctl", "stop", SERVICE], check=False)
    return running


def read_panels(layout):
    """Ask what the numbered pattern shows. Returns a panels string."""
    if layout == "single":
        while True:
            arrow = ask("Which way does the arrow point? up / down / left / right", "up").lower()
            if arrow in mc.ARROWS:
                return arrow
            say("  Please type up, down, left or right.")
    say("  For each number, in order 1 to 4, type its corner (TL, TR, BL, BR) and which way")
    say("  its arrow points (up, down, left, right). For example:")
    say("      BL down, BR down, TR up, TL up")
    while True:
        text = ask("Panels 1 to 4", "")
        try:
            mc.parse_panels(text, 4)
            return " ".join(f"{c}:{a}" for c, a in mc.parse_panels(text, 4))
        except ValueError as e:
            say(f"  That didn't work: {e}. Try again.")


def check_on_panels(layout, panels):
    """Show candidates until the user says the picture is right. Returns panels or None."""
    shower = Shower(layout)
    try:
        while True:
            if panels is None:
                shower.show("--chain")
                if layout == "quad":
                    say("\n  The panels now show their wiring order: 1 is where the Pi plugs in,")
                    say("  and each arrow points to that panel's top edge.")
                else:
                    say("\n  The panel now shows an arrow pointing to its top edge.")
                panels = read_panels(layout)
            shower.show("--panels", panels)
            if layout == "quad":
                say("\n  Look at the panels: TL (yellow) top-left, TR (green) top-right,")
                say("  BL (blue) bottom-left, BR (red) bottom-right, all readable,")
                say("  each with a white stripe along its top?")
            else:
                say("\n  Look at the panel: white stripe along the top, TOP / LEFT readable")
                say("  in the top-left corner, color bars along the bottom?")
            ans = ask("Is that right? y = save, n = show me the wiring, q = quit", "y").lower()
            if ans.startswith("y"):
                return panels
            if ans.startswith("q"):
                return None
            panels = None
    finally:
        shower.stop()


# === Main ===
def choose_quad_preset(current):
    say("\n  How are the four panels wired? As seen from the FRONT (the LED side),")
    say("  following the ribbon cable from the Pi:")
    for i, (desc, _path) in enumerate(mc.QUAD_PRESETS, 1):
        say(f"    {i}) {desc}")
    other = len(mc.QUAD_PRESETS) + 1
    say(f"    {other}) Not sure, or something else: show me on the panels")
    default = other
    for i, (_desc, path) in enumerate(mc.QUAD_PRESETS, 1):
        if mc.panels_from_path(path) == current:
            default = i
    while True:
        ans = ask(f"Type a number 1-{other}", str(default))
        if ans.isdigit() and 1 <= int(ans) <= other:
            n = int(ans)
            return None if n == other else mc.panels_from_path(mc.QUAD_PRESETS[n - 1][1])
        say(f"  Please type a number from 1 to {other}.")


def main():
    if os.geteuid() != 0:
        mc.die("Run this with sudo:  sudo .venv/bin/python3 scripts/panel_setup.py")
    if not sys.stdin.isatty():
        mc.die("panel_setup.py asks questions; run it in a terminal.")
    c = load_config()

    say("Panel setup")
    current_layout = c.get("layout", "single")
    layout = ask("Panels: 'single' (one) or 'quad' (four in a 2x2)", current_layout).lower()
    layout = "quad" if layout.startswith("q") else "single"

    if layout == "quad":
        current = (c.get("quad") or {}).get("panels", mc.DEFAULT_QUAD_PANELS)
        panels = choose_quad_preset(current)
    else:
        panels = (c.get("single") or {}).get("panel", "up")

    if not yes("\n  Are the panels connected and powered on right now?", "y"):
        save_config(c, layout, panels or mc.DEFAULT_QUAD_PANELS)
        say("  Check them later with:  sudo .venv/bin/python3 scripts/panel_setup.py")
        return

    was_running = False
    try:
        was_running = free_the_panels()
        result = check_on_panels(layout, panels)
    except RuntimeError as e:
        say(f"\n  Couldn't light the panels:\n  {e}")
        save_config(c, layout, panels or mc.DEFAULT_QUAD_PANELS)
        say("  Saved your answers. Fix the problem above, then run this again.")
        result = "error"
    finally:
        if was_running:
            subprocess.run(["systemctl", "start", SERVICE], check=False)

    if result is None:
        say("  Quit without saving the panel wiring.")
    elif result != "error":
        save_config(c, layout, result)
        say("  Panels set up.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        say("\n  Cancelled.")
        sys.exit(130)
