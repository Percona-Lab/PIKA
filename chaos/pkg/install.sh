#!/usr/bin/env bash
# PIKA installer (macOS). Private, In-the-moment Knowledge Assistant.
# Speech to text runs on this Mac; no audio is ever written to disk.
# Safe to run again: it updates PIKA and keeps your transcripts and settings.
set -euo pipefail

HOME_DIR="$HOME/.pika"
SKILL_DIR="$HOME/.claude/skills/pika"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODEL="sherpa-onnx-streaming-zipformer-en-2023-06-21"
REL="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models"

LISTENER=1
for a in "$@"; do
  case "$a" in
    --no-listener) LISTENER=0 ;;
    --small) MODEL="sherpa-onnx-streaming-zipformer-en-20M-2023-02-17" ;;
    -h|--help) echo "usage: install.sh [--small] [--no-listener]"; echo "  --small        128 MB speech model instead of 480 MB"; echo "  --no-listener  do not keep PIKA running in the background"; exit 0 ;;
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

# ---- PIKA itself --------------------------------------------------------------
say "Installing PIKA"
cp "$SRC"/bin/*.py "$SRC"/bin/*.swift "$SRC"/bin/*.sh "$HOME_DIR/bin/"
rm -rf "$HOME_DIR/ui"; cp -R "$SRC/ui" "$HOME_DIR/ui"
chmod 700 "$HOME_DIR"/bin/*.py "$HOME_DIR"/bin/*.sh

say "Building the system-audio helper"
swiftc -O -parse-as-library -target "$(uname -m)-apple-macos13.0" \
  -framework ScreenCaptureKit -framework CoreMedia -framework AudioToolbox \
  -o "$HOME_DIR/bin/system-audio" "$HOME_DIR/bin/system-audio.swift" \
  || die "The system-audio helper did not build."

for f in lines.jsonl cards.jsonl asks.jsonl; do touch "$HOME_DIR/$f"; chmod 600 "$HOME_DIR/$f"; done

say "Teaching Claude Code about PIKA"
mkdir -p "$SKILL_DIR"; cp "$SRC/skill/SKILL.md" "$SKILL_DIR/"

if [ "$LISTENER" -eq 1 ]; then
  say "Installing PIKA Listener, which keeps PIKA ready in the background"
  "$HOME_DIR/bin/install-listener.sh" >/dev/null || die "PIKA Listener did not start."
fi

if [ "$LISTENER" -eq 1 ]; then READY="PIKA is installed and ready at http://pika.localhost:8765/
(PIKA Listener keeps it running, and starts it again at every login.)"
else READY="PIKA is installed. Claude starts it when you ask."; fi
cat <<DONE

$READY

  In Claude Code, say:  start PIKA

The first time you press Start listening, macOS asks PIKA Listener for:
  Microphone                      - for your voice
  Screen & System Audio Recording - for the other side of a call
                                    (switch PIKA Listener on in System
                                    Settings, then click Quit & Reopen)
DONE
