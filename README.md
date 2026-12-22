# pimatrix

Turn a Raspberry Pi and 64x64 RGB LED panels into a display you control from your phone. Use one panel (64x64) or four in a 2x2 square (128x128). Show GIFs and images from any link, your own saved files, scrolling or static text, and Pokémon, all from a web dashboard on your home network.

## Features
- **Web dashboard** at `http://matrixpi.local:8000/`, with live brightness, speed, flip and fit controls
- **Any image or GIF from a link**, with recents and favorites, plus a preview before sending
- **Your own files:** a `gifs/` playlist and a `media/` folder of saved images and GIFs
- **Text:** static or scrolling, with colors, outlines and alignment, or as a caption over a GIF; it can also pop up for a few seconds and then return to what was showing
- **Pokémon:** any Pokémon's animated GIF by name or number (from [PokeAPI](https://pokeapi.co)), or a random one on a timer
- **Boot screen:** a retro terminal animation, then a QR code that opens the dashboard
- **Safe by default:** a brightness cap, download size limits, and clear error messages in the dashboard
- **Starts at boot**, and restarts the display by itself if anything crashes
- **REST API** for scripts and other apps (see [endpoints.md](endpoints.md))

---

## 1. What you need

| Part | Notes |
|---|---|
| **Raspberry Pi 3B+ or 4** | The Pi 5 is **not** supported by the LED library yet. A Pi 3B+ handles four panels fine. |
| **microSD card** | **16 GB recommended**, 8 GB minimum. The system and everything the installer adds take about 4–5 GB, leaving room for updates and GIFs. Choose a name-brand card rated A1 or A2 (faster with small files). |
| **64x64 HUB75 RGB LED panel(s)** | 1 or 4. Common pitches are P2.5 (160 mm) and P3 (192 mm). 64-row panels use an extra address line, **E**; see [Wiring](#3-wiring). Each panel normally comes with a ribbon cable and a power cable. |
| **A way to connect the Pi to the panel** | One of: an **Adafruit RGB Matrix Bonnet/HAT** (easiest), a **passive HUB75 adapter board**, or **female-to-female jumper wires** wired directly. |
| **5V power supply for the panels** | 5V 8–10A for one panel, 5V 20A for four. See [Power](#2-power-read-this-before-plugging-anything-in). |
| **Power supply for the Pi** | The official supply: 5V 2.5A micro-USB for a 3B+, 5V 3A USB-C for a Pi 4 |

## 2. Power (read this before plugging anything in)
- **HUB75 panels run on 5V only.** A higher voltage destroys them instantly. If your supply is adjustable, measure it and confirm it reads 5V *before* connecting the panels.
- Power the panels from **their own** 5V supply, and the Pi from **its own** supply. Never power the panels through the Pi.
- Use the panels' own power leads or similarly thick wire. Thin jumper wires get hot.
- Size the supply for the worst case, every LED white at full brightness:

| Setup | Worst-case draw | Recommended supply |
|---|---|---|
| 1 × 64x64 | ~4A | 5V, 8–10A |
| 4 × 64x64 | ~16A (≈9A measured on a real build) | 5V, 20A |

Typical content at the default brightness (40) draws far less. Brightness is also capped at 90 by default (`matrix.max_brightness`).

**Power-on order:** turn on the **panels' supply first (or at the same moment), then the Pi**. Shutting down is the reverse: shut the Pi down (`sudo shutdown now`, or unplug it once it's idle), then turn off the panels. This avoids the Pi driving data into unpowered panels. The ribbon cable already shares ground between the two, so no extra ground wire is needed.

## 3. Wiring
- Each panel has an **input** and an **output** connector. An arrow printed on the back points from input to output. The Pi always connects to the **input** of the first panel.
- **Adafruit Bonnet/HAT:** plug it onto the Pi and connect its HUB75 port to the panel input with the ribbon cable. **For 64x64 panels, solder the bonnet's "E" address jumper** (usually to pin 8; check your panel's labels). Use `adafruit-hat` as the wiring type when installing.
- **Passive adapter or direct wiring:** use `regular`. The full pin map, including the **E** line for 64-row panels, is in the LED library's [wiring guide](https://github.com/hzeller/rpi-rgb-led-matrix/blob/master/wiring.md).

