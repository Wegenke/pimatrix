#!/usr/bin/env bash
#
# pimatrix installer for Raspberry Pi OS (Bookworm or newer).
#
#   sudo ./install.sh            # interactive (recommended the first time)
#   sudo ./install.sh --yes      # accept every default, no questions
#
# Safe to run again: it skips what's already done and never overwrites config.json.
# What it does:
#   1. Installs system packages (Python, Node.js, build tools, fonts).
#   2. Builds the LED matrix library (hzeller/rpi-rgb-led-matrix) into ./.venv
#   3. Installs the API's Node packages.
#   4. Creates config.json from your answers (adapter type, brightness, port).
#   5. Turns off onboard audio (it conflicts with the LED timing) and optionally
#      reserves a CPU core for the display.
#   6. Panel setup: one panel or four, how they're wired, checked on the panels.
#   7. Optionally renames the Pi to "matrixpi" (http://matrixpi.local:8000).
#   8. Installs and enables the matrix-api service so everything starts at boot.

set -euo pipefail

# ---------------------------------------------------------------- helpers ---
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ASSUME_YES=0
for arg in "$@"; do
  case "$arg" in
    -y|--yes) ASSUME_YES=1 ;;
    -h|--help) sed -n '2,19p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)"; exit 1 ;;
  esac
done

bold()  { printf '\033[1m%s\033[0m\n' "$*"; }
info()  { printf '  %s\n' "$*"; }
ok()    { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn()  { printf '  \033[33m!\033[0m %s\n' "$*"; }
fail()  { printf '\n\033[31mError:\033[0m %s\n' "$*" >&2; exit 1; }
step()  { printf '\n'; bold "[$1] $2"; }

# ask "Question" "default"  -> echoes the answer (default when --yes or no terminal)
ask() {
  local q="$1" def="$2" ans=""
  if [ "$ASSUME_YES" -eq 1 ] || [ ! -t 0 ]; then echo "$def"; return; fi
  read -r -p "  $q [Enter = $def]: " ans
  echo "${ans:-$def}"
}
# yesno "Question" "Y|N" -> exit status 0 for yes
yesno() {
  local ans
  ans="$(ask "$1 (y/n)" "$2")"
  [[ "$ans" =~ ^[Yy] ]]
}

[ "$(id -u)" -eq 0 ] || fail "Run this with sudo:  sudo ./install.sh"

# The person who owns the project folder; non-root steps run as them.
OWNER="$(stat -c %U "$PROJECT_DIR")"
as_owner() { sudo -u "$OWNER" -H "$@"; }

BOOT_DIR=/boot/firmware
[ -d "$BOOT_DIR" ] || BOOT_DIR=/boot
CONFIG_TXT="$BOOT_DIR/config.txt"
CMDLINE_TXT="$BOOT_DIR/cmdline.txt"
NEEDS_REBOOT=0

bold "pimatrix installer"
info "Project folder: $PROJECT_DIR (owner: $OWNER)"

# ----------------------------------------------------------------- checks ---
step 0 "Checking this device"
# (PIMATRIX_MODEL_FILE lets the installer be tested outside a Pi.)
MODEL="$(tr -d '\0' < "${PIMATRIX_MODEL_FILE:-/proc/device-tree/model}" 2>/dev/null || echo unknown)"
info "Model: $MODEL"
case "$MODEL" in
  *"Raspberry Pi 5"*)
    fail "The LED matrix library doesn't support the Raspberry Pi 5 yet. Use a Pi 3B+ or Pi 4." ;;
  *"Raspberry Pi 4"*) DEFAULT_SLOWDOWN=3 ;;
  *"Raspberry Pi"*)   DEFAULT_SLOWDOWN=2 ;;
  *)
    warn "This doesn't look like a Raspberry Pi."
    yesno "Continue anyway?" "N" || exit 1
    DEFAULT_SLOWDOWN=2 ;;
esac
if [ -r /etc/os-release ]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  info "OS: ${PRETTY_NAME:-unknown}"
fi

# --------------------------------------------------------------- packages ---
step 1 "Installing system packages (this can take a few minutes)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq \
  git curl build-essential cmake cython3 \
  python3 python3-dev python3-venv python3-pil python3-requests python3-qrcode \
  nodejs npm fonts-dejavu-core >/dev/null
ok "System packages installed"
NODE_BIN="$(command -v node)"
NODE_MAJOR="$("$NODE_BIN" -p 'process.versions.node.split(".")[0]')"
if [ "$NODE_MAJOR" -lt 18 ]; then
  fail "Node.js $NODE_MAJOR is too old (need 18+). Install a newer Node.js, then run this again."
