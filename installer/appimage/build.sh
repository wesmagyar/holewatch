#!/usr/bin/env bash
# Build the AppImage using a straightforward approach:
#   1. Build a self-contained AppDir using a multi-stage Dockerfile
#   2. Run appimagetool to package the AppDir into an AppImage
#
# This is more reliable than appimage-builder's recipe-based approach
# because we control every step explicitly.
#
# Requirements:
#   - Docker (with buildx for x86_64 builds on arm64)
#   - On x86_64 Linux hosts, this Just Works.
#   - On arm64 Mac, this requires QEMU user-mode emulation. The
#     recommended path is to build in CI on a real x86_64 runner
#     (see .github/workflows/build-appimage.yml).
#
# Output: installer/appimage/out/holewatch-x.y.z-x86_64.AppImage

set -euo pipefail

cd "$(dirname "$0")/../.."
PROJECT_ROOT=$(pwd)

VERSION=$(grep '^version' pyproject.toml | head -1 | cut -d'"' -f2)
echo "Building holewatch v${VERSION} AppImage"
echo

# ---- 1. Build the AppDir using a Dockerfile ----
echo "==> Building the AppDir with a multi-stage Dockerfile"
docker build --platform linux/amd64 \
    -f installer/appimage/Dockerfile \
    -t holewatch-appdir:dev \
    .

# ---- 2. Extract the AppDir to a local dir ----
echo "==> Extracting AppDir to installer/appimage/build/AppDir"
rm -rf installer/appimage/build
mkdir -p installer/appimage/build
docker create --name holewatch-appdir-tmp --platform linux/amd64 holewatch-appdir:dev
docker cp holewatch-appdir-tmp:/AppDir installer/appimage/build/AppDir
docker rm holewatch-appdir-tmp

# ---- 3. Bundle into an AppImage using appimagetool ----
echo "==> Bundling into an AppImage with appimagetool"
# Download appimagetool (the URL on GitHub changed from
# AppImageCommunity to AppImage).
if [ ! -f "installer/appimage/build/appimagetool-x86_64.AppImage" ]; then
    echo "    Downloading appimagetool..."
    curl -sL --max-time 120 -o "installer/appimage/build/appimagetool-x86_64.AppImage" \
        "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
    chmod +x "installer/appimage/build/appimagetool-x86_64.AppImage"
fi
docker run --rm --platform linux/amd64 \
    --volume "${PROJECT_ROOT}/installer/appimage/build:/work" \
    --workdir /work \
    ubuntu:20.04 \
    bash -c "
        cd /work
        export ARCH=x86_64
        # --appimage-extract-and-run extracts the AppImage contents
        # and runs it without needing FUSE (which isn't in this
        # minimal container).
        ./appimagetool-x86_64.AppImage --appimage-extract-and-run \
            --no-appstream AppDir holewatch-${VERSION}-x86_64.AppImage
    "

# ---- 4. Verify and move to a stable location ----
APPDIR_NAME="holewatch-${VERSION}-x86_64.AppImage"
if [ -f "installer/appimage/build/${APPDIR_NAME}" ]; then
    mkdir -p installer/appimage/out
    mv "installer/appimage/build/${APPDIR_NAME}" "installer/appimage/out/"
    echo
    echo "==> Done!"
    ls -lh "installer/appimage/out/${APPDIR_NAME}"
    echo
    echo "The AppImage is in: installer/appimage/out/${APPDIR_NAME}"
    echo "Upload to GitHub Releases and link it from the README."
else
    echo
    echo "ERROR: AppImage not produced. Check the build output above."
    exit 1
fi
