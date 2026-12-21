#!/usr/bin/env bash
#
# Smoke test for the matrix-api DAEMON model. RUN ON THE PI, after install.sh.
# Verifies everything that can be checked without eyeballing the panel: imports, the single
# persistent daemon, display routes, show-url, brightness cap, flip, cycle/poll
# lifecycle, stop=blank, and graceful shutdown. Leaves the service running normally.
#
# Usage: bash tools/test_matrix_api.sh

set -u

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPTS="$PROJECT_DIR/scripts"
SERVICE="matrix-api.service"
PY="$PROJECT_DIR/.venv/bin/python3"; [ -x "$PY" ] || PY=python3
PORT=$(python3 -c "import json,os;p='$PROJECT_DIR/config.json';p=p if os.path.exists(p) else '$PROJECT_DIR/config.example.json';print(json.load(open(p)).get('api',{}).get('port',8000))")
BASE="http://localhost:$PORT"
GIF_URL="https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/other/showdown/25.gif"

PASS=0
FAIL=0
green() { printf '\033[32m%s\033[0m\n' "$1"; }
red()   { printf '\033[31m%s\033[0m\n' "$1"; }
ok()    { green "  PASS: $1"; PASS=$((PASS + 1)); }
bad()   { red   "  FAIL: $1"; FAIL=$((FAIL + 1)); }
hr()    { echo "------------------------------------------------------------"; }

# Count the daemon process.
daemon_count() { pgrep -fc "python3 .*matrix_daemon.py"; }
api_ok() { curl -s -X POST "$1" | grep -q '"success":true'; }
wait_for_api() { for _ in $(seq 1 20); do curl -s -o /dev/null "$BASE/" && return 0; sleep 0.5; done; return 1; }

echo "matrix-api daemon smoke test  ($(date))"
hr

# [1] Python imports + daemon present
echo "[1] Python + files"
(cd "$SCRIPTS" && "$PY" -c "import matrix_core" 2>/dev/null) && ok "matrix_core imports" || bad "matrix_core import failed"
"$PY" -c "import rgbmatrix" 2>/dev/null && ok "rgbmatrix imports" || bad "rgbmatrix import failed"
[ -f "$SCRIPTS/matrix_daemon.py" ] && ok "matrix_daemon.py present" || bad "matrix_daemon.py missing"
"$PY" -c "import PIL" 2>/dev/null && ok "Pillow imports" || bad "Pillow import failed"
hr

# [2] Service + API
echo "[2] Service + API"
sudo systemctl restart "$SERVICE"
if wait_for_api; then ok "API responds"; else bad "API did not respond after restart"; fi
hr

# [3] Exactly one daemon owns the matrix
echo "[3] Daemon process"
sleep 2
DC=$(daemon_count)
if [ "$DC" -eq 1 ]; then ok "exactly one matrix_daemon.py running"; else bad "expected 1 daemon, found $DC"; fi
hr

# [4] Display routes succeed AND do not spawn per-display processes
echo "[4] Display routes"
api_ok "$BASE/poke-gif/pikachu"      && ok "poke-gif -> success"      || bad "poke-gif failed"
api_ok "$BASE/poke-sprite/charizard" && ok "poke-sprite -> success"   || bad "poke-sprite failed"
api_ok "$BASE/play-gif/random"       && ok "play-gif/random -> success" || bad "play-gif/random failed"
sleep 1
DC=$(daemon_count)
if [ "$DC" -eq 1 ]; then ok "still one daemon (no spawn-per-display)"; else bad "daemon count changed: $DC"; fi
hr

# [5] show-url + bad url
echo "[5] show-url"
curl -s -X POST "$BASE/show-url" -H "Content-Type: application/json" -d "{\"url\":\"$GIF_URL\"}" | grep -q '"success":true' \
  && ok "show-url -> success" || bad "show-url failed"
CODE=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE/show-url" -H "Content-Type: application/json" -d '{"url":"nope"}')
[ "$CODE" = "400" ] && ok "bad url -> 400" || bad "bad url -> $CODE (expected 400)"
hr

