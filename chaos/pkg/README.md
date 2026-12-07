# PIKA

**Perconian's Instantaneous Knowledge Assistant.** Talk on a call, in person, or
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
./install.sh            # about 950 MB of speech models, best accuracy
./install.sh --small    # 128 MB, faster, more mistakes
```

Two models work together: a fast one shows words as they are said, and a
stronger one (NVIDIA Parakeet) writes each finished line again, with punctuation.

Re-running updates PIKA and keeps your transcripts and settings.

## Use

In Claude Code: **"start PIKA"**, then press **Start listening** on the page and
switch **Live advice** on. **"stop PIKA"** when you are done.

**The PIKA app.** The installer puts *PIKA* in `~/Applications` and opens it. Open
it any time (Command-Space, type PIKA): it shows PIKA in its own window, already
signed in. A hidden helper inside it keeps PIKA's server running from login, so the
app opens instantly. It only listens after you press Start listening, and macOS asks
*PIKA* (not Claude) for the two permissions below. Skip the app with
`./install.sh --no-app`; then say "start PIKA" and it opens in your browser at
`http://pika.localhost:8765/` (loopback only; click **Sign in**, then **Allow**).

| Input | Means |
|---|---|
| `me` | the microphone (it hears the whole room) |
| `them` | whatever the Mac plays (the other side of a call) |

## Permissions (granted to PIKA)

| Permission | For |
|---|---|
| Microphone | `me` |
| Screen & System Audio Recording | `them` (macOS shares call audio through ScreenCaptureKit; no video is kept) |

## Files

| Path | What |
|---|---|
| `~/.pika/lines.jsonl` | finished lines, one JSON object each |
| `~/.pika/cards.jsonl` | advice cards shown on the page |
| `~/.pika/bin/` | capture, control server, advisor feed, PIKA app source |
| `~/.pika/server.log` | the server's log |
| `~/.claude/skills/pika/SKILL.md` | what Claude Code follows |

To remove PIKA: run `~/.pika/bin/install-app.sh --remove`, then delete `~/.pika` and `~/.claude/skills/pika`.

[sherpa-onnx]: https://github.com/k2-fsa/sherpa-onnx
