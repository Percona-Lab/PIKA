#!/usr/bin/env python3
"""Unit tests for which calls PIKA listens to and which Claude accounts it uses (fake data only).

    ~/.pika/venv/bin/python -I ~/.pika/bin/test_calls.py
"""
import datetime
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

HOME = tempfile.mkdtemp()
os.environ["HOME"] = HOME                      # keep tests away from the real ~/.pika
(Path(HOME) / ".pika").mkdir()
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.argv = sys.argv[:1]
import claude_account  # noqa: E402
import names  # noqa: E402
import retention  # noqa: E402
import server  # noqa: E402
import sessions  # noqa: E402

assert str(server.ROOT).startswith(HOME)
ME, COL, CUST = {"email": "me@percona.com", "me": True}, {"email": "a@percona.com"}, {"email": "x@acme.example"}


def ev(eid, people, start=-5, end=30, title="T"):
    now = datetime.datetime.now(datetime.timezone.utc)
    t = lambda m: (now + datetime.timedelta(minutes=m)).isoformat()
    return {"id": eid, "title": title, "start": t(start), "end": t(end), "attendees": people}


class Proc:
    def poll(self):
        return None


class Sup:
    def __init__(self):
        self.lock, self.proc, self.paused, self.sent = threading.RLock(), Proc(), False, []

    def pause(self, on):
        self.paused = on
        return True

    def broadcast(self, m):
        self.sent.append(m)


