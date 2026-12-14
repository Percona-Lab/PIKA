#!/usr/bin/env python3
"""Append one advisor card to ~/.pika/cards.jsonl (mode 0600).

    card.py KIND "Title" "Body" [--ref "the line it responds to"] [--model NAME] [--ask ID] [--lookup ID]

Lookups: when a question is asked on the call, show at once that Claude is on it.

    card.py lookup "the question" [--ref "the line"] [--model NAME]   prints the lookup id
    card.py status ID       prints looking, cancelled, done or dropped
    card.py drop ID         no good answer: take the "Answering" card away
    card.py answer "Title" "Body" --lookup ID ...   replaces the "Answering" card,
                            unless the user cancelled it (then nothing is written)

The control page shows cards as they arrive. Cards are display-only: writing
one never sends, posts or changes anything anywhere else.
"""
import argparse, datetime, json, os, secrets, sys
from pathlib import Path

KINDS = ("answer", "suggest", "action", "decision", "risk", "term", "reply", "brief")
OUT = Path.home() / ".pika" / "cards.jsonl"
LOOKUPS = Path.home() / ".pika" / "lookups.jsonl"


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def append(path, obj):
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def lookup_state(lid):
    st = ""
    try:
        for raw in LOOKUPS.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(raw)
            except ValueError:
                continue
            if r.get("id") == lid:
                st = r.get("state", st)
    except OSError:
        pass
    return st


def clip_lines(s, n):
    """Like clip, but keeps line breaks (lists are one item per line)."""
    s = str(s).replace("\\n", "\n")             # a typed "\n" in a shell argument means a new line
    s = "\n".join(x for x in (" ".join(l.split()) for l in s.splitlines()) if x)
    return s if len(s) <= n else s[: n - 1] + "…"


def clip(s, n):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


if len(sys.argv) > 1 and sys.argv[1] in ("lookup", "status", "drop"):
    lp = argparse.ArgumentParser()
    lp.add_argument("cmd")
    lp.add_argument("arg")
    lp.add_argument("--ref", default="")
    lp.add_argument("--model", default="")
    la = lp.parse_args()
    if la.cmd == "lookup":
        lid = secrets.token_hex(3)
        append(LOOKUPS, {"id": lid, "state": "looking", "ts": now(), "q": clip(la.arg, 300),
                         "ref": clip(la.ref, 200), "model": clip(la.model, 30)})
        print(lid)
    elif la.cmd == "status":
        print(lookup_state(la.arg) or "unknown")
    else:
        if lookup_state(la.arg) == "looking":
            append(LOOKUPS, {"id": la.arg, "state": "dropped", "ts": now()})
        print("dropped", la.arg)
    sys.exit(0)

ap = argparse.ArgumentParser()
ap.add_argument("kind", choices=KINDS)
ap.add_argument("title")
ap.add_argument("body")
ap.add_argument("--ref", default="")
ap.add_argument("--model", default="")
ap.add_argument("--ask", default="", help="id of the page question this answers")
ap.add_argument("--lookup", default="", help="id of the lookup this answers")
ap.add_argument("--due", default="", help="action: due date, YYYY-MM-DD, if one was said")
ap.add_argument("--mine", choices=["yes", "no"], default="", help="action: is it the user's own to do")
ap.add_argument("--call", default="", help="action written after a call: that call's session id")
ap.add_argument("--offer", default="",
                help="an action Claude could take, in exact words; the page shows a Do it button")
a = ap.parse_args()

if a.lookup and lookup_state(a.lookup) == "cancelled":
    print("cancelled by the user: card not written")
    sys.exit(0)

def question(ask_id):
    """The page question this card answers, so the card can show it."""
    if not ask_id:
        return ""
    try:
        for raw in reversed((Path.home() / ".pika" / "asks.jsonl").read_text(encoding="utf-8").splitlines()):
            try:
                q = json.loads(raw)
            except ValueError:
                continue
            if q.get("id") == ask_id:
                return q.get("text", "")
    except OSError:
        pass
    return ""

