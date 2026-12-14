#!/bin/bash
# Double click: price today's NBA points props (needs the Odds API key), then publish.
# Costs one Odds API credit per game with lines, plus one Netlify deploy.
cd "$(dirname "$0")" || exit 1
export NVM_DIR="$HOME/.nvm"; [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh" >/dev/null 2>&1
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
[ -f engine/.env ] && { set -a; . engine/.env; set +a; }
cd engine && .venv/bin/python -m closer.cli props --dry-run && .venv/bin/python -m closer.cli props && cd .. && bash scripts/publish.sh | tail -3
echo; read -n 1 -s -r -p "Done. Press any key to close."
