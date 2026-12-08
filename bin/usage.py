#!/usr/bin/env python3
"""Token use of live advice, one line per Claude turn, in ~/.pika/usage.jsonl (0600).

  {"ts", "session", "model", "via", "in", "cache_write", "cache_read", "out", "cost"}

via: "builtin" (PIKA's own advisor) or "session" (an attached Claude Code session,
logged with `usage.py add`). Only counts; no meeting content is stored here.

  usage.py add --tokens N [--model haiku] [--session ID]   log an attached-session turn
  usage.py                                                   print the summary as JSON
"""
import argparse, datetime, json, os, sys, threading, time
from pathlib import Path

ROOT = Path.home() / ".pika"
FILE = ROOT / "usage.jsonl"
LIMITS = ROOT / "limits.json"     # the plan's 5-hour and weekly limits, as Claude last reported them
WINDOWS = {"five_hour": 5 * 3600, "seven_day": 7 * 86400}
LOCK = threading.Lock()


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def current_session():
    try:
        return json.loads((ROOT / "sessions.json").read_text()).get("current", "")
    except (OSError, ValueError, AttributeError):
        return ""


def record(session, model, via, tin=0, cache_write=0, cache_read=0, out=0, cost=0.0, moved=None):
    row = {"ts": _now().strftime("%Y-%m-%dT%H:%M:%SZ"), "session": session or "", "model": model, "via": via,
           "in": int(tin), "cache_write": int(cache_write), "cache_read": int(cache_read), "out": int(out),
           "cost": round(float(cost or 0), 6)}
    if moved:
        row["moved"] = moved          # how far each limit moved during this turn (0..1), an estimate
    with LOCK:
        fd = os.open(FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps(row) + "\n")


def load_limits():
    try:
        d = json.loads(LIMITS.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_limits(info):
    """Keep the latest rate_limit_event windows: {"five_hour": {"utilization", "resetsAt"}, ...}."""
    win = (info or {}).get("unifiedWindows") or {}
    d = {k: {"utilization": float(v.get("utilization") or 0), "resetsAt": int(v.get("resetsAt") or 0)}
         for k, v in win.items() if k in WINDOWS and isinstance(v, dict)}
    if not d:
        return
    d["ts"] = time.time()
    tmp = LIMITS.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(d, f)
    os.replace(tmp, LIMITS)


def _moved(before, info):
    """How far each limit moved since the last reading, if that reading is recent and the
    window is the same. Anything else you did with Claude meanwhile counts too, so it is an estimate."""
    win = (info or {}).get("unifiedWindows") or {}
    if not before or time.time() - float(before.get("ts", 0)) > 600:
        return None
    out = {}
    for k in WINDOWS:
        a, b = before.get(k) or {}, win.get(k) or {}
        if a and b and int(a.get("resetsAt", 0)) == int(b.get("resetsAt", 0)):
            out[k] = round(max(0.0, float(b.get("utilization") or 0) - float(a.get("utilization") or 0)), 4)
    return out or None


def from_result(ev, session, model, prev_cost, limit_info=None):
    """Log one turn from a stream-json result event (and the turn's rate_limit_event info).
    Returns the run's cumulative cost."""
    u = ev.get("usage") or {}
    total = float(ev.get("total_cost_usd") or 0)
    cost = total - prev_cost if total >= prev_cost else total     # the run's total is cumulative
    moved = _moved(load_limits(), limit_info) if limit_info else None
    record(session, model, "builtin", u.get("input_tokens", 0), u.get("cache_creation_input_tokens", 0),
           u.get("cache_read_input_tokens", 0), u.get("output_tokens", 0), cost, moved)
    if limit_info:
        save_limits(limit_info)
    return total


def tokens(r):
    return r.get("in", 0) + r.get("cache_write", 0) + r.get("cache_read", 0) + r.get("out", 0)


def summary(session=None):
    """Totals for this session, today (local time) and all time."""
    session = current_session() if session is None else session
    today = datetime.datetime.now().astimezone().date()
    out = {k: {"tokens": 0, "cost": 0.0, "turns": 0} for k in ("session", "today", "all")}
    try:
        f = open(FILE, encoding="utf-8")
    except OSError:
        return out
    with f:
        for raw in f:
            try:
                r = json.loads(raw)
                day = datetime.datetime.fromisoformat(r["ts"].replace("Z", "+00:00")).astimezone().date()
            except (ValueError, KeyError, TypeError):
                continue
            keys = ["all"] + (["today"] if day == today else []) + (["session"] if session and r.get("session") == session else [])
            for k in keys:
                out[k]["tokens"] += tokens(r)
                out[k]["cost"] += float(r.get("cost") or 0)
                out[k]["turns"] += 1
    for v in out.values():
        v["cost"] = round(v["cost"], 4)
    return out


def limits_summary(session=None):
    """Each plan limit: % used, when it resets, and PIKA's part of it (this session / earlier)."""
    session = current_session() if session is None else session
    lim = load_limits()
    out = {"as_of": lim.get("ts")}
    rows = []
    try:
        with open(FILE, encoding="utf-8") as f:
            for raw in f:
                try:
                    r = json.loads(raw)
                    r["_t"] = datetime.datetime.fromisoformat(r["ts"].replace("Z", "+00:00")).timestamp()
                    rows.append(r)
                except (ValueError, KeyError, TypeError):
                    pass
    except OSError:
        pass
    for k, span in WINDOWS.items():
        w = lim.get(k)
        if not w:
            continue
        end = int(w.get("resetsAt") or 0)
        start = end - span
        used = float(w.get("utilization") or 0)
        mine = [r for r in rows if start <= r["_t"] < end]
        cur = [r for r in mine if session and r.get("session") == session]
        pct = lambda rs: sum(float((r.get("moved") or {}).get(k, 0)) for r in rs)
        s_pct = min(used, pct(cur))
        p_pct = min(used - s_pct, pct(mine) - pct(cur))
        out[k] = {"used": used, "resets": end, "session_pct": round(s_pct, 4), "pika_pct": round(p_pct, 4),
                  "session_tokens": sum(tokens(r) for r in cur), "pika_tokens": sum(tokens(r) for r in mine)}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    a = sub.add_parser("add")
    a.add_argument("--tokens", type=int, required=True, help="total tokens the turn used")
    a.add_argument("--model", default="haiku")
    a.add_argument("--session", default=None)
    args = ap.parse_args()
    if args.cmd == "add":
        record(args.session or current_session(), args.model, "session", tin=max(0, args.tokens))
        print("logged")
    else:
        print(json.dumps(summary(), indent=1))
