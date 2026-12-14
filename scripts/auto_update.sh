#!/bin/bash
# Run on a schedule by launchd (set up by Turn On Auto Updates.command). Never asks anything.
#   markets: Kalshi prices and S&P / Nasdaq fair values, then publish (under a minute)
#   full:    model with live sportsbook odds, prices, NBA points props, tests, then publish (a few minutes)
MODE="${1:-markets}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT" || exit 1
export NVM_DIR="$HOME/.nvm"; [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh" >/dev/null 2>&1
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
export CLOSER_AUTO=1
[ -f engine/.env ] && { set -a; . engine/.env; set +a; }
mkdir -p logs
[ -f logs/auto.log ] && tail -n 3000 logs/auto.log > logs/auto.tmp && mv logs/auto.tmp logs/auto.log
LOCK=logs/.auto.lock
if ! mkdir "$LOCK" 2>/dev/null; then
  if [ -n "$(find "$LOCK" -maxdepth 0 -mmin +30 2>/dev/null)" ]; then rmdir "$LOCK"; mkdir "$LOCK" || exit 0
  else echo "$(date) $MODE skipped: another update is running" >> logs/auto.log; exit 0; fi
fi
trap 'rmdir "$LOCK" 2>/dev/null' EXIT
set -o pipefail
{
  echo "== $(date) $MODE"
  set -e
  cd engine
  if [ "$MODE" = full ]; then
    if [ -n "${ODDS_API_KEY:-}" ]; then .venv/bin/python -m closer.cli feed --live; else .venv/bin/python -m closer.cli feed; fi
  fi
  .venv/bin/python -m closer.markets || echo "markets skipped this time"
  # NBA points props: one Odds API credit per game with lines (listing games is free).
  if [ "$MODE" = full ] && [ -n "${ODDS_API_KEY:-}" ]; then .venv/bin/python -m closer.cli props || echo "props skipped this time"; fi
  if [ "$MODE" = full ]; then .venv/bin/python -m pytest -q tests | tail -2; fi
  cd ..
  if [ "$MODE" = full ]; then node --test --test-reporter=tap web/tests/odds.test.js 2>&1 | tail -3; fi
  # Publishing moved to GitHub Actions (free). Set CLOSER_PUBLISH=1 to also publish to Netlify
  # from this Mac, which costs 15 Netlify credits a deploy.
  if [ -n "${CLOSER_PUBLISH:-}" ]; then bash scripts/publish.sh | tail -3; fi
  echo "== done $(date)"
} >> logs/auto.log 2>&1
