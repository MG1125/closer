#!/bin/bash
# One-shot setup for Closer on macOS (Apple Silicon or Intel).
# Run from the project folder:   bash setup_mac.sh 2>&1 | tee setup.log
# Safe to re-run: every step skips what is already done.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
step() { printf '\n==> %s\n' "$*"; }
# Make Homebrew visible even when the shell profile doesn't load it.
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)" && break; done

step "Checking macOS and Xcode"
sw_vers
HAVE_XCODE=1
if ! xcodebuild -version >/dev/null 2>&1; then
  HAVE_XCODE=0
  echo "Xcode not found. The Python engine will still be set up now."
  echo "To build the app later: install Xcode 26 from the App Store, open it once, then run"
  echo "  sudo xcode-select -s /Applications/Xcode.app/Contents/Developer"
  echo "and double-click 'Setup Closer.command' again."
else
  xcodebuild -version
fi

step "Homebrew packages (python 3.12, xcodegen, libomp)"
if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew not found. Install it with:"
  echo '  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
  exit 1
fi
brew list python@3.12 >/dev/null 2>&1 || brew install python@3.12
if [ "$HAVE_XCODE" = 1 ]; then brew list xcodegen >/dev/null 2>&1 || brew install xcodegen; fi
brew list libomp      >/dev/null 2>&1 || brew install libomp
PY="$(brew --prefix python@3.12)/bin/python3.12"

step "Python engine: virtual environment and packages"
cd "$ROOT/engine"
[ -d .venv ] || "$PY" -m venv .venv
VPY="$ROOT/engine/.venv/bin/python"
"$VPY" -m pip install -q --upgrade pip
"$VPY" -m pip install -q "yfinance>=0.2.54"     # options chains for the Markets tab
"$VPY" -m pip install -q -e ".[dev]"

step "Engine tests (expect 12 passed)"
"$VPY" -m pytest -q tests

step "Building the feed (backtests both sports, about 3 minutes)"
"$VPY" -m closer.cli feed
cp "$ROOT/feed/slate.json" "$ROOT/feed/health.json" "$ROOT/app/Closer/Resources/"

if [ "$HAVE_XCODE" = 0 ]; then
  step "Engine ready. Skipping the app build until Xcode is installed."
  echo "Feed written to $ROOT/feed. Re-run this after installing Xcode to build the app."
  exit 0
fi

step "Generating the Xcode project"
cd "$ROOT/app"
xcodegen generate

step "Compile check: macOS"
xcodebuild -project Closer.xcodeproj -scheme Closer -configuration Debug \
  -destination 'platform=macOS' CODE_SIGNING_ALLOWED=NO build 2>&1 \
  | tee "$ROOT/build_macos.log" | grep -E "error:|warning: .*deprecated|BUILD (SUCCEEDED|FAILED)" || true

step "Compile check: iOS Simulator"
xcodebuild -project Closer.xcodeproj -scheme Closer -configuration Debug \
  -destination 'generic/platform=iOS Simulator' CODE_SIGNING_ALLOWED=NO build 2>&1 \
  | tee "$ROOT/build_ios.log" | grep -E "error:|BUILD (SUCCEEDED|FAILED)" || true

step "Done"
echo "Full build logs: $ROOT/build_macos.log and $ROOT/build_ios.log"
echo "Next: open $ROOT/app/Closer.xcodeproj, set Signing Team, pick My Mac or your iPhone, press Cmd-R."
