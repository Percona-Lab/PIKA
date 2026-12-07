#!/usr/bin/env python3
"""Attach a Zoom notes transcript (with participant names) to a PIKA session.

    zoom_import.py SESSION_ID FILE [--meeting "topic"]

FILE is the JSON the Zoom connector returned for the note or meeting (for
example my_notes_get_note_content with include=transcript). Its transcript has
"speakers" (speaker_id, display_name) and "items" (speaker_id, start_time, text).
Saved as ~/.pika/zoom/<session id>.json (0600); the session's transcript and its
archive file then show the named lines first.
"""
import argparse, datetime, json, os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sessions  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("session")
ap.add_argument("file")
ap.add_argument("--meeting", default="")
a = ap.parse_args()


def find_transcript(obj):
    """The first object holding both "items" and "speakers", wherever it is nested."""
    if isinstance(obj, dict):
        if isinstance(obj.get("items"), list) and isinstance(obj.get("speakers"), list):
            return obj
        for v in obj.values():
            hit = find_transcript(v)
            if hit:
                return hit
    elif isinstance(obj, list):
        for v in obj:
            hit = find_transcript(v)
            if hit:
                return hit
    return None


data = sessions.load()
sess, _, _ = sessions.window(data, a.session)
if not sess:
    sys.exit(f"no PIKA session {a.session!r}")
try:
    raw = json.loads(Path(a.file).read_text(encoding="utf-8"))
except (OSError, ValueError) as e:
    sys.exit(f"cannot read {a.file}: {e}")
if isinstance(raw, list) and raw and isinstance(raw[0], dict) and "text" in raw[0] and isinstance(raw[0]["text"], str):
    try:                                    # an MCP content list: [{"type": "text", "text": "{...}"}]
        raw = json.loads(raw[0]["text"])
    except ValueError:
        pass
tr = find_transcript(raw)
if not tr or not tr["items"]:
    sys.exit("no transcript with speakers in that file (was include=transcript set?)")

names = {}
for sp in tr["speakers"]:
    names[str(sp.get("speaker_id"))] = " ".join(str(sp.get("display_name") or "").split())[:80]
lines = []
for it in tr["items"]:
    text = " ".join(str(it.get("text") or "").split())
    if text:
        lines.append({"start": it.get("start_time"), "name": names.get(str(it.get("speaker_id")), ""), "text": text})

meeting = a.meeting or (raw.get("note_name") if isinstance(raw, dict) else "") or ""
out = {"session": a.session, "meeting": " ".join(str(meeting).split())[:120],
       "imported": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
       "speakers": sorted({n for n in names.values() if n}), "lines": lines}
sessions.ZOOM.mkdir(mode=0o700, exist_ok=True)
dest = sessions.ZOOM / f"{a.session}.json"
tmp = dest.with_suffix(".tmp")
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False)
os.replace(tmp, dest)
print(f"attached {len(lines)} Zoom lines from {len(out['speakers'])} speakers to session {a.session}")
if out["meeting"] and sessions.name_if_generic(a.session, out["meeting"]):
    print(f"session titled: {out['meeting']}")