# [5c] Local media
echo "[5c] Local media"
curl -s "$BASE/local" | grep -q '"success":true' && ok "GET /local lists media/" || bad "GET /local failed"
RC=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE/local/random")
if [ "$RC" = "200" ] || [ "$RC" = "404" ]; then ok "/local/random responds ($RC; 404 = empty media/)"; else bad "/local/random -> $RC"; fi
NF=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE/local/__nope__.png")
[ "$NF" = "404" ] && ok "missing media file -> 404" || bad "missing media -> $NF (expected 404)"
BF=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE/local/..%2Fserver.js")
if [ "$BF" = "400" ] || [ "$BF" = "404" ]; then ok "path-traversal filename rejected ($BF)"; else bad "traversal not rejected ($BF)"; fi
hr

# [5b] Message
echo "[5b] Message"
curl -s -X POST "$BASE/message" -H "Content-Type: application/json" -d '{"text":"HELLO\nWORLD"}' | grep -q '"success":true' \
  && ok "static message -> success" || bad "static message failed"
curl -s -X POST "$BASE/message" -H "Content-Type: application/json" -d '{"text":"scroll test","scroll":true,"direction":"left"}' | grep -q '"success":true' \
  && ok "scrolling message -> success" || bad "scrolling message failed"
curl -s -X POST "$BASE/message" -H "Content-Type: application/json" -d '{"lines":[{"text":"LIVE","color":[255,0,0],"size":24},{"text":"hi"}],"align":"left","wrap":true}' | grep -q '"success":true' \
  && ok "per-line/align/wrap message -> success" || bad "styled message failed"
curl -s -X POST "$BASE/message" -H "Content-Type: application/json" -d '{"text":"HELLO","scroll":true,"direction":"up","char_per_line":true,"font_size":24}' | grep -q '"success":true' \
  && ok "vertical char-per-line message -> success" || bad "char-per-line message failed"
curl -s -X POST "$BASE/message" -H "Content-Type: application/json" -d '{"lines":[{"text":"TOP","valign":"top"},{"text":"BOT","valign":"bottom"}],"outline":[0,0,0]}' | grep -q '"success":true' \
  && ok "split valign + outline message -> success" || bad "split/outline message failed"
curl -s -X POST "$BASE/message" -H "Content-Type: application/json" -d '{"text":"BRB","hold":2}' | grep -q '"success":true' \
  && ok "timed message (hold) -> success" || bad "timed message failed"
curl -s -X POST "$BASE/message" -H "Content-Type: application/json" -d "{\"text\":\"HI\",\"over\":\"$GIF_URL\"}" | grep -q '"success":true' \
  && ok "caption over gif -> success" || bad "caption-over-gif failed"
MCODE=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE/message" -H "Content-Type: application/json" -d '{}')
[ "$MCODE" = "400" ] && ok "empty message -> 400" || bad "empty message -> $MCODE (expected 400)"
OLC=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE/message" -H "Content-Type: application/json" -d '{"text":"hi","over_local":"__nope__.png"}')
[ "$OLC" = "404" ] && ok "over_local missing file -> 404" || bad "over_local missing -> $OLC (expected 404)"
hr

# [5d] Dashboard + listing endpoints
echo "[5d] Dashboard + lists"
curl -s "$BASE/" | grep -qi "<!doctype html" && ok "GET / serves the dashboard" || bad "GET / did not serve HTML"
ECODE=$(curl -s -o /dev/null -w "%{http_code}" "$BASE/style.css")
[ "$ECODE" = "200" ] && ok "static asset (style.css) served" || bad "style.css -> $ECODE (expected 200)"
curl -s "$BASE/endpoints" | grep -q '"endpoint_info"' && ok "GET /endpoints returns the JSON list" || bad "GET /endpoints failed"
curl -s "$BASE/gif-list"  | grep -q '"dir":"gifs"'     && ok "GET /gif-list lists gifs/"          || bad "GET /gif-list failed"
GFC=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE/gif/__nope__.gif")
[ "$GFC" = "404" ] && ok "/gif missing file -> 404" || bad "/gif missing -> $GFC (expected 404)"
GFB=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE/gif/notagif.png")
[ "$GFB" = "400" ] && ok "/gif bad extension -> 400" || bad "/gif bad ext -> $GFB (expected 400)"
hr