def ask_session(ask_id):
    """The earlier session a History question is about, if it is one."""
    if not ask_id:
        return ""
    try:
        for raw in reversed((Path.home() / ".pika" / "asks.jsonl").read_text(encoding="utf-8").splitlines()):
            try:
                q = json.loads(raw)
            except ValueError:
                continue
            if q.get("id") == ask_id:
                return clip(str(q.get("session") or ""), 40)
    except OSError:
        pass
    return ""


def ref_line(ref):
    """The transcript line a card's quote came from, as a names key (session|speaker|voice), so the page
    can say who said it once that voice has a name. Only the recent lines of the current capture run."""
    import re
    norm = lambda t: " ".join(re.findall(r"[a-z0-9']+", str(t).lower()))
    parts = [norm(x) for x in re.split(r"\.\.\.|…", ref or "") if len(norm(x)) >= 8]
    if not parts:
        return ""
    try:
        with open(Path.home() / ".pika" / "lines.jsonl", "rb") as f:
            f.seek(0, 2); f.seek(max(0, f.tell() - 400_000))
            raw = f.read().decode("utf-8", "replace").splitlines()[1:]
    except OSError:
        return ""
    rows = []
    for x in raw:
        try:
            rows.append(json.loads(x))
        except ValueError:
            pass
    rows = [r for r in rows if r.get("speaker") in ("me", "them") and r.get("final", True)]
    if not rows:
        return ""
    run = rows[-1].get("session")
    for r in reversed(rows[-400:]):
        if r.get("session") == run and parts[0] in norm(r.get("text", "")):
            return f"{r.get('session', '')}|{r.get('speaker', '')}|{r.get('voice') or ''}"
    return ""


card = {
    "id": secrets.token_hex(4),
    "ts": now(),
    "kind": a.kind,
    "title": clip(a.title, 90),
    "body": clip_lines(a.body, 1200),
    "ref": clip(a.ref, 200),
    "model": clip(a.model, 30),
    "ask": clip(a.ask, 20),
    "q": clip(question(a.ask), 300),
}
def ask_event(ask_id):
    """For a brief: the calendar event it was asked for."""
    if not ask_id:
        return {}
    try:
        for raw in reversed((Path.home() / ".pika" / "asks.jsonl").read_text(encoding="utf-8").splitlines()):
            try:
                q = json.loads(raw)
            except ValueError:
                continue
            if q.get("id") == ask_id:
                return q.get("event") or {}
    except OSError:
        pass
    return {}


def ask_thread(ask_id):
    """For a follow-up question: the id of the thread's first question."""
    if not ask_id:
        return ""
    try:
        for raw in reversed((Path.home() / ".pika" / "asks.jsonl").read_text(encoding="utf-8").splitlines()):
            try:
                q = json.loads(raw)
            except ValueError:
                continue
            if q.get("id") == ask_id:
                return str(q.get("thread") or "")[:20]
    except OSError:
        pass
    return ""


_th = ask_thread(a.ask)
if _th:
    card["thread"] = _th
if a.kind == "brief":
    _ev = ask_event(a.ask)
    if _ev.get("start"):
        card["for_start"] = clip(_ev["start"], 40)   # the session for that meeting shows it first
        card["for_title"] = clip(_ev.get("title", ""), 200)
_sess = ask_session(a.ask)
if _sess:
    card["session"] = _sess
if a.lookup:
    card["lookup"] = clip(a.lookup, 20)
if a.kind == "action":
    try:
        card["due"] = datetime.date.fromisoformat(a.due.strip()[:10]).isoformat() if a.due.strip() else None
    except ValueError:
        card["due"] = None
    if a.mine:
        card["mine"] = a.mine == "yes"
    if a.call:
        card["call"] = clip(a.call, 40)
        card["after"] = True
    if not card["due"]:
        card.pop("due")
if a.ref and not a.ask:
    _k = ref_line(a.ref)
    if _k and not _k.endswith("|"):           # short voiceless lines share one key: no name for those
        card["ref_key"] = _k
if a.offer.strip():
    card["offer"] = clip(a.offer, 500)
append(OUT, card)
if a.lookup and lookup_state(a.lookup) == "looking":
    append(LOOKUPS, {"id": a.lookup, "state": "done", "ts": now()})
print("card written:", card["kind"], "-", card["title"])
