# PIKA

**Private, In-the-moment Knowledge Assistant.** Talk on a call, in person, or
dictate: your Mac turns it into text, and Claude puts advice beside it while you
talk.

- Speech to text runs **on your Mac** ([sherpa-onnx]). No audio is ever saved.
- Transcripts stay in `~/.pika/` (readable only by you).
- Advice comes from your own Claude subscription, through Claude Code. Transcript
  text goes to Claude only while **Live advice** is on, or when you ask it
  something. Claude may look things up in your connected tools (read-only),
  and never sends, posts or changes anything because of something said.

## Set up

Easiest: paste the setup prompt from the PIKA page into Claude Code. Or run it
yourself:

```
./install.sh            # 480 MB speech model, better accuracy
./install.sh --small    # 128 MB model, faster, more mistakes
```

Re-running updates PIKA and keeps your transcripts and settings.

## Use

In Claude Code: **"start PIKA"**, then press **Start listening** on the page and
switch **Live advice** on. **"stop PIKA"** when you are done.

The page is `http://pika.localhost:8765/` (loopback only). Install it as an app
with Safari's File > Add to Dock or Chrome's install icon, and keep it beside your
call. A browser that has not used PIKA shows **Sign in**: click it, then **Allow**
in the macOS dialog.

**Always ready.** The installer adds *PIKA Listener* (`~/Applications/PIKA Listener.app`)
and a login agent that keep the page running in the background, so the web app
opens any time. It only listens after you press Start listening, and macOS asks
*PIKA Listener* (not Claude) for the two permissions below. Opening PIKA Listener
from Finder opens the page signed in. Remove it with
`~/.pika/bin/install-listener.sh --remove`, or skip it with `./install.sh --no-listener`.

| Input | Means |
|---|---|
| `me` | the microphone (it hears the whole room) |
| `them` | whatever the Mac plays (the other side of a call) |

## Permissions (granted to PIKA Listener)

| Permission | For |
|---|---|
| Microphone | `me` |
| Screen & System Audio Recording | `them` (macOS shares call audio through ScreenCaptureKit; no video is kept) |

## Files

| Path | What |
|---|---|
| `~/.pika/lines.jsonl` | finished lines, one JSON object each |
| `~/.pika/cards.jsonl` | advice cards shown on the page |
| `~/.pika/bin/` | capture, control server, advisor feed, listener app source |
| `~/.pika/server.log` | the listener's log |
| `~/.claude/skills/pika/SKILL.md` | what Claude Code follows |

To remove PIKA: run `~/.pika/bin/install-listener.sh --remove`, then delete `~/.pika` and `~/.claude/skills/pika`.

[sherpa-onnx]: https://github.com/k2-fsa/sherpa-onnx
