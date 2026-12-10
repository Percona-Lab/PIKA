#!/usr/bin/env bash
# Build PIKA.app in ~/Applications and keep PIKA's server running with a login
# item, so the app opens instantly at any time.
#   PIKA.app                                  the window people open
#   PIKA.app/Contents/Helpers/PIKA Background.app
#                                             runs the server from login (shown to
#                                             macOS as "PIKA"; holds the Microphone
#                                             and Screen & System Audio grants)
# Two bundles, because macOS treats a running copy of the same app as "already
# open" and would never show the window.
#   install-app.sh            install or update, and start it
#   install-app.sh --remove   stop it and remove the app and login item
set -euo pipefail
P="$HOME/.pika"
APP="$HOME/Applications/PIKA.app"
HELPER="$APP/Contents/Helpers/PIKA Background.app"
LABEL="com.percona.pika"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

# Earlier versions were called "PIKA Listener": retire it.
OLD="com.percona.pika.listener"
launchctl bootout "$DOMAIN/$OLD" 2>/dev/null || true
rm -rf "$HOME/Library/LaunchAgents/$OLD.plist" "$HOME/Applications/PIKA Listener.app"

launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
# bootout returns before the service is gone; loading it again too soon fails.
for _ in $(seq 1 50); do launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1 || break; sleep 0.2; done
if [ "${1:-}" = "--remove" ]; then
  rm -rf "$APP" "$PLIST"; echo "PIKA app removed."; exit 0
fi

# macOS ties the Microphone and Screen Recording grants to the app's signature.
# An unsigned ("ad hoc") build is identified by its exact code, so every rebuild
# lost them. Sign with a certificate made once on this Mac instead: macOS then
# knows each rebuild as the same app. The certificate lives in its own keychain in
# ~/.pika/signing (never added to the user's keychains); if anything here fails we
# fall back to an ad hoc signature, as before.
SIGN="$P/signing"
signing_identity() {
  local kc="$SIGN/pika.keychain-db" pw
  if [ ! -f "$kc" ] || [ ! -s "$SIGN/pass" ] || [ ! -s "$SIGN/id" ]; then
    rm -rf "$SIGN"; mkdir -p "$SIGN"; chmod 700 "$SIGN"
    ( umask 077
      /usr/bin/openssl rand -hex 24 > "$SIGN/pass"
      printf '[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n[dn]\nCN=PIKA on this Mac\n[ext]\nbasicConstraints=critical,CA:false\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=critical,codeSigning\n' > "$SIGN/cert.cnf"
      /usr/bin/openssl req -x509 -newkey rsa:2048 -nodes -keyout "$SIGN/key.pem" -out "$SIGN/cert.pem" \
        -days 36500 -config "$SIGN/cert.cnf" >/dev/null 2>&1 || exit 1
      pw="$(cat "$SIGN/pass")"
      /usr/bin/openssl pkcs12 -export -inkey "$SIGN/key.pem" -in "$SIGN/cert.pem" -out "$SIGN/id.p12" \
        -passout "pass:$pw" -name "PIKA on this Mac" >/dev/null 2>&1 || exit 1
      security create-keychain -p "$pw" "$kc" >/dev/null 2>&1 || exit 1
      security set-keychain-settings "$kc" >/dev/null 2>&1
      security unlock-keychain -p "$pw" "$kc" >/dev/null 2>&1 || exit 1
      security import "$SIGN/id.p12" -k "$kc" -P "$pw" -T /usr/bin/codesign >/dev/null 2>&1 || exit 1
      security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$pw" "$kc" >/dev/null 2>&1
      /usr/bin/openssl x509 -in "$SIGN/cert.pem" -noout -fingerprint -sha1 | cut -d= -f2 | tr -d : > "$SIGN/id"
      rm -f "$SIGN/key.pem" "$SIGN/id.p12" "$SIGN/cert.cnf"
    ) || { rm -rf "$SIGN"; return 1; }
  fi
  security unlock-keychain -p "$(cat "$SIGN/pass")" "$kc" >/dev/null 2>&1 || return 1
  cat "$SIGN/id"
}
sign_app() {   # $1 = bundle
  local id
  if id="$(signing_identity)" && [ -n "$id" ] &&
     codesign --force --sign "$id" --keychain "$SIGN/pika.keychain-db" "$1" >/dev/null 2>&1; then
    return 0
  fi
  codesign --force --sign - "$1" >/dev/null 2>&1
}

# Only rebuild when the app or this script changed, or the app isn't signed with
# this Mac's certificate yet (one last change of signature, then never again).
SUM="$(cat "$P/bin/pika-app.swift" "$P/bin/pika-calendar.swift" "$0" 2>/dev/null | shasum -a 256 | cut -c1-64)"
if [ -x "$HELPER/Contents/MacOS/PIKA Background" ] && [ "$(cat "$APP/Contents/Resources/build.sha" 2>/dev/null)" = "$SUM" ] &&
   { [ ! -s "$SIGN/id" ] || codesign -d -r- "$HELPER" 2>/dev/null | grep -qi "certificate leaf = H\"$(cat "$SIGN/id")\""; }; then
  :
else
rm -rf "$APP"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$HOME/Library/LaunchAgents"
mkdir -p "$HELPER/Contents/MacOS" "$HELPER/Contents/Resources"
swiftc -O -target "$(uname -m)-apple-macos13.0" -o "$APP/Contents/MacOS/PIKA" "$P/bin/pika-app.swift"
cp "$APP/Contents/MacOS/PIKA" "$HELPER/Contents/MacOS/PIKA Background"
# icon
mkdir "$TMP/PIKA.iconset"
for s in 16 32 128 256 512; do
  sips -z $s $s "$P/ui/icons/icon-1024.png" --out "$TMP/PIKA.iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$P/ui/icons/icon-1024.png" --out "$TMP/PIKA.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$TMP/PIKA.iconset" -o "$APP/Contents/Resources/PIKA.icns"
