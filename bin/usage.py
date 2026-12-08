#!/usr/bin/env python3
"""Token use of live advice, one line per Claude turn, in ~/.pika/usage.jsonl (0600).

  {"ts", "session", "model", "via", "in", "cache_write", "cache_read", "out", "cost"}

via: "builtin" (PIKA's own advisor) or "session" (an attached Claude Code session,
logged with `usage.py add`). Only counts; no meeting content is stored here.

  usage.py add --tokens N [--model haiku] [--session ID]   log an attached-session turn
  usage.py                                                   print the summary as JSON
"""
import argparse, datetime, json, os, sys, threading
from pathlib import Path

ROOT = Path.home() / ".pika"
FILE = ROOT / "usage.jsonl"
LOCK = threading.Lock()


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def current_session():
    try:
        return json.loads((ROOT / "sessions.json").read_text()).get("current", "")
    except (OSError, ValueError, AttributeError):
        return ""


def record(session, model, via, tin=0, cache_write=0, cache_read=0, out=0, cost=0.0):
    row = {"ts": _now().strftime("%Y-%m-%dT%H:%M:%SZ"), "session": session or "", "model": model, "via": via,
           "in": int(tin), "cache_write": int(cache_write), "cache_read": int(cache_read), "out": int(out),
           "cost": round(float(cost or 0), 6)}
    with LOCK:
        fd = os.open(FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps(row) + "\n")


def from_result(ev, session, model, prev_cost):
    """Log one turn from a stream-json result event. Returns the run's cumulative cost."""
    u = ev.get("usage") or {}
    total = float(ev.get("total_cost_usd") or 0)
    cost = total - prev_cost if total >= prev_cost else total     # the run's total is cumulative
    record(session, model, "builtin", u.get("input_tokens", 0), u.get("cache_creation_input_tokens", 0),
           u.get("cache_read_input_tokens", 0), u.get("output_tokens", 0), cost)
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
