"""Which connectors live advice may read from.

~/.pika/advisor.json keeps:
  "default_on": [server, ...]   the set every meeting starts with (Save as default)
  "on": [server, ...]           this meeting's set, changed in the picker
  "on_session": "<session id>"  the meeting "on" belongs to

A new meeting uses "default_on". New users have none switched on. Installs from
before 2.12 (no "default_on" yet) keep what they had: everything except "off".
Server names are as Claude Code reports them, e.g. claude_ai_Slack.
"""
import json
from pathlib import Path

ROOT = Path.home() / ".pika"
STATE = ROOT / "advisor.json"
ALL = None          # "no limit": every connector


def _load(path=STATE):
    try:
        st = json.loads(Path(path).read_text())
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def current_session():
    try:
        return json.loads((ROOT / "sessions.json").read_text()).get("current", "")
    except (OSError, ValueError, AttributeError):
        return ""


def _names(v):
    return frozenset(str(x) for x in v if isinstance(x, str)) if isinstance(v, list) else None


def default_on(st):
    """The default set, or ALL for a pre-2.12 install that never chose one."""
    d = _names(st.get("default_on"))
    if d is not None:
        return d
    if "off" in st or "enabled" in st or "model" in st:      # an install from before 2.12
        return ALL
    return frozenset()                                       # a new user: none until chosen


def effective(st=None, session=None):
    """(set of servers switched on, or ALL), for the current meeting."""
    st = _load() if st is None else st
    sid = current_session() if session is None else session
    on = _names(st.get("on"))
    if on is not None and st.get("on_session") == sid:
        return on
    d = default_on(st)
    if d is ALL:
        off = _names(st.get("off")) or frozenset()
        return ALL if not off else ("ALL_EXCEPT", off)
    return d


def allows(eff, server):
    if eff is ALL:
        return True
    if isinstance(eff, tuple):
        return server not in eff[1]
    return server in eff


def as_list(eff, servers):
    """Concrete list of switched-on servers among the known ones."""
    return sorted(s for s in servers if allows(eff, s))
