# matrix-api — Endpoint Reference

Base URL on the Pi itself: `http://localhost:8000`
From another machine on your network, use the Pi's address: `http://<pi-ip>:8000` (or
`http://<hostname>.local:8000`). The port comes from `api.port` in `config.json`.

A web **dashboard** is served at **`/`** (`http://<pi-ip>:8000/`) — a single page with all the
controls below. The machine-readable endpoint list moved to **`GET /endpoints`**.

A single persistent **matrix daemon** owns the panel(s), so every display change is
**seamless** (no black gap) and brightness/flip/speed apply **live**. Images **fill** the
panel by default (cover + crop; switch with `/fit`). There is no `layout` parameter: the
daemon uses `layout` from `config.json` (`single` 64×64 or `quad` 2×2). All responses are JSON
(`{ "success": true|false, "message": "..." }`), except `GET /` and `GET /poll-status`.

**Display routes wait for the result.** `/show-url`, `/poke-*`, `/pokemon-*`, `/gif/:filename`,
`/play-gif/random`, `/local/*` and `/message` answer only after the display has actually
loaded the image (or failed). A failure returns `422` with a readable reason, for example:

| Problem | Message |
|---|---|
| Link is a web page, not an image | "That link is a web page, not an image. Right-click the image and choose "Copy image address"…" |
| File over `limits.max_download_mb` | "That file is 19.1 MB; the limit is 15 MB…" |
| Image over `limits.max_source_pixels` | "That image is 5000x5000; the limit is 16,000,000 pixels…" |
| Not an image | "That file isn't an image or GIF the display can read." |
| HTTP error / unreachable | "The server answered HTTP 404…" / "Couldn't connect to that site…" |

GIFs longer than `limits.max_frames` play their first frames only. If the display process
ever crashes, the API restarts it automatically and restores the brightness, flip, speed,
fit and last image.

---

## Endpoints