**Four panels (2x2):** chain them with the ribbon cables, *output → input*, so one cable from the Pi runs through all four. Any order works; the installer's **panel setup** (step 6) asks how you wired them and checks the result on the panels. The common wirings, as seen from the **front** (the LED side), following the cable from the Pi:

```
  U, starts bottom-left              Z, starts top-left
  [4] ◄── [3]                        Pi ──► [1] ──► [2]
           ▲                                       ╱
  Pi ──► [1] ──► [2]                        [3] ──► [4]
```
- **U** layouts (start in any corner and fold back along the other row) need only short cables. One row ends up turned around, so two panels' bottom edges meet in the middle. On some panels that edge shows as a faint colored line.
- **Z** layouts keep every panel the same way up, so there's no seam, but the cable from panel 2 to panel 3 has to cross the back diagonally.
- Don't worry about which panels count as "upside down". The printing on the back often doesn't match a panel's real top edge, so the setup finds out by lighting each panel with an arrow to its top.

## 4. Prepare the Pi
1. Install **[Raspberry Pi Imager](https://www.raspberrypi.com/software/)** on your computer.
2. Choose your device (for example Raspberry Pi 3), then the OS: **Raspberry Pi OS Lite (64-bit)**, the current release. Lite is usually under **Raspberry Pi OS (other)**. "Lite" has no desktop, which leaves more CPU for smooth animation.
3. In the Imager's customisation settings, set:
   - **Hostname:** `matrixpi`
   - **Username and password.** Write the password down; recovering a lost one means taking out the SD card.
   - **Wi-Fi** network and country, unless you'll use Ethernet
   - **Remote access: enable SSH.** Pick the authentication method:
     - **Use password:** simplest. You log in with the username and password above.
     - **Use public key:** more secure, and no typing the password each time. Paste in your computer's public key (for example `~/.ssh/id_ed25519.pub`; create one with `ssh-keygen -t ed25519`). Only computers with that key can log in over SSH.
   - **Raspberry Pi Connect:** optional; pimatrix doesn't need it. It lets you open a terminal on the Pi from a web browser anywhere, through a free Raspberry Pi ID account. It's worth turning on only if you want to reach the Pi away from home. You can turn it on later.
4. Write the card, put it in the Pi, and power up (panels first, then the Pi).
5. From your computer, connect: `ssh <username>@matrixpi.local`

## 5. Install
```bash
sudo apt update
sudo apt install -y git
git clone https://github.com/Wegenke/pimatrix.git
cd pimatrix
sudo ./install.sh
sudo reboot
```
`install.sh` asks a few questions; press Enter to accept a default (`--yes` accepts all of them). It:
1. Installs the system packages (Python, Node.js, build tools)
2. Builds the LED library. **This takes about 5–10 minutes on a Pi 3B+.**
3. Installs the dashboard/API packages
4. Creates `config.json` from your answers: adapter type, brightness and port
5. Turns off the Pi's onboard audio, which conflicts with the LED timing (HDMI/USB audio still work)
6. Runs the **panel setup**: one panel or four, how they're wired, and a check on the panels themselves (see step 6 below)
7. Offers to rename the Pi to `matrixpi`, if you didn't already
8. Sets everything to start automatically at boot

It's safe to run again; it skips what's already done and never overwrites your `config.json`.

After the reboot, the panel shows a **boot screen**: green terminal text types out the Pi's address, then a **QR code** appears for 10 seconds. Scan it with your phone to open the dashboard, or type the address shown underneath.

**Tip:** in your router's settings, give the Pi a **DHCP reservation** (a fixed IP). Then the address and QR code never change.

## 6. Panel setup
The installer runs this for you. Run it again whenever you rewire, add panels or remount the display:
```bash
cd ~/pimatrix
sudo .venv/bin/python3 scripts/panel_setup.py
```
It asks **single or quad** and, for four panels, which of the common wirings you used (or "not sure"). Then it lights the panels and asks whether the picture is right:
- **One panel:** a white stripe along the **top**, "TOP" / "LEFT" readable in the top-left corner, and color bars along the bottom.
- **2x2:** four colored squares labeled **TL** (yellow), **TR** (green), **BL** (blue) and **BR** (red), each in its own corner, readable, with a white stripe along its top.

If it isn't right, the setup switches to a **wiring view**. Each panel shows a big number in wiring order (**1** is the panel the Pi plugs into) and an **arrow pointing to that panel's top edge**. You type what you see, for example `BL down, BR down, TR up, TL up`, and it checks again. The answer is saved in `config.json` as `quad.panels` (or `single.panel`).

The setup pauses the dashboard service while it uses the panels and restarts it afterwards. You can also show either pattern by hand:
```bash
sudo systemctl stop matrix-api
sudo .venv/bin/python3 scripts/panel_check.py            # the finished picture
sudo .venv/bin/python3 scripts/panel_check.py --chain    # the wiring view
sudo systemctl start matrix-api
```

Other things the patterns can show:

| You see | Fix |
|---|---|
| Flickering, ghosting or garbled pixels | Raise `"matrix": { "gpio_slowdown": 3 }` in `config.json` (try 2–4) |
| Wrong colors, or only half of a panel works | Check the adapter type (`matrix.hardware_mapping`); for 64x64 panels, check the **E** line or jumper |
| A panel stays dark | Check its power and that its ribbon goes into its **input** |

## 7. Using the dashboard
Open `http://matrixpi.local:8000/` (or the IP address) on any phone or computer on the same network.

| Section | What it does |
|---|---|
| **Status bar** | Current mode, brightness, speed, flip and fit, plus a connection dot. **Stop / Blank** turns the panel off. |
| **Knobs** | Brightness (capped), playback speed, left-right flip, and **fit** (show the whole image) vs **fill** (fill the panel, cropping edges) |
| **Custom URL** | Paste a link to an image or GIF. Use **Preview** to check it first and **Add text** to caption it. Recent links appear below. |
| **Favorites** | Star a link to keep it handy (saved in your browser) |
| **Media** | Files in `media/`. Click one to show it, or **Cycle** through them on a timer. |
| **GIF playlist** | Files in `gifs/`, with click-to-show and **Cycle gifs** |
| **Pokémon** | Type a name or number (`pikachu`, `25`, `random`) for its animated GIF or still sprite. If there's no animated GIF, a still sprite shows with a **NO GIF** label. |
| **Message** | Static or scrolling text, with colors, outline, alignment and size. Optionally show it over an image, for a set time, or for a set number of loops. |

The dashboard waits for the panel to confirm, so if something fails (a broken link, a file that's too big, a web page instead of an image) you'll see the reason.

**Finding an image link:** on most sites, right-click (or long-press) the image and choose **Copy image address**. A link to the page around the image won't work; the dashboard will tell you so.

## 8. Adding your own GIFs and images
- `gifs/`: the GIF playlist (and the default startup cycle)
- `media/`: saved images and GIFs (`.gif .png .jpg .jpeg .webp .bmp`), shown by name

Copy files over from your computer, then click **Refresh** in the dashboard:
```bash
scp party.gif <username>@matrixpi.local:~/pimatrix/gifs/
scp photo.png <username>@matrixpi.local:~/pimatrix/media/
```
Only use images you have the right to display. `gifs/sample_rainbow.gif` is free to use.

## 9. Configuration
Settings live in `~/pimatrix/config.json`, created by the installer. After editing, apply them with:
```bash
sudo systemctl restart matrix-api
```

| Key | Meaning |
|---|---|
| `layout` | `single` (one 64x64 panel) or `quad` (2x2 = 128x128) |
| `matrix.hardware_mapping` | `regular` (direct wiring or passive adapter), `adafruit-hat`, or `adafruit-hat-pwm` (bonnet with the PWM solder mod) |
| `matrix.gpio_slowdown` | Raise it (2–4) if the panel flickers or shows garbage. The installer picks 2 for a Pi 3 and 3 for a Pi 4. |
| `matrix.brightness` | Starting brightness (1–`max_brightness`) |
| `matrix.max_brightness` | Hard cap enforced everywhere (default 90) |
| `matrix.pwm_bits` | Color depth, 1–11 (default 11). Lower it for a higher refresh rate. |
| `matrix.drop_privileges` | Leave `false`; the display process must keep reading `gifs/` and `media/` |
| `matrix.panel_rows` / `panel_cols` | Size of one panel (default 64x64) |
| `single.panel` | Which way the panel's top edge points: `up` (default), `down`, `left` or `right`. Set by the panel setup. |
| `quad.panels` | The four panels in wiring order as `corner:arrow`, for example `"BL:down BR:down TR:up TL:up"`. Panel 1 is the one the Pi plugs into; the arrow is what the wiring view shows. Set by the panel setup. |
| `quad.custom` | Advanced: if `pixel_mapper_config` is set, it's used instead of `quad.panels`, with your own `chain_length` and `parallel` (any [library mapper](https://github.com/hzeller/rpi-rgb-led-matrix/blob/master/lib/README.md)) |
| `orientation.rotate` | `0`, `90`, `180` or `270`: turn the whole picture, for example to hang the display sideways. Leave it at `0` if you just want the panel setup's result. |
| `orientation.mirror` | Leave `""`. `"H"`/`"V"` show a mirror image, which is only useful if you view the display through a mirror; it never fixes wiring. |
| `limits.max_download_mb` | Largest image/GIF it will download (default 15) |
| `limits.download_seconds` | Give up on a download after this long (default 30) |
| `limits.max_frames` | Longer GIFs play only their first N frames (default 600) |
| `limits.max_source_pixels` | Reject images bigger than this before decoding (default 16,000,000 ≈ 4K) |
| `paths.gifs_dir` / `media_dir` | Folders for the playlist and saved media (relative to the project, or absolute) |
| `paths.font_path` | TTF font used for messages |
| `api.port` / `api.host` | Where the dashboard and API listen (default port 8000, all interfaces) |
| `api.enable_power_routes` | `true` adds **Reboot** and **Shutdown** buttons to the dashboard (off by default) |
| `poller.*` | General URL poller (see [endpoints.md](endpoints.md#poll-routes)); hidden in the dashboard for now |
| `startup.boot_screen` | `true`: terminal animation + QR code at boot |
| `startup.qr_seconds` | How long the QR code stays up (default 10) |
| `startup.network_wait_seconds` | How long the boot screen waits for Wi-Fi/Ethernet (default 15) |
| `startup.mode` / `args` | What shows after the boot screen: `gif_cycle` (default), `gif` (`["name.gif"]`), `url` (`["https://…"]`), `pokemon` (`["pikachu"]` or `["random"]`), `message` (`["HELLO"]`) or `blank` |

## 10. API and scripts
Everything in the dashboard is also available over HTTP. The full reference is in **[endpoints.md](endpoints.md)**. A few examples:
```bash
curl -X POST http://matrixpi.local:8000/show-url -H 'Content-Type: application/json' \
     -d '{"url":"https://example.com/cat.gif"}'
curl -X POST http://matrixpi.local:8000/poke-gif/pikachu
curl -X POST http://matrixpi.local:8000/message -H 'Content-Type: application/json' \
     -d '{"text":"HELLO","scroll":true}'
curl -X POST http://matrixpi.local:8000/brightness/30
curl -X POST http://matrixpi.local:8000/stop
```

**Standalone scripts** in `scripts/` (single-panel and `_quad` versions, plus `panel_setup.py` and `panel_check.py` from step 6) can drive the panel without the dashboard. Stop the service first, since only one program can use the panel at a time:
```bash
sudo systemctl stop matrix-api
cd ~/pimatrix
sudo .venv/bin/python3 scripts/show_url.py https://example.com/cat.gif
sudo .venv/bin/python3 scripts/gif_cycle_quad.py
sudo systemctl start matrix-api
```

**Preview the boot screen** on any computer with Python and Pillow (`pip install pillow qrcode`):
```bash
python3 scripts/boot_screen.py --preview boot.gif --size 64 --ip 192.168.1.50
```

## 11. Updating
```bash
cd ~/pimatrix
git pull
sudo ./install.sh              # picks up any new dependencies; keeps your config.json
sudo systemctl restart matrix-api
```
New settings added in an update are listed in `config.example.json`. Copy any you want into your `config.json`; missing ones use their defaults.

## 12. Troubleshooting
| Problem | Try |
|---|---|
| Panel stays dark | Check that the panel power is on and reads 5V and that the ribbon goes into the panel's **input**, then look at the logs: `sudo journalctl -u matrix-api -n 50` |
| Logs mention `snd_bcm2835` or sound | Onboard audio is still loaded: re-run `sudo ./install.sh` and reboot |
| Flicker, ghosting, random pixels | Raise `gpio_slowdown` (2–4); use shorter or better ribbon cables; use Raspberry Pi OS **Lite** |
| Image upside down, mirrored, panels in the wrong order | Run the panel setup again (step 6): `sudo .venv/bin/python3 scripts/panel_setup.py` |
| Panel setup says it couldn't unload onboard audio | Reboot (the installer has already turned audio off for future boots), then run the panel setup again |
| Only the top half of a 64x64 panel works, or the halves repeat | The **E** address line isn't connected; on an Adafruit bonnet, solder the E jumper |
| Can't open `matrixpi.local` | Use the IP shown on the boot screen. Some Android phones and older Windows PCs don't resolve `.local` names. |
| `matrixpi.local` works from Windows but not from WSL | WSL can't see `.local` names. Use the IP instead (`ping matrixpi.local` in PowerShell shows it), or turn on mirrored networking: add `[wsl2]` and `networkingMode=mirrored` on separate lines to `C:\Users\<you>\.wslconfig`, then run `wsl --shutdown` |
| SSH warns "REMOTE HOST IDENTIFICATION HAS CHANGED" | Expected after re-imaging the card: the Pi has new SSH keys. Clear the old entry with `ssh-keygen -R matrixpi.local` (or the IP), then connect again |
| Don't know the Pi's address | Reboot it and read the boot screen, check your router's device list, or run `hostname -I` on the Pi |
| Dashboard says "That link is a web page" | Right-click the image itself and choose **Copy image address** |
| "Something else is already using port 8000" | Another program is using that port; stop it or change `api.port` |
| Run commands by hand | `sudo systemctl status matrix-api` · `sudo systemctl restart matrix-api` · `sudo journalctl -u matrix-api -f` |
| Remove everything | `sudo ./uninstall.sh` removes the service and system tweaks and keeps your files |

## Project layout
```
install.sh / uninstall.sh   set up / remove the service and system tweaks
config.example.json         default settings (install.sh copies it to config.json)
scripts/                    Python: matrix_core.py (shared), matrix_daemon.py (owns the panel),
                            boot_screen.py, pixel_font.py, panel_setup.py / panel_check.py
                            (panel setup and test patterns), standalone scripts
matrix-api/                 Node/Express API + web dashboard (public/)
systemd/                    service template used by install.sh
endpoints.md                full API reference
gifs/  media/               your GIF playlist and saved media
tools/                      sample GIF generator, on-Pi API smoke test
```

## Roadmap
- **Bigger displays:** more than four panels, or several chains, in the panel setup. The library's `Remap` mapper that the setup uses already supports any arrangement.
- **Python-only:** replace the Node/Express API with a Python server that shares code and config with the display, so only one runtime is needed.
- **General poller + dashboard presets** (the poller exists but is hidden in the dashboard for now): poll any URL that returns JSON and show one field as text, an image or a GIF, with text templates (`"BTC ${value}"`) and green/red coloring by direction of change. Planned presets, each set up from the dashboard:
  - **Crypto ticker:** CoinGecko simple price (for example, BTC in USD)
  - **Weather:** Open-Meteo current temperature and conditions for a location
  - **ISS tracker:** live position, as coordinates or a dot on a tiny world map
  - **Countdown:** days and hours until a date (no URL needed)
- **Custom fonts:** add your own `.ttf`/`.otf` fonts (a `fonts/` folder or an upload in the dashboard) and pick one per message.
- **Save GIFs from the dashboard:** a **Save** button after showing a GIF from a URL, plus uploading a GIF from your phone or computer, both into `gifs/`. Includes deleting from the dashboard, a real-GIF check, safe filenames, a size cap on each file and on the whole folder, and a config switch to turn saving off. Could also save still images to `media/`.
- **Ready-to-flash SD card image:** a pre-built image with pimatrix installed (built with pi-gen or rpi-image-gen), written with Etcher or Imager, so no install step is needed. Depends on:
  - a **dashboard settings page** for layout, mirroring and brightness, which the installer asks about today
  - a **Wi-Fi setup hotspot**: the Pi broadcasts its own network so you can enter your Wi-Fi details from a phone

## Credits
- LED driving by [hzeller/rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix)
- Pokémon data and sprites from [PokeAPI](https://pokeapi.co). Pokémon and its character names are trademarks of Nintendo, Game Freak and The Pokémon Company; this project isn't affiliated with them.

## License
MIT © Matthew Wegenke. See [LICENSE](LICENSE).
