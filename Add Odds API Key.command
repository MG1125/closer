#!/bin/bash
# Double-click, paste your key from the-odds-api.com, press Return.
# The key is saved to engine/.env on this Mac only (never published), for running refreshes by hand.
# This no longer turns on the Mac's hourly updates: GitHub refreshes the app now, using the
# ODDS_API_KEY secret in the GitHub repo.
cd "$(dirname "$0")"
echo "Paste your Odds API key, then press Return:"
read -r KEY
KEY="$(printf '%s' "$KEY" | tr -d '[:space:]')"
if ! [[ "$KEY" =~ ^[A-Za-z0-9]{20,64}$ ]]; then echo "That doesn't look like a key, so nothing was saved."; exit 1; fi
umask 077
printf 'ODDS_API_KEY=%s\n' "$KEY" > engine/.env
echo "Saved to engine/.env. Checking it with The Odds API (this check is free)..."
ODDS_API_KEY="$KEY" engine/.venv/bin/python - <<'PY'
import json, os, ssl, urllib.request
try:
    import certifi
    ctx = ssl.create_default_context(cafile=certifi.where())
except Exception:
    ctx = ssl.create_default_context()
url = "https://api.the-odds-api.com/v4/sports/?apiKey=" + os.environ["ODDS_API_KEY"]
try:
    with urllib.request.urlopen(url, timeout=20, context=ctx) as r:
        n = len(json.loads(r.read()))
        print(f"Key works: {n} sports available, {r.headers.get('x-requests-remaining', '?')} credits left this month.")
except Exception as e:
    print("The key didn't work:", e)
    raise SystemExit(1)
PY
[ $? -ne 0 ] && exit 1
echo
echo "Done. Automatic updates run on GitHub (add the same key there as the ODDS_API_KEY secret)."
read -n 1 -s -r -p "Press any key to close."