| Endpoint | Description |
| --- | --- |
| **Display** | |
| [`POST /poke-gif/:pokemon`](#post-poke-gifpokemon) | animated Pokémon gif (name / id / random) |
| [`POST /poke-sprite/:pokemon`](#post-poke-spritepokemon) | static Pokémon sprite (name / id / random) |
| [`POST /pokemon-gif`](#post-pokemon-gif) | animated Pokémon gif (JSON body) |
| [`POST /pokemon-sprite`](#post-pokemon-sprite) | static Pokémon sprite (JSON body) |
| [`POST /show-url`](#post-show-url) | display any http(s) image/gif URL |
| [`POST /play-gif/random`](#post-play-gifrandom) | random local gif (from `gifs/`) |
| [`POST /play-gif/gif-cycle/:interval`](#post-play-gifgif-cycleinterval) | cycle local gifs every N ms |
| [`POST /gif/:filename`](#post-giffilename) | show a specific gif from `gifs/` by name |
| [`GET /gif-list`](#get-gif-list) | list gifs in `gifs/` (for the dashboard gallery) |
| [`GET /local`](#get-local) | list saved files in `media/` |
| [`POST /local/:filename`](#post-localfilename) | show a saved file from `media/` by name |
| [`POST /local/random`](#post-localrandom) | random file from `media/` |
| [`POST /local/cycle/:interval`](#post-localcycleinterval) | cycle `media/` every N ms |
| **Message** | |
| [`POST /message`](#post-message) | show text — static (auto-fit) or scrolling |
| **Cycle** | |
| [`POST /poke-cycle/:interval`](#post-poke-cycleinterval) | new random Pokémon gif every N ms |
| [`POST /stop-cycle`](#post-stop-cycle) | stop the gif/Pokémon cycle |
| **Poll** | |
| [`POST /start-poll/:interval`](#post-start-pollinterval) | start the general poller (`poller` in config.json) |
| [`POST /stop-poll`](#post-stop-poll) | stop polling |
| [`GET /poll-status`](#get-poll-status) | mode / current Pokémon / last polled value / brightness / flip / speed |
| **Brightness** | |
| [`POST /brightness/:percent`](#post-brightnesspercent) | set brightness 1–cap |
| [`POST /brightness/up`](#post-brightnessup) | +10 (up to the cap) |
| [`POST /brightness/down`](#post-brightnessdown) | −10 (min 1) |
| **Flip** | |
| [`POST /flip`](#post-flip) | toggle horizontal flip |
| [`POST /flip/:state`](#post-flipstate) | set flip on / off / toggle |
| **Speed** | |
| [`POST /speed/:percent`](#post-speedpercent) | set playback speed 25–400% |
| [`POST /speed/up`](#post-speedup) | +25% |
| [`POST /speed/down`](#post-speeddown) | −25% |
| **Fit** | |
| [`POST /fit/:mode`](#post-fitmode) | image scaling: fill (default) or fit |
| **System** | |
| [`POST /stop`](#post-stop) | blank the panel + stop auto-changers |
| [`POST /shutdown`](#post-shutdown) | power off the Pi (if enabled) |
| [`POST /reboot`](#post-reboot) | reboot the Pi (if enabled) |
| **Info** | |
| [`GET /`](#get-) | the web dashboard (control UI) |
| [`GET /endpoints`](#get-endpoints) | list all endpoints as JSON |

---

## Display routes

### POST `/poke-gif/:pokemon`

Show a Pokémon's animated showdown GIF.

- **Path param** `:pokemon` — a name (`pikachu`), a Pokédex id (`25`), or `random`.

If that Pokémon has no animated GIF, its still **back** sprite (or front, if there's no
back) is shown with a small **NO GIF** label in the top-left corner, and the response says
so: `"No animated GIF for pecharunt; showing a still sprite instead."`

```bash
curl -s -X POST "http://localhost:8000/poke-gif/pikachu"; echo
curl -s -X POST "http://localhost:8000/poke-gif/random"; echo
```

### POST `/poke-sprite/:pokemon`

Show a Pokémon's static front sprite.

- **Path param** `:pokemon` — name, id, or `random`.

```bash
curl -s -X POST "http://localhost:8000/poke-sprite/charizard"; echo
```

### POST `/pokemon-gif`

Same as `/poke-gif` but the Pokémon comes from the JSON body.

- **Body** `{ "pokeurl": "<name|id|random>" }`.

```bash
curl -s -X POST "http://localhost:8000/pokemon-gif" \
  -H "Content-Type: application/json" -d '{"pokeurl":"bulbasaur"}'; echo
```

### POST `/pokemon-sprite`

Same as `/poke-sprite` but the Pokémon comes from the JSON body.

- **Body** `{ "pokeurl": "<name|id|random>" }`.

```bash
curl -s -X POST "http://localhost:8000/pokemon-sprite" \
  -H "Content-Type: application/json" -d '{"pokeurl":"squirtle"}'; echo
```

### POST `/show-url`

Fetch any `http(s)` image or GIF URL and display it (animated or static; the format is
sniffed, so no extension is required). Non-`http(s)` URLs are rejected with `400`.

- **Body** `{ "url": "<http(s) image/gif url>" }`.

```bash
curl -s -X POST "http://localhost:8000/show-url" \
  -H "Content-Type: application/json" \
  -d '{"url":"https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/other/showdown/25.gif"}'; echo
```

### POST `/play-gif/random`

Show a single random GIF from `gifs/` on the Pi.

```bash
curl -s -X POST "http://localhost:8000/play-gif/random"; echo
```

### POST `/play-gif/gif-cycle/:interval`

Cycle through every GIF in `gifs/`, advancing every `:interval` ms.

- **Path param** `:interval` — integer ms. Optional — omit (`/play-gif/gif-cycle`) for the
  default 10000.

```bash
curl -s -X POST "http://localhost:8000/play-gif/gif-cycle"; echo
curl -s -X POST "http://localhost:8000/play-gif/gif-cycle/15000"; echo
```

### POST `/gif/:filename`

Show a specific gif from `gifs/` by name (uses the global fit, like random/cycle).
`:filename` is a bare name with a `.gif` extension; `400` if malformed, `404` if it isn't in
`gifs/`.

```bash
curl -s -X POST "http://localhost:8000/gif/party.gif"; echo
```

### GET `/gif-list`

List the gifs in `gifs/` (mirrors `GET /local` for `media/`). Used by the dashboard's gif
gallery. Returns `{ "success": true, "dir": "gifs", "files": [...] }`.

```bash
curl -s "http://localhost:8000/gif-list"; echo
```

---

## Local media routes

Saved files in `media/` on the Pi, shown by name. Supports gif/png/jpg/jpeg/webp/bmp
(static images draw once; gifs animate). Drop files into `media/` and use `GET /local` to
see what's there. (`gifs/` is separate — that's the `/play-gif/random` + `gif-cycle`
playlist.)

### GET `/local`

List the files in `media/`. Returns `{ "success": true, "dir": "media", "files": [...] }`.

```bash
curl -s "http://localhost:8000/local"; echo
```

### POST `/local/:filename`

Display `media/:filename`. `:filename` is a bare name with a supported extension (no path
segments); `400` if malformed, `404` if it isn't in `media/`.

> All `/local/*` routes always render with **fit** (letterboxed, never cropped),
> regardless of the global [`/fit/:mode`](#post-fitmode) setting, so a saved image is never
> accidentally cut off. The global setting still applies to URL/Pokemon/gif displays.

```bash
curl -s -X POST "http://localhost:8000/local/logo.png"; echo
```

### POST `/local/random`

Show a random file from `media/`.

```bash
curl -s -X POST "http://localhost:8000/local/random"; echo
```

### POST `/local/cycle/:interval`

Cycle through all files in `media/`, advancing every `:interval` ms (optional; default 10000).

```bash
curl -s -X POST "http://localhost:8000/local/cycle"; echo
curl -s -X POST "http://localhost:8000/local/cycle/15000"; echo
```

---

## Message route

### POST `/message`

Show text on the panel — static (auto-fit and centered) or scrolling.

- **Body:**
  - `text` — string (use `\n` for line breaks), **or** `lines` — an array whose items are
    either strings or per-line objects `{ "text": "...", "color": [r,g,b], "size": N, "valign": "top|middle|bottom" }`.
  - `color` — `[r,g,b]` default text color (default white). `bg` — `[r,g,b]` background.
  - `align` — horizontal: `left` | `center` | `right` (default `center`).
  - `valign` — vertical: `top` | `middle` | `bottom` (default `middle`). Set it **per line**
    to split a message — e.g. line 1 `top`, line 2 `bottom`.
  - `outline` — `[r,g,b]` text outline/stroke (default none); `outline_width` px (default 2).
    Captions over a gif (`over`) default to a **black outline** so the text stands out.
  - `wrap` — `true` to word-wrap long lines to fit the panel width (static).
  - `font_size` — optional int. Static: omitted = auto-fit. Scroll: the size knob —
    vertical = letter size (smaller → more rows visible), horizontal = text height.
  - `scroll` — `true` to scroll, `false`/omit for a static fitted message.
  - `direction` — `left` | `right` | `up` | `down` (scrolling only; default `left`).
  - `speed` — pixels per frame when scrolling (higher = faster; default 2).
  - `char_per_line` — vertical scroll only: put one character per row.
  - `hold` — static: show for N seconds, then **revert to whatever was displayed before**.
  - `loops` — scroll: play N passes, then **revert to the previous display**.
    (Omit both `hold`/`loops` to show until the next command.)
  - `over` — optional `http(s)` image/gif URL; the text is composited as a **static caption
    on top of it** (the background keeps animating). Scroll is ignored when `over` is set.
  - `over_local` — optional `media/` filename (bare name, supported extension). Same as
    `over` but uses a locally saved image/gif as the caption background (the server resolves
    it to a path; `404` if it isn't in `media/`). Use either `over` or `over_local`.

```bash
# Static, auto-fit, centered:
curl -s -X POST "http://localhost:8000/message" \
  -H "Content-Type: application/json" -d '{"text":"HELLO\nWORLD"}'; echo

# Per-line color + size, left-aligned:
curl -s -X POST "http://localhost:8000/message" \
  -H "Content-Type: application/json" \
  -d '{"lines":[{"text":"LIVE","color":[255,0,0],"size":24},{"text":"now streaming"}],"align":"left"}'; echo

# Word-wrapped paragraph:
curl -s -X POST "http://localhost:8000/message" \
  -H "Content-Type: application/json" \
  -d '{"text":"a longer sentence that should wrap to fit","wrap":true}'; echo

# Split: line 1 pinned to the top, line 2 to the bottom:
curl -s -X POST "http://localhost:8000/message" \
  -H "Content-Type: application/json" \
  -d '{"lines":[{"text":"TOP","valign":"top"},{"text":"BOTTOM","valign":"bottom"}]}'; echo

# Caption at the bottom of a gif (white text, black outline is the default for `over`):
curl -s -X POST "http://localhost:8000/message" \
  -H "Content-Type: application/json" \
  -d '{"text":"caption","valign":"bottom","over":"https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/other/showdown/25.gif"}'; echo

# Caption over a locally saved file in media/ (over_local takes a bare filename):
curl -s -X POST "http://localhost:8000/message" \
  -H "Content-Type: application/json" \
  -d '{"text":"caption","valign":"bottom","over_local":"logo.png"}'; echo

# Outline on plain text (white on red border):
curl -s -X POST "http://localhost:8000/message" \
  -H "Content-Type: application/json" \
  -d '{"text":"BORDERED","outline":[255,0,0],"outline_width":2}'; echo

# Scrolling marquee, left, green:
curl -s -X POST "http://localhost:8000/message" \
  -H "Content-Type: application/json" \
  -d '{"text":"Now streaming!","scroll":true,"direction":"left","speed":2,"color":[0,255,0]}'; echo

# Vertical scroll, one letter per row, small letters (more visible at once):
curl -s -X POST "http://localhost:8000/message" \
  -H "Content-Type: application/json" \
  -d '{"text":"HELLO","scroll":true,"direction":"up","char_per_line":true,"font_size":24}'; echo

# Pop "BRB" over whatever is playing for 10s, then auto-return to it:
curl -s -X POST "http://localhost:8000/message" \
  -H "Content-Type: application/json" -d '{"text":"BRB","hold":10}'; echo

# Scroll a notice 3 times, then revert to the previous display:
curl -s -X POST "http://localhost:8000/message" \
  -H "Content-Type: application/json" \
  -d '{"text":"Thanks for the follow!","scroll":true,"loops":3}'; echo

# Caption text over an animated gif background:
curl -s -X POST "http://localhost:8000/message" \
  -H "Content-Type: application/json" \
  -d '{"text":"HYPE!","color":[255,255,0],"over":"https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/other/showdown/25.gif"}'; echo
```

Notes: long lines wrap only when `wrap:true`; otherwise static mode shrinks the font to
fit and scrolling mode may clip a line wider than the panel.

---

## Cycle routes

### POST `/poke-cycle/:interval`

New random Pokémon gif every `:interval` ms, seamless. Starting a cycle stops any active
poll/cycle (only one auto-changer runs at a time). End it with `/stop-cycle` or `/stop`.

- **Path param** `:interval` — integer ms. Optional — omit (`/poke-cycle`) for 10000.

```bash
curl -s -X POST "http://localhost:8000/poke-cycle"; echo
curl -s -X POST "http://localhost:8000/poke-cycle/15000"; echo
```

### POST `/stop-cycle`

Stop the gif/Pokémon cycle. Returns `400` if no cycle is running.

```bash
curl -s -X POST "http://localhost:8000/stop-cycle"; echo
```

---

## Poll routes

### POST `/start-poll/:interval`

General-purpose poller. Every `:interval` ms (default `poller.interval_ms`) it fetches
`poller.url`, reads `poller.json_field` (dots for nested fields, e.g. `bitcoin.usd`), and
when the value changes it runs `poller.action`:

| `poller.action` | The value is… |
|---|---|
| `text` | shown as a static message |
| `image_url` | an http(s) image/GIF URL to show |
| `gif` | a filename in `gifs/` |

Returns `400` until `poller.url` is set to a real http(s) URL in `config.json`.
The dashboard's poll section is hidden for now (see the README roadmap).

```bash
curl -s -X POST "http://localhost:8000/start-poll/3000"; echo
```

### POST `/stop-poll`

Stop polling. Returns `400` if no poll is running.

```bash
curl -s -X POST "http://localhost:8000/stop-poll"; echo
```

### GET `/poll-status`

Report current state: `{ "mode": "poll|cycle|gifcycle|mediacycle|none", "running": bool,
"currentPokemon": "<id|none>", "lastPolledValue": "<value|none>", "layout": "single|quad",
"brightness": N, "maxBrightness": N, "powerRoutes": bool, "flipped": bool, "speed": N,
"fit": "fill|fit" }`.

```bash
curl -s "http://localhost:8000/poll-status"; echo
```

---

## Brightness routes

Brightness is capped at `matrix.max_brightness` in `config.json` (default **90**) across the board, by both the API and the daemon.

### POST `/brightness/:percent`

Set brightness to `:percent` (clamped to 1–cap).

```bash
curl -s -X POST "http://localhost:8000/brightness/75"; echo
```

### POST `/brightness/up`

Increase brightness by 10 (up to the cap).

```bash
curl -s -X POST "http://localhost:8000/brightness/up"; echo
```

### POST `/brightness/down`

Decrease brightness by 10 (min 1).

```bash
curl -s -X POST "http://localhost:8000/brightness/down"; echo
```

---

## Flip routes

Mirror the whole display left-to-right (live, no reload).

### POST `/flip`

Toggle horizontal flip.

```bash
curl -s -X POST "http://localhost:8000/flip"; echo
```

### POST `/flip/:state`

Set flip explicitly: `on`, `off`, or `toggle`.

```bash
curl -s -X POST "http://localhost:8000/flip/on"; echo
curl -s -X POST "http://localhost:8000/flip/off"; echo
```

---

## Speed routes

Global **playback speed** (100 = normal). Scales the timing of whatever's displayed — it
speeds up / slows down **gifs** and changes the **scroll frame rate**, live. Bounds 25–400%.
(Distinct from a scrolling message's per-message `speed`, which is the px-per-frame *step*.)

### POST `/speed/:percent`

Set playback speed to `:percent` (clamped 25–400). 200 = 2× faster, 50 = half speed.

```bash
curl -s -X POST "http://localhost:8000/speed/200"; echo
```

### POST `/speed/up`

Increase playback speed by 25% (max 400).

```bash
curl -s -X POST "http://localhost:8000/speed/up"; echo
```

### POST `/speed/down`

Decrease playback speed by 25% (min 25).

```bash
curl -s -X POST "http://localhost:8000/speed/down"; echo
```

---

## Fit route

Global image scaling for gifs/images (does not affect text). **`fill` is the default** —
cover the whole panel and crop the overflow, so there are no black bars. `fit` letterboxes
instead (shows the whole image, with bars on mismatched aspect ratios). Applied live:
changing it re-fits the image currently on screen.

### POST `/fit/:mode`

`:mode` is `fill` or `fit`.

```bash
curl -s -X POST "http://localhost:8000/fit/fit"; echo    # letterbox (show everything)
curl -s -X POST "http://localhost:8000/fit/fill"; echo   # cover + crop (default)
```

---

## System routes

### POST `/stop`

Blank the panel (goes dark) and stop any active poll/cycle. The daemon keeps running, so
the next display command is instant.

```bash
curl -s -X POST "http://localhost:8000/stop"; echo
```

### POST `/shutdown`

⚠️ Powers off the Raspberry Pi immediately. Disabled (`403`) unless `api.enable_power_routes` is `true` in `config.json`.

```bash
curl -s -X POST "http://localhost:8000/shutdown"; echo
```

### POST `/reboot`

⚠️ Reboots the Raspberry Pi immediately. Disabled (`403`) unless `api.enable_power_routes` is `true` in `config.json`.

```bash
curl -s -X POST "http://localhost:8000/reboot"; echo
```

---

## Info

### GET `/`

Serves the **dashboard** (single-page control UI). Open it in a browser.

### GET `/endpoints`

List all endpoints as JSON (the machine-readable index that used to live at `/`). No effect
on the matrix.

```bash
curl -s "http://localhost:8000/endpoints"; echo
```
