import express from 'express';
import { exec, spawn } from 'child_process';
import { promisify } from 'util';
import path from 'path';
import fs from 'fs';
import { fileURLToPath } from 'url';
import { pollURL } from './utilities/pollURL.js';
import { loadConfig, resolvePath, PROJECT_ROOT } from './utilities/config.js';

const execAsync = promisify(exec);
const __dirname = path.dirname(fileURLToPath(import.meta.url));  // ESM has no __dirname

const app = express();
app.use(express.json());
// app.use(cors());

// === Config (from config.json; see config.example.json) ===
const CONFIG = loadConfig();
const API_CFG = CONFIG.api ?? {};
const PORT = process.env.PORT || API_CFG.port || 8000;
const HOST = API_CFG.host || '0.0.0.0';
const ENABLE_POWER_ROUTES = API_CFG.enable_power_routes === true;
const PUBLIC_DIR = path.join(__dirname, 'public');   // matrix-api/public — the dashboard
const GIF_DIR = resolvePath(CONFIG.paths?.gifs_dir ?? 'gifs');
const MEDIA_DIR = resolvePath(CONFIG.paths?.media_dir ?? 'media');
const DAEMON = path.join(PROJECT_ROOT, 'scripts', 'matrix_daemon.py');
// Python with the rgbmatrix module: install.sh puts it in the project's .venv.
const VENV_PYTHON = path.join(PROJECT_ROOT, '.venv', 'bin', 'python3');
const PYTHON = process.env.MATRIX_PYTHON || (fs.existsSync(VENV_PYTHON) ? VENV_PYTHON : 'python3');
const LAYOUT = CONFIG.layout === 'quad' ? 'quad' : 'single';
const MAX_POKEMON_ID = 1025;
const BRIGHTNESS_MAX = Math.max(1, Math.min(100, CONFIG.matrix?.max_brightness ?? 90));
const BRIGHTNESS_MIN = 1;
const BRIGHTNESS_STEP = 10;
const SPEED_MAX = 400;                 // playback speed % bounds (4x .. 0.25x)
const SPEED_MIN = 25;
const SPEED_STEP = 25;
const DEFAULT_CYCLE_INTERVAL_MS = 10000;
const POKEAPI = 'https://pokeapi.co/api/v2/pokemon';
const POLLER = CONFIG.poller ?? {};
const DEFAULT_POLL_INTERVAL_MS = POLLER.interval_ms ?? 3000;
const STARTUP = CONFIG.startup ?? { mode: 'gif_cycle', args: [] };

// === Matrix daemon (the single long-lived process that owns the panel) ===
// We spawn ONE matrix_daemon.py, hold its stdin, and send it newline-delimited JSON
// commands. It renders seamlessly (no black gap) and applies brightness/flip live.
let daemonProc = null;
let shuttingDown = false;
let restartDelayMs = 2000;           // grows on repeated crashes, resets after a stable run
let lastContentCmd = null;           // last show/message, replayed after a daemon restart
const ACK_TIMEOUT_MS = ((CONFIG.limits?.download_seconds ?? 30) + 15) * 1000;
const waiters = new Map();           // request id -> { resolve, kind, timer }
let nextId = 1;

function settle(id, result) {
  const w = waiters.get(id);
  if (!w) return;
  clearTimeout(w.timer);
  waiters.delete(id);
  w.resolve(result);
}

function handleDaemonLine(line) {
  if (line.startsWith('@ack ')) {
    try {
      const { id, ok, message } = JSON.parse(line.slice(5));
      settle(id, { ok, message });
    } catch { console.error('bad ack from daemon:', line); }
    return;
  }
  if (line.trim()) console.log(line);
}

