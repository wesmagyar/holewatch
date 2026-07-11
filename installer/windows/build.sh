#!/usr/bin/env bash
# Build the Windows installer on macOS / Linux.
#
# This script:
#   1. Builds the Python launcher into holewatch.exe (via PyInstaller + Wine)
#   2. Compiles the Inno Setup script into holewatch-Setup-X.Y.Z.exe
#
# You need:
#   - wine (brew install --cask wine-stable or apt install wine)
#   - Inno Setup for Windows (download the .exe, install into ~/.wine)
#   - Python 3.12+ with pystray, pillow, pyinstaller
#
# This is for developers building releases. End users don't need this.
set -euo pipefail

cd "$(dirname "$0")/../.."
PROJECT_ROOT=$(pwd)

VERSION=$(grep '^version' pyproject.toml | head -1 | cut -d'"' -f2)
echo "Building holewatch v${VERSION}"
echo

# ----- 1. Build the Python launcher into an .exe -----
echo "==> Building holewatch.exe with PyInstaller + Wine"
mkdir -p installer/windows/dist
pushd installer/windows >/dev/null

# Create a venv with the build deps
python3 -m venv build_venv
./build_venv/bin/pip install --quiet --upgrade pip
./build_venv/bin/pip install --quiet pystray pillow pyinstaller

# Run PyInstaller under Wine
wine ./build_venv/Scripts/pyinstaller.exe --onefile --windowed \
    --icon=holewatch.ico \
    --name "holewatch" \
    --distpath=dist \
    --workpath=build_work \
    --specpath=build_work \
    holewatch-launcher.py

popd >/dev/null

# Verify the .exe exists
if [ ! -f "installer/windows/dist/holewatch.exe" ]; then
    echo "ERROR: PyInstaller did not produce holewatch.exe"
    exit 1
fi
echo "    Built installer/windows/dist/holewatch.exe"
echo

# ----- 2. Compile the Inno Setup script -----
echo "==> Compiling holewatch.iss into the installer"
ISCC_PATH=$(find ~/.wine/drive_c/Program\ Files* -name "ISCC.exe" 2>/dev/null | head -1)
if [ -z "$ISCC_PATH" ]; then
    echo "ERROR: Inno Setup not found. Install it with:"
    echo "  wine inno-setup-installer.exe"
    exit 1
fi
echo "    Inno Setup: $ISCC_PATH"

wine "$ISCC_PATH" installer/windows/holewatch.iss

# Verify the installer was built
if [ ! -f "installer/windows/output/holewatch-Setup-${VERSION}.exe" ]; then
    echo "ERROR: Inno Setup did not produce the installer"
    exit 1
fi
echo
echo "==> Done!"
ls -la "installer/windows/output/holewatch-Setup-${VERSION}.exe"
echo
echo "Upload this file to GitHub Releases."
