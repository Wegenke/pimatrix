'use strict';

// Served same-origin by matrix-api, so requests are relative. For local dev against the
// live Pi, set API_BASE to "http://<pi-ip>:8000" (needs CORS enabled on the API).
const API_BASE = '';

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];

// Controls the user is actively touching — skip overwriting them on the next status poll.
const editing = new Set();

// ---- core request + feedback ----
async function api(path, body) {
  const opts = { method: 'POST' };
  if (body !== undefined) {
    opts.headers = { 'Content-Type': 'application/json' };
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(API_BASE + path, opts);
  let data = null;
  try { data = await res.json(); } catch { /* non-JSON / empty */ }
  return { ok: res.ok, status: res.status, data };
}

let toastTimer = null;
function toast(msg, ok = true) {
  const el = $('#toast');
  el.textContent = msg;
  el.className = 'toast show ' + (ok ? 'ok' : 'err');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.className = 'toast'; }, ok ? 3000 : 6000);  // errors stay longer
}

// Fire a POST, surface the result, then refresh the live status.
async function action(path, body) {
  // Show progress: downloads can take a few seconds, and the API now waits for the
  // display to confirm before answering.
  const slow = setTimeout(() => toast('Working…'), 300);
  try {
    const { ok, data } = await api(path, body);
    const success = ok && data?.success !== false;
    clearTimeout(slow);
    toast(data?.message || (success ? 'OK' : 'Request failed'), success);
  } catch (e) {
    clearTimeout(slow);
    toast('Network error: ' + e.message, false);
  }
  refreshStatus();
}

// ---- live status sync ----
function setDot(live) {
  $('#st-dot').className = 'dot ' + (live ? 'live' : 'dead');
}
function setFitUI(mode) {
  $$('#fit-seg button').forEach((b) => b.classList.toggle('on', b.dataset.fit === mode));
}

async function refreshStatus() {
  try {
    const res = await fetch(API_BASE + '/poll-status');
    const s = await res.json();
    setDot(true);
    $('#st-mode').textContent = s.mode;
    $('#st-pokemon').textContent = s.currentPokemon;
    $('#st-bright').textContent = s.brightness;
    $('#st-speed').textContent = s.speed;
    $('#st-flip').textContent = s.flipped ? 'on' : 'off';
    $('#st-fit').textContent = s.fit;
    if (s.maxBrightness) $('#bright').max = s.maxBrightness;
    $('#sys-reboot').hidden = !s.powerRoutes;
    $('#sys-shutdown').hidden = !s.powerRoutes;
    $('#sys-hint').hidden = !s.powerRoutes;
    if (!editing.has('bright')) { $('#bright').value = s.brightness; $('#bright-val').textContent = s.brightness; }
    if (!editing.has('speed')) { $('#speed').value = s.speed; $('#speed-val').textContent = s.speed; }
    if (!editing.has('flip')) $('#flip').checked = s.flipped;
    if (!editing.has('fit')) setFitUI(s.fit);
  } catch {
    setDot(false);
  }
}

// ---- generic [data-act] buttons (plain POST, no body) ----
$$('[data-act]').forEach((btn) => {
  btn.addEventListener('click', () => action(btn.dataset.act));
});

// ---- Display: pokemon + url ----
$$('[data-poke]').forEach((btn) => {
  btn.addEventListener('click', () => {
    const v = $('#poke-input').value.trim();
    if (!v) return toast('Enter a pokemon name or id', false);
    const kind = btn.dataset.poke; // 'gif' | 'sprite'
    action(`/poke-${kind}/${encodeURIComponent(v)}`);
  });
});
// Saved URLs: auto-tracked recents (last 10) + manually pinned favorites, in localStorage
// (per-browser). Rendered as clickable chips under the Show-URL field.
const LS_RECENT = 'pimatrix.recentUrls';
const LS_FAV = 'pimatrix.favUrls';
const URL_LIMIT = 5;

function lsGet(key) { try { return JSON.parse(localStorage.getItem(key)) || []; } catch { return []; } }
function lsSet(key, arr) { try { localStorage.setItem(key, JSON.stringify(arr)); } catch { /* quota/private mode */ } }

function rememberUrl(url) {
  url = url.trim();
  if (!url) return;
  const recents = [url, ...lsGet(LS_RECENT).filter((u) => u !== url)].slice(0, URL_LIMIT);
  lsSet(LS_RECENT, recents);
  renderUrlSaves();
}
function toggleFav(url) {
  const favs = lsGet(LS_FAV);
  lsSet(LS_FAV, favs.includes(url) ? favs.filter((u) => u !== url) : [url, ...favs]);
  renderUrlSaves();
}
function removeRecent(url) {
  lsSet(LS_RECENT, lsGet(LS_RECENT).filter((u) => u !== url));
  renderUrlSaves();
}

