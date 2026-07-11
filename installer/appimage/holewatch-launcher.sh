#!/bin/bash
# holewatch AppImage launcher
#
# This runs when the user double-clicks holewatch-x86_64.AppImage.
# It:
#   1. Sets up the runtime environment
#   2. Checks if Docker is installed; if not, tells the user
#   3. Pulls the holewatch image if needed
#   4. Brings up the container
#   5. Opens the dashboard in the default browser
#
# The actual data collection happens inside the Docker container
# (same as the Docker install path); this launcher is just glue.

set -e

# Find where we are. The AppImage mounts the contents somewhere and
# runs AppRun (this script). We need to find the bundled Python.
APPDIR="$(dirname "$(readlink -f "$0")")"
export PYTHONPATH="$APPDIR/usr/lib/python3.12"

# Pretty log lines
log() { echo "[holewatch] $*"; }

# ---- 1. Check for Docker ----
if ! command -v docker >/dev/null 2>&1; then
    log "ERROR: Docker is not installed."
    log ""
    log "holewatch needs Docker to run."
    log ""
    log "Install it with one of these commands:"
    log "  Ubuntu/Debian:  sudo apt install docker.io"
    log "  Fedora:         sudo dnf install docker"
    log "  Arch:           sudo pacman -S docker"
    log "  Or get Docker Desktop: https://www.docker.com/products/docker-desktop/"
    log ""
    log "After installing Docker, run this AppImage again."
    read -p "Press Enter to exit..."
    exit 1
fi

# ---- 2. Check that Docker daemon is running ----
if ! docker info >/dev/null 2>&1; then
    log "ERROR: Docker is installed but the daemon is not running."
    log ""
    log "Start it with: sudo systemctl start docker"
    log "(or open Docker Desktop if you installed that)"
    read -p "Press Enter to exit..."
    exit 1
fi

# ---- 3. Initialize (first run) or open dashboard (subsequent runs) ----
DATA_DIR="$HOME/.local/share/holewatch"
mkdir -p "$DATA_DIR"

if [ ! -f "$DATA_DIR/config.toml" ]; then
    log "First run - starting the setup wizard."
    log "Press Ctrl+C at any time to cancel."
    sleep 2
    exec "$APPDIR/usr/lib/python3.12/bin/holewatch" init
fi

# ---- 4. Pull the image if not cached ----
log "Pulling the latest holewatch image (only on first run or version bump)..."
# This is a no-op if the image is already cached
docker pull ghcr.io/wesmagyar/holewatch:dev 2>/dev/null || \
    log "(could not pull from registry; using whatever's cached locally)"

# ---- 5. Bring up the container ----
log "Starting the holewatch container..."
cd "$DATA_DIR"
docker compose up -d 2>/dev/null || {
    # No docker-compose.yml in the data dir; create a minimal one
    cat > "$DATA_DIR/docker-compose.yml" <<'YAML'
services:
  holewatch:
    image: ghcr.io/wesmagyar/holewatch:dev
    container_name: holewatch
    restart: unless-stopped
    ports:
      - "127.0.0.1:8765:8765"
    volumes:
      - eve-data:/data
    environment:
      HOLEWATCH_DATA_DIR: /data
      HOLEWATCH_CONFIG: /data/config.toml
      HOLEWATCH_LOG_DIR: /data/logs
volumes:
  eve-data:
    name: holewatch-data
YAML
    docker compose up -d
}

# ---- 6. Wait for the dashboard ----
log "Waiting for the dashboard to come up..."
for i in {1..30}; do
    if curl -sf http://127.0.0.1:8765/ >/dev/null 2>&1; then
        break
    fi
    sleep 1
done

# ---- 7. Open the browser ----
log "Opening dashboard in your browser..."
xdg-open http://127.0.0.1:8765/ 2>/dev/null || \
    open http://127.0.0.1:8765/ 2>/dev/null || \
    log "(couldn't open a browser. Go to http://127.0.0.1:8765/ in your browser.)"

log "holewatch is running."
log "Close this window to leave the container running in the background."
log "Re-run this AppImage any time to open the dashboard."