function startDaemon({ boot = true } = {}) {
  // The LED library needs root for GPIO. The systemd service runs the API as root, so no
  // sudo is needed here. Running by hand? Use: sudo node server.js
  if (typeof process.getuid === 'function' && process.getuid() !== 0) {
    console.warn('Warning: not running as root; the matrix daemon will not be able to drive the panel.');
  }
  const args = [DAEMON, LAYOUT, ...(boot ? [] : ['--no-boot'])];
  // stdin: commands to the daemon. stdout: its logs + "@ack" result lines. stderr: logs.
  const proc = spawn(PYTHON, args, { stdio: ['pipe', 'pipe', 'inherit'] });
  const startedAt = Date.now();
  let buf = '';
  proc.stdout.on('data', (chunk) => {
    buf += chunk.toString();
    let nl;
    while ((nl = buf.indexOf('\n')) >= 0) {
      handleDaemonLine(buf.slice(0, nl));
      buf = buf.slice(nl + 1);
    }
  });
  proc.on('error', (e) => console.error('daemon spawn error:', e));
  if (proc.stdin) proc.stdin.on('error', () => {}); // ignore EPIPE if it dies mid-write
  proc.on('exit', (code, signal) => {
    if (daemonProc !== proc) return;
    daemonProc = null;
    for (const id of [...waiters.keys()]) {
      settle(id, { ok: false, message: 'The display process stopped; it is restarting. Try again in a moment.' });
    }
    if (shuttingDown) return;
    if (Date.now() - startedAt > 60000) restartDelayMs = 2000;   // it had been running fine
    console.error(`matrix_daemon exited (${signal ?? `code ${code}`}); restarting in ${restartDelayMs / 1000}s`);
    setTimeout(restartDaemon, restartDelayMs);
    restartDelayMs = Math.min(restartDelayMs * 2, 60000);
  });
  return proc;
}

// After a crash: start without the boot screen and restore the knobs + last content.
function restartDaemon() {
  if (shuttingDown || daemonProc) return;
  daemonProc = startDaemon({ boot: false });
  sendCmd({ cmd: 'brightness', value: brightness });
  sendCmd({ cmd: 'flip', value: flipped });
  sendCmd({ cmd: 'speed', value: playbackSpeed });
  sendCmd({ cmd: 'fit', value: fitMode });
  if (lastContentCmd) sendCmd(lastContentCmd);
}

function sendCmd(obj) {
  if (obj.cmd === 'show') {
    // The daemon only decodes the newest show, so older ones still waiting are superseded.
    for (const [wid, w] of waiters) {
      if (w.kind === 'show' && wid !== obj.id) settle(wid, { ok: true, message: 'Replaced by a newer request' });
    }
  }
  if (obj.cmd === 'show' || obj.cmd === 'message') {
    const { id, ...rest } = obj;   // remember it (without the request id) for restarts
    lastContentCmd = rest;
  } else if (obj.cmd === 'blank') {
    lastContentCmd = null;
  }
  if (daemonProc && daemonProc.stdin && daemonProc.stdin.writable) {
    daemonProc.stdin.write(JSON.stringify(obj) + '\n');
    return true;
  }
  console.error('daemon unavailable for command', obj.cmd);
  return false;
}

// Send a show/message and wait for the daemon to say whether it worked.
function sendAndWait(obj) {
  return new Promise((resolve) => {
    const id = nextId++;
    const timer = setTimeout(
      () => settle(id, { ok: false, message: 'The display did not answer in time.' }),
      ACK_TIMEOUT_MS,
    );
    waiters.set(id, { resolve, kind: obj.cmd, timer });
    if (!sendCmd({ ...obj, id })) settle(id, { ok: false, message: 'The display process is not running.' });
  });
}

// Show something and answer the HTTP request with the real result.
async function respondWithDisplay(res, obj, okMessage) {
  const r = await sendAndWait(obj);
  if (r.ok) return res.json({ success: true, message: okMessage ?? r.message });
  res.status(422).json({ success: false, message: r.message });
}

// Optional `fit` ('fit'|'fill') overrides the global scaling for this one image only.
const showSrc = (src, fit) => sendCmd(fit ? { cmd: 'show', src, fit } : { cmd: 'show', src });
const blank = () => sendCmd({ cmd: 'blank' });

// === State ===
let currPokemonMatrixId;
let lastPolledValue;        // last value the poller saw
let brightness = Math.max(BRIGHTNESS_MIN, Math.min(BRIGHTNESS_MAX, CONFIG.matrix?.brightness ?? 40));
let flipped = false;        // horizontal flip state
let playbackSpeed = 100;    // playback speed % (100 = normal; affects gifs + scroll)
let fitMode = 'fill';       // image scaling: 'fill' (cover + crop) or 'fit' (letterbox)
let autoTimer = null;       // the single active auto-changer interval
let autoMode = null;        // 'poll' | 'cycle' | 'gifcycle' | null

// Only one auto-changer (poll / pokemon cycle / gif cycle) runs at a time.
function stopAuto() {
  if (autoTimer !== null) { clearInterval(autoTimer); autoTimer = null; }
  autoMode = null;
}

