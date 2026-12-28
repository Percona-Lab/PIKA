"""Customer calls are off by default; raw transcripts expire.

Customer call: a call with anyone from outside the company's own email domains on the invite
(customers, former customers, prospects, partners). A call PIKA can't identify counts as one until
the person says only colleagues are on it. PIKA stays paused on customer calls, writes no brief for
them and fetches no Zoom transcript of them, unless "customer_calls" is true in retention.json AND
an AI opt-out check is set up (customers_allowed). It is not in Settings: it needs approval first.

Once allowed, they follow Clari. On one, PIKA collects only while Clari's notetaker is on the Zoom call: Clari announces itself and
handles consent, so PIKA listens exactly when Clari does (paused before it joins, and again if it
is removed). Customer-call transcripts are deleted after Clari's retention period.

AI opt-out: customers who opted out of Percona's AI policy are never transcribed, Clari or not.
Their email domains are in ai-optout.json (0600), filled from the company's list. The check runs
on this Mac only: the list and any match are never sent to Claude, logged, or shown by name.

Internal calls keep their transcripts unless an internal period is set (to match Zoom's retention).

What expires is the raw record: PIKA's transcript lines (speech and chat) and the imported Zoom
transcript. Advice cards, briefs, tasks and the session itself are kept (they're your notes).
Deletion only runs while nothing is being captured: capture appends to the same lines file.
"""
import datetime
import hashlib
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sessions  # noqa: E402

ROOT = Path.home() / ".pika"
CONF = ROOT / "retention.json"
OPTOUT = ROOT / "ai-optout.json"      # {"domains": [...], "updated": iso, "source": "..."}
LINES = ROOT / "lines.jsonl"
UTC = datetime.timezone.utc

DEFAULTS = {
    "customer_days": 30,          # Clari's retention: set to match it
    "internal_days": 0,           # 0 = keep; set to match Zoom's retention
    "domains": ["percona.com"],   # the company's own email domains: anyone else makes it a customer call
    "customer_calls": False,      # not in Settings: turn on only once customer calls are approved
    "claude_org": r"\bpercona\b",  # names of the company's Claude workspaces (see claude_account.py)
    "clari": r"\bclari\b|copilot|notetaker|wingman",   # how Clari's notetaker shows in Zoom's participant list
}
RESOURCE = re.compile(r"(?i)@(resource\.calendar\.google\.com|group\.calendar\.google\.com|group\.v\.calendar\.google\.com)$")


