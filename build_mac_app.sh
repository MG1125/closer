#!/bin/bash
# Build and launch the Closer Mac app using only the Command Line Tools (no Xcode).
# Log: build_mac.log next to this script.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
step() { printf '\n==> %s\n' "$*"; }

step "Swift toolchain"
xcode-select -p || true
swift --version

step "Compiling (first build takes a few minutes)"
cd "$ROOT/app"
swift build -c release
BIN="$(swift build -c release --show-bin-path)/Closer"

step "Packaging Closer.app"
APP="$ROOT/Closer.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/Closer"
cp "$ROOT/feed/slate.json" "$ROOT/feed/health.json" "$APP/Contents/Resources/"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>com.thecolonialduck.closer</string>
  <key>CFBundleName</key><string>Closer</string>
  <key>CFBundleDisplayName</key><string>Closer</string>
  <key>CFBundleExecutable</key><string>Closer</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>26.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.sports</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
codesign --force --deep -s - "$APP"

step "Launching"
open "$APP"
echo "Closer.app is in $ROOT. Drag it to Applications if you want to keep it."
