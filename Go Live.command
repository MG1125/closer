#!/bin/bash
# Double-click once to get Closer running: checks Kalshi and the options data, rebuilds the model,
# runs the tests and publishes to Netlify (creating the site the first time).
# Takes about 5 minutes. Everything is also saved to logs/golive.txt.
cd "$(dirname "$0")"
# Finder runs this with a bare PATH: find node/npx from nvm or Homebrew.
export NVM_DIR="$HOME/.nvm"; [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh" >/dev/null 2>&1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
[ -f engine/.env ] && { set -a; . engine/.env; set +a; }     # optional: ODDS_API_KEY=... for live sportsbook odds
mkdir -p logs
set -o pipefail
{
  set -e
  echo "== $(date)"
  echo "node: $(command -v node || echo missing)"
  cd engine
  .venv/bin/python -c "import yfinance" 2>/dev/null || .venv/bin/pip install -q "yfinance>=0.2.54"
  echo "== Kalshi and options check"
  .venv/bin/python -m closer.markets --dry-run --debug || true
  echo "== Rebuilding the model (about 3 minutes)"
  if [ -n "${ODDS_API_KEY:-}" ]; then .venv/bin/python -m closer.cli feed --live; else .venv/bin/python -m closer.cli feed; fi
  echo "== Writing Kalshi prices"
  .venv/bin/python -m closer.markets || echo "Kalshi prices skipped this time"
  echo "== Tests"
  .venv/bin/python -m pytest -q tests
  cd ..
  node --test --test-reporter=tap web/tests/odds.test.js 2>&1 | tail -9
  bash scripts/publish.sh
  echo "== done"
} 2>&1 | tee logs/golive.txt
echo
echo "Finished. On your iPhone, open the link above in Safari, then Share > Add to Home Screen."
