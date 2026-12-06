#!/usr/bin/env python3
"""Feed for a Claude advisor session: one stdout line per batch, not per utterance.

Run under the Monitor tool. Every printed line wakes Claude once, so this is
what keeps advising affordable. Prints:

  ASK id=<id> model=<m> :: <question typed on the control page>
  BATCH id=<n> model=<m> lines=<k> :: them: ... // me: ...

Batches are only printed while the page's Advisor switch is on
(~/.pika/advisor.json). Questions from the page always go through,
because the user asked them.
"""
import argparse, json, os, sys, time
from pathlib import Path

ROOT = Path.home() / ".pika"
ap = argparse.ArgumentParser()
ap.add_argument("--lines", default=str(ROOT / "lines.jsonl"))
ap.add_argument("--asks", default=str(ROOT / "asks.jsonl"))
ap.add_argument("--state", default=str(ROOT / "advisor.json"))
ap.add_argument("--quiet", type=float, default=4.0, help="pause after the last line before sending")
ap.add_argument("--min-gap", type=float, default=30.0, help="minimum seconds between batches")
ap.add_argument("--max-wait", type=float, default=60.0, help="send anyway once the oldest line is this old")
ap.add_argument("--max-chars", type=int, default=2400)
args = ap.parse_args()


class Follower:
    """tail -F for one file: starts at the end, survives truncation and replacement."""
    def __init__(self, path):
        self.path = Path(path)
        self.f = None
        self.ino = None
        self.buf = ""
        self._open(at_end=True)

    def _open(self, at_end):
        try:
            self.f = open(self.path, "r", encoding="utf-8", errors="replace")
            st = os.fstat(self.f.fileno())
            self.ino = st.st_ino
            if at_end:
                self.f.seek(0, os.SEEK_END)
        except FileNotFoundError:
            self.f, self.ino = None, None

    def read(self):
        if self.f is None:
            self._open(at_end=False)
            if self.f is None:
                return []
        try:
            st = os.stat(self.path)
            if st.st_ino != self.ino or st.st_size < self.f.tell():
                self.f.close()
                self._open(at_end=False)
                if self.f is None:
                    return []
        except FileNotFoundError:
            return []
        self.buf += self.f.read()
        *done, self.buf = self.buf.split("\n")
        out = []
        for raw in done:
            raw = raw.strip()
            if not raw:
                continue
            try:
                out.append(json.loads(raw))
            except json.JSONDecodeError:
                pass
        return out


def state():
    try:
        s = json.loads(Path(args.state).read_text())
        return bool(s.get("enabled")), str(s.get("model") or "session")
    except (OSError, ValueError):
        return False, "session"


def one_line(s):
    return " ".join(str(s).split())


def emit(s):
    sys.stdout.write(s + "\n")
    sys.stdout.flush()


HEARTBEAT = ROOT / "advisor.heartbeat"   # tells the page a Claude session is attached
lines, asks = Follower(args.lines), Follower(args.asks)
pending, first_at, last_at, last_sent, batch_no = [], 0.0, 0.0, 0.0, 0
was_on, beat = None, 0.0

while True:
    now = time.monotonic()
    if now - beat >= 3:
        HEARTBEAT.touch(mode=0o600)
        os.utime(HEARTBEAT)
        beat = now
    on, model = state()
    if on and not was_on:
        last_sent = now - args.min_gap + args.quiet   # first batch soon after switching on
    was_on = on

    for q in asks.read():
        text = one_line(q.get("text", ""))
        if text:
            emit(f"ASK id={one_line(q.get('id', '?'))} model={model} :: {text}")

    for ev in lines.read():
        if not on or not ev.get("text"):
            continue
        if not pending:
            first_at = now
        pending.append(ev)
        last_at = now
    if not on:
        pending = []

    ready = pending and (
        (now - last_at >= args.quiet and now - last_sent >= args.min_gap)
        or now - first_at >= args.max_wait)
    if ready:
        batch_no += 1
        parts = [f"{e.get('speaker', '?')}: {one_line(e['text'])}" for e in pending]
        dropped = 0
        while len(" // ".join(parts)) > args.max_chars and len(parts) > 1:
            parts.pop(0)
            dropped += 1
        head = f"BATCH id={batch_no} model={model} lines={len(pending)}"
        if dropped:
            head += f" (first {dropped} omitted, see lines.jsonl)"
        emit(f"{head} :: " + " // ".join(parts))
        pending, last_sent = [], now
    time.sleep(0.5)