def conf():
    c = dict(DEFAULTS)
    try:
        c.update({k: v for k, v in json.loads(CONF.read_text()).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return c


def set_conf(**ch):
    c = conf()
    for k in ("customer_days", "internal_days"):
        if k in ch:
            try:
                c[k] = max(0, min(3650, int(ch[k])))
            except (TypeError, ValueError):
                pass
    if "domains" in ch:
        ds = ch["domains"] if isinstance(ch["domains"], list) else str(ch["domains"]).replace(",", " ").split()
        ds = [d.strip().lower().lstrip("@") for d in ds if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", d.strip().lower().lstrip("@"))]
        if ds:
            c["domains"] = ds[:10]
    fd = os.open(CONF, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(c, indent=1))
    return c


# ---- customer calls ----

def customers_allowed():
    """May PIKA listen on customer calls at all? Needs the switch and a working opt-out source."""
    if conf()["customer_calls"] is not True:
        return False
    try:
        import optout_gateway
        return bool(optout()) or optout_gateway.enabled()
    except Exception:                       # noqa: BLE001
        return False


def off_limits(e):
    """Why nothing about this event may go to Claude ("customer", "optout"), or ""."""
    if external(e) and not customers_allowed():
        return "customer"
    return "optout" if opted_out(e) else ""


def external(e, domains=None):
    """Attendees (by email) from outside the company's domains. Rooms and group calendars don't count."""
    domains = [d.lower() for d in (domains or conf()["domains"])]
    out = []
    for p in e.get("attendees") or []:
        em = str(p.get("email") or "").strip().lower()
        if not em or "@" not in em or RESOURCE.search(em) or p.get("me"):
            continue
        dom = em.rsplit("@", 1)[1]
        if not any(dom == d or dom.endswith("." + d) for d in domains):
            out.append(em)
    return out


def events_now(events, now=None, early_min=10):
    """Calendar events under way now (or starting within `early_min` minutes)."""
    now = now or datetime.datetime.now(UTC)
    out = []
    for e in events or []:
        st, en = sessions.parse(e.get("start")), sessions.parse(e.get("end"))
        if st and en and st - datetime.timedelta(minutes=early_min) <= now < en:
            out.append(e)
    return out


# ---- AI opt-out ----

DOMAIN = re.compile(r"(?im)(?:@|^|[\s,;\"'<(/])((?:[a-z0-9-]+\.)+[a-z]{2,})(?=$|[\s,;\"'>)/:])")


def optout():
    """The AI opt-out list: {"domains", "updated", "source"}, or None when it isn't set up."""
    try:
        d = json.loads(OPTOUT.read_text())
        ds = [str(x).lower() for x in d.get("domains") or [] if x]
        return {"domains": ds, "updated": d.get("updated"), "source": d.get("source", "")} if ds else None
    except (OSError, ValueError, AttributeError):
        return None


def optout_set(domains, source=""):
    """Replace the list. Returns how many domains it holds. The company's own domains never count."""
    own = [d.lower() for d in conf()["domains"]]
    ds = sorted({d.strip().lower().lstrip("@").rstrip(".") for d in domains if d and str(d).strip()})
    ds = [d for d in ds if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", d) and not any(d == o or d.endswith("." + o) for o in own)]
    fd = os.open(OPTOUT, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps({"domains": ds, "source": str(source)[:200],
                            "updated": sessions.iso(datetime.datetime.now(UTC))}))
    return len(ds)


def domains_in(text):
    """Every email or web domain in a text or CSV export (email addresses and bare domains)."""
    return {re.sub(r"^www\.", "", m.group(1).lower()) for m in DOMAIN.finditer(str(text)) if not m.group(1)[0].isdigit()}


def _me(e):
    return next((str(p.get("email") or "") for p in e.get("attendees") or [] if p.get("me") and p.get("email")), "")


def opted_out(e, ds=None, cached_only=False):
    """Is anyone from an opted-out customer on the invite? The local list (subdomains count) and,
    when it's switched on, the data catalog gateway, which fails closed: an error is a yes.
    cached_only: no network (inside the capture lock); no verdict yet counts as a yes."""
    ext = external(e)
    if not ext:
        return False
    if ds is None:
        o = optout()
        ds = o["domains"] if o else []
    for em in ext:
        dom = em.rsplit("@", 1)[1]
        if any(dom == d or dom.endswith("." + d) for d in ds):
            return True
    try:
        import optout_gateway
        if optout_gateway.enabled():
            return optout_gateway.check([em.rsplit("@", 1)[1] for em in ext], _me(e), cached_only=cached_only)["blocked"]
    except Exception:                       # noqa: BLE001  - can't check means don't transcribe
        return True
    return False


def kind_of(e):
    """"customer" (someone from outside), "internal" (colleagues only) or "" (the invite doesn't say:
    nobody else on it, or a guest without an email address)."""
    if external(e):
        return "customer"
    others = [p for p in e.get("attendees") or [] if not p.get("me") and not RESOURCE.search(str(p.get("email") or ""))]
    return "internal" if others and all("@" in str(p.get("email") or "") for p in others) else ""


def clari_present(people, pattern=None):
    """Is Clari's notetaker in Zoom's participant list? None when the list isn't available."""
    if people is None:
        return None
    rx = re.compile(pattern or conf()["clari"], re.I)
    return any(rx.search(str(p or "")) for p in people)


# ---- expiry ----

def _rewrite_lines(start, end):
    """Remove the lines said inside [start, end) from lines.jsonl, in place (same file: a capture
    started later appends to it). Returns how many were removed."""
    try:
        with open(LINES, "r+", encoding="utf-8") as f:
            raw = f.readlines()
            keep, gone = [], 0
            for ln in raw:
                try:
                    r = json.loads(ln)
                except ValueError:
                    keep.append(ln); continue
                t = sessions.line_time(r)
                if t is not None and t >= start and (end is None or t < end):
                    gone += 1
                else:
                    keep.append(ln)
            if gone:
                f.seek(0); f.writelines(keep); f.truncate()
            return gone
    except FileNotFoundError:
        return 0


def _drop_archive_file(sid):
    """The archive folder's copy of this session: removed if nobody edited it, so the next archive
    sync writes it again without the transcript."""
    try:
        import archive
        d = archive.folder()
        index = json.loads(archive.INDEX.read_text()) if archive.INDEX.exists() else {}
    except Exception:                       # noqa: BLE001
        return
    old = index.get(sid) or {}
    if d and old.get("file"):
        p = Path(d) / old["file"]
        try:
            if p.exists() and hashlib.sha256(p.read_bytes()).hexdigest() == old.get("sha"):
                p.unlink()
        except OSError:
            pass
    if sid in index:
        index.pop(sid, None)
        archive._write_private(archive.INDEX, json.dumps(index, indent=1))


def purge(sid, why=""):
    """Delete one session's raw transcript (PIKA's lines and the Zoom copy); keep its notes."""
    with sessions.LOCK:
        data = sessions.load()
        s, start, end = sessions.window(data, sid)
        if not s or start is None:
            return 0
        gone = _rewrite_lines(start, end)
        z = sessions.ZOOM / f"{sid}.json"
        had_zoom = z.exists()
        try:
            z.unlink()
        except OSError:
            pass
        for x in data["sessions"]:
            if x["id"] == sid:
                x["expired"] = sessions.iso(datetime.datetime.now(UTC))
                if why:
                    x["expired_why"] = why
        sessions._write(data)
    _drop_archive_file(sid)
    return gone + (1 if had_zoom else 0)


def _rewrite_jsonl(path, fn):
    """Rewrite a JSONL file in place: fn(record) returns the record to keep (maybe changed) or None."""
    try:
        with open(path, "r+", encoding="utf-8") as f:
            out, changed = [], 0
            for ln in f.readlines():
                try:
                    r = json.loads(ln)
                except ValueError:
                    out.append(ln); continue
                k = fn(dict(r))
                if k is None or k != r:
                    changed += 1
                if k is not None:
                    out.append(ln if k == r else json.dumps(k, ensure_ascii=False) + "\n")
            if changed:
                f.seek(0); f.writelines(out); f.truncate()
            return changed
    except FileNotFoundError:
        return 0


def delete_call(sid, everything=False):
    """The user deletes a call. Always: PIKA's lines, the Zoom copy, the archive file, and the quotes
    cards carry from the call. everything=True: also its cards, questions and tasks (the call is gone).
    Returns counts."""
    _, _, cards, asks = sessions.contents(sid)
    card_ids = {c.get("id") for c in cards if c.get("id")}
    ask_ids = {a.get("id") for a in asks if a.get("id")}
    gone = purge(sid, "deleted by you")
    if not everything:
        def strip(c):
            if c.get("id") in card_ids and c.get("ref"):
                c.pop("ref", None)
            return c
        _rewrite_jsonl(sessions.CARDS, strip)
        return {"transcript": gone, "cards": 0, "tasks": 0}
    ncards = _rewrite_jsonl(sessions.CARDS, lambda c: None if c.get("id") in card_ids else c)
    _rewrite_jsonl(sessions.ASKS, lambda a: None if a.get("id") in ask_ids else a)
    ntasks = 0
    try:
        import tasks
        with tasks.LOCK:
            st = tasks._state()
            for cid in card_ids:
                st.pop(cid, None)
            st.get("suggest", {}) and [st["suggest"].pop(cid, None) for cid in card_ids]
            before = len(st["own"])
            st["own"] = [o for o in st["own"] if o.get("session") != sid]
            ntasks = before - len(st["own"]) + sum(1 for c in cards if c.get("kind") == "action")
            tasks._save(st)
    except Exception:                       # noqa: BLE001
        pass
    with sessions.LOCK:
        data = sessions.load()
        for x in data["sessions"]:
            if x["id"] == sid:
                x["deleted"] = x["expired"]
                x["name"] = ""
        sessions._write(data)
    return {"transcript": gone, "cards": ncards, "tasks": ntasks}


def due(now=None, data=None):
    """Sessions whose raw transcript is past its period: [(sid, why)]. The newest session never."""
    now = now or datetime.datetime.now(UTC)
    c = conf()
    data = data or sessions.load()
    ss = data["sessions"]
    out = []
    for i, s in enumerate(ss[:-1]):
        if s.get("expired"):
            continue
        days = c["customer_days"] if s.get("customer") else c["internal_days"]
        if not days:
            continue
        end = sessions.parse(ss[i + 1]["started"])
        if end and now - end >= datetime.timedelta(days=days):
            out.append((s["id"], f"{'customer' if s.get('customer') else 'internal'} call, {days} days"))
    return out


def mark_optout(sid):
    """Note on the session that a customer on it opted out of AI: nothing from it goes to Claude
    afterwards either (no Zoom transcript import, no task reading)."""
    with sessions.LOCK:
        data = sessions.load()
        for s in data["sessions"]:
            if s["id"] == sid and not s.get("optout"):
                s["optout"] = True
                sessions._write(data)
                return True
    return False


def mark_off(sid, on=True):
    """Note on the session that PIKA stayed off for this call (customer or unidentified): nothing from
    it goes to Claude afterwards either, such as its Zoom transcript. Cleared if it turns out internal."""
    with sessions.LOCK:
        data = sessions.load()
        for s in data["sessions"]:
            if s["id"] == sid and bool(s.get("off")) != on:
                if on:
                    s["off"] = True
                else:
                    s.pop("off", None)
                sessions._write(data)
                return True
    return False


def session_optout(sid):
    return any(s["id"] == sid and (s.get("optout") or s.get("off")) for s in sessions.load()["sessions"])


def mark_customer(sid, title=""):
    """Note on the session that it's a customer call (its transcript gets Clari's period)."""
    with sessions.LOCK:
        data = sessions.load()
        for s in data["sessions"]:
            if s["id"] == sid and not s.get("customer"):
                s["customer"] = True
                sessions._write(data)
                return True
    return False


def _optout_cli(argv):
    """retention.py optout-import FILE [--source NAME]: read domains and emails from a text or CSV
    export of the AI opt-out list. Prints only the count, never the names."""
    if not argv:
        o = optout()
        print(f"AI opt-out list: {len(o['domains'])} domains, updated {o['updated']}" if o else "AI opt-out list: not set up")
        return
    src = argv[argv.index("--source") + 1] if "--source" in argv else Path(argv[0]).name
    n = optout_set(domains_in(Path(argv[0]).read_text(encoding="utf-8", errors="replace")), src)
    print(f"AI opt-out list: {n} domains saved to {OPTOUT}")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in ("optout", "optout-import"):
        _optout_cli(sys.argv[2:])
    elif len(sys.argv) > 1 and sys.argv[1] == "due":
        for sid, why in due():
            print(sid, why)
    else:
        print(json.dumps(conf(), indent=1))
