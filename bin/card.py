#!/usr/bin/env python3
"""Append one advisor card to ~/.pika/cards.jsonl (mode 0600).

    card.py KIND "Title" "Body" [--ref "the line it responds to"] [--model NAME] [--ask ID]

The control page shows cards as they arrive. Cards are display-only: writing
one never sends, posts or changes anything anywhere else.
"""
import argparse, datetime, json, os, sys
from pathlib import Path

KINDS = ("answer", "suggest", "action", "decision", "risk", "term", "reply")
OUT = Path.home() / ".pika" / "cards.jsonl"

ap = argparse.ArgumentParser()
ap.add_argument("kind", choices=KINDS)
ap.add_argument("title")
ap.add_argument("body")
ap.add_argument("--ref", default="")
ap.add_argument("--model", default="")
ap.add_argument("--ask", default="", help="id of the page question this answers")
a = ap.parse_args()

def clip(s, n):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"

def question(ask_id):
    """The page question this card answers, so the card can show it."""
    if not ask_id:
        return ""
    try:
        for raw in reversed((Path.home() / ".pika" / "asks.jsonl").read_text(encoding="utf-8").splitlines()):
            try:
                q = json.loads(raw)
            except ValueError:
                continue
            if q.get("id") == ask_id:
                return q.get("text", "")
    except OSError:
        pass
    return ""

card = {
    "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    "kind": a.kind,
    "title": clip(a.title, 90),
    "body": clip(a.body, 700),
    "ref": clip(a.ref, 200),
    "model": clip(a.model, 30),
    "ask": clip(a.ask, 20),
    "q": clip(question(a.ask), 300),
}
fd = os.open(OUT, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
with os.fdopen(fd, "a") as f:
    f.write(json.dumps(card, ensure_ascii=False) + "\n")
print("card written:", card["kind"], "-", card["title"])
