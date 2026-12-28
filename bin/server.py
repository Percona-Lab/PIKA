#!/usr/bin/env python3
"""PIKA control page.

Binds 127.0.0.1 only. Served at http://pika.localhost:<port>/ (macOS and
browsers resolve *.localhost to loopback). The first visit carries the token
in the URL, which is swapped for an HttpOnly SameSite=Strict cookie and a clean
address; every POST also needs a custom header, which a cross-site page cannot
send without a preflight we never answer. So a page on some other site cannot
reach in and start your microphone. Capture itself is still capture.py.
"""

import argparse
import collections
import datetime
import json
import mimetypes
import os
import queue
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent))   # our own bin/ (not on the path under -I)
import sessions  # noqa: E402
import tasks  # noqa: E402
import connectors  # noqa: E402
import names  # noqa: E402
import updater  # noqa: E402
import usage  # noqa: E402
import archive  # noqa: E402
import retention  # noqa: E402

ROOT = Path.home() / ".pika"
UI = ROOT / "ui"
PYBIN = ROOT / "venv/bin/python"
CAPTURE = ROOT / "bin/capture.py"
FRIENDLY_HOST = "pika.localhost"
ALLOWED_HOSTS = {FRIENDLY_HOST, "127.0.0.1", "localhost", "[::1]"}
COOKIE = "pika"
LINES = ROOT / "lines.jsonl"
CARDS = ROOT / "cards.jsonl"
ASKS = ROOT / "asks.jsonl"
LOOKUPS = ROOT / "lookups.jsonl"
LOOKUP_TTL = 300          # an "Answering" card older than this is given up on
ADVISOR = ROOT / "advisor.json"
AUTO_HB = ROOT / "advisor-auto.heartbeat"
AUTO_STATUS = ROOT / "advisor-auto.json"
AUTO = ROOT / "auto.json"               # {"zoom": true}: listen during Zoom meetings by itself
WATCHER = ROOT / "bin" / "meeting-watch"
MEETING_END_GRACE = 5                   # seconds of no Zoom meeting before auto-stop
HEARTBEAT = ROOT / "advisor.heartbeat"
MODELS = ("haiku", "sonnet", "opus")      # Haiku unless the user picks another
mimetypes.add_type("application/manifest+json", ".webmanifest")

