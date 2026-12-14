#!/bin/bash
# Double-click to refresh only the Kalshi prices and the S&P / Nasdaq fair values, then publish.
# Takes under a minute (the model itself isn't rebuilt; Deploy Closer.command does that).
cd "$(dirname "$0")"
# Finder runs this with a bare PATH: find node/npx from nvm or Homebrew.
export NVM_DIR="$HOME/.nvm"; [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh" >/dev/null 2>&1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
[ -f engine/.env ] && { set -a; . engine/.env; set +a; }
set -e
echo "==> Kalshi prices and options fair values"
cd engine
.venv/bin/python -c "import yfinance" 2>/dev/null || .venv/bin/pip install -q "yfinance>=0.2.54"
.venv/bin/python -m closer.markets
cd ..
echo
mkdir -p logs
bash scripts/publish.sh
echo
echo "Done. Pull down to refresh Closer on your phone. On this Mac, web/index.html already has the new prices."
