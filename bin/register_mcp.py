#!/usr/bin/env python3
"""Let Claude search PIKA's transcripts: register the local pika-transcripts MCP server.

    register_mcp.py            add it to Claude Code and to the Claude desktop app's Chat
    register_mcp.py --remove   take it out of both

Claude Code gets it through `claude mcp add -s user`. The desktop app's Chat reads
~/Library/Application Support/Claude/claude_desktop_config.json; only the
pika-transcripts entry is touched, every other setting is kept as it is. Chat
picks it up the next time the app starts. The server is read-only and local:
nothing leaves this Mac.
"""
import json, os, shutil, subprocess, sys
from pathlib import Path

NAME = "pika-transcripts"
HOME_DIR = Path.home() / ".pika"
PY = str(HOME_DIR / "venv" / "bin" / "python")
SERVER = str(HOME_DIR / "bin" / "mcp_server.py")
DESKTOP = Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
ENTRY = {"command": PY, "args": ["-I", SERVER]}


def claude_bin():
    found = shutil.which("claude")
    if found:
        return found
    local = Path.home() / ".local" / "bin" / "claude"
    return str(local) if local.exists() else None


def claude_code(remove):
    c = claude_bin()
    if not c:
        return "Claude Code: not installed, skipped"
    have = subprocess.run([c, "mcp", "get", NAME], capture_output=True).returncode == 0
    if remove:
        if have:
            subprocess.run([c, "mcp", "remove", "-s", "user", NAME], capture_output=True)
        return "Claude Code: removed" if have else "Claude Code: was not registered"
    if have:
        return "Claude Code: already registered"
    r = subprocess.run([c, "mcp", "add", "-s", "user", NAME, "--", PY, "-I", SERVER], capture_output=True, text=True)
    return "Claude Code: registered" if r.returncode == 0 else f"Claude Code: could not register ({r.stderr.strip()[:200]})"


def desktop(remove):
    if not DESKTOP.parent.exists():
        return "Claude desktop app: not installed, skipped"
    try:
        cfg = json.loads(DESKTOP.read_text()) if DESKTOP.exists() and DESKTOP.read_text().strip() else {}
    except (OSError, ValueError):
        return "Claude desktop app: its config file isn't valid JSON, left alone"
    if not isinstance(cfg, dict):
        return "Claude desktop app: unexpected config, left alone"
    servers = cfg.get("mcpServers")
    if servers is not None and not isinstance(servers, dict):
        return "Claude desktop app: unexpected mcpServers, left alone"
    servers = servers or {}
    if remove:
        if NAME not in servers:
            return "Claude desktop app: was not registered"
        servers.pop(NAME)
    else:
        if servers.get(NAME) == ENTRY:
            return "Claude desktop app: already registered"
        servers[NAME] = ENTRY
    cfg["mcpServers"] = servers
    if DESKTOP.exists():
        shutil.copy2(DESKTOP, DESKTOP.with_name(DESKTOP.name + ".pika-backup"))
    tmp = DESKTOP.with_name(DESKTOP.name + ".pika-tmp")
    mode = DESKTOP.stat().st_mode & 0o777 if DESKTOP.exists() else 0o600
    tmp.write_text(json.dumps(cfg, indent=2) + "\n")
    os.chmod(tmp, mode)
    os.replace(tmp, DESKTOP)
    return ("Claude desktop app: removed" if remove else
            "Claude desktop app: registered (Chat picks it up after you quit and reopen Claude)")


if __name__ == "__main__":
    rm = "--remove" in sys.argv[1:]
    for line in (claude_code(rm), desktop(rm)):
        print("  " + line)
