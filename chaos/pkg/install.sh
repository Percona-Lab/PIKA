#!/usr/bin/env bash
# PIKA installer (macOS). Perconian's Instantaneous Knowledge Assistant.
# Speech to text runs on this Mac; no audio is ever written to disk.
# Safe to run again: it updates PIKA and keeps your transcripts and settings.
set -euo pipefail

HOME_DIR="$HOME/.pika"
SKILL_DIR="$HOME/.claude/skills/pika"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODEL="sherpa-onnx-streaming-zipformer-en-2023-06-21"
REL="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models"

APP=1; OPEN=1
for a in "$@"; do
  case "$a" in
    --no-app|--no-listener) APP=0 ;;
    --no-open) OPEN=0 ;;
    --small) MODEL="sherpa-onnx-streaming-zipformer-en-20M-2023-02-17"; NO_REFINE=1 ;;
    -h|--help) echo "usage: install.sh [--small] [--no-app] [--no-open]"
               echo "  --small    128 MB live model instead of 480 MB, and no 460 MB second pass"
               echo "  --no-app   skip the PIKA app (Claude starts PIKA when asked)"
               echo "  --no-open  do not open PIKA when done"; exit 0 ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done

say()  { printf '\033[1m==>\033[0m %s\n' "$*"; }
die()  { printf '\033[31mStopped:\033[0m %s\n' "$*" >&2; exit 1; }

# ---- requirements -----------------------------------------------------------
[ "$(uname -s)" = "Darwin" ] || die "PIKA runs on macOS only."
MAJOR="$(sw_vers -productVersion | cut -d. -f1)"
[ "$MAJOR" -ge 13 ] || die "PIKA needs macOS 13 or later (this Mac has $(sw_vers -productVersion))."

if ! xcode-select -p >/dev/null 2>&1 || ! command -v swiftc >/dev/null; then
  xcode-select --install >/dev/null 2>&1 || true
  die "macOS needs its free developer tools first. A window should have opened: click Install,
wait until it says the software was installed (a few minutes), then run this installer again."
fi

PY=""
if command -v uv >/dev/null; then PY="uv"
elif command -v python3 >/dev/null && python3 -c 'import sys; sys.exit(0 if sys.version_info[:2] >= (3,9) else 1)' 2>/dev/null; then
  PY="$(command -v python3)"
else die "Python 3.9 or later was not found. It comes with the developer tools; reinstall them and try again."
fi

say "Installing PIKA into $HOME_DIR"
mkdir -p "$HOME_DIR/bin" "$HOME_DIR/models"
chmod 700 "$HOME_DIR"

# ---- python environment -----------------------------------------------------
if [ ! -x "$HOME_DIR/venv/bin/python" ]; then
  say "Creating PIKA's private Python environment"
  if [ "$PY" = "uv" ]; then uv venv --quiet "$HOME_DIR/venv"; else "$PY" -m venv "$HOME_DIR/venv"; fi
fi
say "Installing the speech-to-text libraries"
if [ "$PY" = "uv" ]; then
  uv pip install --quiet --python "$HOME_DIR/venv/bin/python" sherpa-onnx sounddevice numpy
else
  "$HOME_DIR/venv/bin/python" -m pip install --quiet --disable-pip-version-check sherpa-onnx sounddevice numpy
fi
"$HOME_DIR/venv/bin/python" -c 'import sherpa_onnx, sounddevice, numpy' \
  || die "The speech libraries did not install; see the messages above."

# ---- models -----------------------------------------------------------------
if [ -d "$HOME_DIR/models/$MODEL" ]; then
  say "Speech model already downloaded"
