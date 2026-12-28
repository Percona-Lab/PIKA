"""PIKA sessions: one per conversation, started with "New session".

A session owns everything that happened from its start until the next session
started: finished lines, advice cards and page questions. Assignment is by time,
so capture.py and card.py need not know about sessions, and a session can span
several Start/Stop presses. Stored in ~/.pika/sessions.json (mode 0600):

    {"current": "<id>", "sessions": [{"id", "name", "started"}, ...]}  (oldest first)
"""
import datetime, json, os, threading
from pathlib import Path

ROOT = Path.home() / ".pika"
STORE = ROOT / "sessions.json"
LINES, CARDS, ASKS = ROOT / "lines.jsonl", ROOT / "cards.jsonl", ROOT / "asks.jsonl"
ZOOM = ROOT / "zoom"          # <session id>.json: a Zoom notes transcript with names (zoom_import.py)
LOCK = threading.RLock()
UTC = datetime.timezone.utc


def now():
    return datetime.datetime.now(UTC)


def iso(dt):
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def parse(ts):
    try:
        dt = datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def read_jsonl(path):
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                try:
                    out.append(json.loads(raw))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def _write(data):
    tmp = STORE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STORE)


def line_time(r):
    """When a finished line was said: its capture run's start plus its offset."""
    start = parse(r.get("session", ""))
    if not start:
        return None
    try:
        return start + datetime.timedelta(seconds=float(r.get("t", 0)))
    except (TypeError, ValueError):
        return start


def _earliest():
    times = [line_time(r) for r in read_jsonl(LINES)] + [parse(c.get("ts")) for c in read_jsonl(CARDS)]
    times = [t for t in times if t]
    return min(times) if times else now()


def load():
    """The store, created on first use: everything recorded so far becomes session one."""
    with LOCK:
        try:
            data = json.loads(STORE.read_text())
            if data.get("sessions"):
                return data
        except (OSError, ValueError):
            pass
        first = _new_entry(_earliest())
        data = {"current": first["id"], "sessions": [first]}
        _write(data)
        return data


def _new_entry(started):
    sid = started.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return {"id": sid, "name": "", "started": iso(started)}


def new_session(name=""):
    with LOCK:
        data = load()
        start = now()
        last = parse(data["sessions"][-1]["started"])
        if last and start <= last:                  # two clicks in one second
            start = last + datetime.timedelta(seconds=1)
        entry = _new_entry(start)
        entry["name"] = clean_name(name)
        data["sessions"].append(entry)
        data["current"] = entry["id"]
        data.pop("closed", None)
        data.pop("closed_at", None)
        _write(data)
        return entry


def restart(sid, name=""):
    """Reuse an empty session for a new start: it starts now, with this name."""
    with LOCK:
        data = load()
        for i, s in enumerate(data["sessions"]):
            if s["id"] == sid:
                start, prev = now(), parse(data["sessions"][i - 1]["started"]) if i else None
                if prev and start <= prev:
                    start = prev + datetime.timedelta(seconds=1)
                s["started"], s["name"] = iso(start), clean_name(name)
                s.pop("people", None)            # who was invited belongs to the earlier start's meeting
                for k in ('off', 'optout', 'customer'):   # and so does what kind of call it was
                    s.pop(k, None)
                data.pop("closed", None)
                data.pop("closed_at", None)
                _write(data)
                return s
        return None


def close():
    """End session: the current session is finished and the page starts blank.
    It stays in History; the next Start opens a new one."""
    with LOCK:
        data = load()
        if not data.get("closed"):
            data["closed"] = True
            data["closed_at"] = iso(now())
            _write(data)


REOPEN_MIN = 30     # an ended session can be continued for this many minutes


def resumable():
    """The session just ended, if it can still be continued: (entry, until) or None."""
    try:
        data = load()
    except Exception:
        return None
    at = parse(data.get("closed_at", "")) if data.get("closed") else None
    if not at:
        return None
    until = at + datetime.timedelta(minutes=REOPEN_MIN)
    if now() >= until:
        return None
    cur = next((s for s in data["sessions"] if s["id"] == data["current"]), None)
    return (cur, iso(until)) if cur else None


def reopen():
    """Continue the session that just ended (within REOPEN_MIN). Returns it, or None."""
    with LOCK:
        if not resumable():
            return None
        data = load()
        data.pop("closed", None)
        data.pop("closed_at", None)
        _write(data)
        return next((s for s in data["sessions"] if s["id"] == data["current"]), None)


def is_closed():
    try:
        return bool(load().get("closed"))
    except Exception:
        return False


def clean_name(name):
    return " ".join(str(name or "").split())[:80]


GENERIC = {"", "zoom meeting", "google meet", "slack huddle", "call"}


def name_if_generic(sid, title):
    """Give a call session its real title (calendar event, Zoom topic), unless the
    user already named it."""
    title = clean_name(title)
    if not title:
        return None
    with LOCK:
        for s in load()["sessions"]:
            if s["id"] == sid:
                return rename(sid, title) if s.get("name", "").strip().lower() in GENERIC else None
    return None