class Calls(unittest.TestCase):
    def setUp(self):
        sessions.STORE.unlink(missing_ok=True)          # session ids are per second: start clean
        for f in (retention.CONF, retention.OPTOUT, server.GATE_FILE):
            f.unlink(missing_ok=True)
        self.sup = Sup()
        self.cal(access="granted")
        server.calendar = lambda refresh=False: {"access": server.CAL["access"], "events": server.CAL["events"]}
        self.meeting("m1")
        server.GATE.update(state="", title="", why="", held=False, absent_since=None, choice=None, since=None,
                           hint="", optout=None, live=False)
        names._last_people[0] = None
        sessions.new_session("t")

    def cal(self, *events, access="granted"):
        server.CAL.update(access=access, events=list(events))

    def meeting(self, since):
        server.MEETING.update(on=bool(since), since=since, app="zoom")

    def tick(self):
        server.gate_tick(self.sup)
        self.assertEqual(self.sup.paused, server.GATE["state"] not in server.LISTENING)
        return server.GATE["state"]

    def allow(self):
        retention.CONF.write_text(json.dumps({"customer_calls": True}))
        retention.optout_set(["optedout.example"])

    def session(self):
        d = sessions.load()
        return next(s for s in d["sessions"] if s["id"] == d["current"])

    def test_internal_listens(self):
        self.cal(ev("i", [ME, COL]))
        self.assertFalse(server.gate_hold_at_start())
        self.assertEqual(self.tick(), "")

    def test_customer_off_by_default_even_with_clari(self):
        self.cal(ev("c", [ME, COL, CUST]))
        self.assertTrue(server.gate_hold_at_start())
        self.assertEqual(self.tick(), "off")
        names._last_people[0] = ["Me", "Clari Notetaker"]
        self.assertEqual(self.tick(), "off")
        self.assertTrue(retention.session_optout(self.session()["id"]))
        self.assertFalse(json.loads(server.GATE_FILE.read_text())["listen"])

    def test_switch_needs_optout_source(self):
        retention.CONF.write_text(json.dumps({"customer_calls": True}))
        self.assertFalse(retention.customers_allowed())
        retention.optout_set(["optedout.example"])
        self.assertTrue(retention.customers_allowed())

    def test_switch_survives_settings_and_is_not_settable_there(self):
        self.allow()
        self.assertIs(retention.set_conf(customer_days=10)["customer_calls"], True)
        retention.CONF.unlink()
        self.assertIs(retention.set_conf(customer_calls=True)["customer_calls"], False)

    def test_unknown_asks(self):
        for setup in (dict(access="denied"), dict(access=None), dict()):
            self.setUp(); self.cal(**setup)
            self.assertTrue(server.gate_hold_at_start())
            self.assertEqual(self.tick(), "ask")
        self.assertTrue(server.gate_set(self.sup, "internal"))
        self.assertEqual(server.GATE["state"], "")
        self.assertFalse(self.sup.paused)
        self.assertFalse(retention.session_optout(self.session()["id"]))
        self.meeting("m2")                              # the answer doesn't carry over
        self.assertEqual(self.tick(), "ask")

    def test_block_or_guest_without_email_is_unknown(self):
        self.cal(ev("b", [ME])); self.assertEqual(self.tick(), "ask")
        self.cal(ev("g", [ME, COL, {"name": "Guest", "email": ""}])); self.assertEqual(self.tick(), "ask")

    def test_consented_is_gone(self):
        self.cal(ev("c", [ME, CUST])); self.tick()
        self.assertFalse(server.gate_set(self.sup, "consented"))

    def test_nothing_undoes_an_optout(self):
        self.allow()
        self.cal(ev("o", [ME, {"email": "x@eu.optedout.example"}]))
        names._last_people[0] = ["Clari Notetaker"]
        self.assertEqual(self.tick(), "blocked")
        self.assertEqual(server.gate_view()["choices"], [])
        self.assertFalse(server.gate_set(self.sup, "internal"))
        self.cal(ev("c", [ME, CUST]))                   # runs over into another customer's slot
        self.assertEqual(self.tick(), "blocked")
        self.cal()
        self.assertEqual(self.tick(), "blocked")

    def test_optout_beats_an_earlier_answer(self):
        self.allow()
        self.assertEqual(self.tick(), "ask")
        server.gate_set(self.sup, "internal")
        self.cal(ev("o", [ME, {"email": "x@optedout.example"}]))
        self.assertEqual(self.tick(), "blocked")

    def test_allowed_follows_clari(self):
        self.allow()
        self.cal(ev("c", [ME, CUST]))
        names._last_people[0] = ["Me"]
        self.assertEqual(self.tick(), "waiting")
        names._last_people[0] = ["Me", "Clari Notetaker"]
        self.assertEqual(self.tick(), "ok")
        self.assertTrue(self.session()["customer"])
        self.assertFalse(retention.session_optout(self.session()["id"]))

    def test_running_over(self):
        self.cal(ev("i", [ME, COL])); self.assertEqual(self.tick(), "")
        self.cal(ev("c", [ME, CUST], start=5, end=30)); self.assertEqual(self.tick(), "")     # not started yet
        self.cal(); self.assertEqual(self.tick(), "")
        self.cal(ev("c", [ME, CUST], start=-1, end=30)); self.assertEqual(self.tick(), "off")
        self.cal(ev("i2", [ME, COL])); self.assertEqual(self.tick(), "off")

    def test_joining_a_customer_call_early(self):
        self.cal(ev("c", [ME, CUST], start=5, end=30))
        self.assertTrue(server.gate_hold_at_start())
        self.assertEqual(self.tick(), "off")

    def test_started_by_hand(self):
        self.meeting(None)
        self.assertFalse(server.gate_hold_at_start())   # dictation, in person: no call to hold
        self.assertEqual(self.tick(), "")
        self.cal(ev("c", [ME, CUST]))                   # a customer event in an app PIKA doesn't detect
        self.assertTrue(server.gate_hold_at_start())
        self.assertEqual(self.tick(), "off")
        self.cal(); self.assertEqual(self.tick(), "off")

    def test_briefs(self):
        self.assertEqual(retention.off_limits(ev("c", [ME, CUST])), "customer")
        self.assertEqual(retention.off_limits(ev("i", [ME, COL])), "")
        self.allow()
        self.assertEqual(retention.off_limits(ev("c", [ME, CUST])), "")
        self.assertEqual(retention.off_limits(ev("o", [ME, {"email": "x@optedout.example"}])), "optout")

    def test_reused_session_starts_clean(self):
        sid = self.session()["id"]
        retention.mark_off(sid); retention.mark_optout(sid)
        sessions.restart(sid)
        self.assertFalse(retention.session_optout(sid))


class Account(unittest.TestCase):
    OK = {"loggedIn": True, "authMethod": "claude.ai", "email": "me@percona.com", "orgName": "Percona Team X", "subscriptionType": "team"}

    def test_company(self):
        self.assertEqual(claude_account.problem(self.OK), "")
        self.assertEqual(claude_account.problem(dict(self.OK, subscriptionType="enterprise")), "")

    def test_others(self):
        for ch in ({"email": "me@gmail.com"}, {"email": "me@notpercona.com"}, {"orgName": "me@percona.com's Organization"},
                   {"orgName": "Acme"}, {"orgName": None}, {"subscriptionType": "max"}, {"authMethod": "api_key"}, {"email": None}):
            self.assertEqual(claude_account.problem(dict(self.OK, **ch)), claude_account.NOT_COMPANY, ch)

    def test_signed_out_or_unreadable(self):
        for st in (None, {}, [], {"loggedIn": False}):
            self.assertEqual(claude_account.problem(st), claude_account.SIGNED_OUT)
        self.assertEqual(claude_account.check("/nonexistent"), claude_account.SIGNED_OUT)


if __name__ == "__main__":
    unittest.main(verbosity=1)
