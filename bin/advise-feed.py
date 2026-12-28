#!/usr/bin/env python3
"""Feed for a Claude advisor session: one stdout line per batch, not per utterance.

Run under the Monitor tool. Every printed line wakes Claude once, so this is
what keeps advising affordable. Prints:

  ASK id=<id> model=<m> :: <question typed on the control page>
  BATCH id=<n> model=<m> lines=<k> :: them: ... // me: ...
  QUESTION id=<n> model=<m> lines=<k> :: <speaker>: <the question> || before: them: ... // me: ...
  DO id=<id> card=<card> :: <action>   the user clicked "Do it" on a card: do exactly that
  CANCEL lookup=<id>         the user cancelled that lookup on the page: stop it
  ZOOM session=<id> start=<utc> end=<utc> [auto]   fetch the Zoom notes transcript
                             for that time and attach it (auto: listening just stopped)

A line that sounds like a question is sent at once as a QUESTION (with the
lines before it) instead of waiting for the batch, so the advisor can show an
"Answering" card while it looks the answer up.

Batches are only printed while the page's Advisor switch is on
(~/.pika/advisor.json). Questions from the page always go through,
because the user asked them.
"""
import argparse, json, os, re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import connectors  # noqa: E402

ROOT = Path.home() / ".pika"
ap = argparse.ArgumentParser()
ap.add_argument("--lines", default=str(ROOT / "lines.jsonl"))
ap.add_argument("--asks", default=str(ROOT / "asks.jsonl"))
ap.add_argument("--state", default=str(ROOT / "advisor.json"))
ap.add_argument("--quiet", type=float, default=4.0, help="pause after the last line before sending")
ap.add_argument("--min-gap", type=float, default=30.0, help="minimum seconds between batches")
ap.add_argument("--max-wait", type=float, default=60.0, help="send anyway once the oldest line is this old")
ap.add_argument("--max-chars", type=int, default=2400)
ap.add_argument("--lookups", default=str(ROOT / "lookups.jsonl"))
ap.add_argument("--heartbeat", default=str(ROOT / "advisor.heartbeat"),
                help="file touched every few seconds while this feed runs")
args = ap.parse_args()

if not os.environ.get("PIKA_FEED_CHECKED"):   # a Claude Code session runs this itself (the built-in advisor has already checked)
    import claude_account  # noqa: E402
    _why = claude_account.check()
    if _why:
        sys.exit("PIKA: " + _why)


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
        model = str(s.get("model") or "haiku")
        if model not in ("haiku", "sonnet", "opus"):   # "session" was removed in 2.16
            model = "haiku"
        eff = connectors.effective(s)  # this meeting's connectors ride along with the model
        if eff is not connectors.ALL:
            if isinstance(eff, tuple):
                model += " off=" + ",".join(sorted(eff[1]))
            else:
                model += " connectors=" + (",".join(sorted(eff)) or "none")
        return bool(s.get("enabled")), model
    except (OSError, ValueError, AttributeError):
        return False, "haiku"


def one_line(s):
    return " ".join(str(s).split())


def optout(sid):
    """Did a customer on this session opt out of AI, or did PIKA stay off for it? Then nothing of it goes to Claude."""
    try:
        return any(s.get("id") == sid and (s.get("optout") or s.get("off")) for s in json.loads((ROOT / "sessions.json").read_text())["sessions"])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def emit(s):
    sys.stdout.write(s + "\n")
    sys.stdout.flush()


QWORDS = re.compile(r"^(how|what|what's|whats|why|when|where|which|who|can|could|does|do|did|is|are|was|"
                    r"should|would|will|have|has|any idea|is there|are there|do you know)\b", re.I)


def is_question(text):
    """Cheap first pass; the advisor decides whether it is worth looking up."""
    t = text.strip()
    if len(t.split()) < 4:
        return False
    return t.endswith("?") or bool(QWORDS.match(t))


PIDFILE = ROOT / "capture.pid"
MIN_CALL = 120          # listening for at least this long counts as a call worth a Zoom lookup


def utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def current_session():
    try:
        return json.loads((ROOT / "sessions.json").read_text()).get("current", "")
    except (OSError, ValueError):
        return ""


