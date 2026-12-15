#!/usr/bin/env python3
"""Who is speaking: real names for PIKA's voice labels (me 1, them 2 ...).

Three sources, strongest first:
  you    - a name the user typed on a voice badge (kept in sessions.json)
  zoom   - matched against the imported Zoom notes transcript, which has
           participant names: same words at the same point in the meeting
  unmuted - live on Zoom calls: Zoom marks who is unmuted; a call voice that
           keeps speaking while one other person is the only one unmuted is
           that person (needs Accessibility for PIKA; see zoom-speakers.swift)
  invite - a call with one other person on the calendar invite: every call
           voice is them, the microphone is the user (known from the start)
  guess  - inferred from greetings ("Hey Mike" -> the voice that answers is
           probably Mike); shown with a question mark

A voice is identified by capture run + input + voice number, because voice
numbers restart each time capture starts.
"""
import datetime, json, os, re, sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sessions  # noqa: E402

WORD = re.compile(r"[a-z0-9']{3,}")
GREET = re.compile(r"^(?:hey|hi|hello|hiya|morning|good morning|good afternoon|thanks|thank you)[\s,]+"
                   r"([A-Za-z][a-z]{2,14})\b", re.I)
NOT_NAMES = {"there", "everyone", "everybody", "guys", "all", "team", "folks", "you", "man", "again",
             "for", "so", "very", "much", "again", "both", "the", "and", "how", "yes", "yeah", "okay",
             "sir", "buddy", "friend", "dude", "mate", "again",
             "thanks", "thank", "hey", "hello", "hiya", "morning", "afternoon", "evening", "sorry", "well",
             "just", "let", "can", "this", "that", "what", "one", "now", "good", "great", "cool", "right"}


SPEAKERS = Path.home() / ".pika" / "speakers.jsonl"    # who Zoom shows unmuted, when it changes
_last_people = [None]


