#!/usr/bin/env python3
"""Keep a folder of PIKA transcripts up to date, one Markdown file per session.

The folder is chosen in the PIKA app and kept in ~/.pika/archive.json. Files are
named "<date> <time> <session name>.md" so they sort by date and read well in
Finder; Claude can search the folder ("search my PIKA transcripts").

    python -I archive.py            write every session now
"""
import hashlib, json, os, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sessions  # noqa: E402

ROOT = Path.home() / ".pika"
CONF = ROOT / "archive.json"
INDEX = ROOT / "archive-index.json"     # session id -> {"file", "sha"} of what we last wrote


def _read(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def _write_private(path, text):
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def folder():
    d = _read(CONF, {}).get("dir") or ""
    return Path(d) if d else None


def set_folder(path):
    """Use this folder from now on ("" turns saving off). Returns (ok, message)."""
    path = str(path or "").strip()
    if not path:
        _write_private(CONF, json.dumps({"dir": ""}))
        return True, ""
    p = Path(os.path.expanduser(path))
    if not p.is_absolute():
        return False, "Choose a full folder path."
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".pika-write-test"
        probe.write_text("ok"); probe.unlink()
    except OSError as e:
        return False, f"PIKA can't write there ({e.strerror or e})."
    _write_private(CONF, json.dumps({"dir": str(p)}))
    _write_private(INDEX, "{}")
    return True, str(p)


def file_name(s):
    t = sessions.parse(s["started"])
    stamp = t.astimezone().strftime("%Y-%m-%d %H%M") if t else s["id"]
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", s.get("name") or "").strip(" .")[:70] or "PIKA session"
    return f"{stamp} {name}.md"


def sync():
    """Write sessions whose text changed. Returns how many files were written."""
    d = folder()
    if not d or not d.is_dir():
        return 0
    index = _read(INDEX, {})
    wrote = 0
    for s in sessions.listing()["sessions"]:
        if not (s["lines"] or s["cards"] or s.get("zoom")):
            continue
        _, md = sessions.transcript_md(s["id"])
        sha = hashlib.sha256(md.encode()).hexdigest()
        name = file_name(s)
        old = index.get(s["id"], {})
        if old.get("sha") == sha and old.get("file") == name and (d / name).exists():
            continue
        if old.get("file") and old["file"] != name:          # renamed: move our old file away
            prev = d / old["file"]
            try:
                if hashlib.sha256(prev.read_bytes()).hexdigest() == old.get("sha"):
                    prev.unlink()                              # only if nobody edited it
            except OSError:
                pass
        try:
            _write_private(d / name, md)
        except OSError:
            continue
        index[s["id"]] = {"file": name, "sha": sha}
        wrote += 1
    if wrote:
        _write_private(INDEX, json.dumps(index, indent=1))
    return wrote


if __name__ == "__main__":
    print(f"{sync()} file(s) written to {folder() or '(no archive folder set)'}")