else
  say "Downloading the speech model (the big step: $( [ "${MODEL#*20M}" != "$MODEL" ] && echo 128 || echo 480 ) MB)"
  curl -fL --retry 3 --progress-bar -o "$HOME_DIR/models/$MODEL.tar.bz2" "$REL/$MODEL.tar.bz2"
  tar xjf "$HOME_DIR/models/$MODEL.tar.bz2" -C "$HOME_DIR/models"
  rm -f "$HOME_DIR/models/$MODEL.tar.bz2"
fi
if [ ! -f "$HOME_DIR/models/silero_vad.onnx" ]; then
  say "Downloading the voice-detection model (1 MB)"
  curl -fsSL -o "$HOME_DIR/models/silero_vad.onnx" "$REL/silero_vad.onnx"
fi

VOICE=3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx
if [ ! -f "$HOME_DIR/models/$VOICE" ]; then
  say "Downloading the model that tells voices apart (30 MB)"
  curl -fL --retry 3 --progress-bar -o "$HOME_DIR/models/$VOICE.part" \
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/$VOICE" \
    && mv "$HOME_DIR/models/$VOICE.part" "$HOME_DIR/models/$VOICE" \
    || { rm -f "$HOME_DIR/models/$VOICE.part"; say "  (skipped: lines will not be split by voice)"; }
fi
REFINE=sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8
if [ -z "${NO_REFINE:-}" ] && [ ! -d "$HOME_DIR/models/$REFINE" ]; then
  say "Downloading the accurate speech model (460 MB, once)"
  T="$HOME_DIR/models/.$REFINE.part"; rm -rf "$T"; mkdir -p "$T"
  if curl -fL --retry 3 --progress-bar -o "$T/m.tar.bz2" "$REL/$REFINE.tar.bz2" \
     && tar xjf "$T/m.tar.bz2" -C "$T" && [ -f "$T/$REFINE/encoder.int8.onnx" ]; then
    rm -rf "$T/$REFINE/test_wavs"; mv "$T/$REFINE" "$HOME_DIR/models/$REFINE"
  else
    say "  (skipped: lines keep the live model's text; run the installer again to retry)"
  fi
  rm -rf "$T"
fi

# ---- PIKA itself --------------------------------------------------------------
say "Installing PIKA"
cp "$SRC"/bin/*.py "$SRC"/bin/*.swift "$SRC"/bin/*.sh "$HOME_DIR/bin/"
rm -rf "$HOME_DIR/ui"; cp -R "$SRC/ui" "$HOME_DIR/ui"
cp "$SRC/VERSION" "$SRC/CHANGELOG.json" "$HOME_DIR/"
rm -f "$HOME_DIR/update.json"                                  # this update is done
chmod 700 "$HOME_DIR"/bin/*.py "$HOME_DIR"/bin/*.sh

say "Building the system-audio helper"
swiftc -O -parse-as-library -target "$(uname -m)-apple-macos13.0" \
  -framework ScreenCaptureKit -framework CoreMedia -framework AudioToolbox \
  -o "$HOME_DIR/bin/system-audio" "$HOME_DIR/bin/system-audio.swift" \
  || die "The system-audio helper did not build."
swiftc -O -target "$(uname -m)-apple-macos13.0" -framework CoreAudio -framework CoreGraphics \
  -o "$HOME_DIR/bin/meeting-watch" "$HOME_DIR/bin/meeting-watch.swift" \
  || die "The Zoom meeting helper did not build."
# Which permissions PIKA has, for the page's Set up PIKA checklist.
swiftc -O -target "$(uname -m)-apple-macos13.0" -framework ScreenCaptureKit \
  -o "$HOME_DIR/bin/pika-access" "$HOME_DIR/bin/pika-access.swift" 2>/dev/null \
  || rm -f "$HOME_DIR/bin/pika-access"
# One picture of Zoom's window when the user clicks Ask about the screen. Optional.
swiftc -O -target "$(uname -m)-apple-macos14.0" -framework ScreenCaptureKit \
  -o "$HOME_DIR/bin/zoom-shot" "$HOME_DIR/bin/zoom-shot.swift" 2>/dev/null \
  || rm -f "$HOME_DIR/bin/zoom-shot"
# Next meetings from the Mac's Calendar, for briefs. Optional.
swiftc -O -target "$(uname -m)-apple-macos13.0" \
  -o "$HOME_DIR/bin/pika-calendar" "$HOME_DIR/bin/pika-calendar.swift" 2>/dev/null \
  || rm -f "$HOME_DIR/bin/pika-calendar"
# Live names on Zoom calls (who is unmuted). Optional: PIKA works without it.
swiftc -O -target "$(uname -m)-apple-macos13.0" \
  -o "$HOME_DIR/bin/zoom-speakers" "$HOME_DIR/bin/zoom-speakers.swift" 2>/dev/null \
  || rm -f "$HOME_DIR/bin/zoom-speakers"
# Search by meaning uses Apple's on-device language model (macOS 14+). Without it,
# transcript search still works, by exact words.
swiftc -O -target "$(uname -m)-apple-macos14.0" -framework NaturalLanguage \
  -o "$HOME_DIR/bin/embed" "$HOME_DIR/bin/embed.swift" 2>/dev/null \
  || { rm -f "$HOME_DIR/bin/embed"; say "  (search by meaning needs macOS 14; search will use exact words)"; }

for f in lines.jsonl cards.jsonl asks.jsonl; do touch "$HOME_DIR/$f"; chmod 600 "$HOME_DIR/$f"; done

# ---- Claude Code: PIKA's advisor runs your own Claude through it ---------------
CLAUDE_BIN="$(command -v claude || true)"
[ -z "$CLAUDE_BIN" ] && [ -x "$HOME/.local/bin/claude" ] && CLAUDE_BIN="$HOME/.local/bin/claude"
if [ -z "$CLAUDE_BIN" ]; then
  say "Installing Claude Code (Anthropic's official installer)"
  curl -fsSL https://claude.ai/install.sh | bash >/dev/null 2>&1 \
    || say "  (Claude Code did not install; Live advice will ask for it)"
fi

say "Teaching Claude Code about PIKA"
mkdir -p "$SKILL_DIR"; cp "$SRC/skill/SKILL.md" "$SKILL_DIR/"
# Claude Code and the Claude desktop app's Chat can search your saved transcripts
# through a local, read-only MCP server (pika-transcripts). Only that entry is touched.
say "Letting Claude search your PIKA transcripts"
"$HOME_DIR/venv/bin/python" -I "$HOME_DIR/bin/register_mcp.py" \
  || say "  (could not register the transcript search server; PIKA still works)"

rm -f "$HOME_DIR/bin/install-listener.sh" "$HOME_DIR/bin/pika-listener.swift"   # older versions

if [ "$APP" -eq 1 ]; then
  say "Installing the PIKA app"
  "$HOME_DIR/bin/install-app.sh" >/dev/null || die "The PIKA app did not install."
  # The current icon as a Finder custom icon: it sits outside the app's signed
  # contents, so a new icon never costs the Microphone or Screen Recording grants.
  osascript -l JavaScript -e 'ObjC.import("AppKit"); $.NSWorkspace.sharedWorkspace.setIconForFileOptions($.NSImage.alloc.initWithContentsOfFile("'"$HOME_DIR"'/ui/icons/icon-1024.png"), "'"$HOME"'/Applications/PIKA.app", 0)' >/dev/null 2>&1 || true
  cat <<DONE

PIKA $(cat "$HOME_DIR/VERSION") is installed. Open it any time: press Command-Space and type PIKA.
The first time you press Start listening, click Allow when your Mac asks.
If it opens System Settings instead, switch PIKA on there.
DONE
  [ "$OPEN" -eq 1 ] && open "$HOME/Applications/PIKA.app"
else
  cat <<DONE

PIKA $(cat "$HOME_DIR/VERSION") is installed. In Claude Code, say: start PIKA
DONE
fi
