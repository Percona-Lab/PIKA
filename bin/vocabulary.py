#!/usr/bin/env python3
"""Words PIKA should know: internal names and acronyms the speech models mishear.

~/.pika/vocabulary.json (0600), edited on the page:
  {"terms": [{"term": "clib", "sounds_like": ["see lib", "c-lig"]}, {"term": "PXB"}, ...]}

Each term is used twice:
  - fix(text): after a line is transcribed, anything that matches the term in any
    case or spacing ("P X B", "pxb", "pg back rest"), or one of its sounds-like
    spellings, is rewritten as the term.
  - hotwords(tokens.txt): the live model is nudged towards the terms while it listens.

  vocabulary.py                 print the list
  vocabulary.py fix "text"      show what a line becomes
"""
import json, os, re, sys, threading
from pathlib import Path

ROOT = Path.home() / ".pika"
FILE = ROOT / "vocabulary.json"
SEP = r"[\s.\-_]*"

# Percona's own names and acronyms. Ordinary words (Orchestrator, Everest) are left
# out on purpose: rewriting them would be wrong more often than right.
DEFAULT = [
    {"term": "Percona"}, {"term": "PXB"}, {"term": "PXC"}, {"term": "PSMDB"}, {"term": "PBM"},
    {"term": "PMM"}, {"term": "PPG"}, {"term": "PDPS"}, {"term": "PDPXC"}, {"term": "CVE"},
    {"term": "clib", "sounds_like": ["see lib", "sea lib", "c lib", "c-lig", "c lig"]},
    {"term": "XtraBackup", "sounds_like": ["extra backup"]}, {"term": "XtraDB", "sounds_like": ["extra db"]},
    {"term": "ProxySQL", "sounds_like": ["proxy sql", "proxy sequel"]},
    {"term": "pgBackRest", "sounds_like": ["pg back rest", "pg backrest"]},
    {"term": "Patroni"}, {"term": "Valkey", "sounds_like": ["val key"]},
    {"term": "MySQL", "sounds_like": ["my sql", "my sequel"]},
    {"term": "PostgreSQL", "sounds_like": ["postgres q l", "postgres sql"]},
    {"term": "MongoDB", "sounds_like": ["mongo db"]}, {"term": "InnoDB", "sounds_like": ["inno db"]},
    {"term": "MyRocks", "sounds_like": ["my rocks"]}, {"term": "Galera"}, {"term": "GTID"},
    {"term": "binlog", "sounds_like": ["bin log"]}, {"term": "Kubernetes"}, {"term": "Jira"},
]

_cache = {"mtime": None, "rules": []}
_lock = threading.Lock()


def load():
    try:
        d = json.loads(FILE.read_text())
        terms = d.get("terms") if isinstance(d, dict) else None
        if isinstance(terms, list):
            return [t for t in terms if isinstance(t, dict) and str(t.get("term", "")).strip()]
    except (OSError, ValueError):
        pass
    return [dict(t) for t in DEFAULT]


def save(terms):
    clean = []
    seen = set()
    for t in terms[:500]:
        term = " ".join(str((t or {}).get("term", "")).split())[:60]
        if not term or term.lower() in seen:
            continue
        seen.add(term.lower())
        alts = [" ".join(str(a).split())[:60] for a in (t.get("sounds_like") or [])][:10]
        clean.append({"term": term, **({"sounds_like": [a for a in alts if a]} if any(alts) else {})})
    tmp = FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"terms": clean}, f, indent=1)
    os.replace(tmp, FILE)
    return clean


def _chunks(term):
    """"pgBackRest" -> pg, Back, Rest; "PXB" -> P, X, B; "my sql" -> my, sql."""
    if re.fullmatch(r"[A-Z0-9]{2,8}", term):
        return list(term)
    return [c for c in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", term)] or [term]


def _rules(terms):
    rules = []
    for t in terms:
        term = t["term"].strip()
        pats = [SEP.join(re.escape(c) for c in _chunks(term))]
        for a in t.get("sounds_like") or []:
            words = a.split()
            if words:
                pats.append(SEP.join(re.escape(w) for w in words))
        rx = re.compile(r"(?<![\w])(?:" + "|".join(pats) + r")(?![\w])", re.I)
        rules.append((rx, term))
    rules.sort(key=lambda r: -len(r[1]))           # longer terms first: PDPXC before PXC
    return rules


def rules():
    try:
        m = FILE.stat().st_mtime
    except OSError:
        m = 0
    with _lock:
        if _cache["mtime"] != m:
            _cache["rules"], _cache["mtime"] = _rules(load()), m
        return _cache["rules"]


def fix(text):
    for rx, term in rules():
        text = rx.sub(term, text)
    return text


def hotwords(tokens_path, out_path, upper=True):
    """Write a hotwords file for a BPE transducer: each term as its own tokens. Returns
    the path, or None if no term could be written in that model's tokens."""
    try:
        vocab = {l.split()[0] for l in open(tokens_path, encoding="utf-8") if l.strip()}
    except OSError:
        return None
    lines = []
    for t in load():
        words = t["term"].split()
        enc = []
        for w in words:
            w = w.upper() if upper else w.lower()
            i, first = 0, True
            while i < len(w):
                for j in range(len(w), i, -1):
                    piece = ("▁" if first else "") + w[i:j]
                    if piece in vocab:
                        enc.append(piece); i, first = j, False; break
                else:
                    enc = None; break
            if enc is None:
                break
        if enc:
            lines.append(" ".join(enc))
    if not lines:
        return None
    Path(out_path).write_text("\n".join(lines) + "\n")
    return str(out_path)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "fix":
        print(fix(" ".join(sys.argv[2:])))
    else:
        for t in load():
            print(t["term"] + ("  = " + ", ".join(t["sounds_like"]) if t.get("sounds_like") else ""))