function showUrl(url) {
  url = url.trim();
  if (!url) return toast('Enter an image/gif URL', false);
  rememberUrl(url);
  action('/show-url', { url });
}

// Empty the Custom URL input and dismiss any preview.
function clearCustomUrl() {
  $('#url-input').value = '';
  const box = $('#url-preview-box');
  box.hidden = true;
  box.innerHTML = '';
}

function shortUrl(u) {
  try { const p = new URL(u); return (p.hostname + p.pathname).replace(/\/$/, ''); } catch { return u; }
}

// A saved URL renders as a thumbnail tile (the browser fetches the image/gif directly).
function makeUrlTile(url, isFav) {
  const tile = document.createElement('div');
  tile.className = 'thumb urltile';
  tile.title = url;
  tile.addEventListener('click', () => showUrl(url));

  const img = document.createElement('img');
  img.loading = 'lazy';
  img.src = url;
  img.alt = '';
  // Not every saved URL is a direct image (could be an HTML page) — fall back to a glyph.
  img.addEventListener('error', () => { tile.classList.add('broken'); });

  const label = document.createElement('span');
  label.textContent = shortUrl(url);

  const actions = document.createElement('div');
  actions.className = 'tile-actions';
  const cap = document.createElement('button');
  cap.className = 'tcaption';
  cap.textContent = 'T';
  cap.title = 'Add text over this';
  cap.addEventListener('click', (e) => { e.stopPropagation(); captionWithUrl(url); });
  actions.append(cap);
  const star = document.createElement('button');
  star.className = 'tstar' + (isFav ? ' on' : '');
  star.textContent = isFav ? '★' : '☆';
  star.title = isFav ? 'Remove from favorites' : 'Pin to favorites';
  star.addEventListener('click', (e) => { e.stopPropagation(); toggleFav(url); });
  actions.append(star);
  if (!isFav) {
    const del = document.createElement('button');
    del.className = 'tx';
    del.textContent = '✕';
    del.title = 'Remove from recents';
    del.addEventListener('click', (e) => { e.stopPropagation(); removeRecent(url); });
    actions.append(del);
  }

  tile.append(img, label, actions);
  return tile;
}

function renderGalleryInto(wrap, urls, isFav, emptyMsg) {
  wrap.innerHTML = '';
  if (!urls.length) { wrap.innerHTML = `<p class="empty">${emptyMsg}</p>`; return; }
  const grid = document.createElement('div');
  grid.className = 'gallery';
  urls.forEach((u) => grid.append(makeUrlTile(u, isFav)));
  wrap.append(grid);
}

function renderUrlSaves() {
  const favs = lsGet(LS_FAV);
  const recents = lsGet(LS_RECENT).filter((u) => !favs.includes(u)); // don't list a url twice
  renderGalleryInto($('#url-saves'), favs, true, 'No favorites yet — ☆ a recent or preview to pin it.');
  renderGalleryInto($('#url-recents'), recents, false, 'No recent URLs yet.');
}

$('#url-show').addEventListener('click', () => { showUrl($('#url-input').value); clearCustomUrl(); });

// ---- Brightness / Speed sliders ----
function wireSlider(id, valId, route, key) {
  const slider = $(id);
  slider.addEventListener('input', () => { editing.add(key); $(valId).textContent = slider.value; });
  slider.addEventListener('change', () => { action(`${route}/${slider.value}`); editing.delete(key); });
}
wireSlider('#bright', '#bright-val', '/brightness', 'bright');
wireSlider('#speed', '#speed-val', '/speed', 'speed');

// ---- Flip toggle ----
$('#flip').addEventListener('change', async (e) => {
  editing.add('flip');
  await action(`/flip/${e.target.checked ? 'on' : 'off'}`);
  editing.delete('flip');
});

// ---- Fit segmented ----
$$('#fit-seg button').forEach((btn) => {
  btn.addEventListener('click', async () => {
    editing.add('fit');
    setFitUI(btn.dataset.fit);
    await action(`/fit/${btn.dataset.fit}`);
    editing.delete('fit');
  });
});

// ---- Galleries ----
// Inputs are in seconds; the API path wants milliseconds.
function intervalMs(id, fallbackSec = 10) {
  const sec = parseFloat($(id).value);
  const s = Number.isFinite(sec) && sec > 0 ? sec : fallbackSec;
  return Math.round(s * 1000);
}

