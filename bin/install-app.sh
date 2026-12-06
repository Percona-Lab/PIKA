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

# macOS ties the Microphone and Screen Recording grants to this exact build, so
# only rebuild when the app or this script changed; otherwise an update would
# quietly cost the user their permissions.
SUM="$(cat "$P/bin/pika-app.swift" "$0" | shasum -a 256 | cut -c1-64)"
if [ -x "$HELPER/Contents/MacOS/PIKA Background" ] && [ "$(cat "$APP/Contents/Resources/build.sha" 2>/dev/null)" = "$SUM" ]; then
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
</dict></plist>
PL
echo "$SUM" > "$APP/Contents/Resources/build.sha"
codesign --force --sign - "$HELPER" >/dev/null 2>&1
codesign --force --sign - "$APP" >/dev/null 2>&1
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