def record_speakers(ev):
    """Append one zoom-speakers answer, stamped now. The participant list only when it changed."""
    row = {"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")}
    if ev.get("meeting"):
        row["unmuted"] = list(ev.get("unmuted") or [])[:60]
        people = list(ev.get("people") or [])[:300]
        if people != _last_people[0]:
            row["people"] = _last_people[0] = people
    else:
        row["meeting"] = False
        _last_people[0] = None
    fd = os.open(SPEAKERS, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a") as f:
        f.write(json.dumps(row) + "\n")


def speakers_between(start, end):
    """[(datetime, unmuted set or None)] and everyone seen, for one session's time window."""
    out, people = [], []
    try:
        with open(SPEAKERS, encoding="utf-8") as f:
            for raw in f:
                try:
                    r = json.loads(raw)
                    t = sessions.parse(r["ts"])
                except (ValueError, KeyError):
                    continue
                if t is None or (end is not None and t >= end):
                    continue
                if start is not None and t < start:            # the state when the session began
                    out = [(start, set(r.get("unmuted") or []) if r.get("meeting", True) else None)]
                    if r.get("people"):
                        people = list(r["people"])
                    elif r.get("meeting") is False:
                        people = []
                    continue
                out.append((t, set(r.get("unmuted") or []) if r.get("meeting", True) else None))
                for n in r.get("people") or []:
                    if n not in people:
                        people.append(n)
    except OSError:
        pass
    return out, people


def _state_at(timeline, t):
    cur = None
    for when, st in timeline:
        if when > t:
            break
        cur = st
    return cur


def from_unmuted(lines, timeline, me=""):
    """{key: name}: the person who is unmuted on Zoom whenever a call voice speaks, and
    mostly muted while the other voices speak. Others may be unmuted but quiet; they are
    unmuted for everyone's lines, so they don't stand out. Each person names one voice."""
    if not timeline:
        return {}
    mine = {me.strip().lower()} if me else set()
    others = lambda st: {n for n in st if n.strip().lower() not in mine and not n.endswith("(me)")}
    seen = defaultdict(list)                 # voice -> [set of others unmuted for that line]
    for r in lines:
        if r.get("speaker") != "them" or not r.get("voice"):
            continue
        t = sessions.line_time(r)
        if t is None:
            continue
        a, b = _state_at(timeline, t), _state_at(timeline, t + datetime.timedelta(seconds=1.5))
        if a is None or b is None:
            continue
        both = others(a) & others(b)
        if both:
            seen[key(r)].append(both)
    scored = []
    for k, sets in seen.items():
        if len(sets) < 3:
            continue
        rest = [x for k2, v in seen.items() if k2 != k for x in v]
        def score(n):
            f = sum(n in x for x in sets) / len(sets)
            g = sum(n in x for x in rest) / len(rest) if rest else 0.0
            return f, f - g
        ranked = sorted(((score(n), n) for n in set().union(*sets)), key=lambda x: -x[0][1])
        (f, lead), name = ranked[0]
        second = ranked[1][0][1] if len(ranked) > 1 else -1.0
        if f >= 0.8 and lead >= 0.4 and lead - second >= 0.25:
            scored.append((lead, k, name))
    out, used = {}, set()
    for lead, k, name in sorted(scored, reverse=True):
        if name not in used:
            out[k] = name; used.add(name)
    return out


def from_unmute_onsets(lines, timeline, me="", taken=()):
    """{key: name}: whoever unmutes on Zoom just before a call voice starts a turn is very likely that voice.
    Works when others leave themselves unmuted, which the plain unmuted list can't see past.
    Each person names one voice; names in `taken` (already given by stronger signals) are skipped."""
    if not timeline:
        return {}
    mine = me.strip().lower()
    skip = lambda n: (mine and n.strip().lower() == mine) or n.endswith("(me)")
    onsets, prev = [], None                      # (when, name) each time someone goes from muted to unmuted
    for when, st in timeline:
        if st is not None and prev is not None:
            onsets += [(when, n) for n in st - prev if not skip(n)]
        prev = st
    if not onsets:
        return {}
    calls = sorted(((sessions.line_time(r), key(r)) for r in lines
                    if r.get("speaker") == "them" and r.get("voice") and sessions.line_time(r)), key=lambda x: x[0])
    votes, last = defaultdict(Counter), (None, None)
    for t, k in calls:
        turn = last[1] != k or (t - last[0]).total_seconds() > 6
        last = (t, k)
        if not turn:
            continue
        near = {n for when, n in onsets if -8 <= (when - t).total_seconds() <= 1}
        now = _state_at(timeline, t + datetime.timedelta(seconds=0.5)) or set()
        near = {n for n in near if n in now}     # still unmuted as they talk
        for n in near:
            votes[k][n] += 1 / len(near)
    per_name = Counter()
    for c in votes.values():
        per_name.update(c)
    scored = []
    for k, c in votes.items():
        ranked = c.most_common(2)
        (name, v), second = ranked[0], (ranked[1][1] if len(ranked) > 1 else 0)
        total = sum(c.values())
        if v >= 1.5 and v / total >= 0.6 and v >= 2 * second and v / per_name[name] >= 0.5:
            scored.append((v, k, name))
    out, used = {}, set(taken)
    for v, k, name in sorted(scored, reverse=True):
        if name not in used:
            out[k] = name; used.add(name)
    return out


def key(r):
    return f"{r.get('session', '')}|{r.get('speaker', '')}|{r.get('voice') or ''}"


def _words(text):
    return set(WORD.findall(text.lower()))


def _zoom_sec(v):
    if isinstance(v, str) and ":" in v:
        try:
            h, m, s = v.split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
        except ValueError:
            return None
    try:
        return float(v) / 1000
    except (TypeError, ValueError):
        return None


def from_zoom(lines, zoom):
    """{key: name} by matching each PIKA line to the Zoom line with the same words."""
    cand = _zoom_matches(lines, zoom)
    votes = defaultdict(Counter)
    for k, name, sc, _ in cand:
        votes[k][name] += sc
    out = {}
    for k, c in votes.items():
        name, top = c.most_common(1)[0]
        total = sum(c.values())
        if top / total >= 0.6 and (top >= 1.5 or (total == top and top >= 0.8)):
            out[k] = name
    return out


def zoom_offset(lines, zoom):
    """Seconds since the epoch at Zoom's 00:00:00, from lines both heard, or None if too few agree."""
    offs = sorted(c[3] for c in _zoom_matches(lines, zoom) if c[3] is not None and c[2] >= 0.7)
    return offs[len(offs) // 2] if len(offs) >= 3 else None


def zoom_primary(lines, zoom):
    """Should Zoom's transcript lead for this call, and which of PIKA's lines did Zoom miss?
    {"lead": bool, "coverage": Zoom's words / PIKA's, "missed": [PIKA lines outside Zoom's text]}.
    Zoom leads only when it lines up with PIKA's clock and holds most of what PIKA heard: some Zoom
    transcripts keep only part of a call. Missed = before it starts, after it ends, and long gaps in it."""
    zl = [(x, len((z.get("text") or "").split())) for z in zoom.get("lines", []) if (x := _zoom_sec(z.get("start"))) is not None]
    pw = sum(len((r.get("text") or "").split()) for r in lines)
    zw = sum(n for _, n in zl)
    cov = zw / pw if pw else (1.0 if zw else 0.0)
    off = zoom_offset(lines, zoom) if lines else None
    if not zl or (lines and off is None) or cov < 0.6:
        return {"lead": False, "coverage": round(cov, 2), "missed": []}
    if not lines:
        return {"lead": True, "coverage": 1.0, "missed": []}
    zl.sort()
    spans = [(off + a - 5, off + a + n / 2.0 + 20) for a, n in zl]   # each Zoom line covers ~2 words a second
    def covered(t):
        return any(a <= t <= b for a, b in spans) or any(
            b1 <= t <= a2 and a2 - b1 <= 60 for (_, b1), (a2, _) in zip(spans, spans[1:]))   # short pauses count
    missed = [r for r in lines if (t := sessions.line_time(r)) and not covered(t.timestamp())]
    return {"lead": True, "coverage": round(cov, 2), "missed": missed}


def _zoom_matches(lines, zoom):
    zl = [(_zoom_sec(z.get("start")), z.get("name") or "", _words(z.get("text", ""))) for z in zoom.get("lines", [])]
    zl = [z for z in zl if z[1] and z[2]]
    if not zl:
        return []
    cand = []                                   # (key, name, score, offset seconds)
    for r in lines:
        a = _words(r.get("text", ""))
        if len(a) < 3:
            continue
        best = None
        for i, (zs, name, b) in enumerate(zl):
            # a PIKA line can span two Zoom lines
            both = b | zl[i + 1][2] if i + 1 < len(zl) and zl[i + 1][1] == name else b
            hit = len(a & both)
            if hit < 3:
                continue
            sc = hit / len(a)
            if not best or sc > best[0]:
                best = (sc, name, zs)
        if best and best[0] >= 0.5:
            t = sessions.line_time(r)
            off = (t.timestamp() - best[2]) if (t and best[2] is not None) else None
            cand.append((key(r), best[1], best[0], off))
    # Same meeting, same clock: keep matches that agree on the offset between the two.
    offs = sorted(c[3] for c in cand if c[3] is not None and c[2] >= 0.7)
    if offs:
        mid = offs[len(offs) // 2]
        cand = [c for c in cand if c[3] is None or abs(c[3] - mid) <= 120]
    return cand


def from_greetings(lines, people=()):
    """{key: name}: "Hey Mike" said by one voice names the voice that answers.
    When the meeting's people are known (invite or Zoom), the name must be one of their first names."""
    firsts = {}
    for p in people or ():
        f = (p or "").replace("(me)", "").strip().split(" ")[0].strip(",").lower()
        if len(f) >= 3:
            firsts.setdefault(f, p.replace("(me)", "").strip())
    votes = defaultdict(Counter)
    for i, r in enumerate(lines):
        if r.get("speaker") == "chat":
            continue                             # a greeting typed in chat says nothing about voices
        m = GREET.match(r.get("text", "").strip())
        if not m or m.group(1).lower() in NOT_NAMES:
            continue
        name, me = m.group(1).capitalize(), key(r)
        if firsts:
            if name.lower() not in firsts:
                continue                         # not anyone in this meeting
            name = firsts[name.lower()]
        ok = lambda x: key(x) != me and x.get("voice") and x.get("session") == r.get("session")   # skip voiceless fragments
        other = next((key(x) for x in lines[i + 1:i + 4] if ok(x)), None) \
            or next((key(x) for x in reversed(lines[max(0, i - 3):i]) if ok(x)), None)
        if other:
            votes[other][name] += 1
    return {k: c.most_common(1)[0][0] for k, c in votes.items()}


def many_voices(lines):
    """The call audio clearly has several people: three or more voices with real turns.
    (Voice numbers can split one person in two, so a stray extra voice proves nothing.)"""
    n = Counter(r.get("voice") for r in lines if r.get("speaker") == "them" and r.get("voice"))
    return sum(1 for c in n.values() if c >= 5) >= 3


def from_invite(lines, people):
    """A call with one other invitee: every call voice is them, the microphone is the user.
    Not when the invite hides its guests or invites a group, and not when the call audio
    plainly has several people: a big meeting often shows just its organizer."""
    if not people or len(people.get("others") or []) != 1 or people.get("more") or many_voices(lines):
        return {}
    other, me = people["others"][0], people.get("me") or ""
    out = {}
    for r in lines:
        if r.get("speaker") == "them":
            out[key(r)] = other
        elif r.get("speaker") == "me" and me:
            out[key(r)] = me
    return out


def people_of(sid):
    """Everyone the invite lists, the user first, for naming a voice by hand."""
    s = next((x for x in sessions.load()["sessions"] if x["id"] == sid), None)
    p = (s or {}).get("people") or {}
    out = [n for n in [p.get("me")] + list(p.get("others") or []) if n]
    if s:                                        # everyone Zoom showed during the call
        _, start, end = sessions.window(sessions.load(), sid)
        out += [n for n in speakers_between(start, end)[1] if n not in out]
    return out


def for_session(sid, lines):
    """{key: {"name": str, "how": "you"|"zoom"|"guess"}} for a session's lines."""
    data = sessions.load()
    s = next((x for x in data["sessions"] if x["id"] == sid), None)
    if not s:
        return {}
    _, start, end = sessions.window(data, sid)
    timeline, zoom_people = speakers_between(start, end)
    p = s.get("people") or {}
    known = [n for n in [p.get("me")] + list(p.get("others") or []) + list(zoom_people or []) if n]
    out = {k: {"name": n, "how": "guess"} for k, n in from_greetings(lines, known).items()}
    out.update({k: {"name": n, "how": "invite"} for k, n in from_invite(lines, s.get("people")).items()})
    me = ((s.get("people") or {}).get("me") or "")
    held = from_unmuted(lines, timeline, me)
    onset = from_unmute_onsets(lines, timeline, me, taken=set(held.values()))
    out.update({k: {"name": n, "how": "unmuted"} for k, n in onset.items() if k not in held})
    out.update({k: {"name": n, "how": "unmuted"} for k, n in held.items()})
    z = sessions.zoom_for(sid)
    if z:
        out.update({k: {"name": n, "how": "zoom"} for k, n in from_zoom(lines, z).items()})
    for k, n in (s.get("names") or {}).items():
        if n:
            out[k] = {"name": n, "how": "you"}
        else:
            out.pop(k, None)                     # cleared by the user: show the voice label
    # Lines too short for a voice print share one group, whoever said them: a name from a greeting,
    # Zoom or the unmuted list would land on everyone's short words. Only a one-guest invite holds.
    for k in [k for k, v in out.items() if k.endswith("|") and v["how"] not in ("invite", "you")]:
        out.pop(k)
    return out


def set_name(sid, k, name):
    """The user's own name for a voice; "" clears it (back to Zoom, a guess or the label)."""
    name = " ".join(str(name or "").split())[:60]
    if not isinstance(k, str) or k.count("|") != 2 or len(k) > 120:
        return None
    with sessions.LOCK:
        data = sessions.load()
        for s in data["sessions"]:
            if s["id"] == sid:
                names = s.setdefault("names", {})
                if name:
                    names[k] = name
                else:
                    names.pop(k, None)
                if not names:
                    s.pop("names")
                sessions._write(data)
                return True
    return None


def label(r, nm):
    """How a line's speaker reads in text: "Mike (them 1)", "Mike? (them 1)" or "them 1"."""
    base = f"{r.get('speaker', '?')}{' ' + str(r['voice']) if r.get('voice') else ''}"
    n = nm.get(key(r))
    return f"{n['name']}{'?' if n['how'] == 'guess' else ''} ({base})" if n else base