// === Helpers ===
const randomPokemonId = () => String(Math.floor(Math.random() * MAX_POKEMON_ID) + 1);

const normalizePokemon = (value) => {
  const v = String(value ?? '').trim();
  return v.toLowerCase() === 'random' ? randomPokemonId() : v;
};

const listGifs = () => {
  try {
    return fs.readdirSync(GIF_DIR).filter((f) => f.toLowerCase().endsWith('.gif')).sort();
  } catch {
    return [];
  }
};

async function pokeApi(idOrName) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 10000);
  try {
    const res = await fetch(`${POKEAPI}/${encodeURIComponent(String(idOrName).toLowerCase())}`,
      { signal: controller.signal });
    if (!res.ok) return null;
    return await res.json();
  } finally {
    clearTimeout(timer);
  }
}
const showdownGif = (data) => data?.sprites?.other?.showdown?.front_default ?? null;
const resolveShowdownGifUrl = async (idOrName) => showdownGif(await pokeApi(idOrName));

async function randomShowdownGifUrl(maxTries = 6) {
  for (let i = 0; i < maxTries; i++) {
    try {
      const url = await resolveShowdownGifUrl(randomPokemonId());
      if (url) return url;  // not every Pokemon has a showdown gif
    } catch { /* try another id */ }
  }
  return null;
}

// Resolve a Pokemon (name/id/random) to an image and show it. `kind` = 'gif' | 'sprite'.
// No animated GIF? Fall back to the still back sprite (then front) with a "NO GIF" badge.
async function showPokemon(res, value, kind) {
  try {
    stopAuto();
    const id = normalizePokemon(value);
    if (!/^[a-z0-9-]{1,40}$/i.test(id)) {
      return res.status(400).json({ success: false, message: 'Use a Pokémon name, number, or "random".' });
    }
    const data = await pokeApi(id);
    if (!data) return res.status(404).json({ success: false, message: `No Pokémon found for "${id}".` });
    const name = data.name ?? id;
    const back = data.sprites?.back_default;
    const front = data.sprites?.front_default;

    if (kind === 'sprite') {
      if (!front) return res.status(404).json({ success: false, message: `No sprite for ${name}.` });
      currPokemonMatrixId = id;
      return respondWithDisplay(res, { cmd: 'show', src: front }, `Showing sprite for ${name}`);
    }
    const gif = showdownGif(data);
    if (gif) {
      currPokemonMatrixId = id;
      return respondWithDisplay(res, { cmd: 'show', src: gif }, `Showing GIF for ${name}`);
    }
    const still = back || front;
    if (!still) return res.status(404).json({ success: false, message: `No GIF or sprite for ${name}.` });
    currPokemonMatrixId = id;
    return respondWithDisplay(res, { cmd: 'show', src: still, badge: 'NO GIF' },
      `No animated GIF for ${name}; showing a still sprite instead.`);
  } catch (err) {
    console.error('showPokemon failed:', err);
    res.status(502).json({ success: false, message: 'Could not reach the Pokémon database (PokeAPI).' });
  }
}

// === Pokemon Routes ===
app.post('/poke-gif/:pokemon', (req, res) => showPokemon(res, req.params.pokemon, 'gif'));
app.post('/poke-sprite/:pokemon', (req, res) => showPokemon(res, req.params.pokemon, 'sprite'));
app.post('/pokemon-gif', (req, res) => showPokemon(res, req.body?.pokeurl, 'gif'));
app.post('/pokemon-sprite', (req, res) => showPokemon(res, req.body?.pokeurl, 'sprite'));

// === Local file display (shared by gifs/ and media/) ===
function showRandomFrom(res, files, dir, label, fit) {
  if (!files.length) return res.status(404).json({ success: false, message: `No ${label} found.` });
  stopAuto();
  const file = files[Math.floor(Math.random() * files.length)];
  respondWithDisplay(res, { cmd: 'show', src: path.join(dir, file), ...(fit ? { fit } : {}) },
    `Showing ${file}`);
}

function startFileCycle(req, res, files, dir, mode, label, fit) {
  const interval = req.params.interval ? parseInt(req.params.interval, 10) : DEFAULT_CYCLE_INTERVAL_MS;
  if (isNaN(interval) || interval <= 0) {
    return res.status(400).json({ success: false, message: 'Invalid interval value' });
  }
  if (!files.length) return res.status(404).json({ success: false, message: `No ${label} found.` });
  stopAuto();
  let i = 0;
  const tick = () => { showSrc(path.join(dir, files[i % files.length]), fit); i++; };
  tick();
  autoTimer = setInterval(tick, interval);
  autoMode = mode;
  res.json({ success: true, message: `Cycling ${files.length} ${label} every ${interval}ms` });
}