async function loadGallery(listPath, byteDir, mountId, { show, caption }) {
  const mount = $(mountId);
  try {
    const res = await fetch(API_BASE + listPath);
    const data = await res.json();
    const files = data.files || [];
    if (!files.length) { mount.innerHTML = '<p class="empty">Empty — drop files in ' + byteDir + '/ on the Pi.</p>'; return; }
    mount.innerHTML = '';
    files.forEach((name) => {
      const cell = document.createElement('div');
      cell.className = 'thumb';
      cell.title = name;
      if (show) { cell.classList.add('selectable'); cell.addEventListener('click', () => show(name)); }
      const img = document.createElement('img');
      img.loading = 'lazy';
      img.src = `${API_BASE}/${byteDir}/${encodeURIComponent(name)}`;
      img.alt = name;
      const label = document.createElement('span');
      label.textContent = name;
      cell.append(img, label);
      if (caption) {
        const actions = document.createElement('div');
        actions.className = 'tile-actions';
        const t = document.createElement('button');
        t.className = 'tcaption';
        t.textContent = 'T';
        t.title = 'Add text over this';
        t.addEventListener('click', (e) => { e.stopPropagation(); caption(name); });
        actions.append(t);
        cell.append(actions);
      }
      mount.append(cell);
    });
  } catch (e) {
    mount.innerHTML = '<p class="empty">Failed to load list.</p>';
  }
}

const loadMedia = () => loadGallery('/local', 'media', '#media-gallery',
  { show: (n) => action(`/local/${encodeURIComponent(n)}`), caption: captionWithLocal });
const loadGifs = () => loadGallery('/gif-list', 'gifs', '#gif-gallery',
  { show: (n) => action(`/gif/${encodeURIComponent(n)}`) });

$('#media-refresh').addEventListener('click', () => { loadMedia(); loadOverLocalOptions(); });
$('#gif-refresh').addEventListener('click', loadGifs);
$('#media-cycle').addEventListener('click', () => action(`/local/cycle/${intervalMs('#media-interval')}`));
$('#gif-cycle').addEventListener('click', () => action(`/play-gif/gif-cycle/${intervalMs('#gif-interval')}`));

// ---- Pokémon cycle ----
$('#poke-cycle-start').addEventListener('click', () => action(`/poke-cycle/${intervalMs('#poke-cycle-interval')}`));
// External poll UI is commented out in index.html for now; re-enable both together:
// $('#poll-start').addEventListener('click', () => action(`/start-poll/${intervalMs('#poll-interval', 3)}`));

// ---- Message composer ----
function hexToRgb(hex) {
  const m = hex.replace('#', '');
  return [parseInt(m.slice(0, 2), 16), parseInt(m.slice(2, 4), 16), parseInt(m.slice(4, 6), 16)];
}
function isScrollMode() {
  return $('#msg-mode button.on').dataset.mode === 'scroll';
}

// Mode toggle enables/disables the scroll-only / static-only fields.
$$('#msg-mode button').forEach((btn) => {
  btn.addEventListener('click', () => {
    $$('#msg-mode button').forEach((b) => b.classList.toggle('on', b === btn));
    const scroll = isScrollMode();
    $('.scroll-only').disabled = !scroll;
    $$('.static-only input').forEach((i) => { i.disabled = scroll; });
  });
});
// initial enable/disable state
$('.scroll-only').disabled = !isScrollMode();

// ---- Over (caption background) source picker ----
function updateOverMode() {
  const mode = $('#msg-over-mode').value;
  $('.over-url').hidden = mode !== 'url';
  $('.over-local').hidden = mode !== 'local';
}
$('#msg-over-mode').addEventListener('change', updateOverMode);

async function loadOverLocalOptions() {
  try {
    const res = await fetch(API_BASE + '/local');
    const data = await res.json();
    const sel = $('#msg-over-local');
    const keep = sel.value;
    sel.innerHTML = '<option value="">— pick a file —</option>';
    (data.files || []).forEach((f) => {
      const o = document.createElement('option');
      o.value = f; o.textContent = f;
      sel.append(o);
    });
    sel.value = keep;
  } catch { /* leave as-is */ }
}
function ensureOverLocalOption(name) {
  const sel = $('#msg-over-local');
  if (![...sel.options].some((o) => o.value === name)) {
    const o = document.createElement('option');
    o.value = name; o.textContent = name;
    sel.append(o);
  }
}
function focusComposer() {
  const t = $('#msg-text');
  t.scrollIntoView({ behavior: 'smooth', block: 'center' });
  t.focus();
}
function captionWithUrl(url) {
  $('#msg-over-mode').value = 'url';
  updateOverMode();
  $('#msg-over').value = url;
  focusComposer();
  toast('Caption background set — type your text, then Send');
}
function captionWithLocal(name) {
  $('#msg-over-mode').value = 'local';
  updateOverMode();
  ensureOverLocalOption(name);
  $('#msg-over-local').value = name;
  focusComposer();
  toast('Caption over ' + name + ' — type your text, then Send');
}

