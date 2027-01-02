#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

APP_NAME="重庆交通大学网络看门狗"
PRODUCT="CQJTUWatchdog"
VERSION="2.10"
DIST="$PWD/dist"
APP="$DIST/$APP_NAME.app"

rm -rf "$DIST"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

echo "[build] compiling universal release binary..."
BIN="$PWD/.build/apple/Products/Release/$PRODUCT"
if ! swift build -c release --arch arm64 --arch x86_64; then
  echo "[build] universal build unavailable; falling back to native arch"
  swift build -c release
  BIN="$PWD/.build/release/$PRODUCT"
fi
if [ ! -f "$BIN" ]; then
  BIN="$PWD/.build/release/$PRODUCT"
fi

cp "$BIN" "$APP/Contents/MacOS/$PRODUCT"
chmod +x "$APP/Contents/MacOS/$PRODUCT"
cp "$PWD/Resources/Info.plist" "$APP/Contents/Info.plist"

ICONSET="$DIST/AppIcon.iconset"
mkdir -p "$ICONSET"
SRC="$PWD/Resources/AppIcon.png"
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" "$SRC" --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
  double=$((size * 2))
  sips -z "$double" "$double" "$SRC" --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"
rm -rf "$ICONSET"

echo "[build] ad-hoc signing..."
codesign --force --deep --sign - "$APP"

ZIP="$DIST/CQJTU-Net-Watchdog-v${VERSION}-macOS.zip"
ditto -c -k --keepParent "$APP" "$ZIP"
echo "[build] done: $ZIP"
ls -lh "$ZIP"