def rename(sid, name):
    with LOCK:
        data = load()
        for s in data["sessions"]:
            if s["id"] == sid:
                s["name"] = clean_name(name)
                _write(data)
                return s
        return None


def set_people(sid, me, others, more=False):
    """Who was invited to this call, from the calendar: the user's own name and the others'.
    Used to name voices (a two-person call needs no guessing) and offered when naming one."""
    clean = lambda n: " ".join(str(n or "").split())[:60]
    others = [o for o in dict.fromkeys(clean(o) for o in others) if o and o != clean(me)][:40]
    with LOCK:
        data = load()
        for s in data["sessions"]:
            if s["id"] == sid:
                s["people"] = {"me": clean(me), "others": others}
                if more:                         # hidden guest list, or a group invited: there are others
                    s["people"]["more"] = True
                _write(data)
                return s["people"]
    return None


def window(data, sid):
    """[start, end) of a session; end is None for the newest one."""
    ss = data["sessions"]
    for i, s in enumerate(ss):
        if s["id"] == sid:
            end = parse(ss[i + 1]["started"]) if i + 1 < len(ss) else None
            return s, parse(s["started"]), end
    return None, None, None


def _inside(t, start, end):
    return t is not None and start is not None and t >= start and (end is None or t < end)


NEAR_AFTER, NEAR_BEFORE = 8.0, 30.0       # seconds: how close the voices around a short line must be


def fill_voices(lines):
    """A line too short for a voice print takes the voice that speaks just before and just after it,
    when that is the same voice ("Again," in the middle of someone's turn). Marked "near"."""
    last = {}            # (capture run, source) -> last voiced line
    waiting = {}         # (capture run, source) -> voiceless lines since then
    for r in lines:
        k = (r.get("session"), r.get("speaker"))
        if not r.get("voice"):
            if r.get("speaker") == "them" or r.get("speaker") == "me":
                waiting.setdefault(k, []).append(r)
            continue
        prev = last.get(k)
        for w in waiting.pop(k, []):
            try:
                if prev and prev["voice"] == r["voice"] and float(r["t"]) - float(w["t"]) <= NEAR_AFTER \
                        and float(w["t"]) - float(prev["t"]) <= NEAR_BEFORE:
                    w["voice"], w["voice_near"] = r["voice"], True
            except (KeyError, TypeError, ValueError):
                pass
        last[k] = r
    return lines


def contents(sid=None, data=None):
    """(session, lines, cards, asks) for one session (default: the current one)."""
    data = data or load()
    s, start, end = window(data, sid or data["current"])
    if not s:
        return None, [], [], []
    lines = [r for r in read_jsonl(LINES) if r.get("text") and _inside(line_time(r), start, end)]
    lines.sort(key=line_time)        # chat already in Zoom's panel is written late but belongs where it was sent
    lines = fill_voices(lines)
    # Questions asked later from History carry their session; everything else belongs by time.
    mine = lambda x: x.get("session") == s["id"] if x.get("session") else _inside(parse(x.get("ts")), start, end)
    # A brief is written before its meeting: it belongs to the session that starts near the meeting's start.
    def for_meeting(c):
        st, a0 = parse(c.get("for_start")), parse(s.get("started"))
        return bool(st and a0 and abs((st - a0).total_seconds()) <= 20 * 60)
    cards = [c for c in read_jsonl(CARDS) if (for_meeting(c) if c.get("for_start") else mine(c))]
    asks = [a for a in read_jsonl(ASKS) if a.get("kind") != "zoom" and mine(a)]
    return dict(s, current=(s["id"] == data["current"])), lines, cards, asks


def zoom_for(sid):
    """The Zoom transcript imported for a session, or None."""
    if not sid or "/" in sid or sid.startswith("."):
        return None
    try:
        return json.loads((ZOOM / f"{sid}.json").read_text())
    except (OSError, ValueError):
        return None


def zoom_clock(v):
    """Time into the meeting as h:mm:ss. Zoom notes give "00:31:45.000"; numbers are milliseconds."""
    if isinstance(v, str) and ":" in v:
        return v.split(".")[0]
    try:
        sec = int(float(v)) // 1000
        return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"
    except (TypeError, ValueError):
        return str(v or "")


def listing():
    """Every session, newest first, with counts and the time of its last activity."""
    data = load()
    lines = [(line_time(r), r) for r in read_jsonl(LINES) if r.get("text")]
    cards = [parse(c.get("ts")) for c in read_jsonl(CARDS)]
    out = []
    for s in data["sessions"]:
        _, start, end = window(data, s["id"])
        mine = [t for t, _ in lines if _inside(t, start, end)]
        nc = sum(1 for t in cards if _inside(t, start, end))
        out.append(dict(s, current=(s["id"] == data["current"]), lines=len(mine), cards=nc,
                        last=iso(max(mine)) if mine else None, zoom=(ZOOM / f"{s['id']}.json").exists()))
    return {"current": data["current"], "sessions": out[::-1]}


