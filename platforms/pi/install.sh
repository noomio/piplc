#!/usr/bin/env bash
# Set up a Raspberry Pi (tested: Pi 4 Model B, Raspberry Pi OS Bookworm) to run piplc.
#
#   ./platforms/pi/install.sh                       # packages + gpio group only
#   ./platforms/pi/install.sh --service PROGRAM.st IO.toml
#                                                   # also install and start piplc.service
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
USER_NAME="${SUDO_USER:-$USER}"

model="$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || echo unknown)"
echo "Board: $model"
case "$model" in
  *"Raspberry Pi 4 Model B"*) ;;
  *"Raspberry Pi"*) echo "Note: piplc is tested on Pi 4 Model B; this board should work but is untested." ;;
  *) echo "This does not look like a Raspberry Pi. Stopping."; exit 1 ;;
esac

py_ok="$(python3 -c 'import sys; print(sys.version_info >= (3, 11))')"
if [ "$py_ok" != "True" ]; then
  echo "Python 3.11+ is needed (Raspberry Pi OS Bookworm or newer)."; exit 1
fi

if ! python3 -c 'import gpiozero' 2>/dev/null; then
  echo "Installing gpiozero..."
  sudo apt-get update
  sudo apt-get install -y python3-gpiozero python3-lgpio
fi

if ! id -nG "$USER_NAME" | grep -qw gpio; then
  echo "Adding $USER_NAME to the gpio group (log out and back in afterwards)."
  sudo usermod -aG gpio "$USER_NAME"
fi

echo "Checking the runtime..."
(cd "$DIR" && python3 -m piplc board pi >/dev/null && echo "piplc OK")

if [ "${1:-}" = "--service" ]; then
  prog="${2:?usage: install.sh --service PROGRAM.st IO.toml}"
  io="${3:?usage: install.sh --service PROGRAM.st IO.toml}"
  (cd "$DIR" && python3 -m piplc check "$prog" >/dev/null)
  sed -e "s|@USER@|$USER_NAME|" -e "s|@DIR@|$DIR|" -e "s|@PROGRAM@|$prog|" -e "s|@IO@|$io|" \
      "$DIR/platforms/pi/piplc.service" | sudo tee /etc/systemd/system/piplc.service >/dev/null
  sudo systemctl daemon-reload
  sudo systemctl enable --now piplc.service
  echo "piplc.service started. Logs: journalctl -u piplc -f"
fi
