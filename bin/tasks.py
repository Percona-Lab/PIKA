#!/usr/bin/env python3
"""Tasks: a to-do list fed by your calls.

Two kinds of task:
  - from a call: the action cards Claude wrote in cards.jsonl (live, or after the call),
    each tagged with the call (session) it came from. Nothing is copied: tasks.json only
    keeps what the user changed (done, due, title, notes, deleted), keyed by card id.
  - your own: added by the user, kept whole in tasks.json under "own".
tasks.json is 0600.

    tasks.py [open|today|upcoming|overdue|done|all] [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--json]
"""
import datetime, json, os, secrets, sys, threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sessions  # noqa: E402

ROOT = Path.home() / ".pika"
STATE = ROOT / "tasks.json"
LOCK = threading.Lock()


def _state():
    try:
        st = json.loads(STATE.read_text())
    except (OSError, ValueError):
        st = {}
    st.setdefault("own", [])
    return st


def _save(st):
    tmp = STATE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def today():
    return datetime.date.today()


def _date(s):
    try:
        return datetime.date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def _suggest_of(st, tid):
    s = st.get("suggest", {}).get(tid)
    return s if s and s.get("verdict") in ("done", "drop") else None


def _finish(t, now):
    dd = _date(t["due"]) if t.get("due") else None
    t["due"] = dd.isoformat() if dd else None
    t["overdue"] = bool(dd and dd < now and not t.get("done"))
    t["today"] = bool(dd and dd <= now and not t.get("done"))
    return t


def all_tasks(removed=False):
    """Every task, newest first: id, title, notes, ts, session, call, due, done, mine, own, overdue, today."""
    data = sessions.load()
    wins = [(s, *sessions.window(data, s["id"])[1:]) for s in data["sessions"]]
    names = {s["id"]: s.get("name") or "" for s in data["sessions"]}
    st, now, out = _state(), today(), []
    for c in sessions.read_jsonl(sessions.CARDS):
        if c.get("kind") != "action" or not c.get("id"):
            continue
        e = st.get(c["id"], {})
        if bool(e.get("deleted")) != removed:
            continue
        t = sessions.parse(c.get("ts"))
        sid = c.get("call") or c.get("session") or next((s["id"] for s, a, b in wins if sessions._inside(t, a, b)), "")
        out.append(_finish({
            "id": c["id"], "title": e.get("title") or c.get("title", ""),
            "notes": e["notes"] if "notes" in e else c.get("body", ""), "ts": c.get("ts"),
            "session": sid, "call": names.get(sid, ""), "due": e["due"] if "due" in e else c.get("due"),
            "done": e.get("done"), "mine": c.get("mine"), "own": False, "after": bool(c.get("after")), "removed": e.get("deleted"),
            "star": bool(e.get("star")), "rank": e.get("rank"), "srank": e.get("srank"), "trank": e.get("trank"),
        }, now))
    for o in st["own"]:
        if bool(o.get("deleted")) != removed:
            continue
        out.append(_finish({
            "id": o["id"], "title": o.get("title", ""), "notes": o.get("notes", ""), "ts": o.get("ts"),
            "session": o.get("session", ""), "call": names.get(o.get("session", ""), ""), "due": o.get("due"),
            "done": o.get("done"), "mine": True, "own": True, "after": False, "removed": o.get("deleted"),
            "star": bool(o.get("star")), "rank": o.get("rank"), "srank": o.get("srank"), "trank": o.get("trank"),
        }, now))
    for t in out:                                   # Claude's tidy-up suggestion, while the task is still open
        sg = None if t["done"] or removed else _suggest_of(st, t["id"])
        if sg:
            t["suggest"] = sg
    out.sort(key=lambda r: r.get("ts") or "", reverse=True)
    return out


def pick(rows, status="open", since=None, until=None):
    since, until = _date(since) if since else None, _date(until) if until else None
    now, keep = today(), []
    for r in rows:
        day = (sessions.parse(r["ts"]) or datetime.datetime.now()).astimezone().date()
        if since and day < since or until and day > until:
            continue
        due = _date(r["due"]) if r["due"] else None
        if status == "open" and r["done"] or status == "done" and not r["done"] or status == "overdue" and not r["overdue"]:
            continue
        if status == "today" and not r["today"] or status == "upcoming" and (r["done"] or not due or due <= now):
            continue
        keep.append(r)
    return keep


def add(title, due=None, notes="", session=""):
    title = " ".join(str(title).split())[:200]
    if not title:
        return None
    d = _date(due) if due else None
    t = {"id": "t" + secrets.token_hex(4), "title": title, "notes": str(notes)[:2000], "ts": now_iso(),
         "due": d.isoformat() if d else None, "session": str(session)[:40]}
    with LOCK:
        st = _state()
        st["own"].append(t)
        _save(st)
    return next(r for r in all_tasks() if r["id"] == t["id"])


