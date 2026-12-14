#!/usr/bin/env python3
"""Tasks: the action items Claude noted during calls, each tagged with the call it came from.

The tasks themselves are the action cards in cards.jsonl (nothing is copied). What the user
changes, done and due date, lives in tasks.json (0600), keyed by card id.

    tasks.py [open|overdue|done|all] [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--json]
"""
import datetime, json, os, sys, threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sessions  # noqa: E402

ROOT = Path.home() / ".pika"
STATE = ROOT / "tasks.json"
LOCK = threading.Lock()


def _state():
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}


def _save(st):
    tmp = STATE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)


def today():
    return datetime.date.today()


def _date(s):
    try:
        return datetime.date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def all_tasks():
    """Every task, newest first: dicts with id, title, body, ts, session, call, due, done, mine, overdue."""
    data = sessions.load()
    wins = [(s, *sessions.window(data, s["id"])[1:]) for s in data["sessions"]]
    names = {s["id"]: s.get("name") or "" for s in data["sessions"]}
    st, now, out = _state(), today(), []
    for c in sessions.read_jsonl(sessions.CARDS):
        if c.get("kind") != "action" or not c.get("id"):
            continue
        t = sessions.parse(c.get("ts"))
        sid = c.get("session") or next((s["id"] for s, a, b in wins if sessions._inside(t, a, b)), "")
        mine = st.get(c["id"], {})
        due = mine["due"] if "due" in mine else c.get("due")
        dd = _date(due) if due else None
        out.append({
            "id": c["id"], "title": c.get("title", ""), "body": c.get("body", ""), "ts": c.get("ts"),
            "session": sid, "call": names.get(sid, ""), "due": dd.isoformat() if dd else None,
            "done": mine.get("done"), "mine": c.get("mine"),
            "overdue": bool(dd and dd < now and not mine.get("done")),
        })
    return out[::-1]


def pick(rows, status="open", since=None, until=None):
    since, until = _date(since) if since else None, _date(until) if until else None
    keep = []
    for r in rows:
        day = (sessions.parse(r["ts"]) or datetime.datetime.now()).astimezone().date()
        if since and day < since or until and day > until:
            continue
        if status == "open" and r["done"] or status == "done" and not r["done"] or status == "overdue" and not r["overdue"]:
            continue
        keep.append(r)
    return keep


def update(tid, done=None, due=...):
    """Mark a task done or not, and/or set (or clear, with None) its due date. Returns the task or None."""
    if not any(r["id"] == tid for r in all_tasks()):
        return None
    with LOCK:
        st = _state()
        e = st.setdefault(tid, {})
        if done is not None:
            if done:
                e["done"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            else:
                e.pop("done", None)
        if due is not ...:
            d = _date(due) if due else None
            e["due"] = d.isoformat() if d else None
        _save(st)
    return next(r for r in all_tasks() if r["id"] == tid)


def as_text(rows):
    if not rows:
        return "No tasks."
    out = []
    for r in rows:
        made = (sessions.parse(r["ts"]) or datetime.datetime.now()).astimezone().strftime("%a %b %-d")
        flags = (" · DONE" if r["done"] else "") + (" · OVERDUE" if r["overdue"] else "")
        due = f" · due {r['due']}" if r["due"] else ""
        out.append(f"- [{'x' if r['done'] else ' '}] {r['title']}{due}{flags} · from {r['call'] or 'an untitled call'}, "
                   f"{made} (task_id {r['id']}, session_id {r['session']})" + (f"\n  {r['body']}" if r["body"] else ""))
    return "\n".join(out)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("status", nargs="?", default="open", choices=["open", "overdue", "done", "all"])
    ap.add_argument("--since"); ap.add_argument("--until"); ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rows = pick(all_tasks(), a.status, a.since, a.until)
    print(json.dumps(rows, indent=1) if a.json else as_text(rows))