// === Local Gif Routes (gifs/) ===
app.post('/play-gif/random', (req, res) => showRandomFrom(res, listGifs(), GIF_DIR, 'gifs'));
app.post('/play-gif/gif-cycle', (req, res) => startFileCycle(req, res, listGifs(), GIF_DIR, 'gifcycle', 'gifs'));
app.post('/play-gif/gif-cycle/:interval', (req, res) => startFileCycle(req, res, listGifs(), GIF_DIR, 'gifcycle', 'gifs'));

// Show a specific gif from gifs/ by name (uses the global fit, like random/cycle do).
app.post('/gif/:filename', (req, res) => {
  const name = req.params.filename;
  if (name !== path.basename(name) || path.extname(name).toLowerCase() !== '.gif') {
    return res.status(400).json({ success: false, message: 'Invalid filename — a bare name with a .gif extension.' });
  }
  const full = path.join(GIF_DIR, name);
  if (!fs.existsSync(full)) {
    return res.status(404).json({ success: false, message: `Not found in gifs/: ${name}` });
  }
  stopAuto();
  respondWithDisplay(res, { cmd: 'show', src: full }, `Showing ${name}`);
});

// === Local media (saved files in media/, shown by name) ===
const MEDIA_EXTS = new Set(['.gif', '.png', '.jpg', '.jpeg', '.webp', '.bmp']);

const listMedia = () => {
  try {
    return fs.readdirSync(MEDIA_DIR)
      .filter((f) => MEDIA_EXTS.has(path.extname(f).toLowerCase()))
      .sort();
  } catch {
    return [];
  }
};

// === Static assets (same-origin, so the dashboard needs no CORS / API base) ===
// The dashboard SPA at "/", plus read-only byte access to media/ and gifs/ so the gallery
// can show thumbnails (<img src="/media/foo.png">). These only handle GET/HEAD, so the POST
// action routes below (/local/:filename etc.) are unaffected.
app.use(express.static(PUBLIC_DIR));
app.use('/media', express.static(MEDIA_DIR));
app.use('/gifs', express.static(GIF_DIR));

// List the gifs/ playlist (mirrors GET /local for media/); the gallery needs the filenames.
app.get('/gif-list', (req, res) => {
  res.status(200).json({ success: true, dir: 'gifs', files: listGifs() });
});

app.get('/local', (req, res) => {
  res.status(200).json({ success: true, dir: 'media', files: listMedia() });
});

// Literal routes must be registered before /local/:filename so they aren't read as names.
// Saved media always uses 'fit' so a saved image is never accidentally cropped.
app.post('/local/random', (req, res) => showRandomFrom(res, listMedia(), MEDIA_DIR, 'media files', 'fit'));
app.post('/local/cycle', (req, res) => startFileCycle(req, res, listMedia(), MEDIA_DIR, 'mediacycle', 'media files', 'fit'));
app.post('/local/cycle/:interval', (req, res) => startFileCycle(req, res, listMedia(), MEDIA_DIR, 'mediacycle', 'media files', 'fit'));

app.post('/local/:filename', (req, res) => {
  const name = req.params.filename;
  // basename only (no path traversal) + a supported image/gif extension
  if (name !== path.basename(name) || !MEDIA_EXTS.has(path.extname(name).toLowerCase())) {
    return res.status(400).json({
      success: false,
      message: 'Invalid filename — a bare name with a .gif/.png/.jpg/.jpeg/.webp/.bmp extension.',
    });
  }
  const full = path.join(MEDIA_DIR, name);
  if (!fs.existsSync(full)) {
    return res.status(404).json({ success: false, message: `Not found in media/: ${name}` });
  }
  stopAuto();
  // saved media uses 'fit' so it's never accidentally cropped
  respondWithDisplay(res, { cmd: 'show', src: full, fit: 'fit' }, `Showing ${name}`);
});

// === Arbitrary URL Route ===
app.post('/show-url', (req, res) => {
  const url = req.body?.url;
  if (!url || !/^https?:\/\//i.test(url)) {
    return res.status(400).json({
      success: false,
      message: 'Provide a valid http(s) image/gif URL in the JSON body as { "url": "..." }.',
    });
  }
  stopAuto();
  respondWithDisplay(res, { cmd: 'show', src: url });
});