def removed_titles(session):
    """Titles of tasks from this call that the user removed as not real: a later scan must not add them back."""
    return [t["title"] for t in all_tasks(removed=True) if t["session"] == session and not t["own"]]


def update(tid, done=None, due=..., title=None, notes=None, deleted=None, star=None):
    """Change a task: done or not, due date (None clears), title, notes, or remove it (deleted=False brings it back).
    Returns it, or None."""
    tid = str(tid)
    with LOCK:
        st = _state()
        own = next((o for o in st["own"] if o["id"] == tid), None)
        if own is None and not any(r["id"] == tid for r in all_tasks() + all_tasks(removed=True)):
            return None
        e = own if own is not None else st.setdefault(tid, {})
        if done is not None:
            if done:
                e["done"] = now_iso()
            else:
                e.pop("done", None)
        if due is not ...:
            d = _date(due) if due else None
            e["due"] = d.isoformat() if d else None
        if title is not None and " ".join(str(title).split()):
            e["title"] = " ".join(str(title).split())[:200]
        if notes is not None:
            e["notes"] = str(notes)[:2000]
        if star is not None:                         # urgent: highlighted, and first on Today
            if star:
                e["star"] = True
            else:
                e.pop("star", None)
        if done or deleted:
            st.get("suggest", {}).pop(tid, None)     # acted on: the suggestion is answered
        if deleted:
            e["deleted"] = now_iso()
        elif deleted is False:
            e.pop("deleted", None)
        _save(st)
    if deleted:
        return {"id": tid, "deleted": True}
    return next((r for r in all_tasks() if r["id"] == tid), None)


def reorder(ids, key="rank"):
    """The user dragged tasks into this order: a call's tasks ("rank"), Starred ("srank") or Today ("trank"). Returns how many moved."""
    ids = [str(i)[:20] for i in ids][:300]
    with LOCK:
        st = _state()
        known = {r["id"] for r in all_tasks()}
        n = 0
        for i, tid in enumerate(ids):
            if tid not in known:
                continue
            own = next((o for o in st["own"] if o["id"] == tid), None)
            e = own if own is not None else st.setdefault(tid, {})
            e[key if key in ("srank", "trank") else "rank"] = i
            n += 1
        _save(st)
    return n


def suggest(tid, verdict, why):
    """Claude's tidy-up: suggest an open task is done, or not needed. The user decides; nothing changes here."""
    if verdict not in ("done", "drop"):
        return "verdict must be done or drop"
    with LOCK:
        st = _state()
        t = next((r for r in all_tasks() if r["id"] == str(tid)), None)
        if not t or t["done"]:
            return f"no open task {tid}"
        if st.get("suggest", {}).get(t["id"], {}).get("verdict") == "keep":
            return f"the user chose to keep {tid}"
        st.setdefault("suggest", {})[t["id"]] = {"verdict": verdict, "why": " ".join(str(why).split())[:500], "ts": now_iso()}
        _save(st)
    return f"suggested {verdict} for {tid}"


def keep(tid):
    """The user disagreed with a suggestion: keep the task, and don't suggest it again."""
    with LOCK:
        st = _state()
        st.setdefault("suggest", {})[str(tid)] = {"verdict": "keep", "ts": now_iso()}
        _save(st)


def kept_ids():
    return {k for k, v in _state().get("suggest", {}).items() if v.get("verdict") == "keep"}


def as_text(rows):
    if not rows:
        return "No tasks."
    out = []
    for r in rows:
        made = (sessions.parse(r["ts"]) or datetime.datetime.now()).astimezone().strftime("%a %b %-d")
        flags = (" · DONE" if r["done"] else "") + (" · OVERDUE" if r["overdue"] else "")
        due = f" · due {r['due']}" if r["due"] else ""
        src = f"from {r['call'] or 'an untitled call'}" if r["session"] else "added by the user"
        out.append(f"- [{'x' if r['done'] else ' '}] {r['title']}{due}{flags} · {src}, {made} (task_id {r['id']}"
                   + (f", session_id {r['session']}" if r["session"] else "") + ")"
                   + (f"\n  {r['notes']}" if r["notes"] else ""))
    return "\n".join(out)


if __name__ == "__main__":
    if sys.argv[1:2] == ["suggest"]:                # tasks.py suggest TASK_ID done|drop "why, with links"
        if len(sys.argv) != 5:
            sys.exit('usage: tasks.py suggest TASK_ID done|drop "why"')
        print(suggest(sys.argv[2], sys.argv[3], sys.argv[4]))
        sys.exit(0)
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("status", nargs="?", default="open", choices=["open", "today", "upcoming", "overdue", "done", "all"])
    ap.add_argument("--since"); ap.add_argument("--until"); ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rows = pick(all_tasks(), a.status, a.since, a.until)
    print(json.dumps(rows, indent=1) if a.json else as_text(rows))