function buildMessageBody() {
  const text = $('#msg-text').value;
  if (!text.trim()) return null;
  const scroll = isScrollMode();
  const body = { text, scroll, color: hexToRgb($('#msg-color').value) };

  body.bg = hexToRgb($('#msg-bg').value);
  body.align = $('#msg-align').value;
  body.valign = $('#msg-valign').value;

  const font = $('#msg-font').value;
  if (font) body.font_size = parseInt(font, 10);

  if ($('#msg-outline-on').checked) {
    body.outline = hexToRgb($('#msg-outline').value);
    body.outline_width = parseInt($('#msg-outline-w').value, 10) || 2;
  }
  if ($('#msg-wrap').checked) body.wrap = true;

  if (scroll) {
    body.direction = $('#msg-direction').value;
    body.speed = parseInt($('#msg-speed').value, 10) || 2;
    if ($('#msg-cpl').checked) body.char_per_line = true;
    const loops = $('#msg-loops').value;
    if (loops) body.loops = parseInt(loops, 10);
  } else {
    const hold = $('#msg-hold').value;
    if (hold) body.hold = parseInt(hold, 10);
  }

  const overMode = $('#msg-over-mode').value;
  if (overMode === 'url') {
    const over = $('#msg-over').value.trim();
    if (over) body.over = over;
  } else if (overMode === 'local') {
    const f = $('#msg-over-local').value;
    if (f) body.over_local = f;
  }

  return body;
}

$('#msg-send').addEventListener('click', () => {
  const body = buildMessageBody();
  if (!body) return toast('Enter some text first', false);
  action('/message', body);
});

// "Add text" on the Custom URL row → caption over that URL.
$('#url-caption').addEventListener('click', () => {
  const url = $('#url-input').value.trim();
  if (!url) return toast('Enter a URL first', false);
  captionWithUrl(url);
});

// "Preview" — load the image/gif in the browser only (no matrix command), with quick actions.
function previewUrl(url) {
  url = url.trim();
  if (!url) return toast('Enter a URL first', false);
  const box = $('#url-preview-box');
  box.hidden = false;
  box.innerHTML = '';

  const img = document.createElement('img');
  img.src = url;
  img.alt = 'preview';
  img.addEventListener('error', () => {
    box.innerHTML = '<p class="hint">Couldn\'t load a preview — the URL may not be a direct image/gif, or the host blocks hotlinking. It can still be shown on the panel (the Pi fetches it server-side).</p>';
  });

  const actions = document.createElement('div');
  actions.className = 'preview-actions';
  const mkBtn = (label, cls, fn) => {
    const b = document.createElement('button');
    b.textContent = label;
    if (cls) b.className = cls;
    b.addEventListener('click', fn);
    return b;
  };
  const favLabel = () => (lsGet(LS_FAV).includes(url) ? '★ Favorited' : '☆ Favorite');
  const fav = mkBtn(favLabel(), 'ghost', () => { toggleFav(url); fav.textContent = favLabel(); });
  actions.append(
    mkBtn('Add text', 'ghost', () => captionWithUrl(url)),
    fav,
    mkBtn('Clear', 'ghost', clearCustomUrl),
  );

  box.append(img, actions);
}
$('#url-preview').addEventListener('click', () => previewUrl($('#url-input').value));
$('#url-clear').addEventListener('click', clearCustomUrl);

// ---- System (confirm destructive) ----
$('#sys-reboot').addEventListener('click', () => {
  if (confirm('Reboot the Raspberry Pi now?')) action('/reboot');
});
$('#sys-shutdown').addEventListener('click', () => {
  if (confirm('Shut down the Raspberry Pi now? You will need physical access to power it back on.')) action('/shutdown');
});

// ---- boot ----
loadMedia();
loadGifs();
loadOverLocalOptions();
updateOverMode();
renderUrlSaves();
refreshStatus();
setInterval(refreshStatus, 3000);