fi
ok "Node.js $("$NODE_BIN" --version)"

# ---------------------------------------------------------- matrix library ---
step 2 "LED matrix library"
VENV="$PROJECT_DIR/.venv"
if [ ! -x "$VENV/bin/python3" ]; then
  # --system-site-packages: the venv also sees the apt Pillow/requests/qrcode.
  as_owner python3 -m venv --system-site-packages "$VENV"
  ok "Created $VENV"
fi
if as_owner "$VENV/bin/python3" -c "import rgbmatrix" 2>/dev/null; then
  ok "rgbmatrix already installed"
else
  info "Building rpi-rgb-led-matrix from GitHub (about 5-10 minutes on a Pi 3B+)..."
  if ! as_owner "$VENV/bin/pip" install --quiet "git+https://github.com/hzeller/rpi-rgb-led-matrix"; then
    fail "Building the LED library failed. Check the output above, then run ./install.sh again.
       Library docs: https://github.com/hzeller/rpi-rgb-led-matrix"
  fi
  as_owner "$VENV/bin/python3" -c "import rgbmatrix" || fail "rgbmatrix built but can't be imported."
  ok "rgbmatrix installed"
fi

# ---------------------------------------------------------------- node api ---
step 3 "API packages"
(cd "$PROJECT_DIR/matrix-api" && as_owner npm ci --omit=dev --no-audit --no-fund --loglevel=error)
ok "Node packages installed"

# ------------------------------------------------------------------ config ---
step 4 "Settings (config.json)"
CONFIG="$PROJECT_DIR/config.json"
NEW_CONFIG=0
if [ -f "$CONFIG" ]; then
  ok "Keeping your existing config.json (edit it any time, then: sudo systemctl restart matrix-api)"
else
  info "Answer a few questions (press Enter for the default)."
  MAPPING="$(ask "Wiring: 'regular' (direct/passive adapter), 'adafruit-hat', 'adafruit-hat-pwm'" "regular")"
  BRIGHT="$(ask "Starting brightness (1-90)" "40")"
  PORT="$(ask "Dashboard port" "8000")"
  as_owner cp "$PROJECT_DIR/config.example.json" "$CONFIG"
  as_owner python3 - "$CONFIG" "$MAPPING" "$BRIGHT" "$PORT" "$DEFAULT_SLOWDOWN" <<'PY'
import json, sys
path, mapping, bright, port, slowdown = sys.argv[1:]
c = json.load(open(path))
c["matrix"]["hardware_mapping"] = mapping if mapping in ("regular", "adafruit-hat", "adafruit-hat-pwm") else "regular"
c["matrix"]["brightness"] = max(1, min(90, int(bright))) if bright.isdigit() else 40
c["matrix"]["gpio_slowdown"] = int(slowdown)
c["api"]["port"] = int(port) if port.isdigit() else 8000
json.dump(c, open(path, "w"), indent=2)
open(path, "a").write("\n")
PY
  ok "Wrote config.json"
  NEW_CONFIG=1
fi
PORT="$(python3 -c "import json;print(json.load(open('$CONFIG')).get('api',{}).get('port',8000))")"

# ------------------------------------------------------------- pi tuning ---
step 5 "Raspberry Pi tuning"
# Onboard audio uses the same hardware timer as the LED library, which refuses to run
# while the sound module is loaded.
BLACKLIST=/etc/modprobe.d/blacklist-rgb-matrix.conf
if [ ! -f "$BLACKLIST" ]; then
  mkdir -p "$(dirname "$BLACKLIST")"
  echo "blacklist snd_bcm2835   # added by pimatrix install.sh" > "$BLACKLIST"
  command -v update-initramfs >/dev/null && update-initramfs -u >/dev/null 2>&1 || true
  NEEDS_REBOOT=1
fi
if [ -f "$CONFIG_TXT" ]; then
  if grep -q '^dtparam=audio=on' "$CONFIG_TXT"; then
    sed -i 's/^dtparam=audio=on.*/dtparam=audio=off  # pimatrix (was on)/' "$CONFIG_TXT"
    NEEDS_REBOOT=1
  elif ! grep -q '^dtparam=audio=off' "$CONFIG_TXT"; then
    echo 'dtparam=audio=off  # pimatrix' >> "$CONFIG_TXT"
    NEEDS_REBOOT=1
  fi
fi
ok "Onboard audio disabled (HDMI/USB audio still work)"
if grep -q '^snd_bcm2835' <<<"$(lsmod 2>/dev/null)"; then NEEDS_REBOOT=1; fi

