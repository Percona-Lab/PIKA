#!/bin/bash
# Publish pika.html to CHAOS Pages. Creates the page the first time, then
# adds a new version on each run. Token: $CHAOS_TOKEN or ~/.config/chaos/token.
set -euo pipefail
SLUG="${CHAOS_SLUG:-pika}"
TITLE="PIKA: Perconian's Instantaneous Knowledge Assistant"
SHARED="${CHAOS_SHARED:-false}"            # true = listed for every signed-in user
API="https://chaos.percona.com/api/pages"   # create/update work without the VPN
HERE="$(cd "$(dirname "$0")" && pwd)"
HTML="$HERE/pika.html"

TOKEN="${CHAOS_TOKEN:-}"
TOKFILE="$HOME/.config/chaos/token"
if [ -z "$TOKEN" ] && [ -f "$TOKFILE" ]; then
  if [ "$(stat -f %Lp "$TOKFILE")" != "600" ]; then echo "refusing: $TOKFILE must be mode 600" >&2; exit 1; fi
  TOKEN="$(tr -d '[:space:]' < "$TOKFILE")"
fi
[ -n "$TOKEN" ] || { echo "no token: set CHAOS_TOKEN or write it to $TOKFILE (chmod 600)" >&2; exit 1; }

python3 "$HERE/build.py"

# Keep the token off the command line (ps can see argv): pass headers via a file.
HDR="$(mktemp)"; BODY="$(mktemp)"; trap 'rm -f "$HDR" "$BODY"' EXIT
chmod 600 "$HDR"
printf 'Authorization: Token %s\nContent-Type: application/json\nAccept: application/json\n' "$TOKEN" > "$HDR"

req() { curl -sS -m 60 -o "$BODY" -w '%{http_code}' -H @"$HDR" "$@"; }

# The public release first: installed copies update from it (anonymous download, no sign-in).
if [ "$SLUG" = "pika" ]; then
  V="$(tr -d '[:space:]' < "$HERE/../VERSION")"
  if gh release view "v$V" -R Percona-Lab/PIKA >/dev/null 2>&1; then
    # Already released: leave its files alone. Replacing a file resets its GitHub download count (the stats page's
    # numbers) and changes the checksum installed copies expect. REUPLOAD=1 replaces them on purpose.
    if [ "${REUPLOAD:-}" = "1" ]; then
      gh release upload "v$V" "$HERE/build/pika.tar.gz" "$HERE/build/latest.json" --clobber -R Percona-Lab/PIKA >/dev/null
    else
      echo "release v$V exists: files left as they are (REUPLOAD=1 to replace them)"
    fi
  else
    gh release create "v$V" "$HERE/build/pika.tar.gz" "$HERE/build/latest.json" -R Percona-Lab/PIKA \
      --title "PIKA $V" --notes "$(jq -r '.changelog[0] | ((.features // []) + (.fixes // [])) | map("- " + .) | join("\n")' "$HERE/build/latest.json")" >/dev/null
  fi
  echo "release: https://github.com/Percona-Lab/PIKA/releases/tag/v$V"
  # The move from pika-releases: copies on 2.21.0 look there, so the version that moves them is posted there too.
  if [ "$V" = "2.21.1" ] && ! gh release view "v$V" -R Percona-Lab/pika-releases >/dev/null 2>&1; then
    gh release create "v$V" "$HERE/build/pika.tar.gz" "$HERE/build/latest.json" -R Percona-Lab/pika-releases \
      --title "PIKA $V" --notes "PIKA's releases have moved to https://github.com/Percona-Lab/PIKA/releases. This version moves installed copies there." >/dev/null
    echo "bridge: posted v$V to pika-releases"
  fi
fi

code=$(req -X PATCH "$API/$SLUG/" --data-binary @<(jq -n --rawfile html "$HTML" --arg t "$TITLE" '{html:$html,title:$t}'))
if [ "$code" = "404" ]; then
  code=$(req -X POST "$API/" --data-binary @<(jq -n --rawfile html "$HTML" --arg s "$SLUG" --arg t "$TITLE" --argjson sh "$SHARED" '{slug:$s,title:$t,is_shared:$sh,html:$html}'))
fi
case "$code" in
  2*) jq '{slug,url,current_version,is_shared,updated_at}' "$BODY" ;;
  *)  echo "HTTP $code" >&2; head -c 600 "$BODY" >&2; echo >&2; exit 1 ;;
esac

# PIKA stats rides along: created private (sharing it is the owner's call), then updated in place.
if [ -f "$HERE/stats.html" ] && [ "$SLUG" = "pika" ]; then
  code=$(req -X PATCH "$API/pika-stats/" --data-binary @<(jq -n --rawfile html "$HERE/stats.html" '{html:$html,title:"PIKA stats"}'))
  if [ "$code" = "404" ]; then
    code=$(req -X POST "$API/" --data-binary @<(jq -n --rawfile html "$HERE/stats.html" '{slug:"pika-stats",title:"PIKA stats",is_shared:false,html:$html}'))
  fi
  case "$code" in
    2*) jq '{stats: .slug, current_version, is_shared}' "$BODY" ;;
    *)  echo "stats page: HTTP $code" >&2; head -c 300 "$BODY" >&2; echo >&2 ;;
  esac
fi