cp "$APP/Contents/Resources/PIKA.icns" "$HELPER/Contents/Resources/PIKA.icns"

cat > "$APP/Contents/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>$LABEL</string>
  <key>CFBundleName</key><string>PIKA</string>
  <key>CFBundleDisplayName</key><string>PIKA</string>
  <key>CFBundleExecutable</key><string>PIKA</string>
  <key>CFBundleIconFile</key><string>PIKA</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>2.0</string>
  <key>CFBundleVersion</key><string>2</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.productivity</string>
  <key>NSHumanReadableCopyright</key><string>Private, in-the-moment knowledge assistant. Nothing leaves this Mac; no audio is saved.</string>
  <key>NSMicrophoneUsageDescription</key><string>PIKA turns what your microphone hears into text on this Mac. No audio is saved.</string>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
PL
cat > "$HELPER/Contents/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>$LABEL.background</string>
  <key>CFBundleName</key><string>PIKA</string>
  <key>CFBundleDisplayName</key><string>PIKA</string>
  <key>CFBundleExecutable</key><string>PIKA Background</string>
  <key>CFBundleIconFile</key><string>PIKA</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>2.0</string>
  <key>CFBundleVersion</key><string>2</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSUIElement</key><true/>
  <key>LSBackgroundOnly</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>PIKA turns what your microphone hears into text on this Mac. No audio is saved.</string>
  <key>NSCalendarsFullAccessUsageDescription</key><string>PIKA reads your calendar on this Mac to offer a brief a few minutes before each meeting. It never changes your calendar.</string>
  <key>NSCalendarsUsageDescription</key><string>PIKA reads your calendar on this Mac to offer a brief a few minutes before each meeting. It never changes your calendar.</string>
</dict></plist>
PL
echo "$SUM" > "$APP/Contents/Resources/build.sha"
sign_app "$HELPER"            # the inner app first: the outer signature seals it
sign_app "$APP"
fi

# PIKA Calendar: reads the Mac's Calendar for briefs. A small app of its own, kept outside
# PIKA.app so rebuilding PIKA never touches it, and signed the standard (ad hoc) way: macOS
# won't show the Calendars prompt for one signed with PIKA's own certificate. Rebuilt only
# when its code changes, so the Calendars permission carries over. Optional.
CALAPP="$P/PIKA Calendar.app"
CALSUM="cal1-$(shasum -a 256 < "$P/bin/pika-calendar.swift" 2>/dev/null | cut -c1-64)"   # bump cal1 if the plist below changes
if [ -f "$P/bin/pika-calendar.swift" ] && { [ ! -d "$CALAPP" ] || [ "$(cat "$P/calendar-app.sha" 2>/dev/null)" != "$CALSUM" ]; }; then
  rm -rf "$CALAPP"
  mkdir -p "$CALAPP/Contents/MacOS" "$CALAPP/Contents/Resources"
  if swiftc -O -target "$(uname -m)-apple-macos13.0" -o "$CALAPP/Contents/MacOS/PIKA Calendar" "$P/bin/pika-calendar.swift" 2>/dev/null; then
    cp "$APP/Contents/Resources/PIKA.icns" "$CALAPP/Contents/Resources/PIKA.icns" 2>/dev/null || true
cat > "$CALAPP/Contents/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>$LABEL.calendar</string>
  <key>CFBundleName</key><string>PIKA</string>
  <key>CFBundleDisplayName</key><string>PIKA</string>
  <key>CFBundleExecutable</key><string>PIKA Calendar</string>
  <key>CFBundleIconFile</key><string>PIKA</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>2.0</string>
  <key>CFBundleVersion</key><string>2</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSUIElement</key><true/>
  <key>NSCalendarsFullAccessUsageDescription</key><string>PIKA reads your calendar on this Mac to offer a brief a few minutes before each meeting. It never changes your calendar.</string>
  <key>NSCalendarsUsageDescription</key><string>PIKA reads your calendar on this Mac to offer a brief a few minutes before each meeting. It never changes your calendar.</string>
</dict></plist>
PL
    codesign --force --sign - "$CALAPP" >/dev/null 2>&1 || true
    echo "$CALSUM" > "$P/calendar-app.sha"
  else
    rm -rf "$CALAPP"
  fi
fi

cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>$HELPER/Contents/MacOS/PIKA Background</string><string>--serve</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>ProcessType</key><string>Interactive</string>
  <key>LimitLoadToSessionType</key><string>Aqua</string>
  <key>Umask</key><integer>63</integer>
  <key>StandardOutPath</key><string>$P/server.log</string>
  <key>StandardErrorPath</key><string>$P/server.log</string>
</dict></plist>
PL
touch "$P/server.log"; chmod 600 "$P/server.log"
ok=0
for _ in 1 2 3 4 5; do
  if launchctl bootstrap "$DOMAIN" "$PLIST" 2>/dev/null; then ok=1; break; fi
  sleep 1
done
[ "$ok" -eq 1 ] || launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1 || { echo "PIKA's background service did not start." >&2; exit 1; }
# Let Spotlight and Launchpad find it straight away.
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$APP" 2>/dev/null || true
echo "PIKA is installed in your Applications folder and runs in the background from login."