if [ -f "$CMDLINE_TXT" ] && ! grep -q 'isolcpus=3' "$CMDLINE_TXT"; then
  info "Optional: reserve one CPU core for the display (slightly smoother, less flicker)."
  if yesno "Reserve CPU core 3 for the display?" "N"; then
    sed -i '1 s/$/ isolcpus=3/' "$CMDLINE_TXT"
    ok "Added isolcpus=3 to $CMDLINE_TXT"
    NEEDS_REBOOT=1
  fi
fi

# ----------------------------------------------------------------- panels ---
step 6 "Panel setup"
# After the audio step on purpose: the LED library won't start while onboard audio is
# loaded, and panel_setup.py unloads it for the check instead of waiting for a reboot.
PANEL_SETUP=(".venv/bin/python3" "scripts/panel_setup.py")
if [ "$ASSUME_YES" -eq 1 ] || [ ! -t 0 ]; then
  info "Skipped (no questions with --yes). Set up the panels later from $PROJECT_DIR with:"
  info "  sudo ${PANEL_SETUP[*]}"
elif [ "$NEW_CONFIG" -eq 1 ] || yesno "Run the panel setup again?" "N"; then
  (cd "$PROJECT_DIR" && "${PANEL_SETUP[@]}") || warn "Panel setup didn't finish. Run it again later: sudo ${PANEL_SETUP[*]}"
else
  ok "Keeping the panel setup in config.json"
fi

# --------------------------------------------------------------- hostname ---
step 7 "Hostname"
CURRENT_HOST="$(hostname)"
NEW_HOST="$CURRENT_HOST"
if [ "$CURRENT_HOST" = "matrixpi" ]; then
  ok "Hostname is already matrixpi"
else
  info "Current name: $CURRENT_HOST. A short name fits on the boot screen and gives an easy"
  info "address: http://matrixpi.local:$PORT"
  if yesno "Rename this Pi to 'matrixpi'?" "Y"; then
    if command -v raspi-config >/dev/null; then
      raspi-config nonint do_hostname matrixpi
    else
      hostnamectl set-hostname matrixpi
      # Rewrite in place (keeps the file itself, which some systems require).
      if grep -q '^127\.0\.1\.1' /etc/hosts; then
        HOSTS="$(sed "s/^127\.0\.1\.1.*/127.0.1.1\tmatrixpi/" /etc/hosts)"
        printf '%s\n' "$HOSTS" > /etc/hosts
      else
        printf '127.0.1.1\tmatrixpi\n' >> /etc/hosts
      fi
    fi
    ok "Renamed to matrixpi (takes full effect after reboot)"
    NEW_HOST=matrixpi
    NEEDS_REBOOT=1
  fi
fi

# ---------------------------------------------------------------- service ---
step 8 "Start at boot (matrix-api service)"
if command -v ss >/dev/null && grep -q ":$PORT " <<<"$(ss -ltn 2>/dev/null)" \
   && ! systemctl is-active --quiet matrix-api; then
  warn "Something else is already using port $PORT. Stop it, or pick another port in config.json."
fi
SERVICE=/etc/systemd/system/matrix-api.service
mkdir -p "$(dirname "$SERVICE")"
sed -e "s|@PROJECT_DIR@|$PROJECT_DIR|g" -e "s|@NODE@|$NODE_BIN|g" \
  "$PROJECT_DIR/systemd/matrix-api.service.template" > "$SERVICE"
systemctl daemon-reload
if yesno "Start the display automatically at boot?" "Y"; then
  systemctl enable --quiet matrix-api
  ok "Enabled matrix-api at boot"
fi
if [ "$NEEDS_REBOOT" -eq 0 ]; then
  systemctl restart matrix-api
  ok "matrix-api started"
else
  info "Not starting it yet: a reboot is needed first."
fi

# ------------------------------------------------------------------- done ---
IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
printf '\n'
bold "All set!"
info "Dashboard:   http://${IP:-<pi-ip>}:$PORT/   or   http://$NEW_HOST.local:$PORT/"
info "Panels:      cd $PROJECT_DIR && sudo .venv/bin/python3 scripts/panel_setup.py   (redo the setup)"
info "Logs:        sudo journalctl -u matrix-api -f"
info "Tip: reserve this Pi's IP in your router (\"DHCP reservation\") so the address never changes."
if [ "$NEEDS_REBOOT" -eq 1 ]; then
  printf '\n'
  warn "Reboot to finish:  sudo reboot"
  info "After the reboot the panel shows a boot screen with a QR code for the dashboard."
fi
