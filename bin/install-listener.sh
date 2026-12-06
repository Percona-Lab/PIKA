#!/usr/bin/env bash
# Build "PIKA Listener.app" in ~/Applications and keep it running with a login
# agent, so http://pika.localhost:8765/ (and the PIKA web app) always opens.
#   install-listener.sh            install or update, and start it
#   install-listener.sh --remove   stop it and remove the app and agent
set -euo pipefail
P="$HOME/.pika"
APP="$HOME/Applications/PIKA Listener.app"
LABEL="com.percona.pika.listener"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
if [ "${1:-}" = "--remove" ]; then
  rm -rf "$APP" "$PLIST"; echo "PIKA Listener removed."; exit 0
fi

# macOS ties the Microphone and Screen Recording grants to this exact build, so
# only rebuild when the launcher or this script changed; otherwise an update
# would quietly cost the user their permissions.
SUM="$(cat "$P/bin/pika-listener.swift" "$0" | shasum -a 256 | cut -c1-64)"
if [ -x "$APP/Contents/MacOS/PIKA Listener" ] && [ "$(cat "$APP/Contents/Resources/build.sha" 2>/dev/null)" = "$SUM" ]; then
  :
else
rm -rf "$APP"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$HOME/Library/LaunchAgents"
swiftc -O -target "$(uname -m)-apple-macos13.0" -o "$APP/Contents/MacOS/PIKA Listener" "$P/bin/pika-listener.swift"

# icon
mkdir "$TMP/PIKA.iconset"
for s in 16 32 128 256 512; do
  sips -z $s $s "$P/ui/icons/icon-1024.png" --out "$TMP/PIKA.iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$P/ui/icons/icon-1024.png" --out "$TMP/PIKA.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$TMP/PIKA.iconset" -o "$APP/Contents/Resources/PIKA.icns"

cat > "$APP/Contents/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>$LABEL</string>
  <key>CFBundleName</key><string>PIKA Listener</string>
  <key>CFBundleDisplayName</key><string>PIKA Listener</string>
  <key>CFBundleExecutable</key><string>PIKA Listener</string>
  <key>CFBundleIconFile</key><string>PIKA</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSUIElement</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>PIKA turns what your microphone hears into text on this Mac. No audio is saved.</string>
</dict></plist>
PL
echo "$SUM" > "$APP/Contents/Resources/build.sha"
codesign --force --sign - "$APP" >/dev/null 2>&1
fi

cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>$APP/Contents/MacOS/PIKA Listener</string><string>--serve</string>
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
launchctl bootstrap "$DOMAIN" "$PLIST"
echo "PIKA Listener is running and starts at every login: http://pika.localhost:8765/"
