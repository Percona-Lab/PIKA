#!/usr/bin/env python3
"""AI opt-out check through Percona's data catalog gateway (`check_email_domains`).

Before PIKA transcribes a customer call, writes a brief for it or sends anything about it to
Claude, it sends the attendees' email *domains* (never names or addresses) to the gateway and
gets a verdict per domain. Any DENIED domain, `fail_closed`, a timeout, a transport error or a
malformed reply means: don't transcribe, and send nothing about that meeting to Claude.

Off until switched on (`optout_gateway.py on`): the gateway tool must be live first.
Settings live in ~/.pika/optout-gateway.json (0600): {"enabled", "url", "token", "requester"}.
The token is the user's own, minted with `/sherpa catalog-token pika-<name>` in Slack.

Transport: MCP over SSE (2024-11-05). GET <url> opens the event stream, whose first `endpoint`
event names where to POST JSON-RPC; replies arrive on the stream. Standard library only.

    optout_gateway.py                  show status (never prints the token)
    optout_gateway.py token            read a token from stdin and save it
    optout_gateway.py on | off         switch the check on or off
    optout_gateway.py test <domain>... ask the gateway (prints verdict counts only)
"""
import http.client
import json
import os
import queue
import sys
import threading
import time
import urllib.parse
from pathlib import Path

ROOT = Path.home() / ".pika"
CONF = ROOT / "optout-gateway.json"
DEFAULT_URL = "http://10.30.10.25:8411/sse"
INTENT = "transcribe call"
MAX_DOMAINS = 100
TIMEOUT = 8.0                     # seconds for the whole exchange
TTL_OK, TTL_DENIED, TTL_ERROR = 900, 900, 60   # how long a verdict stands before asking again

_CACHE = {}                       # tuple(sorted domains) -> (until, result)
_LOCK = threading.Lock()
STATUS = {"t": 0.0, "ok": None, "error": ""}   # the last exchange, for Settings (no domains in it)


def conf():
    c = {"enabled": False, "url": DEFAULT_URL, "token": "", "requester": ""}
    try:
        c.update({k: v for k, v in json.loads(CONF.read_text()).items() if k in c})
    except (OSError, ValueError):
        pass
    return c


def save(**ch):
    c = conf()
    c.update({k: v for k, v in ch.items() if k in c})
    fd = os.open(CONF, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(c, indent=1))
    return c


def enabled():
    c = conf()
    return bool(c["enabled"])


class GatewayError(Exception):
    pass