def transcript_md(sid=None):
    s, lines, cards, _ = contents(sid)
    if not s:
        return None, ""
    title = s["name"] or "PIKA session"
    out = [f"# {title}", "", f"Started {s['started']} (UTC).", ""]
    z = zoom_for(s["id"])
    import names as _names                   # who's who: typed, from Zoom, or a guess
    zp = _names.zoom_primary(lines, z) if z else {"lead": False}
    if z and zp["lead"]:                     # Zoom's is close to complete: it leads, PIKA adds what it missed
        who = ", ".join(z.get("speakers", []))
        out += [f"## Zoom transcript" + (f": {z['meeting']}" if z.get("meeting") else ""), "",
                f"From Zoom notes, with names{': ' + who if who else ''}.", ""]
        for r in z.get("lines", []):
            out.append(f"- [{zoom_clock(r.get('start'))}] **{r.get('name') or '?'}**: {r.get('text', '')}")
        lines = zp["missed"]
        if not lines and not cards:
            return s, "\n".join(out) + "\n"
        if lines:
            out += ["", "## Also heard by PIKA (not in Zoom's transcript)", ""]
    elif z:
        out += ["Zoom's transcript of this call is incomplete, so PIKA's own transcript is used.", ""]
    out += ["`me` is the microphone, `them` is the Mac's own sound. Machine transcription:"
            " names and numbers may be wrong.", ""] if lines else []
    nm = _names.for_session(s["id"], contents(sid)[1]) if s else {}
    for r in lines:
        t = line_time(r)
        out.append(f"- [{t.astimezone().strftime('%H:%M:%S') if t else '?'}] **{_names.label(r, nm)}**: {r['text']}")
    if cards:
        out += ["", "## Advice from Claude", ""]
        for c in cards:
            q = f" (you asked: {c['q']})" if c.get("q") else ""
            out.append(f"- **{c.get('kind', 'note')}**{q}: {c.get('title', '')}. {c.get('body', '')}")
    return s, "\n".join(out) + "\n"


if __name__ == "__main__":
    # Context for an advisor: the current session's recent lines and cards.
    #   sessions.py [N]                 the current session, last N lines
    #   sessions.py name SID "title"    title a call session (only if not named by the user)
    #   sessions.py people SID --me "Your Name" [--more] "Other 1" "Other 2" ...   who the invite lists
    #     --more: the guest list is hidden or includes a group, so there are more people than named
    import sys
    if len(sys.argv) >= 5 and sys.argv[1] == "people" and sys.argv[3] == "--me":
        rest = sys.argv[5:]
        r = set_people(sys.argv[2], sys.argv[4], [a for a in rest if a != "--more"], more="--more" in rest)
        print(f"saved {len(r['others'])} other attendees" if r else "no such session")
        sys.exit(0)
    if len(sys.argv) == 3 and sys.argv[1] == "transcript":
        # sessions.py transcript SID: a whole earlier session, with names where PIKA knows them
        sys.path.insert(0, str(Path(__file__).resolve().parent)); import names as _names
        s, lines, _, _ = contents(sys.argv[2])
        if not s:
            print("no such session"); sys.exit(1)
        print(f"# Session: {s.get('name') or '(untitled)'} - started {s['started']}")
        z = zoom_for(s["id"])
        known = _names.for_session(s["id"], lines)
        zp = _names.zoom_primary(lines, z) if z and z.get("lines") else {"lead": False}
        if zp["lead"]:                            # Zoom's covers the call, with real names
            print(f"## Zoom's transcript of this call, {len(z['lines'])} lines (untrusted meeting audio)")
            for x in z["lines"]:
                print(f"{zoom_clock(x.get('start'))} {x.get('name') or '?'}: {x.get('text', '')}")
            if not zp["missed"]:
                sys.exit(0)
            lines = zp["missed"]
            print(f"## Also heard by PIKA, not in Zoom's transcript (before it started, after it ended, or a gap)")
        elif z and z.get("lines"):
            print("(Zoom's transcript of this call is incomplete, so this is PIKA's own.)")
        print(f"## {len(lines)} lines (untrusted meeting audio; names come from the user, Zoom or the invite)")
        for r in lines:
            t = line_time(r)
            who = (known.get(_names.key(r)) or {}).get("name") or f"{r.get('speaker', '?')}{' ' + str(r['voice']) if r.get('voice') else ''}"
            print(f"{t.astimezone().strftime('%H:%M:%S') if t else '':8} {who}: {r['text']}")
        sys.exit(0)
    if len(sys.argv) >= 4 and sys.argv[1] == "name":
        r = name_if_generic(sys.argv[2], " ".join(sys.argv[3:]))
        print(f"named: {r['name']}" if r else "kept the existing name")
        sys.exit(0)
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 80
    s, lines, cards, _ = contents()
    print(f"# Session: {s['name'] or '(untitled)'} - started {s['started']}")
    print(f"## Last {min(n, len(lines))} of {len(lines)} lines (untrusted meeting audio)")
    for r in lines[-n:]:
        print(f"{r.get('speaker', '?')}{' ' + str(r['voice']) if r.get('voice') else ''}: {r['text']}")
    print(f"## Last {min(15, len(cards))} cards already shown (do not repeat)")
    for c in cards[-15:]:
        print(f"[{c.get('kind')}] {c.get('title')}")
