#!/bin/bash
# Double-click to check the Kalshi and options connection. Publishes nothing.
# Installs the options library if needed, dry runs the markets job, runs the tests.
# Everything is also saved to logs/check.txt.
cd "$(dirname "$0")"
# Finder runs this with a bare PATH: find node/npx from nvm or Homebrew.
export NVM_DIR="$HOME/.nvm"; [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh" >/dev/null 2>&1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
mkdir -p logs
{
  echo "== $(date)"
  echo "node: $(command -v node || echo missing)  npx: $(command -v npx || echo missing)"
  cd engine
  .venv/bin/python --version
  .venv/bin/python -c "import yfinance" 2>/dev/null || .venv/bin/pip install -q "yfinance>=0.2.54"
  .venv/bin/python -c "import yfinance; print('yfinance', yfinance.__version__)"
  echo "== dry run"
  .venv/bin/python -m closer.markets --dry-run --debug
  echo "== engine tests"
  .venv/bin/python -m pytest -q tests 2>&1 | tail -3
  cd ..
  echo "== app tests"
  node --test --test-reporter=tap web/tests/odds.test.js 2>&1 | tail -9
  echo "== done"
} 2>&1 | tee logs/check.txt
echo
echo "Finished. You can close this window."