def _sse_call(url, token, tool, args, timeout=None):
    """One MCP session: initialize, call `tool`, return its result. Raises GatewayError."""
    timeout = timeout or TIMEOUT
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise GatewayError("bad gateway url")
    Conn = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    deadline = time.monotonic() + timeout
    left = lambda: max(0.1, deadline - time.monotonic())
    auth = {"Authorization": f"Bearer {token}"}
    stream = Conn(u.hostname, u.port, timeout=left())
    events = queue.Queue()
    try:
        stream.request("GET", u.path or "/", headers=dict(auth, Accept="text/event-stream"))
        resp = stream.getresponse()
        if resp.status != 200:
            raise GatewayError(f"gateway answered {resp.status}")

        def read():
            ev, data = "message", []
            try:
                while True:
                    raw = resp.readline()
                    if not raw:
                        break
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if not line:
                        if data:
                            events.put((ev, "\n".join(data)))
                        ev, data = "message", []
                    elif line.startswith("event:"):
                        ev = line[6:].strip()
                    elif line.startswith("data:"):
                        data.append(line[5:].lstrip())
            except (OSError, http.client.HTTPException):
                pass
            events.put(("eof", ""))
        threading.Thread(target=read, daemon=True).start()

        def next_event():
            try:
                return events.get(timeout=left())
            except queue.Empty:
                raise GatewayError("gateway timed out") from None

        ev, data = next_event()
        while ev != "endpoint":
            if ev == "eof":
                raise GatewayError("gateway closed the stream")
            ev, data = next_event()
        post_url = urllib.parse.urljoin(url, data.strip())
        p = urllib.parse.urlsplit(post_url)
        if p.hostname != u.hostname:                       # never send the token elsewhere
            raise GatewayError("gateway endpoint on another host")
        target = p.path + (("?" + p.query) if p.query else "")

        def post(msg):
            c = Conn(p.hostname, p.port, timeout=left())
            try:
                c.request("POST", target, body=json.dumps(msg).encode(),
                          headers=dict(auth, **{"Content-Type": "application/json"}))
                r = c.getresponse(); r.read()
                if r.status >= 300:
                    raise GatewayError(f"gateway answered {r.status}")
            finally:
                c.close()

        def reply(mid):
            while True:
                ev, data = next_event()
                if ev == "eof":
                    raise GatewayError("gateway closed the stream")
                if ev != "message":
                    continue
                try:
                    m = json.loads(data)
                except ValueError:
                    continue
                if m.get("id") == mid:
                    if "error" in m:
                        raise GatewayError("gateway error: " + str((m["error"] or {}).get("message", ""))[:120])
                    return m.get("result") or {}

        post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "pika", "version": "1"}}})
        reply(1)
        post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        post({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": args}})
        return reply(2)
    except (OSError, http.client.HTTPException) as e:
        raise GatewayError(f"gateway unreachable ({type(e).__name__})") from None
    finally:
        stream.close()


def _parse(result, domains):
    """The tool's JSON answer -> True (all allowed) / False (denied). Anything odd raises."""
    if result.get("isError"):
        raise GatewayError("gateway tool error")
    text = "".join(c.get("text", "") for c in result.get("content") or [] if c.get("type") == "text")
    try:
        v = json.loads(text)
    except ValueError:
        raise GatewayError("gateway reply was not JSON") from None
    if not isinstance(v, dict) or not isinstance(v.get("verdicts"), dict) or "fail_closed" not in v:
        raise GatewayError("gateway reply missing fields")
    if v.get("fail_closed"):
        return False
    verdicts = {str(k).lower(): str(x).upper() for k, x in v["verdicts"].items()}
    if any(verdicts.get(d) != "ALLOWED" for d in domains):   # a domain it didn't answer for is not allowed
        return False
    return bool(v.get("all_allowed")) and not v.get("denied")


def check(domains, requester="", cached_only=False):
    """{"blocked": bool, "error": str} for a call with these attendee domains.
    cached_only: answer from the cache, or blocked if there's no verdict yet (no network)."""
    ds = sorted({str(d).strip().lower().rsplit("@", 1)[-1] for d in domains if d and str(d).strip()})
    if not ds:
        return {"blocked": False, "error": ""}
    if len(ds) > MAX_DOMAINS:
        return {"blocked": True, "error": "too many attendee domains to check"}
    key, now = tuple(ds), time.monotonic()
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and hit[0] > now:
            return hit[1]
    if cached_only:
        return {"blocked": True, "error": "not checked yet"}
    c = conf()
    try:
        if not c["token"]:
            raise GatewayError("no gateway token: run /sherpa catalog-token pika-<name> in Slack")
        ok = _parse(_sse_call(c["url"], c["token"], "check_email_domains",
                              {"domains": ds, "requester": requester or c["requester"], "intent": INTENT}), ds)
        res, ttl = {"blocked": not ok, "error": ""}, (TTL_OK if ok else TTL_DENIED)
        STATUS.update(t=time.time(), ok=True, error="")
    except GatewayError as e:
        res, ttl = {"blocked": True, "error": str(e)}, TTL_ERROR
        STATUS.update(t=time.time(), ok=False, error=str(e))
    with _LOCK:
        _CACHE[key] = (time.monotonic() + ttl, res)
    return res


def main(argv):
    c = conf()
    if not argv:
        print(f"AI opt-out gateway: {'on' if c['enabled'] else 'off'}; url {c['url']}; "
              f"token {'set' if c['token'] else 'not set'}; requester {c['requester'] or '(from the calendar)'}")
    elif argv[0] == "token":
        t = sys.stdin.readline().strip()
        if not t:
            sys.exit("no token read from stdin")
        save(token=t)
        print("token saved to", CONF)
    elif argv[0] in ("on", "off"):
        save(enabled=argv[0] == "on")
        print("AI opt-out gateway check:", argv[0])
    elif argv[0] == "url" and len(argv) > 1:
        save(url=argv[1]); print("url saved")
    elif argv[0] == "requester" and len(argv) > 1:
        save(requester=argv[1]); print("requester saved")
    elif argv[0] == "test" and len(argv) > 1:
        r = check(argv[1:])
        print("blocked" if r["blocked"] else "allowed", f"({r['error']})" if r["error"] else "")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
