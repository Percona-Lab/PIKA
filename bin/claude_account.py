#!/usr/bin/env python3
"""Is the Claude account signed in on this Mac the company's own?

Call text may only go to a company Claude workspace, never a personal account. This reads
`claude auth status --json` (local: no model call) and fails closed: anything missing means no.
Company account = signed in through claude.ai, with a company email, in a Team or Enterprise
workspace whose name matches `claude_org` in ~/.pika/retention.json (there can be several).

    claude_account.py        says whether this Mac's account can be used (exit 0 or 1)
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import retention  # noqa: E402

NOT_COMPANY = "This Claude account isn't a Percona workspace. Connect Claude with your Percona account."
SIGNED_OUT = "Click Connect Claude to sign in."


def problem(st, conf=None):
    """Why this `claude auth status` answer can't be used, or "" when it can."""
    if not isinstance(st, dict) or not st.get("loggedIn"):
        return SIGNED_OUT
    c = conf or retention.conf()
    dom = str(st.get("email") or "").strip().lower().rpartition("@")[2]
    org = str(st.get("orgName") or "")
    ok = (st.get("authMethod") == "claude.ai"
          and any(dom == d or dom.endswith("." + d) for d in c["domains"])
          and str(st.get("subscriptionType") or "").lower() in ("team", "enterprise")
          and "@" not in org                       # personal workspaces are named after the email
          and re.search(c["claude_org"], org, re.I))
    return "" if ok else NOT_COMPANY


def status(exe, cwd=None, env=None):
    try:
        r = subprocess.run([exe, "auth", "status", "--json"], capture_output=True, text=True, timeout=20,
                           stdin=subprocess.DEVNULL, cwd=cwd, env=env)
        return json.loads(r.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def check(exe=None, cwd=None, env=None):
    exe = exe or shutil.which("claude") or next((str(p) for p in (
        Path.home() / ".local/bin/claude", Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")) if p.exists()), None)
    return problem(status(exe, cwd, env)) if exe else SIGNED_OUT


if __name__ == "__main__":
    why = check()
    print(why or "This Claude account can be used with PIKA.")
    sys.exit(1 if why else 0)