// === Message / Text Route ===
app.post('/message', (req, res) => {
  const body = req.body || {};
  const lines = Array.isArray(body.lines) ? body.lines : null;
  const text = body.text;
  if (!lines && (text === undefined || text === null || String(text).trim() === '')) {
    return res.status(400).json({
      success: false,
      message: 'Provide "text" (string, \\n for line breaks) or "lines" (array).',
    });
  }
  // Optional caption background. `over` is an http(s) URL; `over_local` is a media/ filename
  // we resolve to an absolute path (the daemon's `over` decoder accepts a local file path).
  let over = body.over;
  if (body.over_local) {
    const name = String(body.over_local);
    if (name !== path.basename(name) || !MEDIA_EXTS.has(path.extname(name).toLowerCase())) {
      return res.status(400).json({ success: false, message: 'Invalid over_local filename.' });
    }
    const full = path.join(MEDIA_DIR, name);
    if (!fs.existsSync(full)) {
      return res.status(404).json({ success: false, message: `Not found in media/: ${name}` });
    }
    over = full;
  }

  stopAuto();
  respondWithDisplay(res, {
    cmd: 'message',
    text: lines ?? String(text),         // string, or array of strings / {text,color,size}
    scroll: !!body.scroll,
    direction: body.direction || 'left', // left | right | up | down
    speed: body.speed ?? 2,
    color: body.color,                   // optional [r,g,b] default for lines
    bg: body.bg,                         // optional [r,g,b]
    align: body.align || 'center',       // horizontal: left | center | right
    valign: body.valign || 'middle',     // vertical: top | middle | bottom (per-line too)
    wrap: !!body.wrap,                   // word-wrap to fit width
    font_size: body.font_size,           // optional int; auto-fit (static) if omitted
    char_per_line: !!body.char_per_line, // vertical scroll: one character per row
    outline: body.outline,               // optional [r,g,b] text outline; over defaults to black
    outline_width: body.outline_width,   // optional int (default 2)
    hold: body.hold,                     // static: show N seconds then revert to previous
    loops: body.loops,                   // scroll: N passes then revert to previous
    over,                                // http(s) url OR resolved local media path
  });
});

// === Random Pokemon Cycle (seamless via the daemon) ===
async function startPokeCycle(req, res) {
  const interval = req.params.interval ? parseInt(req.params.interval, 10) : DEFAULT_CYCLE_INTERVAL_MS;
  if (isNaN(interval) || interval <= 0) {
    return res.status(400).json({ success: false, message: 'Invalid interval value' });
  }
  stopAuto();
  const tick = async () => {
    const url = await randomShowdownGifUrl();
    if (url) showSrc(url);
    else console.warn('poke-cycle: no showdown gif this round');
  };
  tick();
  autoTimer = setInterval(tick, interval);
  autoMode = 'cycle';
  res.json({ success: true, message: `Random Pokemon cycle every ${interval}ms` });
}
app.post('/poke-cycle', startPokeCycle);
app.post('/poke-cycle/:interval', startPokeCycle);

app.post('/stop-cycle', (req, res) => {
  if (autoMode === 'cycle' || autoMode === 'gifcycle' || autoMode === 'mediacycle') {
    stopAuto();
    return res.json({ success: true, message: 'Cycle stopped.' });
  }
  res.status(400).json({ success: false, message: 'No active cycle to stop.' });
});

// === Poll Routes (general poller; configured in config.json "poller") ===
// Fetches poller.url, reads poller.json_field, and when the value changes runs poller.action:
//   "text"      -> show the value as a static message
//   "image_url" -> the value is an http(s) image/gif URL to show
//   "gif"       -> the value is a filename in gifs/
const pollConfigured = () => /^https?:\/\//i.test(POLLER.url ?? '');

