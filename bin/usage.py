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


# $ per million tokens: input, output, cache write, cache read. Only used to weigh
# PIKA's share against your other Claude Code use; plan limits are not dollars.
PRICES = {"opus": (5, 25, 6.25, 0.5), "sonnet": (3, 15, 3.75, 0.3), "haiku": (1, 5, 1.25, 0.1)}
PROJECTS = Path.home() / ".claude" / "projects"
TAIL = 6 * 1024 * 1024        # read at most the end of each transcript


def _price(model, u):
    m = str(model or "").lower()
    p = next((v for k, v in PRICES.items() if k in m), PRICES["sonnet"])
    return (p[0] * int(u.get("input_tokens") or 0) + p[1] * int(u.get("output_tokens") or 0)
            + p[2] * int(u.get("cache_creation_input_tokens") or 0)
            + p[3] * int(u.get("cache_read_input_tokens") or 0)) / 1e6


def other_cost(t0, t1):
    """Your other Claude Code use between t0 and t1 (epoch seconds), in API-price dollars,
    from the transcripts Claude Code keeps on this Mac. Only usage numbers are read.
    PIKA's own advisor keeps no transcript, so it is never counted here."""
    total, seen = 0.0, set()
    if not PROJECTS.is_dir():
        return 0.0
    lo = datetime.datetime.fromtimestamp(t0, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    hi = datetime.datetime.fromtimestamp(t1, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    for f in PROJECTS.rglob("*.jsonl"):
        try:
            if f.stat().st_mtime < t0:
                continue
            with open(f, "rb") as fh:
                size = fh.seek(0, 2)
                fh.seek(max(0, size - TAIL))
                chunk = fh.read().decode("utf-8", "replace")
        except OSError:
            continue
        for line in chunk.splitlines():
            if '"usage"' not in line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            ts = str(r.get("timestamp") or "")[:19]
            msg = r.get("message") if isinstance(r.get("message"), dict) else {}
            u = msg.get("usage")
            if not (lo <= ts <= hi) or not isinstance(u, dict):
                continue
            mid = msg.get("id") or r.get("uuid")
            if mid in seen:                      # one reply is logged once per content block
                continue
            seen.add(mid)
            total += _price(msg.get("model"), u)
    return total


def _moved(before, info, mine=0.0):
    """PIKA's share of how far each limit moved since the last reading. The limits count
    all your Claude use, so the movement is split by what PIKA used against what your
    other Claude Code sessions used in the same minutes. Use in claude.ai itself can't
    be seen from here, so this is still an estimate."""
    win = (info or {}).get("unifiedWindows") or {}
    if not before or time.time() - float(before.get("ts", 0)) > 600:
        return None
    share = 1.0
    if mine > 0:
        other = other_cost(float(before.get("ts", 0)), time.time())
        share = mine / (mine + other)
    out = {}
    for k in WINDOWS:
        a, b = before.get(k) or {}, win.get(k) or {}
        if a and b and int(a.get("resetsAt", 0)) == int(b.get("resetsAt", 0)):
            out[k] = round(share * max(0.0, float(b.get("utilization") or 0) - float(a.get("utilization") or 0)), 4)
    return out or None


def from_result(ev, session, model, prev_cost, limit_info=None):
    """Log one turn from a stream-json result event (and the turn's rate_limit_event info).
    Returns the run's cumulative cost."""
    u = ev.get("usage") or {}
    total = float(ev.get("total_cost_usd") or 0)
    cost = total - prev_cost if total >= prev_cost else total     # the run's total is cumulative
    mine = cost if cost > 0 else _price(model, u)
    moved = _moved(load_limits(), limit_info, mine) if limit_info else None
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
