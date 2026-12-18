#!/bin/bash
# Refresh daverosenberg.us/skiing from this week's snapshot and deploy it.
#
#   scripts/publish_site.sh [YYYY-MM-DD] [--commit]     (date default: today)
#
# Steps: write site/skiing/data/week.json with export_site_data.py, stop if
# private data leaked in (PRIVATE_TERMS), deploy the site repo's site/ folder (working tree,
# current branch) to the Cloudflare Worker with wrangler, then check that the
# live week.json carries the new "generated" time. The page's "Last updated"
# stamp reads that field.
#
# Git: nothing is committed or pushed unless --commit is passed (Dave's rule:
# no commits or pushes unless he asks). With --commit, week.json is committed
# on the current branch and pushed.
#
# Needs: the site repo at $SITE_REPO (default ~/github/personal/daverosenberg.us) and its public URL in $SITE_URL
# with its wrangler.jsonc, and a saved Cloudflare login (npx wrangler login)
# or CLOUDFLARE_API_TOKEN + CLOUDFLARE_ACCOUNT_ID in this skill's .env.
# Exit codes: 0 ok, 2 private data found, 3 deploy failed, 4 live check failed.
set -euo pipefail

DATE="$(date +%F)"; COMMIT=0
for arg in "$@"; do
  case "$arg" in
    --commit) COMMIT=1 ;;
    [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]) DATE="$arg" ;;
    *) echo "unknown argument: $arg" >&2; exit 1 ;;
  esac
done

BS="$(cd "$(dirname "$0")/.." && pwd)"
SITE="${SITE_REPO:-$HOME/github/personal/daverosenberg.us}"
OUT="$SITE/site/skiing/data/week.json"
WRANGLER="wrangler@4.160.0"
LIVE="${SITE_URL:-https://daverosenberg.us}/skiing/data/week.json"   # set SITE_URL in .env for another site
export WRANGLER_SEND_METRICS=false

# Cloudflare token, if Dave chose the .env route. Never echoed.
if [ -f "$BS/.env" ]; then
  set -a; . "$BS/.env"; set +a
fi

[ -f "$SITE/site/skiing/index.html" ] || { echo "No /skiing page in $SITE (wrong branch?)" >&2; exit 1; }
[ -f "$SITE/wrangler.jsonc" ] || { echo "No wrangler.jsonc in $SITE" >&2; exit 1; }

python3 "$BS/scripts/export_site_data.py" --date "$DATE" --out "$OUT"

# Private terms: Facebook and Strava always; add your own (for example your neighborhood) as
# PRIVATE_TERMS="facebook|strava|<word>" in .env.
PRIVATE_TERMS="${PRIVATE_TERMS:-facebook|strava}"
if grep -rqiE "$PRIVATE_TERMS" "$(dirname "$OUT")"; then
  echo "STOP: the site data (week.json or NWAC map) mentions a private term (PRIVATE_TERMS). Not published." >&2
  (cd "$SITE" && git checkout -q -- "$OUT")
  exit 2
fi

GEN="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["generated"])' "$OUT")"

if [ "$COMMIT" = 1 ]; then
  cd "$SITE"
  if git diff --quiet -- "$OUT"; then
    echo "week.json unchanged ($GEN), nothing to commit"
  else
    NICE="$(date -j -f %F "$DATE" +%m/%d/%Y 2>/dev/null || echo "$DATE")"
    git add "$OUT"
    git commit -q -m "Ski data for $NICE (generated $GEN)"
    git push -q
    echo "committed and pushed week.json ($GEN)"
  fi
fi

cd "$SITE"
if ! npx --yes "$WRANGLER" deploy; then
  echo "DEPLOY FAILED: week.json was written locally but is not live." >&2
  exit 3
fi

# Live check: the deployed file must carry this run's generated time.
LIVE_GEN=""
for i in 1 2 3 4 5 6; do
  LIVE_GEN="$(curl -fsS "$LIVE?v=$(date +%s)" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("generated",""))' 2>/dev/null || true)"
  if [ "$LIVE_GEN" = "$GEN" ]; then
    echo "LIVE OK: daverosenberg.us/skiing updated $GEN"
    exit 0
  fi
  sleep 10
done
echo "LIVE CHECK FAILED: live generated='$LIVE_GEN', expected '$GEN'." >&2
exit 4