# [6] Brightness (capped at config matrix.max_brightness)
echo "[6] Brightness"
CAP=$(curl -s "$BASE/poll-status" | python3 -c "import sys,json;print(json.load(sys.stdin).get('maxBrightness',90))")
api_ok "$BASE/brightness/30" && ok "set brightness 30" || bad "set brightness failed"
curl -s "$BASE/poll-status" | grep -q '"brightness":30' && ok "status shows 30" || bad "brightness not reflected"
api_ok "$BASE/brightness/999" && ok "set brightness 999 (request ok)" || bad "set brightness 999 failed"
curl -s "$BASE/poll-status" | grep -q "\"brightness\":$CAP" && ok "clamped to $CAP" || bad "not clamped to $CAP"
api_ok "$BASE/brightness/up"   && ok "brightness up"   || bad "brightness up failed"
api_ok "$BASE/brightness/down" && ok "brightness down" || bad "brightness down failed"
hr

# [7] Flip
echo "[7] Flip"
api_ok "$BASE/flip/on" && ok "flip on" || bad "flip on failed"
curl -s "$BASE/poll-status" | grep -q '"flipped":true' && ok "status shows flipped" || bad "flip not reflected"
api_ok "$BASE/flip/off" && ok "flip off" || bad "flip off failed"
hr

# [7b] Playback speed
echo "[7b] Playback speed"
api_ok "$BASE/speed/200" && ok "set speed 200%" || bad "set speed failed"
curl -s "$BASE/poll-status" | grep -q '"speed":200' && ok "status shows speed 200" || bad "speed not reflected"
api_ok "$BASE/speed/9999" && ok "set speed 9999 (request ok)" || bad "set speed 9999 failed"
curl -s "$BASE/poll-status" | grep -q '"speed":400' && ok "speed clamped to 400" || bad "speed not clamped to 400"
api_ok "$BASE/speed/up" && ok "speed up" || bad "speed up failed"
api_ok "$BASE/speed/down" && ok "speed down" || bad "speed down failed"
api_ok "$BASE/speed/100" && ok "speed back to 100%" || bad "reset speed failed"
hr

# [7c] Fit mode
echo "[7c] Fit mode"
api_ok "$BASE/fit/fit" && ok "fit -> fit" || bad "fit/fit failed"
curl -s "$BASE/poll-status" | grep -q '"fit":"fit"' && ok "status shows fit=fit" || bad "fit not reflected"
api_ok "$BASE/fit/fill" && ok "fit -> fill" || bad "fit/fill failed"
FCODE=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE/fit/bogus")
[ "$FCODE" = "400" ] && ok "bad fit mode -> 400" || bad "bad fit mode -> $FCODE (expected 400)"
hr

# [8] Cycle + poll lifecycle
echo "[8] Cycle + poll"
api_ok "$BASE/poke-cycle/10000" && ok "poke-cycle started" || bad "poke-cycle failed"
curl -s "$BASE/poll-status" | grep -q '"mode":"cycle"' && ok "mode=cycle" || bad "mode not cycle"
api_ok "$BASE/stop-cycle" && ok "stop-cycle" || bad "stop-cycle failed"
if api_ok "$BASE/start-poll/3000"; then
  ok "start-poll"
  curl -s "$BASE/poll-status" | grep -q '"mode":"poll"' && ok "mode=poll" || bad "mode not poll"
  api_ok "$BASE/stop-poll" && ok "stop-poll" || bad "stop-poll failed"
else
  PC=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE/start-poll/3000")
  [ "$PC" = "400" ] && ok "start-poll refused (poller.url not set, 400)" || bad "start-poll -> $PC"
fi
hr

# [9] Stop blanks but the daemon stays alive
echo "[9] Stop = blank"
api_ok "$BASE/stop" && ok "stop -> success" || bad "stop failed"
sleep 1
DC=$(daemon_count)
if [ "$DC" -eq 1 ]; then ok "daemon still running after stop"; else bad "daemon not running after stop ($DC)"; fi
hr

# [10] Graceful shutdown leaves no orphans
echo "[10] Graceful shutdown"
sudo systemctl stop "$SERVICE"
sleep 2
NODES=$(pgrep -fc "node server.js")
DMN=$(daemon_count)
if [ "$NODES" -eq 0 ] && [ "$DMN" -eq 0 ]; then ok "no orphan node/daemon after stop"; else bad "orphans: node=$NODES daemon=$DMN"; fi
hr

echo "Restoring service..."
sudo systemctl start "$SERVICE"
if wait_for_api; then green "Service back up."; else red "Service did NOT come back up!"; fi
hr

echo "SUMMARY: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
