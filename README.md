# PIKA

**P**erconian's **I**nstantaneous **K**nowledge **A**ssistant.

Calls, in-person conversations and dictation become text on your Mac, and Claude
puts advice on screen beside them while you talk. Speech-to-text runs locally
with sherpa-onnx; no audio is ever saved and nothing leaves the Mac.

## Why a pika?

Climb above the tree line and you'll often hear a pika before you see one. It's a
small, round-eared cousin of the rabbit that lives in rock fields high in the
mountains. Pikas keep watch from the boulders and whistle a warning when something
matters, and they spend the summer gathering hay into piles to see them through
the winter. PIKA does the same for your calls: it listens, speaks up when it's
useful, and keeps what you gather on your own Mac. It shares the mountains with
the Percona G.O.A.T.

**Internal use only.** PIKA is built for Percona's own internal calls and meetings.
Do not use it on customer, partner or other external calls.

## What is here

| Path | What it is |
|---|---|
| `bin/capture.py` | Microphone ("me") and system audio ("them") to finished lines in `lines.jsonl` |
| `bin/system-audio.swift` | ScreenCaptureKit helper for the Mac's own sound |
| `bin/server.py` | The local page at `http://pika.localhost:8765/` (loopback only, cookie sign-in, Allow dialog) |
| `bin/advise-feed.py`, `bin/card.py` | Batches lines for a Claude Code session and writes advice cards |
| `bin/pika-app.swift`, `bin/install-app.sh` | The PIKA Mac app (its own window, signed in) plus the hidden helper and login agent that keep the server running |
| `ui/` | The page, PWA manifest, service worker, icons, brand fonts, and the Percona G.O.A.T. (`percona-goat.js`, by Doug, kept unchanged) |
| `skill/SKILL.md` | The Claude Code skill ("start PIKA", "stop PIKA", live advisor) |
| `chaos/` | Builds `pika.tar.gz` and the single-file CHAOS setup page, and publishes it |

## Install

People install from the CHAOS page: Download PIKA, paste one message into Claude
Code, click Allow. The package's own steps are in `chaos/pkg/README.md` and `chaos/pkg/install.sh`.

## Working on it

This repo lives at `~/.pika`, the same folder PIKA runs from. The `.gitignore` is an
allow-list, so transcripts, cards, tokens, logs, the venv and the models stay out.

```
~/.pika/venv/bin/python -I ~/.pika/chaos/build.py     # rebuild package + page
launchctl kickstart -k gui/$(id -u)/com.percona.pika   # after server.py changes
```

`chaos/publish.sh` reads the CHAOS token from `~/.config/chaos/token` and keeps the
page private unless `CHAOS_SHARED=true` is set.

## License

Apache License 2.0. See LICENSE and NOTICE.