# Shown instead of the app when this browser has no sign-in cookie yet.
SIGNIN_PAGE = b"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>PIKA</title>
<script>(function(){var t="dark";try{t=localStorage.getItem("p-theme")||"dark"}catch(e){}
document.documentElement.setAttribute("data-theme",t==="light"?"light":"dark")})();</script>
<link rel="icon" href="/ui/icons/favicon.svg"><link rel="manifest" href="/ui/manifest.webmanifest">
<link rel="apple-touch-icon" href="/ui/icons/apple-touch-icon.png"><meta name="theme-color" content="#1f1e1e">
<link rel="stylesheet" href="/ui/styles.css">
<style>
:root[data-theme="dark"]{color-scheme:dark;--bg:#282727;--card:#2f2e2e;--tx:#fff;--mu:#b9b8b8;--hair:#3a3939;--pur:#7b5bf5;--bad:#ff8a7a}
:root[data-theme="light"]{color-scheme:light;--bg:#fff;--card:#fff;--tx:#282727;--mu:#5e5d5d;--hair:#e9e9e9;--pur:#653df4;--bad:#b42318}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:1.5rem;background:var(--bg);
color:var(--tx);font-family:var(--font-poppins),system-ui,sans-serif;font-weight:300}
main{width:100%;max-width:30rem;background:var(--card);border:1px solid var(--hair);border-radius:8px;overflow:hidden}
.band{position:relative;background:radial-gradient(360px 160px at 90% -20%,rgba(123,91,245,.4),transparent 70%),#1f1e1e;color:#fff;
padding:1.5rem 1.5rem 2.2rem;clip-path:polygon(0 0,100% 0,100% calc(100% - 18px),calc(100% - 31px) 100%,0 100%)}
.brand{display:flex;align-items:center;gap:14px}.brand img{width:40px;height:auto;filter:brightness(0) invert(1)}
h1{font-family:var(--font-ardela-edge);font-weight:700;text-transform:uppercase;letter-spacing:var(--tracking-headline);
font-variant-ligatures:none;font-size:2.4rem;line-height:.85;margin:0}
.acro{margin:.9rem 0 0;font-size:12.5px;font-weight:600;letter-spacing:.1em;text-transform:uppercase;color:rgba(255,255,255,.62)}
.acro b{color:#f6fe54;font-weight:700;font-size:1.3em}.acro i{font-style:normal;color:rgba(255,255,255,.28)}.acro span{white-space:nowrap}
.body{padding:1.5rem}p{font-size:1.05rem;line-height:1.55;margin:0 0 .8rem}b{font-weight:600}small{color:var(--mu)}
button{font-family:inherit;font-weight:600;font-size:1rem;border:0;border-radius:999px;padding:13px 30px;
background:var(--pur);color:#fff;cursor:pointer;margin:.4rem 0 1rem}button:disabled{opacity:.5;cursor:default}
button:focus-visible{outline:2px solid var(--pur);outline-offset:2px}
#msg{min-height:1.6em;color:var(--mu)}#msg.bad{color:var(--bad)}</style></head>
<body><main><div class="band"><div class="brand"><img src="/ui/assets/logo/mountain-mark-white.svg" alt="Percona"><h1>PIKA</h1></div>
<p class="acro"><span><b>P</b>rivate</span> <i>/</i> <span><b>I</b>n-the-moment</span> <i>/</i> <span><b>K</b>nowledge</span> <i>/</i> <span><b>A</b>ssistant</span></p></div>
<div class="body"><p>This browser has not opened PIKA before.</p>
<button id="go" type="button">Sign in</button>
<p id="msg"></p>
<p><small>A small window from PIKA appears on your screen. Click <b>Allow</b> and this page opens PIKA.
It only works on this Mac, for the person signed in to it.</small></p>
</div></main>
<script>
const go = document.getElementById("go"), msg = document.getElementById("msg");
const say = (t, bad) => { msg.textContent = t; msg.className = bad ? "bad" : ""; };
go.addEventListener("click", async () => {
  go.disabled = true; say("Waiting for you to click Allow in the PIKA window...");
  try {
    const r = await fetch("/pair", {method: "POST", headers: {"X-PIKA": "1"}});
    if (r.status === 429) { say("A sign-in window is already open. Answer it first.", true); go.disabled = false; return; }
    if (!r.ok) throw new Error(r.status);
    const {id} = await r.json();
    for (let i = 0; i < 150; i++) {
      await new Promise((ok) => setTimeout(ok, 1000));
      const s = await fetch("/pair/" + id, {cache: "no-store"});
      if (s.status === 200) { say("Signed in."); location.replace("/"); return; }
      if (s.status !== 202) { say("Not allowed. Click Sign in to try again.", true); go.disabled = false; return; }
    }
    say("No answer. Click Sign in to try again.", true);
  } catch (e) { say("PIKA did not answer. Is it running?", true); }
  go.disabled = false;
});
</script></body></html>"""

# Pending sign-ins from the page's button: id -> [created, state]. Approval is a
# macOS dialog on this Mac's screen, so only the person at the Mac can allow it.
PAIRS = {}
PAIR_LOCK = threading.Lock()
PAIR_TTL = 180
DIALOG_ICON = Path.home() / "Applications/PIKA.app/Contents/Resources/PIKA.icns"


def ask_to_allow(pid):
    icon = f'with icon (POSIX file "{DIALOG_ICON}")' if DIALOG_ICON.exists() else "with icon note"
    script = ('activate\n' 'display dialog "A browser on this Mac wants to open PIKA.\\n\\n'
              'Allow it only if you just clicked Sign in." with title "PIKA" '
              f'buttons {{"Don\'t Allow", "Allow"}} default button "Allow" {icon} giving up after 120')
    try:
        out = subprocess.run(["osascript"], input=script, capture_output=True, text=True, timeout=130).stdout
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    with PAIR_LOCK:
        if pid in PAIRS:
            PAIRS[pid][1] = "allowed" if "button returned:Allow" in out and "gave up:true" not in out else "denied"


def load_token():
    """Kept in a 0600 file so a bookmark keeps working across restarts.
    Anything that can read it can already run capture.py as you; the token is
    there to stop web pages, which cannot read files."""
    path = ROOT / "control.token"
    try:
        tok = path.read_text().strip()
        if len(tok) >= 20 and (path.stat().st_mode & 0o077) == 0:
            return tok
    except OSError:
        pass
    tok = secrets.token_urlsafe(24)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(tok)
    os.chmod(path, 0o600)
    return tok


TOKEN = load_token()


def write_private(path, text):
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def append_private(path, obj):
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def read_jsonl(path):
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                try:
                    out.append(json.loads(raw))
                except json.JSONDecodeError:
                    pass
    except OSError:
        pass
    return out


def advisor_state():
    try:
        st = json.loads(ADVISOR.read_text())
    except (OSError, ValueError):
        st = {}
    model = st.get("model") if st.get("model") in MODELS else "haiku"    # Haiku unless chosen
    return {"enabled": bool(st.get("enabled")), "model": model}


def advisor_raw():
    try:
        st = json.loads(ADVISOR.read_text())
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def advisor_save(**changes):
    """Update advisor.json, keeping every key the page does not send."""
    st = advisor_raw()
    st.update(changes)
    st.setdefault("model", advisor_state()["model"])
    write_private(ADVISOR, json.dumps(st))


def connector_label(sid):
    """claude_ai_Salesforce_Read_Only -> Salesforce Read Only"""
    if sid == "pika-transcripts":
        return "PIKA transcripts"
    name = sid[len("claude_ai_"):] if sid.startswith("claude_ai_") else sid
    return name.replace("_", " ").replace(" v2", "").strip() or sid


def advisor_view():
    """Advisor state for the page, with the connectors advice can read from."""
    st = advisor_state()
    try:
        info = json.loads((ROOT / "advisor-tools.json").read_text())
    except (OSError, ValueError):
        info = {}
    counts = collections.Counter(t.split("__")[1] for t in info.get("read", [])
                                 if isinstance(t, str) and t.count("__") >= 2)
    st["connectors"] = sorted(({"id": sid, "label": connector_label(sid), "tools": n}
                               for sid, n in counts.items()), key=lambda c: c["label"].lower())
    raw, ids = advisor_raw(), [c["id"] for c in st["connectors"]]
    st["on"] = connectors.as_list(connectors.effective(raw), ids)
    d = connectors.default_on(raw)
    st["default_on"] = connectors.as_list(connectors.ALL if d is None else d, ids)
    st["usage"] = dict(usage.summary(), limits=usage.limits_summary())
    return st


def _fresh(path, secs=12):
    try:
        return time.time() - path.stat().st_mtime < secs
    except OSError:
        return False


def zoom_request(sid):
    """Ask Claude to fetch Zoom's transcript (with everyone's names) for a session."""
    data = sessions.load()
    sess, start, end = sessions.window(data, sid)
    if not sess:
        return None
    now = datetime.datetime.now(datetime.timezone.utc)
    req = {"id": secrets.token_hex(3), "kind": "zoom", "session": sess["id"],
           "start": sessions.iso(start), "end": sessions.iso(end or now), "ts": sessions.iso(now)}
    append_private(ASKS, req)
    return req


TASKS_MODE = ROOT / "tasks-mode.txt"            # how Tasks finds action items: auto (after each call), manual, off
TASKS_SCANNED = ROOT / "tasks-scanned.json"      # advisor.py: session -> when Claude finished reading it for tasks
SCAN_DAYS, SCAN_MAX, SCAN_MIN_LINES = 7, 12, 12


def tasks_mode(set_to=None):
    if set_to in ("auto", "manual", "off"):
        TASKS_MODE.write_text(set_to)
    try:
        m = TASKS_MODE.read_text().strip()
    except OSError:
        m = ""
    return m if m in ("auto", "manual", "off") else None      # None: the user hasn't chosen yet


def tasks_scans():
    """{session: {"asked": ts, "done": ts|None}} for every call ever sent to Claude for tasks."""
    try:
        done = json.loads(TASKS_SCANNED.read_text())
    except (OSError, ValueError):
        done = {}
    out = {}
    for q in sessions.read_jsonl(ASKS):
        if q.get("kind") == "tasks" and q.get("session"):
            out[q["session"]] = {"asked": q.get("ts"), "done": None}
    for sid, ts in done.items():
        out.setdefault(sid, {"asked": ts})["done"] = ts
    for v in out.values():                          # a run that never reported back counts as finished after 15 min
        if not v["done"] and (time.time() - (sessions.parse(v["asked"]) or datetime.datetime.now(datetime.timezone.utc)).timestamp()) > 900:
            v["done"] = v["asked"]
    return out


TIDY = ROOT / "tasks-tidy.json"                   # the last tidy-up: {"asked": ts, "done": ts|None}


def tidy_state():
    try:
        d = json.loads(TIDY.read_text())
    except (OSError, ValueError):
        return {}
    if not d.get("done") and time.time() - (sessions.parse(d.get("asked")) or datetime.datetime.now(datetime.timezone.utc)).timestamp() > 1200:
        d["done"] = d.get("asked")                    # never reported back: don't spin for ever
    return d


def queue_tasks_scan(sid):
    append_private(ASKS, {"id": secrets.token_hex(3), "kind": "tasks", "session": sid,
                          "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")})


def scan_candidates(days=SCAN_DAYS):
    """Finished calls from the last few days, long enough to hold action items, not yet read for tasks."""
    data, seen, out = sessions.load(), tasks_scans(), []
    cutoff = time.time() - days * 86400
    for s in reversed(data["sessions"]):
        if s["id"] == data.get("current") or s["id"] in seen:
            continue
        _, start, end = sessions.window(data, s["id"])
        if not start or start.timestamp() < cutoff:
            continue
        _, lines, _, _ = sessions.contents(s["id"], data)
        if len(lines) >= SCAN_MIN_LINES:
            out.append({"session": s["id"], "name": s.get("name") or "", "start": sessions.iso(start)})
        if len(out) >= SCAN_MAX:
            break
    return out


def tasks_after_call(sid):
    """A session just ended: in automatic mode, ask Claude for its action items (once per session)."""
    try:
        if not sid or tasks_mode() != "auto" or sid in tasks_scans():
            return
        _, lines, _, _ = sessions.contents(sid)
        if len(lines) < SCAN_MIN_LINES:              # too little said to hold any action items
            return
        queue_tasks_scan(sid)
        print("[pika] asked Claude for this call's action items", file=sys.stderr, flush=True)
    except Exception as e:                           # never let this break ending a session
        print(f"[pika] action items after call: {e}", file=sys.stderr, flush=True)


def zoom_asked(sid):
    try:
        return any(json.loads(x).get("kind") == "zoom" and json.loads(x).get("session") == sid
                   for x in ASKS.read_text().splitlines() if '"zoom"' in x)
    except (OSError, ValueError):
        return False


def zoom_lead(sid, lines):
    """For History: does Zoom's transcript lead, and which PIKA lines (by index) did it miss."""
    z = sessions.zoom_for(sid)
    if not z:
        return None
    r = names.zoom_primary(lines, z)
    missed = {id(x) for x in r["missed"]}
    return {"lead": r["lead"], "coverage": r["coverage"], "missed": [i for i, x in enumerate(lines) if id(x) in missed]}


def zoom_after_call():
    """A Zoom call just ended: fetch Zoom's transcript for its session without being asked,
    if PIKA heard enough of it to be worth naming. Claude retries while Zoom finishes it."""
    sid = sessions.load().get("current")
    if not sid or sessions.zoom_for(sid) or zoom_asked(sid):
        return
    _, lines, _, _ = sessions.contents(sid)
    if sum(1 for r in lines if r.get("speaker") == "them") < 5:
        return
    zoom_request(sid)
    print("[pika] Zoom call ended: asked Claude for Zoom's transcript", file=sys.stderr, flush=True)


def advisor_linked():
    """True while Claude answers the feed: a Claude Code session running
    advise-feed.py, or PIKA's built-in advisor (advisor.py), once signed in."""
    return _fresh(HEARTBEAT) or _fresh(AUTO_HB)


def advisor_auto():
    """How the built-in advisor is doing, for the page."""
    try:
        st = json.loads(AUTO_STATUS.read_text())
    except (OSError, ValueError):
        st = {}
    return {"state": st.get("state") or "starting", "detail": st.get("detail", ""),
            "session": _fresh(HEARTBEAT), "builtin": _fresh(AUTO_HB) and not _fresh(HEARTBEAT)}


CARDS_FILE = ROOT / "cards.jsonl"
DONE_OFFERS, DONE_LOCK = set(), threading.Lock()
CONNECT = {"proc": None}


def claude_bin():
    import shutil
    for c in (shutil.which("claude"), str(Path.home() / ".local/bin/claude"),
              "/opt/homebrew/bin/claude", "/usr/local/bin/claude"):
        if c and Path(c).exists():
            return c
    return None


def claude_connect():
    """Start Claude Code's own browser sign-in. PIKA never sees a password or token."""
    exe = claude_bin()
    if not exe:
        return {"ok": False, "error": "Claude Code is not installed. Reinstall PIKA to add it."}
    p = CONNECT["proc"]
    if p is not None and p.poll() is None:
        return {"ok": True, "waiting": True}
    try:
        CONNECT["proc"] = subprocess.Popen([exe, "auth", "login", "--claudeai"], cwd=str(ROOT),
                                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        return {"ok": False, "error": str(e)}
    write_private(AUTO_STATUS, json.dumps({"state": "connecting", "detail": "Waiting for you to authorize in your browser."}))
    # Live advice on by default once connected: this is what people install PIKA for.
    advisor_save(enabled=True)
    return {"ok": True, "waiting": True}


def keep_advisor():
    """Keep PIKA's built-in advisor running, so Live advice needs no Claude Code window."""
    script = ROOT / "bin" / "advisor.py"
    while True:
        if not script.exists():
            time.sleep(60); continue
        try:
            p = subprocess.Popen([str(PYBIN), "-I", "-u", str(script)], stdout=subprocess.DEVNULL)
            p.wait()
        except OSError as e:
            print(f"[pika] advisor: {e}", file=sys.stderr, flush=True)
        time.sleep(10)


class Supervisor:
    """Owns at most one capture.py. Changing inputs restarts it."""

    def __init__(self, extra_args):
        self.lock = threading.RLock()
        self.extra = extra_args
        self.proc = None
        self.expect_exit = False
        self.sources = []
        self.paused = False
        self.status = {}
        self.session = None
        self.pid = None
        self.partials = {}
        self.lines = collections.deque(maxlen=40)
        self.log = collections.deque(maxlen=60)
        self.clients = []
        self.clients_lock = threading.Lock()
        self.auto = False          # this capture was started by a Zoom meeting
        self.last_stop = None      # when capture last ended (monotonic)
        self.next_name = ""        # typed on the page while idle: names the next session

    # -- fan-out

    def subscribe(self):
        q = queue.Queue(maxsize=500)
        with self.clients_lock:
            self.clients.append(q)
        return q

    def unsubscribe(self, q):
        with self.clients_lock:
            if q in self.clients:
                self.clients.remove(q)

    def broadcast(self, obj):
        with self.clients_lock:
            targets = list(self.clients)
        for q in targets:
            try:
                q.put_nowait(obj)
            except queue.Full:
                pass

    def snapshot(self):
        cur, cur_lines, cur_cards, _ = sessions.contents()
        with self.lock:
            running = self.proc is not None and self.proc.poll() is None
            resume = None
            if not running and sessions.is_closed():      # ended: start blank, it's in History
                cur_lines, cur_cards = [], []
                r = sessions.resumable()
                if r:
                    resume = {"id": r[0]["id"], "name": r[0].get("name", ""), "started": r[0]["started"], "until": r[1]}
            return {
                "type": "snapshot",
                "running": running,
                "paused": running and self.paused,
                "gate": gate_view(),
                "resumable": resume,
                "sources": list(self.sources),
                "status": dict(self.status),
                "session": self.session,
                "pid": self.pid,
                "partials": dict(self.partials),
                "lines": cur_lines[-300:],
                "log": list(self.log),
                "advisor": dict(advisor_view(), linked=advisor_linked(), auto=advisor_auto()),
                "cards": cur_cards[-60:],
                "lookups": open_lookups(),
                "meeting": dict(MEETING, auto=auto_state()["zoom"], listening_for_it=self.auto, save_chat=not SAVE_CHAT_OFF.exists()),
                "current": cur,
                "names": names.for_session(cur["id"], cur_lines) if cur else {},
                "people": names.people_of(cur["id"]) if cur else [],
                "next_name": self.next_name,
                "brief": brief_state(),
            }

    # -- reading the child

    def _read_events(self, proc):
        for raw in proc.stdout:
            raw = raw.strip()
            if not raw:
                continue
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                continue
            with self.lock:
                kind = ev.get("type")
                if kind == "partial":
                    self.partials[ev.get("speaker", "?")] = ev.get("text", "")
                elif kind == "final":
                    self.lines.append(ev)
                elif kind == "status":
                    name = ev.get("event")
                    if name == "ready":
                        self.status[ev.get("source")] = {"state": "ready",
                                                         "detail": ev.get("detail", "")}
                    elif name == "failed":
                        self.status[ev.get("source")] = {"state": "failed",
                                                         "detail": ev.get("detail", "")}
                    elif name in ("paused", "resumed"):
                        self.paused = name == "paused"
                    elif name == "listening":
                        self.paused = False
                        self.session = ev.get("session")
                        self.pid = ev.get("pid")
                        self.sources = ev.get("sources", [])
            self.broadcast(ev)
            if ev.get("type") == "final" and names.GREET.match(str(ev.get("text", "")).strip()):
                self.broadcast(current_names())          # "Hey Mike": a new guess at who's who
        with self.lock:
            self.partials = {}
            self.pid = None
            self.status = {}
            self.last_stop = time.monotonic()
            expected = self.expect_exit
            self.expect_exit = False
        self.broadcast({"type": "status", "event": "exited",
                        "expected": expected, "code": proc.poll()})

    def _read_log(self, proc):
        for raw in proc.stderr:
            line = raw.rstrip()
            if not line:
                continue
            with self.lock:
                self.log.append(line)
            self.broadcast({"type": "log", "text": line})

    # -- lifecycle

    def set_sources(self, sources):
        wanted = [s for s in ("me", "them") if s in sources]
        with self.lock:
            self._stop()
            self.status = {}
            self.partials = {}
            self.session = None
            self.sources = wanted
            self.paused = False
            if not wanted:
                ended = sessions.load().get("current")
                sessions.close()
                threading.Thread(target=tasks_after_call, args=(ended,), daemon=True).start()
                threading.Thread(target=reindex, daemon=True).start()   # the ended session becomes searchable
                self.broadcast({"type": "status", "event": "stopped"})
                self.broadcast({"type": "status", "event": "ended"})
                self.broadcast(self.snapshot())          # blank page, with Continue for 30 min
                return
            cmd = [str(PYBIN), "-I", str(CAPTURE), "--events"]
            if "me" not in wanted:
                cmd.append("--no-mic")
            if "them" not in wanted:
                cmd.append("--no-system-audio")
            cmd += self.extra
            if gate_hold_at_start():                 # customer or unidentified call: hear nothing until it's cleared
                cmd.append("--paused")
                GATE["held"] = True
            self.status = {s: {"state": "starting", "detail": ""} for s in wanted}
            self.broadcast({"type": "status", "event": "starting",
                            "sources": wanted})
            self.proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, bufsize=1)
            threading.Thread(target=self._read_events, args=(self.proc,),
                             daemon=True).start()
            threading.Thread(target=self._read_log, args=(self.proc,),
                             daemon=True).start()

    def _stop(self):
        proc = self.proc
        self.proc = None
        if proc is None or proc.poll() is not None:
            return
        self.expect_exit = True   # so the page can tell a Stop from a crash
        proc.send_signal(signal.SIGINT)   # let it finish the line in progress
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()

    def stop(self):
        with self.lock:
            self._stop()

    def pause(self, on):
        """Pause or resume transcription without ending the session."""
        with self.lock:
            proc = self.proc
            if proc is None or proc.poll() is not None:
                return False
            proc.send_signal(signal.SIGUSR1 if on else signal.SIGUSR2)
            return True


SUP = None


def open_lookups():
    """Lookups still being answered (not done, dropped, cancelled or stale)."""
    state = {}
    try:
        for raw in LOOKUPS.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(raw)
            except ValueError:
                continue
            if r.get("state") == "looking":
                state[r.get("id")] = r
            else:
                state.pop(r.get("id"), None)
    except OSError:
        return []
    cutoff = time.time() - LOOKUP_TTL
    out = []
    for r in state.values():
        try:
            if datetime.datetime.fromisoformat(r["ts"]).timestamp() >= cutoff:
                out.append(r)
        except (KeyError, ValueError):
            pass
    return out


MEETING = {"on": False, "app": "", "how": "", "since": None, "names_access": None}
SPEAKERS_HELPER = ROOT / "bin" / "zoom-speakers"
ACCESS_HELPER = ROOT / "bin" / "pika-access"
SHOT_HELPER = ROOT / "bin" / "zoom-shot"
SHOTS = ROOT / "advisor-work" / "shots"      # one picture per screen question, deleted once answered


def zoom_shot(aid):
    """Take one picture of Zoom's meeting window for ask `aid`. (ok, error message)"""
    if not SHOT_HELPER.exists():
        return False, "This Mac doesn't have the screen helper yet. Update PIKA."
    SHOTS.mkdir(parents=True, exist_ok=True)
    os.chmod(SHOTS, 0o700)
    now = time.time()
    for old in SHOTS.glob("*.png"):              # never keep a picture longer than an hour
        try:
            if now - old.stat().st_mtime > 3600:
                old.unlink()
        except OSError:
            pass
    try:
        r = subprocess.run([str(SHOT_HELPER), str(SHOTS / f"{aid}.png")], capture_output=True, text=True, timeout=12)
        res = json.loads(r.stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        res = {}
    if res.get("ok") and res.get("hidden"):      # the share is full screen on a desktop that isn't showing
        for p in SHOTS.glob(f"{aid}*.png"):
            p.unlink(missing_ok=True)
        res = {"error": "hidden"}
    if res.get("ok"):
        return True, ""
    return False, {"no-zoom-window": "No Zoom meeting window is open on screen.",
                   "hidden": "The share is full screen on another desktop, and macOS only lets PIKA see a desktop that's showing. "
                             "Switch to Zoom's full-screen view and ask again. To avoid this, in Zoom's settings under Share Screen, "
                             "stop shared screens opening in full screen.",
                   "denied": "PIKA needs Screen Recording permission to see the share. Open Set up PIKA."
                   }.get(res.get("error"), "Couldn't take the picture of Zoom's window.")
BG_APP = Path.home() / "Applications/PIKA.app/Contents/Helpers/PIKA Background.app"
PANES = {"screen": "Privacy_ScreenCapture", "accessibility": "Privacy_Accessibility", "microphone": "Privacy_Microphone",
         "calendars": "Privacy_Calendars"}
_access = {"t": 0.0, "v": None}


def access():
    """PIKA's macOS permissions (asked as PIKA, since the server runs inside it), cached 2 s."""
    if time.monotonic() - _access["t"] < 2 and _access["v"] is not None:
        return _access["v"]
    v = {}
    if ACCESS_HELPER.exists():
        try:
            v = json.loads(subprocess.run([str(ACCESS_HELPER)], capture_output=True, text=True, timeout=10).stdout or "{}")
        except (OSError, ValueError, subprocess.TimeoutExpired):
            v = {}
    v["app"] = BG_APP.exists()                  # the PIKA app is installed (developer runs may not have it)
    _access.update(t=time.monotonic(), v=v)
    return v


def open_setting(what):
    """Open the right Privacy & Security list, with PIKA Background shown in Finder to drag in."""
    if what == "screen" and not access().get("screen"):
        # An entry left by an older, differently signed PIKA can't be matched, and removing
        # it in Settings doesn't always clear it. Clear PIKA's own (not working) entries so
        # the one added next is the one macOS uses. Touches no other app.
        for bid in ("com.percona.pika", "com.percona.pika.background"):
            subprocess.run(["tccutil", "reset", "ScreenCapture", bid], capture_output=True, timeout=10)
    subprocess.Popen(["open", f"x-apple.systempreferences:com.apple.preference.security?{PANES.get(what, 'Privacy')}"])
    # Screen recording is decided for the PIKA app itself; Accessibility for PIKA Background.
    target = BG_APP.parent.parent.parent if what == "screen" else BG_APP
    if what in ("screen", "accessibility") and target.exists():
        subprocess.Popen(["open", "-R", str(target)])


def restart_pika():
    agent = Path.home() / "Library/LaunchAgents/com.percona.pika.plist"
    if not agent.exists():
        return False
    subprocess.Popen(["/bin/sh", "-c", f"sleep 1; launchctl kickstart -k gui/{os.getuid()}/com.percona.pika"],
                     start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True
APP_NAMES = {"zoom": "Zoom meeting", "meet": "Google Meet", "slack": "Slack huddle"}


def auto_state():
    try:
        return {"zoom": bool(json.loads(AUTO.read_text()).get("zoom"))}
    except (OSError, ValueError, AttributeError):
        return {"zoom": False}


def meeting_event(sup):
    with sup.lock:
        mine = sup.auto
    sup.broadcast(dict(MEETING, type="meeting", auto=auto_state()["zoom"], listening_for_it=mine,
                       save_chat=not SAVE_CHAT_OFF.exists()))




def update_tick(sup):
    """Install a downloaded update once nothing is being captured."""
    def idle():
        with sup.lock:
            return not (sup.proc is not None and sup.proc.poll() is None)
    try:
        msg = updater.tick(idle)
    except Exception as e:                      # noqa: BLE001
        msg = f"update check failed: {e}"
    if msg and msg != getattr(update_tick, "last", None):
        print(f"[pika] update: {msg}", file=sys.stderr, flush=True)
    update_tick.last = msg
    v = updater.view()
    if v != getattr(update_tick, "view", None):     # tell the page only when something changed
        update_tick.view = v
        sup.broadcast(dict(v, type="update"))


def keep_updating(sup):
    while True:
        time.sleep(30)
        update_tick(sup)


def current_names():
    cur, lines, _, _ = sessions.contents()
    return {"type": "names", "session": cur["id"] if cur else None,
            "names": names.for_session(cur["id"], lines) if cur else {},
            "people": names.people_of(cur["id"]) if cur else []}


def reindex():
    try:
        import search
        search.update()
    except Exception as e:
        print(f"[pika] search index: {e}", file=sys.stderr, flush=True)


def fresh_session(sup, name=""):
    """Start listening = start a new session, named with what was typed before Start.
    An empty current session (nothing said, no cards) is reused rather than piling
    up empty ones."""
    name = sup.next_name or name                     # a name typed before a call starts wins
    sup.next_name = ""
    cur, lines, cards, _ = sessions.contents()
    if cur and not lines and not cards:
        sessions.restart(cur["id"], name)
    else:
        sessions.new_session(name)
    sup.broadcast(sup.snapshot())


def meeting_started(sup):
    if not auto_state()["zoom"]:
        return
    with sup.lock:
        if sup.proc is not None and sup.proc.poll() is None:
            return                                  # already listening: leave it as the person set it
        fresh_session(sup, APP_NAMES.get(MEETING.get("app"), "Call"))
        sup.set_sources(["me", "them"])
        sup.auto = True
    print(f"[pika] {APP_NAMES.get(MEETING.get('app'), 'call')} started: listening", file=sys.stderr, flush=True)


def meeting_ended(sup):
    with sup.lock:
        if not sup.auto:
            return                                  # only stop what a meeting started
        sup.auto = False
        sup.set_sources([])
    print("[pika] call ended: stopped listening", file=sys.stderr, flush=True)


# ---- which calls PIKA may listen to (see retention.py) ----
# Customer calls are off unless they're approved and switched on; then PIKA listens only while Clari's
# notetaker is on. A call PIKA can't identify stays paused until the person says only colleagues are
# on it. That answer holds for this call only and is noted locally, without names. Nothing undoes the
# block for a customer who opted out of AI.
GATE = {"state": "", "title": "", "why": "", "held": False, "absent_since": None, "choice": None, "since": None,
        "hint": "", "optout": None}
CLARI_GONE_GRACE = 20          # seconds Clari may vanish from the participant list before PIKA pauses
CHOICES = ("customer", "internal")
GATE_CHOICES = ROOT / "gate-choices.jsonl"      # what the person answered, when (no names): their record
GATE_FILE = ROOT / "gate.json"                  # {"listen": bool}: the advisor leaves held calls alone
LISTENING = ("", "ok")


def gate_events(refresh=False, early_min=10):
    """Calendar events under way (or about to start), or [] when the calendar can't say."""
    try:
        cal = calendar() if refresh else CAL
        return retention.events_now(cal.get("events") or [], early_min=early_min) if cal.get("access") == "granted" else []
    except Exception:                                # noqa: BLE001
        return []


def gate_key(events=None):
    """What an answer belongs to: the detected call, or a customer event under way while PIKA was
    started by hand (a call in an app PIKA doesn't detect). None: no call, so nothing to hold."""
    if MEETING.get("on"):
        return MEETING.get("since")
    e = next((e for e in (gate_events(early_min=0) if events is None else events) if retention.external(e)), None)
    return f"event:{e.get('id')}" if e else None


def gate_read(events, hint="", optout=None, cached_only=False):
    """(hint, opted-out event id, event) from the calendar, given what this call was known as so far.
    What a call is known as outlasts its calendar slot: calls run over."""
    cust = next((e for e in events if retention.external(e)), None)
    out = next((e for e in events if retention.opted_out(e, cached_only=cached_only)), None)
    if out:
        optout = out.get("id") or "?"
    elif optout and any(e.get("id") == optout for e in events):
        optout = None                                # still on, and now cleared: the check had failed before
    if cust:
        hint = "customer"
    elif not hint and any(retention.kind_of(e) == "internal" for e in events):
        hint = "internal"
    return hint, optout, cust


def gate_decide(hint, optout, clari, choice, allowed, left=False):
    """(state, why) for the current call. Listening states: "" (colleagues only), "ok" (approved
    customer call with Clari on). Paused: "blocked" (a customer who opted out of AI: nothing undoes it),
    "off" (customer calls are off), "waiting" (Clari not on), "ask" (PIKA can't tell who's on it)."""
    if optout:
        return "blocked", ""
    if clari:
        return ("ok", "") if allowed else ("off", "clari")
    if choice == "internal":
        return "", ""
    if hint == "customer" or choice == "customer":
        if not allowed:
            return "off", ""
        return "waiting", ("no-names" if clari is None else "left" if left else "")
    return ("", "") if hint == "internal" else ("ask", "")


def gate_choice(key):
    """The person's answer for this call, or None (a new call starts with none)."""
    return GATE["choice"] if key and GATE["since"] == key else None


def gate_note(listen):
    """Tell the advisor (another process) whether this call may be looked at."""
    try:
        write_private(GATE_FILE, json.dumps({"listen": bool(listen)}))
    except OSError:
        pass


def gate_hold_at_start():
    """Start capture paused? Runs inside the capture lock: cached calendar and verdicts only."""
    key = gate_key()
    if not key:
        gate_note(True)
        return False
    same = GATE["since"] == key
    hint, out, _ = gate_read(gate_events(), GATE["hint"] if same else "", GATE["optout"] if same else None, cached_only=True)
    state, _ = gate_decide(hint, out, retention.clari_present(names._last_people[0]), gate_choice(key), retention.customers_allowed())
    if state not in LISTENING:
        GATE["held"] = True                           # PIKA's pause, so an answer or Clari can lift it
    gate_note(state in LISTENING)
    return state not in LISTENING


def gate_view():
    import optout_gateway
    o = retention.optout()
    gw = None
    if optout_gateway.enabled():
        st = optout_gateway.STATUS
        gw = {"ok": st["ok"], "error": st["error"], "t": st["t"]}
    st = GATE["state"]
    allowed = retention.customers_allowed()
    choices = {"ask": ["internal", "customer"], "waiting": ["internal"], "off": [] if GATE["why"] == "clari" else ["internal"],
               "": ["customer"] if MEETING.get("on") else []}.get(st, [])
    return {"state": st, "title": GATE["title"], "why": GATE["why"], "choices": choices,
            "days": retention.conf()["customer_days"], "customers": allowed,
            "optout": {"n": len(o["domains"]) if o else 0, "updated": o["updated"] if o else None, "gateway": gw} if (o or gw) else None}


def gate_set(sup, choice):
    """The person answered for this call."""
    key = gate_key()
    if choice not in CHOICES or not key or GATE["state"] == "blocked":
        return False
    GATE.update(choice=choice, since=key)
    append_private(GATE_CHOICES, {"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                                  "session": sessions.load().get("current"), "meeting_since": MEETING.get("since"), "choice": choice})
    gate_tick(sup)
    return True


def gate_tick(sup):
    with sup.lock:
        running = sup.proc is not None and sup.proc.poll() is None
        paused = sup.paused
    key = gate_key(gate_events(refresh=True, early_min=0)) if running else None
    if not key and running and str(GATE["since"] or "").startswith("event:") and GATE.get("live"):
        key = GATE["since"]                          # started by hand on a customer event: still that call when it runs over
    if not key:
        if GATE["state"] or GATE["held"] or GATE.get("live"):
            if GATE["held"] and running and paused:   # no call any more: give the pause back
                sup.pause(False)
            GATE.update(state="", title="", why="", held=False, absent_since=None, live=False)
            gate_note(True)
            sup.broadcast(dict(gate_view(), type="gate"))
        return
    if GATE["since"] != key:                          # a new call: ask afresh, nothing carried over
        GATE.update(choice=None, since=key, state="", why="", absent_since=None, hint="", optout=None)
    # a call already known as internal isn't the customer meeting that's about to start
    early = 0 if GATE["hint"] == "internal" or GATE["choice"] == "internal" else 10
    hint, out, e = gate_read(gate_events(refresh=True, early_min=early), GATE["hint"], GATE["optout"])
    GATE.update(hint=hint, optout=out)
    present = retention.clari_present(names._last_people[0])
    if present and GATE["choice"] is None:
        GATE["choice"] = "customer"                    # Clari is on: a customer call, so if it leaves, PIKA pauses
    allowed = retention.customers_allowed()
    left = False
    if not present and GATE["state"] == "ok" and allowed and not out:   # Clari was on: let the list settle
        GATE["absent_since"] = GATE["absent_since"] or time.monotonic()
        if time.monotonic() - GATE["absent_since"] < CLARI_GONE_GRACE:
            return
        left = True
    elif present:
        GATE["absent_since"] = None
    if not present and GATE["why"] == "left":
        left = True
    state, why = gate_decide(hint, out, present, GATE["choice"], allowed, left)
    cur = sessions.load().get("current")
    if cur and (state in ("ok", "waiting") or present):
        retention.mark_customer(cur)                   # outside guests: the transcript gets the customer period
    if cur and state == "blocked":
        retention.mark_optout(cur)
    if cur and why != "left":
        retention.mark_off(cur, state not in LISTENING)
    if state in LISTENING:
        if paused and GATE["held"]:                    # never undo the person's own pause
            sup.pause(False)
        GATE["held"] = False
    else:
        if not paused:
            sup.pause(True)
        GATE["held"] = True
    title = "" if state == "blocked" else str((e or {}).get("title") or "")[:120]
    if (state, why, title, True) != (GATE["state"], GATE["why"], GATE["title"], GATE.get("live")):
        GATE.update(state=state, why=why, title=title, live=True)
        gate_note(state in LISTENING)
        print(f"[pika] call check: {state or 'internal'}{' (' + why + ')' if why else ''}", file=sys.stderr, flush=True)
        sup.broadcast(dict(gate_view(), type="gate"))


def watch_gate(sup):
    while True:
        time.sleep(2)
        try:
            gate_tick(sup)
        except Exception as e:                       # never let this stop
            print(f"[pika] customer-call check: {e}", file=sys.stderr, flush=True)


def keep_expiring(sup):
    """Delete raw transcripts past their period (customer calls: Clari's; internal: Zoom's, if set).
    Only while nothing is being captured, and holding the capture lock so a Start waits for it."""
    time.sleep(90)
    while True:
        try:
            done = []
            with sup.lock:
                if not (sup.proc is not None and sup.proc.poll() is None):
                    for sid, why in retention.due():
                        retention.purge(sid, why)
                        done.append(sid)
                        print(f"[pika] retention: deleted the transcript of {sid} ({why}); notes kept", file=sys.stderr, flush=True)
            if done:
                reindex()
                try:                                 # deleted text shouldn't linger in the search file's free pages
                    import search
                    import sqlite3
                    c = sqlite3.connect(search.DB); c.execute("VACUUM"); c.close()
                except Exception:                    # noqa: BLE001
                    pass
                archive.sync()
                sup.broadcast({"type": "expired", "sessions": done})
        except Exception as e:                       # never let this stop
            print(f"[pika] retention: {e}", file=sys.stderr, flush=True)
        time.sleep(600)


def watch_meetings(sup):
    """Run meeting-watch and turn its yes/no into auto start and stop."""
    pending = [None]                                 # the auto-stop timer, if one is counting down

    def end_now():
        pending[0] = None
        was_zoom = MEETING.get("app") == "zoom"
        began = sessions.parse(MEETING.get("since") or "")
        MEETING.update(on=False, app="", how="", since=None)
        meeting_ended(sup)
        meeting_event(sup)
        if was_zoom:
            try:
                zoom_after_call()
            except Exception as e:                  # never let this stop the meeting watcher
                print(f"[pika] Zoom transcript request: {e}", file=sys.stderr, flush=True)
            since = began.timestamp() if began else time.time() - 4 * 3600
            threading.Thread(target=chat_after_call, args=(sup, since), daemon=True).start()

    while True:
        if not WATCHER.exists():
            time.sleep(60)
            continue
        try:
            proc = subprocess.Popen([str(WATCHER)], stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=True, bufsize=1)
        except OSError as e:
            print(f"[pika] meeting-watch: {e}", file=sys.stderr, flush=True)
            time.sleep(60)
            continue
        for raw in proc.stdout:
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if ev.get("meeting") or ev.get("zoom"):
                if pending[0]:
                    pending[0].cancel(); pending[0] = None
                if not MEETING["on"]:
                    MEETING.update(on=True, app=ev.get("app", "zoom"), how=ev.get("how", ""),
                                   since=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"))
                    meeting_started(sup)
                    meeting_event(sup)
            elif MEETING["on"] and not pending[0]:
                pending[0] = threading.Timer(MEETING_END_GRACE, end_now)
                pending[0].daemon = True
                pending[0].start()
        proc.wait()
        time.sleep(5)                                # crashed: try again


CHAT_SEEN = collections.OrderedDict()        # chat messages already written (from|time|text)


def chat_time(clock, now):
    """When a chat message was sent: now if Zoom's clock ("5:27 PM") says it just arrived,
    otherwise that minute today (messages already in the panel when it was opened)."""
    m = re.match(r"(\d{1,2}):(\d\d)\W*([AP]M)?", clock or "", re.I)
    if not m:
        return now
    h, mi = int(m.group(1)), int(m.group(2))
    if m.group(3):
        h = h % 12 + (12 if m.group(3).upper() == "PM" else 0)
    local = now.astimezone()
    sent = local.replace(hour=h, minute=mi, second=30, microsecond=0)
    if sent > local + datetime.timedelta(minutes=5):
        sent -= datetime.timedelta(days=1)
    return now if (local - sent).total_seconds() < 120 else sent.astimezone(datetime.timezone.utc)


def record_chat(sup, msgs):
    """Zoom chat messages become lines of the session (speaker "chat"), only while PIKA is
    listening, like speech. A reply carries the start of the message it answers."""
    with sup.lock:
        run, live = sup.session, sup.pid is not None and not sup.paused
    start = sessions.parse(run or "")
    if not live or not start:
        return
    if not CHAT_SEEN:                            # after a restart: what this run already has
        for r in read_jsonl(LINES)[-3000:]:
            if r.get("speaker") == "chat" and r.get("session") == run:
                CHAT_SEEN[r.get("chat_key", "")] = r
    now = datetime.datetime.now(datetime.timezone.utc)
    for m in msgs:
        who, text = " ".join(str(m.get("from", "")).split())[:80], " ".join(str(m.get("text", "")).split())[:2000]
        k = f"{who}|{m.get('time', '')}|{text}"
        if not who or not text or k in CHAT_SEEN:
            continue
        rec = {"t": round(max(0.0, (chat_time(m.get("time"), now) - start).total_seconds()), 1),
               "speaker": "chat", "from": who, "chat": text, "final": True, "session": run, "chat_key": k}
        to = " ".join(str(m.get("reply_to", "")).split())[:80]
        context = ""
        if to:                                   # the thread: the helper matched its first message
            q = " ".join(str(m.get("reply_text", "")).split())
            if not q:                            # else the last thread this person started, or their last message
                prev = next((r for r in reversed(CHAT_SEEN.values()) if r.get("from") == to and not r.get("reply_to")), None) \
                    or next((r for r in reversed(CHAT_SEEN.values()) if r.get("from") == to), None)
                q = prev.get("chat", "") if prev else ""
            rec["reply_to"] = to
            if q:
                rec["reply_text"] = q[:160]
                context = f' (replying to {to}: "{q[:80]}{"…" if len(q) > 80 else ""}")'
            else:
                context = f" (replying to {to})"
        rec["text"] = f"{who}: {text}{context}"
        CHAT_SEEN[k] = rec
        while len(CHAT_SEEN) > 3000:
            CHAT_SEEN.popitem(last=False)
        append_private(LINES, rec)
        sup.broadcast(dict(rec, type="final"))


ZOOM_DOCS = Path.home() / "Documents" / "Zoom"
SAVE_CHAT_OFF = ROOT / "zoom-save-chat.off"      # present: the Zoom helper doesn't press Save chat
ZOOM_CHAT_HEAD = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) From (.+?) to (.+?):\s*$")


def parse_zoom_chat(path):
    """Zoom's saved chat: "2026-12-09 17:27:24 From Ana to Everyone:" then the message, tab-indented."""
    out, cur = [], None
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = ZOOM_CHAT_HEAD.match(raw)
        if m:
            try:
                when = datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").astimezone()   # Mac local time
            except ValueError:
                cur = None
                continue
            cur = {"when": when, "from": " ".join(m.group(2).split())[:80], "to": m.group(3).strip(), "text": []}
            out.append(cur)
        elif cur is not None and raw.strip():
            cur["text"].append(raw.strip())
    for c in out:
        c["text"] = " ".join(" ".join(c["text"]).split())[:2000]
    return [c for c in out if c["text"]]


def import_zoom_chat(since, sup=None, files=None, dry=False):
    """After a Zoom call: add the chat messages from Zoom's saved chat file that the live reader missed
    (sent before the chat panel was opened, or scrolled past), each at its exact time, in the capture
    run that was listening then. Only messages to Everyone; never direct messages. Returns how many."""
    if files is None:
        files = [f for f in ZOOM_DOCS.glob("*/meeting_saved*chat*.txt") if f.stat().st_mtime >= since]
    all_lines = read_jsonl(LINES)
    norm = lambda t: " ".join(str(t).split()).lower()
    have = {(r.get("from"), norm(r.get("chat", ""))) for r in all_lines if r.get("speaker") == "chat"}
    runs = {}                                   # capture run -> (start, last line time)
    for r in all_lines:
        run, t = r.get("session"), sessions.line_time(r)
        if run and t:
            a, b = runs.get(run, (sessions.parse(run), t))
            runs[run] = (a, max(b, t))
    added = []
    for f in files:
        for c in parse_zoom_chat(f):
            if not c["to"].lower().startswith("everyone") or (c["from"], norm(c["text"])) in have:
                continue
            when = c["when"].astimezone(datetime.timezone.utc)
            fits = [(a, run) for run, (a, b) in runs.items() if a and a <= when <= b + datetime.timedelta(minutes=2)]
            if not fits:
                continue                          # PIKA wasn't listening then
            start, run = max(fits)
            rec = {"t": round((when - start).total_seconds(), 1), "speaker": "chat", "from": c["from"], "chat": c["text"],
                   "final": True, "session": run, "chat_key": f"{c['from']}|file|{c['text']}", "source": "zoom-file",
                   "text": f"{c['from']}: {c['text']}"}
            have.add((c["from"], norm(c["text"])))
            added.append(rec)
    if not dry:
        for rec in added:
            append_private(LINES, rec)
        if added and sup is not None:
            sup.broadcast(sup.snapshot())         # the page redraws the session with them in place
    return added


def chat_after_call(sup, since):
    """Zoom writes its chat file as the meeting ends, if Auto saving chats is on. Wait a few minutes for it."""
    for _ in range(30):
        time.sleep(10)
        try:
            if any(f.stat().st_mtime >= since for f in ZOOM_DOCS.glob("*/meeting_saved*chat*.txt")):
                time.sleep(5)                    # let Zoom finish writing
                n = len(import_zoom_chat(since, sup))
                print(f"[pika] Zoom chat file: added {n} messages the live reader missed", file=sys.stderr, flush=True)
                return
        except Exception as e:
            print(f"[pika] Zoom chat file: {e}", file=sys.stderr, flush=True)
            return


# ---- briefs before meetings: the Mac's Calendar (free, no Claude), then a brief only if the user asks ----
CAL_HELPER = ROOT / "bin" / "pika-calendar"
CAL_APP = ROOT / "PIKA Calendar.app"


def cal_run(args, timeout=20):
    """Run the calendar reader as PIKA Calendar.app (so macOS knows it, and can ask), or the plain
    helper on a Mac without the app. Returns its JSON answer."""
    if CAL_APP.exists():
        out = ROOT / "advisor-work" / f"cal-{secrets.token_hex(4)}.json"
        out.parent.mkdir(mode=0o700, exist_ok=True)
        try:
            subprocess.run(["open", "-n", "-g", "-W", "-a", str(CAL_APP), "--args", *args, "--out", str(out)],
                           capture_output=True, timeout=timeout)
            return json.loads(out.read_text() or "{}")
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return {}
        finally:
            out.unlink(missing_ok=True)
    if not CAL_HELPER.exists():
        return {"access": "missing"}
    try:
        return json.loads(subprocess.run([str(CAL_HELPER), *args], capture_output=True, text=True, timeout=timeout).stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}
BRIEF_OFF = ROOT / "brief-offers.off"            # present: don't offer briefs before meetings
BRIEF_MODEL = ROOT / "brief-model.txt"           # which Claude writes briefs (default Opus: one careful run per meeting)


def brief_model(set_to=None):
    if set_to in ("haiku", "sonnet", "opus"):
        BRIEF_MODEL.write_text(set_to + "\n")
    try:
        m = BRIEF_MODEL.read_text().strip()
    except OSError:
        m = ""
    return m if m in ("haiku", "sonnet", "opus") else "opus"
BRIEFS_SEEN = ROOT / "briefs-offered.json"       # event ids already offered (or briefed), so each is offered once
CAL = {"access": None, "events": [], "google": None, "t": 0.0}
OFFER = {"event": None}                          # the brief currently offered on the page
OFFER_LEAD = 6 * 60                              # offer this long before the start ...
OFFER_LATE = 3 * 60                              # ... until this long after it


def calendar(refresh=False):
    """Next meetings from the Mac's Calendar: {"access", "events"}; read at most every 2 minutes."""
    if not CAL_HELPER.exists() and not CAL_APP.exists():
        return {"access": "missing", "events": []}
    if refresh or time.monotonic() - CAL["t"] > 120:
        v = cal_run(["next", "30"])
        if v:
            CAL.update(access=v.get("access"), events=v.get("events") or [], google=v.get("google"))
        CAL["t"] = time.monotonic()
    return {"access": CAL["access"], "events": CAL["events"]}


def is_meeting(e):
    """Worth a brief: a video link, or someone besides you invited."""
    return bool(e.get("video")) or any(not p.get("me") for p in e.get("attendees") or [])


def next_meeting():
    now = datetime.datetime.now(datetime.timezone.utc)
    for e in calendar()["events"]:
        st = sessions.parse(e.get("start"))
        if st and st > now - datetime.timedelta(seconds=OFFER_LATE) and is_meeting(e):
            return e
    return None


def _seen():
    try:
        return set(json.loads(BRIEFS_SEEN.read_text()))
    except (OSError, ValueError):
        return set()


def _mark_seen(eid):
    seen = _seen() | {eid}
    write_private(BRIEFS_SEEN, json.dumps(sorted(seen)[-300:]))


def brief_state():
    return {"offers": not BRIEF_OFF.exists(), "access": CAL["access"] or (calendar()["access"]), "google": CAL["google"],
            "offer": OFFER["event"] and {k: OFFER["event"].get(k) for k in ("id", "title", "start", "video")},
            "model": brief_model()}


def upcoming():
    """The rest of today's meetings (or tomorrow's, once today's are over) for the home page's Up next list."""
    cal = calendar()
    now = datetime.datetime.now(datetime.timezone.utc)
    briefed = {(q.get("event") or {}).get("id"): q.get("id") for q in sessions.read_jsonl(ASKS) if q.get("kind") == "brief"}
    ready = {c.get("ask") for c in sessions.read_jsonl(CARDS_FILE) if c.get("kind") == "brief" and c.get("ask")}
    rows = []
    for e in cal["events"]:
        st, en = sessions.parse(e.get("start")), sessions.parse(e.get("end"))
        if not st or (en and en <= now) or not is_meeting(e):   # meetings only, not personal blocks
            continue
        others = [p for p in e.get("attendees") or [] if not p.get("me")]
        def first(p):                                # "Ana López" -> Ana; "ana.lopez@x.com" -> Ana
            n = (p.get("name") or "").strip()
            if not n or "@" in n:
                n = (n or p.get("email") or "").split("@")[0].replace("_", ".").split(".")[0]
            return n.split(" ")[0][:1].upper() + n.split(" ")[0][1:]
        names = [first(p) for p in others]
        video = str(e.get("video") or "")
        rows.append({"id": e.get("id"), "title": e.get("title") or "(no title)", "start": e.get("start"), "end": e.get("end"),
                     "day": st.astimezone().date().isoformat(), "now": st <= now,
                     "video": video if video.startswith("https://") else "",
                     "people": [n for n in names if n][:3], "more": max(0, len(others) - 3),
                     "meeting": is_meeting(e), "briefed": e.get("id") in briefed,
                     "ask": briefed.get(e.get("id")), "ready": briefed.get(e.get("id")) in ready})
    today = datetime.date.today().isoformat()
    left = [r for r in rows if r["day"] == today]
    if left:
        return {"access": cal["access"], "when": "today", "events": left[:12]}
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    return {"access": cal["access"], "when": "tomorrow", "events": [r for r in rows if r["day"] == tomorrow][:12]}


def watch_calendar(sup):
    """Every 30 s: a meeting starts in a few minutes and hasn't been offered: offer a brief."""
    while True:
        try:
            if not BRIEF_OFF.exists() and calendar()["access"] == "granted":
                now = datetime.datetime.now(datetime.timezone.utc)
                cur = OFFER["event"]
                if cur and (sessions.parse(cur["start"]) or now) < now - datetime.timedelta(seconds=OFFER_LATE):
                    OFFER["event"] = None                  # too late now
                    sup.broadcast({"type": "brief", **brief_state()})
                seen = _seen()
                for e in calendar()["events"]:
                    st = sessions.parse(e.get("start"))
                    if (st and -OFFER_LATE <= (st - now).total_seconds() <= OFFER_LEAD
                            and is_meeting(e) and e["id"] not in seen and not retention.off_limits(e)):
                        _mark_seen(e["id"])
                        OFFER["event"] = e
                        sup.broadcast({"type": "brief", **brief_state(), "new": True})
                        print("[pika] offered a brief for a meeting starting soon", file=sys.stderr, flush=True)
                        break
        except Exception as e:                        # never let this stop
            print(f"[pika] calendar: {e}", file=sys.stderr, flush=True)
        time.sleep(30)


def request_brief(e):
    """The user said yes: ask Claude for a brief on this calendar event."""
    ev = {"id": str(e.get("id", ""))[:200], "title": str(e.get("title", ""))[:200], "start": e.get("start"),
          "end": e.get("end"), "organizer": str(e.get("organizer", ""))[:200],
          "attendees": [{"name": str(p.get("name", ""))[:80], "email": str(p.get("email", ""))[:120], "me": bool(p.get("me"))}
                        for p in (e.get("attendees") or [])[:60]]}
    ask = {"id": secrets.token_hex(3), "kind": "brief", "text": "Brief: " + (ev["title"] or "next meeting"),
           "event": ev, "model": brief_model(), "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    append_private(ASKS, ask)
    if OFFER["event"] and OFFER["event"].get("id") == ev["id"]:
        OFFER["event"] = None
    _mark_seen(ev["id"])
    SUP.broadcast({"type": "brief", **brief_state()})
    SUP.broadcast(dict(ask, type="ask", linked=advisor_linked()))
    return ask


def watch_speakers(sup):
    """Zoom's unmuted participants, for naming call voices on big calls (names.from_unmuted).
    Needs Accessibility; without it the page offers to set it up."""
    last_push = [0.0]
    while True:
        if not SPEAKERS_HELPER.exists():
            time.sleep(60)
            continue
        try:
            proc = subprocess.Popen([str(SPEAKERS_HELPER)], stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=True, bufsize=1)
        except OSError as e:
            print(f"[pika] zoom-speakers: {e}", file=sys.stderr, flush=True)
            time.sleep(60)
            continue
        for raw in proc.stdout:
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if "chat_saved" in ev:
                print(f"[pika] Zoom Save chat: {json.dumps(ev['chat_saved'])[:200]}", file=sys.stderr, flush=True)
            if "chat" in ev:
                try:
                    record_chat(sup, ev["chat"] or [])
                except Exception as e:           # never let chat take the names reader down
                    print(f"[pika] chat: {e}", file=sys.stderr, flush=True)
                continue
            if "trusted" in ev:
                if MEETING.get("names_access") is not False:
                    MEETING["names_access"] = False
                    meeting_event(sup)
                continue
            if MEETING.get("names_access") is not True:
                MEETING["names_access"] = True
                meeting_event(sup)
            names.record_speakers(ev)
            chat_open = ev.get("chat_open") if ev.get("meeting") else None
            if MEETING.get("chat_open") != chat_open:   # the page's hint to open Zoom's chat panel
                MEETING["chat_open"] = chat_open
                meeting_event(sup)
            if ev.get("meeting") and time.monotonic() - last_push[0] > 5:
                last_push[0] = time.monotonic()
                sup.broadcast(current_names())
        proc.wait()
        time.sleep(5)


def keep_archive(sup):
    """Write changed sessions to the archive folder; tell the page about new Zoom transcripts."""
    def zoom_files():
        try:
            return {f.stem: f.stat().st_mtime for f in sessions.ZOOM.glob("*.json")}
        except OSError:
            return {}
    seen, last_sync = zoom_files(), 0.0
    store = ROOT / "sessions.json"
    names = people_seen = None
    while True:
        time.sleep(3)
        try:                                     # a session titled from the calendar or Zoom
            _all = json.loads(store.read_text())["sessions"]
            now_names = {x["id"]: x.get("name", "") for x in _all}
            now_people = {x["id"]: x.get("people") for x in _all}
            if people_seen is not None and now_people != people_seen:
                sup.broadcast(current_names())   # the calendar invite says who's on the call
            people_seen = now_people
        except (OSError, ValueError, KeyError):
            now_names = names
        if names is not None and now_names != names:
            for sid, nm in now_names.items():
                if names.get(sid) != nm:
                    sup.broadcast({"type": "session-renamed", "id": sid, "name": nm})
        names = now_names
        now_files = zoom_files()
        changed = [sid for sid, m in now_files.items() if seen.get(sid) != m]
        seen = now_files
        for sid in changed:
            sup.broadcast({"type": "zoom", "session": sid})
            sup.broadcast(current_names())          # Zoom notes carry names: relabel the voices
        if changed or time.monotonic() - last_sync >= 15:
            last_sync = time.monotonic()
            try:
                archive.sync()
            except Exception as e:                   # never let the archive stop PIKA
                print(f"[pika] archive: {e}", file=sys.stderr, flush=True)


def follow_lookups(sup):
    """Push lookup changes (answering, cancelled, done, dropped) to the page."""
    pos = LOOKUPS.stat().st_size if LOOKUPS.exists() else 0
    buf = ""
    while True:
        time.sleep(0.4)
        try:
            size = LOOKUPS.stat().st_size
        except OSError:
            continue
        if size < pos:
            pos = 0
        if size == pos:
            continue
        with open(LOOKUPS, encoding="utf-8", errors="replace") as f:
            f.seek(pos)
            buf += f.read()
            pos = f.tell()
        *done, buf = buf.split("\n")
        for raw in done:
            try:
                sup.broadcast(dict(json.loads(raw), type="lookup"))
            except json.JSONDecodeError:
                pass


def follow_cards(sup):
    """Push cards to the page as Claude writes them."""
    pos = CARDS.stat().st_size if CARDS.exists() else 0
    buf = ""
    linked = None
    used = None
    while True:
        time.sleep(0.7)
        try:                                   # token use or limits changed: refresh the usage bars
            m = (usage.FILE.stat().st_mtime if usage.FILE.exists() else 0,
                 usage.LIMITS.stat().st_mtime if usage.LIMITS.exists() else 0,
                 sessions.load()["current"], int(time.time() // 60))
        except (OSError, KeyError, ValueError):
            m = None
        if m != used:
            used = m
            sup.broadcast({"type": "usage", **usage.summary(), "limits": usage.limits_summary()})
        try:
            size = CARDS.stat().st_size
            if size < pos:
                pos = 0
            if size > pos:
                with open(CARDS, encoding="utf-8", errors="replace") as f:
                    f.seek(pos)
                    buf += f.read()
                    pos = f.tell()
                *done, buf = buf.split("\n")
                for raw in done:
                    try:
                        sup.broadcast(dict(json.loads(raw), type="card"))
                    except json.JSONDecodeError:
                        pass
        except OSError:
            pass
        now_linked = (advisor_linked(), json.dumps(advisor_auto(), sort_keys=True))
        if now_linked != linked:
            linked = now_linked
            sup.broadcast(dict(advisor_view(), type="advisor", linked=linked[0], auto=advisor_auto()))


class Handler(BaseHTTPRequestHandler):
    server_version = "pika"

    def log_message(self, *a):
        pass

    # -- guards

    def _host_ok(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        if host not in ALLOWED_HOSTS:
            self._send(403, b"bad host", "text/plain")
            return False
        return True

    def _cookie_token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE:
                return v
        return ""

    def _authorised(self, q):
        if not self._host_ok():
            return False
        tok = self._cookie_token() or (q.get("t") or [""])[0]
        if not secrets.compare_digest(tok, TOKEN):
            if self.command == "GET" and "text/html" in (self.headers.get("Accept") or ""):
                self._send(403, SIGNIN_PAGE, "text/html; charset=utf-8")
                return False
            self._send(403, b"Not signed in. Open the link printed by server.py once; "
                            b"after that this address works on its own.\n", "text/plain")
            return False
        return True

    def _send(self, code, body, ctype, extra=()):
        self.send_response(code)
        for k, v in extra:
            self.send_header(k, v)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    # -- routes

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        # Brand stylesheets, fonts and logo artwork carry no secrets, and the
        # browser sends no token on sub-resource requests (nor does the CSS
        # @import chain). They are still loopback-only.
        if u.path.startswith("/ui/"):
            if not self._host_ok():
                return
            return self._static(u.path[4:])
        # The service worker has to be served from the root to control "/".
        # It holds no secrets: it only shows an offline page when PIKA is not running.
        if u.path.startswith("/pair/"):
            if not self._host_ok():
                return
            return self._pair_status(u.path[len("/pair/"):])
        if u.path in ("/sw.js", "/favicon.ico"):
            if not self._host_ok():
                return
            return self._static("sw.js" if u.path == "/sw.js" else "icons/favicon-32.png")
        if not self._authorised(q):
            return
        if "t" in q and u.path in ("/", "/index.html"):
            # swap the URL token for a cookie and a clean, bookmarkable address
            self.send_response(303)
            self.send_header(*self._signin_cookie())
            view = (q.get("view") or [""])[0]       # keep a pop-out a pop-out
            self.send_header("Location", "/?view=" + view if view in ("words", "advice", "brief", "tasks") else "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if u.path in ("/", "/index.html"):
            return self._static("index.html")
        if u.path == "/events":
            return self._sse()
        if u.path == "/transcript":
            sess, md = sessions.transcript_md((q.get("session") or [None])[0])
            if not sess:
                return self._send(404, b"no such session", "text/plain")
            slug = "".join(c if c.isalnum() else "-" for c in (sess["name"] or "pika").lower()).strip("-")[:40]
            name = f"{slug or 'pika'}-{sess['started'][:10]}.md"
            return self._send(200, md.encode(), "text/markdown; charset=utf-8",
                              [("Content-Disposition", f'attachment; filename="{name}"')]
                              if "download" in q else [])
        if u.path == "/retention":
            return self._send(200, json.dumps(dict(retention.conf(), gate=gate_view())).encode(), "application/json")
        if u.path == "/archive":
            d = archive.folder()
            return self._send(200, json.dumps({"dir": str(d) if d else ""}).encode(), "application/json")
        if u.path == "/version":
            try:
                ver = (ROOT / "VERSION").read_text().strip()
                log = json.loads((ROOT / "CHANGELOG.json").read_text())
            except (OSError, ValueError):
                ver, log = "", []
            return self._send(200, json.dumps({"version": ver, "changelog": log, "update": updater.view()}).encode(),
                              "application/json")
        if u.path == "/search":
            try:
                import search
                res = search.search((q.get("q") or [""])[0], int((q.get("n") or ["12"])[0]))
            except Exception as e:
                return self._send(500, json.dumps({"error": str(e)}).encode(), "application/json")
            return self._send(200, json.dumps({"results": res, "semantic": search.semantic_on()}).encode(),
                              "application/json")
        if u.path == "/vocabulary":
            import vocabulary
            return self._send(200, json.dumps({"terms": vocabulary.load()}).encode(), "application/json")
        if u.path == "/setup":
            v = dict(access())
            if CAL_HELPER.exists() or CAL_APP.exists():   # Google Calendar through the Mac's Calendar, for briefs
                c = calendar()
                v["calendar"], v["google"] = c["access"], bool(CAL["google"])
            return self._send(200, json.dumps(v).encode(), "application/json")
        if u.path == "/search/settings":
            import search
            return self._send(200, json.dumps(search.stats()).encode(), "application/json")
        if u.path == "/upcoming":
            return self._send(200, json.dumps(upcoming()).encode(), "application/json")
        if u.path == "/brief/latest":              # the brief window: the newest brief request and its card
            want = (parse_qs(u.query).get("ask") or [""])[0]
            briefs = [q for q in sessions.read_jsonl(ASKS) if q.get("kind") == "brief"]
            ask = next((q for q in reversed(briefs) if want and q.get("id") == want), None) or (briefs[-1] if briefs else None)
            cards = sessions.read_jsonl(CARDS_FILE)
            card = ask and next((c for c in reversed(cards) if c.get("ask") == ask["id"]), None)
            follow = []                                # questions asked about this brief, and their answers
            if ask:
                last = {c.get("ask"): c for c in cards if c.get("ask")}
                for q in sessions.read_jsonl(ASKS):
                    if q.get("thread") == ask["id"]:
                        c = last.get(q["id"])
                        follow.append(dict(c, thread=ask["id"]) if c else
                                      {"kind": "reply", "title": q.get("text", ""), "q": q.get("text", ""), "thread": ask["id"],
                                       "ask": q["id"], "pending": True, "ts": q.get("ts"),
                                       "body": "Claude is working on it."})
            return self._send(200, json.dumps({"ask": ask, "card": card, "follow": follow[-20:]}).encode(), "application/json")
        if u.path == "/calendar/next":             # the next meeting, for "Brief me on my next meeting"
            c = calendar()
            e = next_meeting() if c["access"] == "granted" else None
            return self._send(200, json.dumps({"access": c["access"], "event": e and {k: e.get(k) for k in ("id", "title", "start")}}).encode(),
                              "application/json")
        if u.path == "/tasks":                     # every action item, tagged with its call
            scans = tasks_scans()
            return self._send(200, json.dumps({"tasks": tasks.all_tasks(), "today": tasks.today().isoformat(),
                                               "mode": tasks_mode(), "scans": scans, "trash": tasks.all_tasks(removed=True),
                                               "tidy": tidy_state(),
                                               "scanning": sorted(k for k, v in scans.items() if not v["done"]),
                                               "candidates": scan_candidates()}).encode(), "application/json")
        if u.path == "/sessions":
            # History lists only sessions with something in them. The live one stays,
            # even before its first line, so it can be opened and renamed.
            out = sessions.listing()
            with SUP.lock:
                live = SUP.proc is not None and SUP.proc.poll() is None
            out["sessions"] = [s for s in out["sessions"]
                               if s["lines"] or s["cards"] or s["zoom"] or (s["current"] and live)]
            return self._send(200, json.dumps(out).encode(), "application/json")
        if u.path.startswith("/sessions/"):
            sess, lines, cards, asks = sessions.contents(u.path[len("/sessions/"):])
            if not sess:
                return self._send(404, b"no such session", "text/plain")
            return self._send(200, json.dumps({"session": sess, "lines": lines, "cards": cards,
                                               "asks": asks, "zoom": sessions.zoom_for(sess["id"]),
                                               "zoom_lead": zoom_lead(sess["id"], lines),
                                               "zoom_asked": zoom_asked(sess["id"]),
                                               "names": names.for_session(sess["id"], lines),
                                               "people": names.people_of(sess["id"])}).encode(),
                              "application/json")
        self._send(404, b"not found", "text/plain")

    def do_POST(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/pair":
            # Needs the custom header, so another website cannot start one.
            if not self._host_ok():
                return
            if self.headers.get("X-PIKA") != "1":
                return self._send(403, b"missing header", "text/plain")
            return self._pair_start()
        if not self._authorised(q):
            return
        # A custom header forces a CORS preflight for any cross-origin page,
        # and we never answer preflights - so only our own page can POST.
        if self.headers.get("X-PIKA") != "1":
            return self._send(403, b"missing header", "text/plain")
        n = int(self.headers.get("Content-Length") or 0)
        if n > 20000:
            return self._send(413, b"too large", "text/plain")
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return self._send(400, b"bad json", "text/plain")
        if u.path == "/advisor":
            ch = {}
            if "enabled" in body:
                ch["enabled"] = bool(body["enabled"])
            if body.get("model") in MODELS:
                ch["model"] = body["model"]
            if isinstance(body.get("on"), list):              # this meeting's connectors
                ch["on"] = sorted({str(x) for x in body["on"]
                                   if isinstance(x, str) and re.fullmatch(r"[\w.-]{1,80}", x)})[:60]
                ch["on_session"] = sessions.load()["current"]
                if body.get("save_default"):                  # and every meeting from now on
                    ch["default_on"] = ch["on"]
            advisor_save(**ch)
            out = dict(advisor_view(), type="advisor", linked=advisor_linked(), auto=advisor_auto())
            SUP.broadcast(out)
            return self._send(200, json.dumps(out).encode(), "application/json")
        if u.path == "/ask":
            text = " ".join(str(body.get("text", "")).split())[:1000]
            if not text and body.get("screen"):
                text = "What's on the shared screen? Give the key point, and one thing worth asking about it."
            if not text:
                return self._send(400, b"empty", "text/plain")
            ask = {"id": secrets.token_hex(3), "text": text,
                   "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
            if body.get("model") in ("haiku", "sonnet", "opus"):
                ask["model"] = body["model"]           # chosen for this question (questions about a brief)
            if body.get("scope") == "full":
                ask["scope"] = "full"                  # read the whole meeting, not only recent lines
            parent = str(body.get("parent") or "")[:20]
            if parent:                                 # a follow-up: the thread is named after its first question
                prev = next((q for q in sessions.read_jsonl(ASKS) if q.get("id") == parent), None)
                if prev:
                    ask["thread"] = prev.get("thread") or parent
                    for k in ("scope", "session"):
                        if prev.get(k) and k not in ask and not body.get("session"):
                            ask[k] = prev[k]
            if body.get("screen"):                     # one still picture of Zoom's window, for this question only
                if GATE["state"] not in LISTENING:     # the picture goes to Claude: not of a call PIKA is off for
                    return self._send(409, json.dumps({"error": "PIKA is off for this call, so it won't take a picture of it."}).encode(), "application/json")
                ok, err = zoom_shot(ask["id"])
                if not ok:                         # hidden: the page counts down so the user can switch to the share
                    out = {"error": err, "hidden": err.startswith("The share is full screen on another desktop")}
                    return self._send(409, json.dumps(out).encode(), "application/json")
                ask["shot"] = 1
            past = str(body.get("session") or "")[:40]
            if past:                                   # asked from History, about that session
                data = sessions.load()
                if not sessions.window(data, past)[0]:
                    return self._send(404, b"no such session", "text/plain")
                ask["session"] = past                  # the current one too: answered in its History view
            append_private(ASKS, ask)
            SUP.broadcast(dict(ask, type="ask", linked=advisor_linked()))
            return self._send(200, json.dumps(ask).encode(), "application/json")
        if u.path == "/retention":                 # {"customer_days", "internal_days", "domains"}
            c = retention.set_conf(**{k: body[k] for k in ("customer_days", "internal_days", "domains") if k in body})
            SUP.broadcast(dict(c, type="retention"))
            return self._send(200, json.dumps(c).encode(), "application/json")
        if u.path == "/archive":
            ok, msg = archive.set_folder(body.get("dir", ""))
            if not ok:
                return self._send(400, json.dumps({"error": msg}).encode(), "application/json")
            threading.Thread(target=archive.sync, daemon=True).start()      # write everything now
            SUP.broadcast({"type": "archive", "dir": msg})
            return self._send(200, json.dumps({"dir": msg}).encode(), "application/json")
        if u.path == "/cards/do":
            cid = str(body.get("id", ""))[:20]
            card = next((c for c in sessions.read_jsonl(CARDS_FILE) if c.get("id") == cid and c.get("offer")), None)
            if not card:
                return self._send(404, b"no such offer", "text/plain")
            with DONE_LOCK:
                if cid in DONE_OFFERS:
                    return self._send(409, b"already done", "text/plain")
                DONE_OFFERS.add(cid)
            req = {"id": secrets.token_hex(3), "kind": "do", "card": cid, "text": card["offer"],
                   "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
            append_private(ASKS, req)
            SUP.broadcast(dict(req, type="ask", text="Do: " + card["offer"], linked=advisor_linked()))
            return self._send(200, json.dumps(req).encode(), "application/json")
        if u.path == "/claude/connect":
            return self._send(200, json.dumps(claude_connect()).encode(), "application/json")
        if u.path == "/auto":
            st = auto_state()
            if "zoom" in body:
                st["zoom"] = bool(body["zoom"])
            write_private(AUTO, json.dumps(st))
            if st["zoom"] and MEETING["on"]:
                threading.Thread(target=meeting_started, args=(SUP,), daemon=True).start()
            meeting_event(SUP)
            return self._send(200, json.dumps(st).encode(), "application/json")
        if u.path == "/tasks/set":                 # {"id", "done"?: bool, "due"?: "YYYY-MM-DD" | null}
            kw = {}
            if "done" in body:
                kw["done"] = bool(body["done"])
            if "due" in body:
                kw["due"] = body["due"] or None
            for k in ("title", "notes"):
                if k in body:
                    kw[k] = str(body[k])
            if "deleted" in body:
                kw["deleted"] = bool(body["deleted"])
            if "star" in body:
                kw["star"] = bool(body["star"])
            t = tasks.update(str(body.get("id", ""))[:20], **kw)
            if not t:
                return self._send(404, b"no such task", "text/plain")
            SUP.broadcast({"type": "tasks"})
            return self._send(200, json.dumps(t).encode(), "application/json")
        if u.path == "/tasks/order":               # {"ids": [...]} the order the user dragged them into
            ids = body.get("ids")
            if not isinstance(ids, list):
                return self._send(400, b"ids must be a list", "text/plain")
            n = tasks.reorder(ids, {"star": "srank", "today": "trank"}.get(body.get("list"), "rank"))
            SUP.broadcast({"type": "tasks"})
            return self._send(200, json.dumps({"ok": True, "moved": n}).encode(), "application/json")
        if u.path == "/tasks/add":                 # {"title", "due"?, "notes"?}
            t = tasks.add(body.get("title", ""), body.get("due") or None, body.get("notes", ""))
            if not t:
                return self._send(400, b"empty", "text/plain")
            SUP.broadcast({"type": "tasks"})
            return self._send(200, json.dumps(t).encode(), "application/json")
        if u.path == "/tasks/tidy":                # Claude checks open tasks for ones that look done or not needed
            if tidy_state().get("asked") and not tidy_state().get("done"):
                return self._send(200, json.dumps({"tidy": tidy_state()}).encode(), "application/json")
            now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            write_private(TIDY, json.dumps({"asked": now, "done": None}))
            append_private(ASKS, {"id": secrets.token_hex(3), "kind": "tidy", "ts": now,
                                  "model": body.get("model") if body.get("model") in ("haiku", "sonnet", "opus") else "sonnet"})
            print("[pika] tidying tasks with Claude", file=sys.stderr, flush=True)
            SUP.broadcast({"type": "tasks"})
            return self._send(200, json.dumps({"tidy": tidy_state()}).encode(), "application/json")
        if u.path == "/tasks/suggest":             # {"id", "action": "accept"|"keep"}
            tid = str(body.get("id", ""))[:20]
            t = next((r for r in tasks.all_tasks() if r["id"] == tid), None)
            if not t or not t.get("suggest"):
                return self._send(404, b"no suggestion", "text/plain")
            if body.get("action") == "accept":
                r = tasks.update(tid, done=True) if t["suggest"]["verdict"] == "done" else tasks.update(tid, deleted=True)
            else:
                tasks.keep(tid); r = next((x for x in tasks.all_tasks() if x["id"] == tid), None)
            SUP.broadcast({"type": "tasks"})
            return self._send(200, json.dumps(r or {}).encode(), "application/json")
        if u.path == "/tasks/mode":                # {"mode": "auto"|"manual"|"off"}
            m = tasks_mode(body.get("mode"))
            SUP.broadcast({"type": "tasks"})
            return self._send(200, json.dumps({"mode": m}).encode(), "application/json")
        if u.path == "/tasks/scan":                # {"session": id} one call (again), or {} the recent unscanned calls
            sid = str(body.get("session") or "")[:40]
            if sid:
                if not any(s["id"] == sid for s in sessions.load()["sessions"]):
                    return self._send(404, b"no such call", "text/plain")
                todo = [sid]
            else:
                todo = [c["session"] for c in scan_candidates()]
            busy = {k for k, v in tasks_scans().items() if not v["done"]}
            todo = [t for t in todo if t not in busy]
            for t in todo:
                queue_tasks_scan(t)
            if todo:
                print(f"[pika] reading {len(todo)} call(s) for tasks", file=sys.stderr, flush=True)
            SUP.broadcast({"type": "tasks"})
            return self._send(200, json.dumps({"queued": len(todo)}).encode(), "application/json")
        if u.path == "/brief/model":               # {"model": "haiku|sonnet|opus"}
            m = brief_model(str(body.get("model") or ""))
            SUP.broadcast({"type": "brief", **brief_state()})
            return self._send(200, json.dumps({"model": m}).encode(), "application/json")
        if u.path == "/brief":                     # {"event": id} or {"next": true}, optional "model"
            brief_model(str(body.get("model") or ""))
            eid = str(body.get("event") or "")
            e = (OFFER["event"] if OFFER["event"] and OFFER["event"].get("id") == eid else
                 next((x for x in calendar(refresh=True)["events"] if x.get("id") == eid), None) if eid else next_meeting())
            if not e:
                return self._send(404, json.dumps({"error": "No upcoming meeting found in your calendar."}).encode(), "application/json")
            why = retention.off_limits(e)              # the invite goes to Claude for a brief: not for these
            if why == "customer":
                return self._send(409, json.dumps({"error": "This meeting has guests from outside Percona, so PIKA won't write a brief for it."}).encode(), "application/json")
            if why:
                return self._send(409, json.dumps({"error": "A customer on this meeting opted out of AI, so PIKA won't write a brief for it."}).encode(), "application/json")
            return self._send(200, json.dumps(request_brief(e)).encode(), "application/json")
        if u.path == "/brief/dismiss":
            OFFER["event"] = None
            SUP.broadcast({"type": "brief", **brief_state()})
            return self._send(200, b'{"ok":true}', "application/json")
        if u.path == "/brief/offers":              # {"on": bool}
            if body.get("on"):
                BRIEF_OFF.unlink(missing_ok=True)
            else:
                write_private(BRIEF_OFF, "off\n")
                OFFER["event"] = None
            SUP.broadcast({"type": "brief", **brief_state()})
            return self._send(200, b'{"ok":true}', "application/json")
        if u.path == "/calendar/accounts":         # System Settings > Internet Accounts, to add Google
            subprocess.Popen(["open", "x-apple.systempreferences:com.apple.Internet-Accounts-Settings.extension"])
            return self._send(200, b'{"ok":true}', "application/json")
        if u.path == "/calendar/refresh":
            calendar(refresh=True)
            SUP.broadcast({"type": "brief", **brief_state()})
            return self._send(200, json.dumps(brief_state()).encode(), "application/json")
        if u.path == "/calendar/request":          # shows macOS's Calendars prompt for PIKA, once
            if not CAL_HELPER.exists() and not CAL_APP.exists():
                return self._send(404, b'{"error":"no helper"}', "application/json")
            def ask_mac():
                v = cal_run(["request"], timeout=180)
                print(f"[pika] Calendar access request: {json.dumps(v)[:120]}", file=sys.stderr, flush=True)
                calendar(refresh=True)
                SUP.broadcast({"type": "brief", **brief_state()})
            threading.Thread(target=ask_mac, daemon=True).start()
            return self._send(202, b'{"ok":true}', "application/json")
        if u.path == "/zoom-save-chat":            # {"on": bool}
            if body.get("on"):
                SAVE_CHAT_OFF.unlink(missing_ok=True)
            else:
                write_private(SAVE_CHAT_OFF, "off\n")
            meeting_event(SUP)
            return self._send(200, b'{"ok":true}', "application/json")
        if u.path == "/debug/zoom-save-chat":      # one-off test of ⋯ > Save chat
            if not SPEAKERS_HELPER.exists():
                return self._send(404, b'{"error":"no helper"}', "application/json")
            r = subprocess.run([str(SPEAKERS_HELPER), "--save-chat"], capture_output=True, text=True, timeout=30)
            return self._send(200, json.dumps({"out": r.stdout.strip()}).encode(), "application/json")
        if u.path == "/archive/open":
            d = archive.folder()
            if not d or not d.is_dir():
                return self._send(404, b"no archive folder", "text/plain")
            subprocess.Popen(["/usr/bin/open", str(d)])
            return self._send(200, b'{"ok":true}', "application/json")
        if u.path == "/zoom/request":
            if retention.session_optout(str(body.get("session", ""))):
                return self._send(409, json.dumps({"error": "PIKA was off for this call, so it won't fetch its transcript."}).encode(), "application/json")
            req = zoom_request(str(body.get("session", "")))
            if not req:
                return self._send(404, b"no such session", "text/plain")
            return self._send(200, json.dumps(dict(req, linked=advisor_linked())).encode(), "application/json")
        if u.path == "/lookups/cancel":
            lid = str(body.get("id", ""))[:20]
            if not any(r.get("id") == lid for r in open_lookups()):
                return self._send(404, b"no such lookup", "text/plain")
            append_private(LOOKUPS, {"id": lid, "state": "cancelled",
                                     "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")})
            return self._send(200, b'{"ok":true}', "application/json")
        if u.path == "/sessions/new":
            entry = sessions.new_session(body.get("name", ""))
            SUP.broadcast(SUP.snapshot())               # every open PIKA window starts fresh
            return self._send(200, json.dumps(entry).encode(), "application/json")
        if u.path == "/sessions/next":                  # name for the session Start will open
            SUP.next_name = sessions.clean_name(body.get("name", ""))
            SUP.broadcast({"type": "next-name", "name": SUP.next_name})
            return self._send(200, b'{"ok":true}', "application/json")
        if u.path == "/sessions/delete":
            sid, everything = str(body.get("id", "")), bool(body.get("everything"))
            with SUP.lock:
                live = SUP.proc is not None and SUP.proc.poll() is None
                data = sessions.load()
                if not any(x["id"] == sid for x in data["sessions"]):
                    return self._send(404, b"no such session", "text/plain")
                if live and sid == data["current"]:
                    return self._send(409, json.dumps({"error": "Stop listening before you delete this call."}).encode(), "application/json")
                n = retention.delete_call(sid, everything)
            reindex()
            try:
                import search
                import sqlite3
                c = sqlite3.connect(search.DB); c.execute("VACUUM"); c.close()
            except Exception:                            # noqa: BLE001
                pass
            archive.sync()
            print(f"[pika] deleted call {sid} ({'everything' if everything else 'transcript'})", file=sys.stderr, flush=True)
            SUP.broadcast({"type": "deleted", "session": sid, "everything": everything})
            return self._send(200, json.dumps(dict(n, ok=True)).encode(), "application/json")
        if u.path == "/sessions/rename":
            entry = sessions.rename(str(body.get("id", "")), body.get("name", ""))
            if not entry:
                return self._send(404, b"no such session", "text/plain")
            SUP.broadcast(dict(entry, type="session-renamed"))
            return self._send(200, json.dumps(entry).encode(), "application/json")
        if u.path == "/vocabulary":
            import vocabulary
            terms = []
            for line in str(body.get("text") or "").splitlines()[:500]:
                term, _, alts = line.partition("=")
                if term.strip():
                    terms.append({"term": term.strip(), "sounds_like": [a.strip() for a in alts.split(",") if a.strip()]})
            saved = vocabulary.save(terms)
            return self._send(200, json.dumps({"terms": saved}).encode(), "application/json")
        if u.path == "/debug/zoom-dump":       # one-off: what Zoom's windows show (stays on this Mac)
            if not SPEAKERS_HELPER.exists():
                return self._send(404, b'{"error":"no helper"}', "application/json")
            r = subprocess.run([str(SPEAKERS_HELPER), "--dump", str(ROOT / "zoom-ax.txt")],
                               capture_output=True, text=True, timeout=60)
            return self._send(200, json.dumps({"out": r.stdout.strip()}).encode(), "application/json")
        if u.path == "/setup/open":
            open_setting(str(body.get("what") or ""))
            _access["t"] = 0.0                       # look again on the next check
            return self._send(200, b'{"ok":true}', "application/json")
        if u.path == "/setup/restart":
            return self._send(200 if restart_pika() else 409, b'{}', "application/json")
        if u.path == "/permissions/accessibility":
            open_setting("accessibility")
            return self._send(200, b'{"ok":true}', "application/json")
        if u.path == "/permissions/screen":
            # System audio was refused: macOS shows no prompt for PIKA's background
            # part, so open the right Settings list with that part ready to drag in,
            # and restart PIKA afterwards so it picks the permission up.
            helper = Path.home() / "Applications/PIKA.app/Contents/Helpers/PIKA Background.app"
            if body.get("action") == "restart":
                agent = Path.home() / "Library/LaunchAgents/com.percona.pika.plist"
                if not agent.exists():
                    return self._send(409, b'{"error":"no background service"}', "application/json")
                subprocess.Popen(["/bin/sh", "-c", f"sleep 1; launchctl kickstart -k gui/{os.getuid()}/com.percona.pika"],
                                 start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                subprocess.Popen(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"])
                if helper.exists():
                    subprocess.Popen(["open", "-R", str(helper)])
            return self._send(200, b'{"ok":true}', "application/json")
        if u.path == "/names":
            sid = str(body.get("session") or "")
            if not names.set_name(sid, body.get("key"), body.get("name")):
                return self._send(400, b"bad name", "text/plain")
            n = current_names()
            if n["session"] == sid:
                SUP.broadcast(n)
            ss, ls, _, _ = sessions.contents(sid)
            return self._send(200, json.dumps({"names": names.for_session(sid, ls)}).encode(), "application/json")
        if u.path == "/update":
            # {"auto": bool} sets automatic installs; {"install": true} installs a
            # downloaded update now; {"seen": true} dismisses the "updated" note.
            if "auto" in body:
                updater.set_auto(bool(body.get("auto")))
            if body.get("install") and not updater.request_install():
                return self._send(409, b"no update downloaded", "text/plain")
            if body.get("seen"):
                updater.mark_seen()
            threading.Thread(target=update_tick, args=(SUP,), daemon=True).start()
            return self._send(200, json.dumps(updater.view()).encode(), "application/json")
        if u.path == "/search/settings":
            import search
            search.set_semantic(bool(body.get("semantic")))
            threading.Thread(target=reindex, daemon=True).start()   # build or drop vectors
            return self._send(200, json.dumps(search.stats()).encode(), "application/json")
        if u.path == "/gate":                      # {"choice": "customer" | "internal"}
            if not gate_set(SUP, str(body.get("choice") or "")):
                return self._send(409, json.dumps({"error": "That choice isn't available for this call."}).encode(), "application/json")
            return self._send(200, json.dumps(gate_view()).encode(), "application/json")
        if u.path == "/pause":
            if not body.get("on") and GATE["state"] not in LISTENING:
                msg = ("A customer on this call opted out of AI: PIKA won't transcribe it." if GATE["state"] == "blocked"
                       else "PIKA can't tell who's on this call: say if only Percona people are on it." if GATE["state"] == "ask"
                       else "Customer calls are off in PIKA." if GATE["state"] == "off"
                       else "Customer call: PIKA listens only while Clari's notetaker is on it.")
                return self._send(409, json.dumps({"error": msg}).encode(), "application/json")
            if not SUP.pause(bool(body.get("on"))):
                return self._send(409, b"not listening", "text/plain")
            return self._send(200, b'{"ok": true}', "application/json")
        if u.path != "/control":
            return self._send(404, b"not found", "text/plain")
        sources = body.get("sources") or []
        if not isinstance(sources, list):
            return self._send(400, b"bad sources", "text/plain")
        with SUP.lock:
            idle = SUP.proc is None or SUP.proc.poll() is not None
        if sources and idle:
            if body.get("resume") and sessions.reopen():  # Continue the session that just ended
                SUP.broadcast(SUP.snapshot())            # its lines and cards come back
            else:
                if "name" in body:                      # what the box says as Start is pressed
                    SUP.next_name = sessions.clean_name(body.get("name"))
                fresh_session(SUP)
        SUP.set_sources([str(s) for s in sources])
        with SUP.lock:
            # Started (or restarted) during a Zoom meeting with auto on: it ends with the
            # meeting. A Stop, or listening that began before the meeting, is left alone.
            SUP.auto = bool(sources) and MEETING["on"] and auto_state()["zoom"]
        meeting_event(SUP)
        self._send(200, json.dumps(SUP.snapshot()).encode(), "application/json")

    def _signin_cookie(self):
        return ("Set-Cookie", f"{COOKIE}={TOKEN}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000")

    def _pair_start(self):
        now = time.time()
        with PAIR_LOCK:
            for k in [k for k, v in PAIRS.items() if now - v[0] > PAIR_TTL]:
                del PAIRS[k]
            if any(v[1] == "pending" for v in PAIRS.values()):
                return self._send(429, b"a sign-in is already waiting", "text/plain")
            pid = secrets.token_urlsafe(16)
            PAIRS[pid] = [now, "pending"]
        threading.Thread(target=ask_to_allow, args=(pid,), daemon=True).start()
        self._send(200, json.dumps({"id": pid}).encode(), "application/json")

    def _pair_status(self, pid):
        with PAIR_LOCK:
            v = PAIRS.get(pid)
            if v and time.time() - v[0] > PAIR_TTL:
                del PAIRS[pid]; v = None
            if v and v[1] != "pending":
                del PAIRS[pid]           # one answer per request
        if not v:
            return self._send(404, b"unknown", "text/plain")
        if v[1] == "pending":
            return self._send(202, b"waiting", "text/plain")
        if v[1] == "allowed":
            return self._send(200, b"ok", "text/plain", [self._signin_cookie()])
        return self._send(403, b"not allowed", "text/plain")

    def _static(self, rel):
        base = UI.resolve()
        try:
            target = (base / rel.lstrip("/")).resolve()
            target.relative_to(base)            # no traversal out of ui/
        except (ValueError, OSError):
            return self._send(404, b"not found", "text/plain")
        if not target.is_file():
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self._send(200, target.read_bytes(), ctype)

    def _sse(self):
        q = SUP.subscribe()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        try:
            self._push(SUP.snapshot())
            while True:
                try:
                    self._push(q.get(timeout=15))
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            SUP.unsubscribe(q)

    def _push(self, obj):
        self.wfile.write(b"data: " + json.dumps(obj).encode() + b"\n\n")
        self.wfile.flush()


def main():
    global SUP
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--open", action="store_true",
                    help="only open the one-time sign-in link in the default browser, then exit")
    ap.add_argument("rest", nargs="*", help="extra flags passed to capture.py")
    args = ap.parse_args()
    if args.open:
        # webbrowser on macOS hands the URL to osascript on stdin, not argv,
        # so the token never shows up in the process list.
        webbrowser.open(f"http://{FRIENDLY_HOST}:{args.port}/?t={TOKEN}")
        return

    SUP = Supervisor(args.rest)
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    srv.daemon_threads = True
    threading.Thread(target=follow_cards, args=(SUP,), daemon=True).start()
    threading.Thread(target=follow_lookups, args=(SUP,), daemon=True).start()
    threading.Thread(target=keep_archive, args=(SUP,), daemon=True).start()
    threading.Thread(target=watch_meetings, args=(SUP,), daemon=True).start()
    threading.Thread(target=watch_gate, args=(SUP,), daemon=True).start()
    threading.Thread(target=keep_expiring, args=(SUP,), daemon=True).start()
    threading.Thread(target=watch_speakers, args=(SUP,), daemon=True).start()
    threading.Thread(target=watch_calendar, args=(SUP,), daemon=True).start()
    threading.Thread(target=keep_advisor, daemon=True).start()
    threading.Thread(target=keep_updating, args=(SUP,), daemon=True).start()
    url = f"http://{FRIENDLY_HOST}:{args.port}/?t={TOKEN}"
    print(f"[pika] control page: http://{FRIENDLY_HOST}:{args.port}/", flush=True)
    print(f"[pika] first visit in a browser: {url}", flush=True)
    print("[pika] loopback only.", flush=True)
    if not args.no_open:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    # Install these explicitly. A non-interactive shell starts background
    # children with SIGINT ignored, and Python keeps an inherited SIG_IGN -
    # relying on the default KeyboardInterrupt leaves the server unstoppable.
    def shutdown(*_):
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        srv.serve_forever()
    finally:
        print("[pika] stopping capture...", flush=True)
        SUP.stop()
        srv.server_close()
        print("[pika] stopped.", flush=True)


if __name__ == "__main__":
    main()
