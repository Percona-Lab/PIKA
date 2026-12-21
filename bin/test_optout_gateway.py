#!/usr/bin/env python3
"""Unit tests for optout_gateway.py against a mock MCP-over-SSE gateway (fake data only).

    ~/.pika/venv/bin/python -I ~/.pika/bin/test_optout_gateway.py
"""
import json
import os
import queue
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOME = tempfile.mkdtemp()
os.environ["HOME"] = HOME                      # keep tests away from the real ~/.pika
(Path(HOME) / ".pika").mkdir()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import optout_gateway as gw  # noqa: E402

TOKEN = "test-token"


class Gateway:
    """mode: allow | deny | fail_closed | unknown_tool | slow | malformed | partial | offhost | 401"""

    def __init__(self):
        self.mode, self.calls, self.auth = "allow", [], []
        self.streams = {}
        g = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                g.auth.append(self.headers.get("Authorization"))
                if g.mode == "401" or self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    self.send_response(401); self.end_headers(); return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream"); self.end_headers()
                sid, q = str(len(g.streams) + 1), queue.Queue()
                g.streams[sid] = q
                where = "http://elsewhere.invalid/messages/?session_id=" + sid if g.mode == "offhost" else "/messages/?session_id=" + sid
                self.wfile.write(f"event: endpoint\ndata: {where}\n\n".encode()); self.wfile.flush()
                while True:
                    try:
                        m = q.get(timeout=5)
                    except queue.Empty:
                        return
                    if m is None:
                        return
                    self.wfile.write(f"event: message\ndata: {json.dumps(m)}\n\n".encode()); self.wfile.flush()

            def do_POST(self):
                sid = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("session_id", [""])[0]
                msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(202); self.end_headers()
                q = g.streams.get(sid)
                if q is None or "id" not in msg:
                    return
                if msg["method"] == "initialize":
                    q.put({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": "2024-11-05", "capabilities": {}}})
                    return
                g.calls.append(msg["params"])
                if g.mode == "slow":
                    return                                       # never answers
                if g.mode == "unknown_tool":
                    q.put({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32602, "message": "Unknown tool: check_email_domains"}})
                    return
                ds = msg["params"]["arguments"]["domains"]
                if g.mode == "malformed":
                    text = "not json"
                else:
                    v = {d: ("DENIED" if (g.mode == "deny" and d.endswith("optedout.example")) or g.mode == "fail_closed" else "ALLOWED") for d in ds}
                    if g.mode == "partial":
                        v.pop(ds[-1])
                    denied = [d for d, x in v.items() if x == "DENIED"]
                    text = json.dumps({"verdicts": v, "denied": denied, "all_allowed": not denied, "fail_closed": g.mode == "fail_closed"})
                q.put({"jsonrpc": "2.0", "id": msg["id"], "result": {"content": [{"type": "text", "text": text}]}})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/sse"


G = Gateway()


class T(unittest.TestCase):
    def setUp(self):
        gw._CACHE.clear()
        G.mode, G.calls = "allow", []
        gw.save(enabled=True, url=G.url, token=TOKEN, requester="")

    def check(self, *ds, **kw):
        return gw.check(list(ds), "me@percona.com", **kw)

    def test_allowed(self):
        r = self.check("acme.example")
        self.assertEqual(r, {"blocked": False, "error": ""})

    def test_denied(self):
        G.mode = "deny"
        self.assertTrue(self.check("acme.example", "eu.optedout.example")["blocked"])

    def test_fail_closed(self):
        G.mode = "fail_closed"
        self.assertTrue(self.check("acme.example")["blocked"])

    def test_unknown_tool_today(self):
        G.mode = "unknown_tool"
        r = self.check("acme.example")
        self.assertTrue(r["blocked"]); self.assertIn("Unknown tool", r["error"])

    def test_timeout(self):
        G.mode = "slow"
        old = gw.TIMEOUT; gw.TIMEOUT = 1.5
        try:
            t0 = time.monotonic()
            r = gw.check(["acme.example"], "me@percona.com")
            self.assertTrue(r["blocked"]); self.assertLess(time.monotonic() - t0, 4)
        finally:
            gw.TIMEOUT = old

    def test_bad_token(self):
        gw.save(token="wrong")
        r = self.check("acme.example")
        self.assertTrue(r["blocked"]); self.assertIn("401", r["error"])

    def test_no_token(self):
        gw.save(token="")
        self.assertTrue(self.check("acme.example")["blocked"])

    def test_unreachable(self):
        gw.save(url="http://127.0.0.1:9/sse")
        self.assertTrue(self.check("acme.example")["blocked"])

    def test_malformed(self):
        G.mode = "malformed"
        self.assertTrue(self.check("acme.example")["blocked"])

    def test_missing_verdict(self):
        G.mode = "partial"
        self.assertTrue(self.check("a.example", "b.example")["blocked"])

    def test_token_never_sent_offhost(self):
        G.mode = "offhost"
        r = self.check("acme.example")
        self.assertTrue(r["blocked"]); self.assertIn("another host", r["error"])

    def test_too_many_domains(self):
        r = self.check(*[f"d{i}.example" for i in range(101)])
        self.assertTrue(r["blocked"]); self.assertEqual(G.calls, [])

    def test_sends_domains_only(self):
        self.check("Jane@Acme.Example", "acme.example", "bob@beta.example")
        args = G.calls[-1]["arguments"]
        self.assertEqual(G.calls[-1]["name"], "check_email_domains")
        self.assertEqual(sorted(args), ["domains", "intent", "requester"])
        self.assertEqual(args["domains"], ["acme.example", "beta.example"])
        self.assertEqual(args["intent"], "transcribe call"); self.assertEqual(args["requester"], "me@percona.com")
        self.assertEqual(G.auth[-1], f"Bearer {TOKEN}")

    def test_cache(self):
        self.check("acme.example"); self.check("acme.example")
        self.assertEqual(len(G.calls), 1)

    def test_cached_only_without_verdict_blocks(self):
        r = self.check("new.example", cached_only=True)
        self.assertTrue(r["blocked"]); self.assertEqual(G.calls, [])

    def test_no_external_domains(self):
        self.assertFalse(gw.check([], "me@percona.com")["blocked"])

    def test_switch_off_means_no_calls(self):
        gw.save(enabled=False)
        import retention
        e = {"attendees": [{"email": "me@percona.com", "me": True}, {"email": "x@acme.example"}]}
        self.assertFalse(retention.opted_out(e, ds=[])); self.assertEqual(G.calls, [])

    def test_retention_uses_gateway_and_fails_closed(self):
        import retention
        e = {"attendees": [{"email": "me@percona.com", "me": True}, {"email": "x@eu.optedout.example"}]}
        G.mode = "deny"; self.assertTrue(retention.opted_out(e, ds=[]))
        gw._CACHE.clear(); G.mode = "unknown_tool"; self.assertTrue(retention.opted_out(e, ds=[]))
        internal = {"attendees": [{"email": "me@percona.com", "me": True}, {"email": "a@percona.com"}]}
        gw._CACHE.clear(); G.calls = []
        self.assertFalse(retention.opted_out(internal, ds=[])); self.assertEqual(G.calls, [])

    def test_config_private(self):
        self.assertEqual(oct(os.stat(gw.CONF).st_mode & 0o777), "0o600")


if __name__ == "__main__":
    unittest.main(verbosity=1)
