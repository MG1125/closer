#!/bin/bash
# Double-click to refresh the data and publish the web app to Netlify (same CLI as Home Budget).
# The first publish creates the Netlify site on your Home Budget team; later runs deploy there.
cd "$(dirname "$0")"
# Finder runs this with a bare PATH: find node/npx from nvm or Homebrew.
export NVM_DIR="$HOME/.nvm"; [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh" >/dev/null 2>&1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
[ -f engine/.env ] && { set -a; . engine/.env; set +a; }
set -e
echo "==> Refreshing the data (about 3 minutes)"
(cd engine && if [ -n "${ODDS_API_KEY:-}" ]; then .venv/bin/python -m closer.cli feed --live; else .venv/bin/python -m closer.cli feed; fi)
echo "==> Kalshi prices and options fair values (a few seconds)"
(cd engine && (.venv/bin/python -c "import yfinance" 2>/dev/null || .venv/bin/pip install -q "yfinance>=0.2.54") \
  && .venv/bin/python -m closer.markets) || echo "Kalshi prices skipped this time; the rest still deploys."
echo "==> Tests"
(cd engine && .venv/bin/python -m pytest -q tests)
node --test web/tests/odds.test.js
mkdir -p logs
bash scripts/publish.sh
echo
echo "Done. Open the Live URL above on your iPhone, then Share > Add to Home Screen."
