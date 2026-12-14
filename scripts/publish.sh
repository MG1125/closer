#!/bin/bash
# Publishes web/ to Netlify. The first time, it creates the site on the same Netlify team as
# Home Budget (no menus to answer) and links this folder to it. Run from the project root.
set -e
NETLIFY="npx -y netlify-cli@27.17.0"
PY=engine/.venv/bin/python
json() { "$PY" -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

if ! $NETLIFY api listAccountsForUser >/dev/null 2>&1; then
  if [ -n "${CLOSER_AUTO:-}" ]; then echo "Netlify isn't signed in. Double click Deploy Closer.command once to sign in."; exit 1; fi
  echo "Netlify needs you to sign in once: a browser window will open. Click Authorize, then come back here."
  $NETLIFY login
fi

if [ ! -f .netlify/state.json ]; then
  echo "==> First publish: creating the Netlify site"
  SLUG=""
  HB="../coding apps/home budget/.netlify/state.json"
  if [ -f "$HB" ]; then
    HBID=$("$PY" -c "import json,sys; print(json.load(open(sys.argv[1]))['siteId'])" "$HB")
    SLUG=$($NETLIFY api getSite --data "{\"site_id\":\"$HBID\"}" 2>/dev/null | json "d.get('account_slug','')" || true)
  fi
  [ -z "$SLUG" ] && SLUG=$($NETLIFY api listAccountsForUser | json "d[0]['slug']")
  echo "    team: $SLUG"
  SITE_JSON=""
  for NAME in closer-mg "closer-mg-$RANDOM" "closer-$RANDOM$RANDOM"; do
    if SITE_JSON=$($NETLIFY api createSiteInTeam --data "{\"account_slug\":\"$SLUG\",\"body\":{\"name\":\"$NAME\"}}" 2>/dev/null); then
      echo "    site: $NAME"; break
    fi
    SITE_JSON=""
  done
  [ -z "$SITE_JSON" ] && { echo "Couldn't create the Netlify site."; exit 1; }
  SITE_ID=$(echo "$SITE_JSON" | json "d['id']")
  mkdir -p .netlify
  printf '{\n  "siteId": "%s"\n}\n' "$SITE_ID" > .netlify/state.json
fi

echo "==> Publishing web/ to Netlify"
$NETLIFY deploy --prod --no-build --dir web | tee logs/last_deploy.txt
grep -Eo "https://[a-zA-Z0-9.-]+\.netlify\.app" logs/last_deploy.txt | grep -v -- "--" | head -1 > LIVE_URL.txt || true
[ -s LIVE_URL.txt ] && echo "Live at $(cat LIVE_URL.txt)"