HEARTBEAT = Path(args.heartbeat)          # tells the page a Claude session is attached
lines, asks, lookups = Follower(args.lines), Follower(args.asks), Follower(args.lookups)
pending, first_at, last_at, last_sent, batch_no = [], 0.0, 0.0, 0.0, 0
was_on, beat = None, 0.0
listening_since = utc_now() if PIDFILE.exists() else None
listening_t0 = time.monotonic() if listening_since else 0.0

while True:
    now = time.monotonic()
    if now - beat >= 3:
        HEARTBEAT.touch(mode=0o600)
        os.utime(HEARTBEAT)
        beat = now
    # Listening stopped after a real call: ask for the Zoom notes transcript of it.
    running = PIDFILE.exists()
    if running and not listening_since:
        listening_since, listening_t0 = utc_now(), now
    elif not running and listening_since:
        if now - listening_t0 >= MIN_CALL and not optout(current_session()):
            emit(f"ZOOM session={current_session()} start={listening_since} end={utc_now()} auto")
        listening_since = None

    on, model = state()
    if on and not was_on:
        last_sent = now - args.min_gap + args.quiet   # first batch soon after switching on
    was_on = on

    for q in asks.read():
        if q.get("kind") == "zoom":
            if optout(q.get("session")):           # a customer on it opted out of AI
                continue
            emit(f"ZOOM session={one_line(q.get('session', '?'))} start={one_line(q.get('start', ''))} "
                 f"end={one_line(q.get('end', ''))}")
            continue
        if q.get("kind") == "tidy":
            tm = q.get("model") if q.get("model") in ("haiku", "sonnet", "opus") else "sonnet"
            emit(f"TIDY id={one_line(q.get('id', '?'))} model={tm}")
            continue
        if q.get("kind") == "tasks":
            if optout(q.get("session")):
                continue
            emit(f"TASKS id={one_line(q.get('id', '?'))} session={one_line(q.get('session', '?'))}")
            continue
        if q.get("kind") == "brief":
            bm = q.get("model") if q.get("model") in ("haiku", "sonnet", "opus") else model
            emit(f"BRIEF id={one_line(q.get('id', '?'))} model={bm} :: {json.dumps(q.get('event') or {}, ensure_ascii=False)}")
            continue
        if q.get("kind") == "do":
            emit(f"DO id={one_line(q.get('id', '?'))} card={one_line(q.get('card', '?'))} :: {one_line(q.get('text', ''))}")
            continue
        text = one_line(q.get("text", ""))
        if text:
            sess = f" session={one_line(q['session'])}" if q.get("session") else (" scope=full" if q.get("scope") == "full" else "")
            shot = " shot=1" if q.get("shot") else ""
            shot += f" thread={one_line(q['thread'])}" if q.get("thread") else ""
            am = q.get("model") if q.get("model") in ("haiku", "sonnet", "opus") else model
            emit(f"ASK id={one_line(q.get('id', '?'))} model={am}{sess}{shot} :: {text}")

    for lk in lookups.read():
        if lk.get("state") == "cancelled":
            emit(f"CANCEL lookup={one_line(lk.get('id', '?'))}")

    question = None
    for ev in lines.read():
        if not on or not ev.get("text"):
            continue
        if not pending:
            first_at = now
        pending.append(ev)
        last_at = now
        if is_question(ev["text"]):
            question = ev
    if not on:
        pending = []

    if question is not None and pending:
        batch_no += 1
        q = f"{question.get('speaker', '?')}{' ' + str(question['voice']) if question.get('voice') else ''}: {one_line(question['text'])}"
        before = [f"{e.get('speaker', '?')}{' ' + str(e['voice']) if e.get('voice') else ''}: {one_line(e['text'])}" for e in pending if e is not question]
        while len(" // ".join(before)) > args.max_chars and before:
            before.pop(0)
        emit(f"QUESTION id={batch_no} model={model} lines={len(pending)} :: {q}"
             + (" || before: " + " // ".join(before) if before else ""))
        pending, last_sent = [], now

    ready = pending and (
        (now - last_at >= args.quiet and now - last_sent >= args.min_gap)
        or now - first_at >= args.max_wait)
    if ready:
        batch_no += 1
        parts = [f"{e.get('speaker', '?')}{' ' + str(e['voice']) if e.get('voice') else ''}: {one_line(e['text'])}" for e in pending]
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