function onPolledValue(value) {
  const v = String(value);
  switch (POLLER.action) {
    case 'image_url':
      if (/^https?:\/\//i.test(v)) showSrc(v);
      else console.error(`poll: value is not an http(s) URL: ${v}`);
      break;
    case 'gif': {
      const full = path.join(GIF_DIR, path.basename(v));
      if (fs.existsSync(full)) showSrc(full);
      else console.error(`poll: no such gif in gifs/: ${v}`);
      break;
    }
    case 'text':
    default:
      sendCmd({ cmd: 'message', text: v });
  }
}

app.post(['/start-poll', '/start-poll/:interval'], (req, res) => {
  if (!pollConfigured()) {
    return res.status(400).json({ success: false, message: 'Set poller.url in config.json first.' });
  }
  const interval = req.params.interval ? parseInt(req.params.interval, 10) : DEFAULT_POLL_INTERVAL_MS;
  if (isNaN(interval) || interval <= 0) {
    return res.status(400).json({ success: false, message: 'Invalid interval value' });
  }
  stopAuto();
  lastPolledValue = undefined;
  const tick = async () => {
    lastPolledValue = await pollURL(POLLER.url, POLLER.json_field, lastPolledValue, onPolledValue);
  };
  tick();
  autoTimer = setInterval(tick, interval);
  autoMode = 'poll';
  res.json({ success: true, message: `Polling every ${interval}ms` });
});

app.post('/stop-poll', (req, res) => {
  if (autoMode === 'poll') {
    stopAuto();
    return res.json({ success: true, message: 'Polling stopped.' });
  }
  res.status(400).json({ success: false, message: 'No active poll to stop.' });
});

app.get('/poll-status', (req, res) => {
  res.status(200).json({
    mode: autoMode ?? 'none',
    running: autoMode !== null,
    currentPokemon: currPokemonMatrixId ?? 'none',
    lastPolledValue: lastPolledValue ?? 'none',
    layout: LAYOUT,
    brightness,
    maxBrightness: BRIGHTNESS_MAX,
    powerRoutes: ENABLE_POWER_ROUTES,
    flipped,
    speed: playbackSpeed,
    fit: fitMode,
  });
});

// === Brightness (capped at config matrix.max_brightness) ===
function applyBrightness(res, value) {
  const v = Math.max(BRIGHTNESS_MIN, Math.min(BRIGHTNESS_MAX, value));
  brightness = v;
  sendCmd({ cmd: 'brightness', value: v });
  res.json({ success: true, message: `Brightness set to ${v}` });
}
// up/down must be registered before :percent so they aren't parsed as a percent.
app.post('/brightness/up', (req, res) => applyBrightness(res, brightness + BRIGHTNESS_STEP));
app.post('/brightness/down', (req, res) => applyBrightness(res, brightness - BRIGHTNESS_STEP));
app.post('/brightness/:percent', (req, res) => {
  const v = parseInt(req.params.percent, 10);
  if (isNaN(v)) return res.status(400).json({ success: false, message: `Invalid percent (1-${BRIGHTNESS_MAX}).` });
  applyBrightness(res, v);
});

// === Horizontal flip (mirror the display left-to-right) ===
function applyFlip(res, value) {
  flipped = value;
  sendCmd({ cmd: 'flip', value: flipped });
  res.json({ success: true, message: `Horizontal flip ${flipped ? 'on' : 'off'}` });
}
app.post('/flip', (req, res) => applyFlip(res, !flipped));         // toggle
app.post('/flip/:state', (req, res) => {
  const s = String(req.params.state).toLowerCase();
  applyFlip(res, s === 'on' ? true : s === 'off' ? false : !flipped);
});

// === Playback speed (affects gifs + scrolling text; 100 = normal) ===
function applySpeed(res, value) {
  const v = Math.max(SPEED_MIN, Math.min(SPEED_MAX, value));
  playbackSpeed = v;
  sendCmd({ cmd: 'speed', value: v });
  res.json({ success: true, message: `Playback speed ${v}%` });
}
// up/down before :percent so they aren't parsed as a percent.
app.post('/speed/up', (req, res) => applySpeed(res, playbackSpeed + SPEED_STEP));
app.post('/speed/down', (req, res) => applySpeed(res, playbackSpeed - SPEED_STEP));
app.post('/speed/:percent', (req, res) => {
  const v = parseInt(req.params.percent, 10);
  if (isNaN(v)) return res.status(400).json({ success: false, message: 'Invalid percent (25-400).' });
  applySpeed(res, v);
});

// === Image fit mode (fill = cover/crop, the default; fit = letterbox) ===
app.post('/fit/:mode', (req, res) => {
  const mode = String(req.params.mode).toLowerCase();
  if (mode !== 'fit' && mode !== 'fill') {
    return res.status(400).json({ success: false, message: 'Mode must be "fit" or "fill".' });
  }
  fitMode = mode;
  sendCmd({ cmd: 'fit', value: mode });
  res.json({ success: true, message: `Image fit mode: ${mode}` });
});

// === System Routes ===
app.post('/stop', (req, res) => {
  stopAuto();
  blank();  // panel goes dark but the daemon keeps running
  res.json({ success: true, message: 'Display blanked; auto-changers stopped.' });
});

// Shutdown/reboot are off unless config.json sets api.enable_power_routes: true.
// The service runs as root, so no sudo is needed.
function powerRoute(command, label) {
  return async (req, res) => {
    if (!ENABLE_POWER_ROUTES) {
      return res.status(403).json({ success: false, message: 'Power routes are disabled (api.enable_power_routes).' });
    }
    try {
      res.json({ success: true, message: `${label}...` });
      console.log(`${label} initiated`);
      await execAsync(command);
    } catch (err) {
      console.error(`${label} failed:`, err);
    }
  };
}
app.post('/shutdown', powerRoute('/sbin/shutdown now', 'Shutting down'));
app.post('/reboot', powerRoute('/sbin/reboot', 'Rebooting'));

// === Endpoint list ===
// "/" serves the dashboard (express.static(PUBLIC_DIR) above); the machine-readable list
// lives here at /endpoints.
app.get('/endpoints', (req, res) => {
  res.status(200).json({
    note: 'A single persistent matrix daemon owns the panel(s); all display changes are seamless.',
    endpoint_info: {
      dashboard: { url: '/', type: 'GET', use: 'The control dashboard (single-page UI).' },
      endpoints: { url: '/endpoints', type: 'GET', use: 'This list. No effect on the matrix.' },
      stop: { url: '/stop', type: 'POST', use: 'Blank the panel and stop any poll/cycle (daemon keeps running).' },
      poke_gif: { url: '/poke-gif/:pokemon', type: 'POST', use: 'Show a pokemon gif (Name, ID, or random).' },
      poke_sprite: { url: '/poke-sprite/:pokemon', type: 'POST', use: 'Show a pokemon static sprite (Name, ID, or random).' },
      pokemon_gif: { url: '/pokemon-gif', type: 'POST', use: 'Show a pokemon gif via JSON body { pokeurl }.' },
      pokemon_sprite: { url: '/pokemon-sprite', type: 'POST', use: 'Show a pokemon sprite via JSON body { pokeurl }.' },
      show_url: { url: '/show-url', type: 'POST', use: 'Display any http(s) image/gif URL. JSON body { url }.' },
      message: { url: '/message', type: 'POST', use: 'Show text. JSON body { text|lines, color, bg, align, valign, outline, outline_width, wrap, font_size, scroll, direction, speed, char_per_line, hold, loops, over, over_local }. over = http(s) caption bg; over_local = media/ filename caption bg. See endpoints.md.' },
      random_gif: { url: '/play-gif/random', type: 'POST', use: 'Show a random local gif from gifs/.' },
      gif_cycle: { url: '/play-gif/gif-cycle/:interval', type: 'POST', use: 'Cycle gifs/ every :interval ms (default 10000).' },
      gif_list: { url: '/gif-list', type: 'GET', use: 'List gifs in gifs/ (for the dashboard gallery).' },
      gif_show: { url: '/gif/:filename', type: 'POST', use: 'Show a specific gif from gifs/ by name.' },
      local_list: { url: '/local', type: 'GET', use: 'List saved files in media/.' },
      local_show: { url: '/local/:filename', type: 'POST', use: 'Show a saved file from media/ by name (gif/png/jpg/webp/bmp). Always uses fit (never cropped).' },
      local_random: { url: '/local/random', type: 'POST', use: 'Show a random file from media/ (always fit).' },
      local_cycle: { url: '/local/cycle/:interval', type: 'POST', use: 'Cycle media/ every :interval ms (default 10000; always fit).' },
      poke_cycle: { url: '/poke-cycle/:interval', type: 'POST', use: 'Seamless new random pokemon gif every :interval ms (default 10000).' },
      stop_cycle: { url: '/stop-cycle', type: 'POST', use: 'Stop the gif/pokemon cycle.' },
      start_poll: { url: '/start-poll/:interval', type: 'POST', use: 'Poll config poller.url every :interval ms; show poller.json_field when it changes (poller.action: text | image_url | gif).' },
      stop_poll: { url: '/stop-poll', type: 'POST', use: 'Stop polling.' },
      poll_status: { url: '/poll-status', type: 'GET', use: 'Report mode, current pokemon, last polled value, layout, brightness (and cap), flip, speed, fit.' },
      brightness_set: { url: '/brightness/:percent', type: 'POST', use: 'Set brightness 1-max (capped at config matrix.max_brightness).' },
      brightness_up: { url: '/brightness/up', type: 'POST', use: 'Increase brightness by 10 (up to the cap).' },
      brightness_down: { url: '/brightness/down', type: 'POST', use: 'Decrease brightness by 10 (min 1).' },
      flip: { url: '/flip', type: 'POST', use: 'Toggle horizontal flip. /flip/on|off|toggle to set explicitly.' },
      speed_set: { url: '/speed/:percent', type: 'POST', use: 'Set playback speed 25-400% (gifs + scroll; 100 = normal).' },
      speed_up: { url: '/speed/up', type: 'POST', use: 'Increase playback speed by 25% (max 400).' },
      speed_down: { url: '/speed/down', type: 'POST', use: 'Decrease playback speed by 25% (min 25).' },
      fit: { url: '/fit/:mode', type: 'POST', use: 'Image scaling: fill (cover+crop, default) or fit (letterbox).' },
      shutdown: { url: '/shutdown', type: 'POST', use: 'Shut down the Raspberry Pi (only if api.enable_power_routes is true).' },
      reboot: { url: '/reboot', type: 'POST', use: 'Reboot the Raspberry Pi (only if api.enable_power_routes is true).' },
    },
  });
});

// === Startup display (config.json "startup") ===
// mode: "gif_cycle" (default) | "gif" (args[0] = filename) | "url" (args[0] = http(s) URL)
//       | "pokemon" (args[0] = name/id/"random") | "message" (args[0] = text) | "blank"
async function runStartup() {
  const arg = (STARTUP.args ?? [])[0];
  const gifs = listGifs();
  try {
    switch (STARTUP.mode) {
      case 'blank': blank(); break;
      case 'gif':
        if (arg && gifs.includes(path.basename(arg))) { showSrc(path.join(GIF_DIR, path.basename(arg))); break; }
        throw new Error(`startup gif not found: ${arg}`);
      case 'url':
        if (/^https?:\/\//i.test(arg ?? '')) { showSrc(arg); break; }
        throw new Error('startup url must be http(s)');
      case 'pokemon': {
        const url = await resolveShowdownGifUrl(normalizePokemon(arg ?? 'random'));
        if (url) { showSrc(url); break; }
        throw new Error(`no gif for pokemon ${arg}`);
      }
      case 'message': sendCmd({ cmd: 'message', text: String(arg ?? 'HELLO') }); break;
      case 'gif_cycle':
      default: {
        if (!gifs.length) throw new Error('gifs/ is empty');
        let i = 0;
        const tick = () => { showSrc(path.join(GIF_DIR, gifs[i % gifs.length])); i++; };
        tick();
        autoTimer = setInterval(tick, DEFAULT_CYCLE_INTERVAL_MS);
        autoMode = 'gifcycle';
      }
    }
    console.log(`Startup display: ${STARTUP.mode ?? 'gif_cycle'}`);
  } catch (err) {
    console.error(`Startup display failed (${err.message}); showing a message instead.`);
    sendCmd({ cmd: 'message', text: 'MATRIX\nREADY' });
  }
}

const server = app.listen(PORT, HOST, async (err) => {
  // Express 5 calls this callback on errors too (e.g. port already in use).
  if (err) {
    console.error(`Could not start on ${HOST}:${PORT}: ${err.message}`);
    process.exit(1);
  }
  console.log(`Matrix API listening on http://${HOST}:${PORT} (layout: ${LAYOUT})`);

  // Kill any stray daemon from a previous run of THIS project, then start a fresh one.
  try { await execAsync(`pkill -f "${DAEMON}"`); } catch { /* none running */ }
  daemonProc = startDaemon();
  runStartup();
});

// === Graceful shutdown ===
function gracefulExit(signal) {
  console.log(`Received ${signal}, shutting down server...`);
  shuttingDown = true;
  stopAuto();
  if (daemonProc) { try { daemonProc.kill('SIGTERM'); } catch { /* already gone */ } }
  server.close(() => process.exit(0));
}

process.on('SIGINT', () => gracefulExit('SIGINT'));
process.on('SIGTERM', () => gracefulExit('SIGTERM'));
