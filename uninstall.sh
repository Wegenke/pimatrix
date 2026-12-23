#!/usr/bin/env bash
#
# Undo install.sh:  sudo ./uninstall.sh
#
# Removes the matrix-api service and the Raspberry Pi tweaks install.sh made (audio
# blacklist, dtparam=audio, isolcpus). Keeps config.json, gifs/ and media/.
# Optionally deletes the built library (.venv) and Node packages (node_modules).
# The hostname is left as it is.

set -euo pipefail
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
info() { printf '  %s\n' "$*"; }
yesno() {
  local ans=""
  [ -t 0 ] && read -r -p "  $1 (y/n) [Enter = $2]: " ans
  [[ "${ans:-$2}" =~ ^[Yy] ]]
}

[ "$(id -u)" -eq 0 ] || { echo "Run this with sudo:  sudo ./uninstall.sh"; exit 1; }

BOOT_DIR=/boot/firmware
[ -d "$BOOT_DIR" ] || BOOT_DIR=/boot

if [ -f /etc/systemd/system/matrix-api.service ]; then
  systemctl disable --now --quiet matrix-api 2>/dev/null || true
  rm -f /etc/systemd/system/matrix-api.service
  systemctl daemon-reload
  ok "Removed the matrix-api service"
fi

if [ -f /etc/modprobe.d/blacklist-rgb-matrix.conf ]; then
  rm -f /etc/modprobe.d/blacklist-rgb-matrix.conf
  command -v update-initramfs >/dev/null && update-initramfs -u >/dev/null 2>&1 || true
  ok "Re-enabled the onboard audio module"
fi
if [ -f "$BOOT_DIR/config.txt" ]; then
  sed -i -e 's/^dtparam=audio=off  # pimatrix (was on)$/dtparam=audio=on/' \
         -e '/^dtparam=audio=off  # pimatrix$/d' "$BOOT_DIR/config.txt"
fi
if [ -f "$BOOT_DIR/cmdline.txt" ] && grep -q ' isolcpus=3' "$BOOT_DIR/cmdline.txt"; then
  sed -i 's/ isolcpus=3//' "$BOOT_DIR/cmdline.txt"
  ok "Removed isolcpus=3"
fi

if yesno "Delete the built LED library (.venv) and Node packages (node_modules)?" "N"; then
  rm -rf "$PROJECT_DIR/.venv" "$PROJECT_DIR/matrix-api/node_modules"
  ok "Deleted .venv and node_modules"
fi

info "Kept: config.json, gifs/, media/. The hostname was not changed."
info "Reboot to finish:  sudo reboot"
