#!/usr/bin/env python3
"""Install PIKA updates by themselves, when nothing is being captured.

The PIKA app checks the CHAOS page (with the person's own Percona sign-in) and
downloads a newer package, checking its SHA-256; it records it in
~/.pika/update.json (version, sha256, file). The page asks for that download
automatically when "Install updates automatically" is on. This module, driven
by the server, then:

  1. checks the file again against update.json and that it is really newer,
  2. moves it out of Downloads into ~/.pika/updates/,
  3. unpacks it into a new folder there (never over ~/.pika),
  4. waits until nothing is being captured, and
  5. runs its install.sh as a one-shot launchd job (com.percona.pika.update), so
     the install carries on while install-app.sh restarts PIKA's server.

The job logs to ~/.pika/update.log, writes ~/.pika/update-result.json and shows
a Mac notification. A git checkout (a developer's copy) is never auto-updated.

  updater.py --status              what it would do now
  updater.py --finished RC VERSION BEFORE AFTER   (called by the job)
"""
import datetime, hashlib, json, os, plistlib, re, shutil, subprocess, sys, tarfile, tempfile, threading, time
from pathlib import Path

ROOT = Path.home() / ".pika"
NOTE = ROOT / "update.json"                     # written by the PIKA app after a download
SETTINGS = ROOT / "update-settings.json"        # {"auto": true|false}
RESULT = ROOT / "update-result.json"            # the last install: version, ok, rebuilt, seen
LOG = ROOT / "update.log"
WORK = ROOT / "updates"
RUNNING = ROOT / "update-running"               # the job's start time while it runs
LABEL = "com.percona.pika.update"
APP = Path.home() / "Applications" / "PIKA.app"
BUILD_SHA = APP / "Contents" / "Resources" / "build.sha"
LOCK = threading.Lock()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def read_json(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def write_json(p, obj):
    p = Path(p)
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, p)


def vtuple(v):
    return tuple(int(x) if x.isdigit() else 0 for x in str(v or "0").split("."))


def installed():
    try:
        return (ROOT / "VERSION").read_text().strip()
    except OSError:
        return "0"


def developer_copy():
    """A git checkout is where releases are made: never install a package over it."""
    return (ROOT / ".git").exists()


def auto_on():
    s = read_json(SETTINGS, {}) or {}
    return s.get("auto", True) is not False


def set_auto(on):
    write_json(SETTINGS, {"auto": bool(on)})


def job_running():
    t = read_json(RUNNING)
    if not t:
        return False
    try:                                       # a job that died leaves the file: stale after 30 min
        age = time.time() - datetime.datetime.fromisoformat(t["started"]).timestamp()
    except (KeyError, ValueError, TypeError):
        return False
    return age < 30 * 60


def pending():
    """update.json if it names a newer version than this one, else None."""
    n = read_json(NOTE)
    if not isinstance(n, dict) or not n.get("version") or not n.get("file"):
        return None
    if vtuple(n["version"]) <= vtuple(installed()):
        return None
    return n


def view():
    """What the page shows about updates."""
    n = pending()
    r = read_json(RESULT)
    return {"auto": auto_on(), "developer": developer_copy(), "running": job_running(),
            "pending": {"version": n["version"], "go": bool(n.get("go"))} if n else None,
            "result": r if isinstance(r, dict) and not r.get("seen") else None}


def mark_seen():
    r = read_json(RESULT)
    if isinstance(r, dict):
        r["seen"] = True
        write_json(RESULT, r)


def request_install():
    """The person pressed Install now (needed when automatic installs are off)."""
    n = pending()
    if not n:
        return False
    n["go"] = True
    write_json(NOTE, n)
    return True


def log(msg):
    try:
        fd = os.open(LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(f"{now()} {msg}\n")
    except OSError:
        pass


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _stage(n):
    """Check the package and unpack it into a new folder. Returns that folder."""
    src = Path(n["file"]).expanduser()
    if not src.is_file():
        raise RuntimeError(f"the downloaded file is missing: {src.name}")
    if sha256(src) != str(n.get("sha256", "")).lower():
        raise RuntimeError("the download does not match its checksum")
    WORK.mkdir(mode=0o700, exist_ok=True)
    pkg = WORK / f"pika-{re.sub(r'[^0-9.]', '', n['version'])}.tar.gz"
    if src.resolve() != pkg.resolve():
        # Out of Downloads: automatic updates shouldn't pile up files there.
        if src.parent == Path.home() / "Downloads" and src.name.startswith("pika"):
            shutil.move(str(src), pkg)
        else:
            shutil.copy2(src, pkg)
        n["file"] = str(pkg)
        write_json(NOTE, n)
    dest = Path(tempfile.mkdtemp(prefix="unpack-", dir=WORK))
    with tarfile.open(pkg, "r:gz") as t:
        for m in t.getmembers():
            parts = Path(m.name).parts
            if (not parts or parts[0] != "pika" or ".." in parts or m.name.startswith("/")
                    or not (m.isfile() or m.isdir())):
                raise RuntimeError(f"unexpected entry in the package: {m.name}")
        try:
            t.extractall(dest, filter="data")
        except TypeError:                       # Python without extraction filters (checked above)
            t.extractall(dest)
    if not (dest / "pika" / "install.sh").is_file():
        raise RuntimeError("the package has no install.sh")
    got = (dest / "pika" / "VERSION").read_text().strip() if (dest / "pika" / "VERSION").exists() else ""
    if got != n["version"]:
        raise RuntimeError(f"the package says it is {got or 'no version'}, expected {n['version']}")
    return dest


def _launch(dest, version):
    domain = f"gui/{os.getuid()}"
    script = dest / "run-update.sh"
    flags = "--no-open" + ("" if APP.exists() else " --no-app")
    py = ROOT / "venv" / "bin" / "python"
    script.write_text(f"""#!/bin/bash
# One-shot PIKA update, run by launchd so it survives PIKA's server restarting.
export HOME='{Path.home()}'
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
echo "== $(date) installing PIKA {version}"
before="$(cat '{BUILD_SHA}' 2>/dev/null)"
bash '{dest}/pika/install.sh' {flags}
rc=$?
after="$(cat '{BUILD_SHA}' 2>/dev/null)"
'{py}' -I '{ROOT}/bin/updater.py' --finished "$rc" '{version}' "$before" "$after"
rm -rf '{dest}'
""")
    os.chmod(script, 0o700)
    plist = dest / "job.plist"
    with open(plist, "wb") as f:
        plistlib.dump({"Label": LABEL, "ProgramArguments": ["/bin/bash", str(script)],
                       "RunAtLoad": True, "StandardOutPath": str(LOG), "StandardErrorPath": str(LOG),
                       "ProcessType": "Background", "Umask": 63}, f)
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True)
    for _ in range(25):                         # bootout returns before the old job is gone
        if subprocess.run(["launchctl", "print", f"{domain}/{LABEL}"], capture_output=True).returncode:
            break
        time.sleep(0.2)
    write_json(RUNNING, {"started": now(), "version": version})
    r = subprocess.run(["launchctl", "bootstrap", domain, str(plist)], capture_output=True, text=True)
    if r.returncode:
        RUNNING.unlink(missing_ok=True)
        raise RuntimeError(f"launchd would not start the update: {r.stderr.strip()[:200]}")


def tick(idle):
    """Called by the server every so often. idle() is True when nothing is being captured.
    Returns a short status for the log, or None when there is nothing to do."""
    with LOCK:
        n = pending()
        if not n or developer_copy() or job_running():
            return None
        if not (auto_on() or n.get("go")):
            return None
        if not idle():
            return "waiting until capture stops"
        try:
            dest = _stage(n)
            log(f"installing {n['version']} from {Path(n['file']).name}")
            _launch(dest, n["version"])
            return f"installing {n['version']}"
        except Exception as e:                  # noqa: BLE001 - report any failure, keep PIKA running
            log(f"update to {n.get('version')} not installed: {e}")
            write_json(RESULT, {"version": n.get("version"), "ok": False, "message": str(e),
                                "finished": now(), "seen": False})
            NOTE.unlink(missing_ok=True)        # a broken download: the next check fetches it again
            return f"failed: {e}"


def notify(title, text):
    esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
    subprocess.run(["osascript", "-e", f'display notification "{esc(text)}" with title "{esc(title)}"'],
                   capture_output=True)


def finished(rc, version, before, after):
    ok = rc == "0" and installed() == version
    rebuilt = ok and bool(after) and before != after
    msg = ("" if ok else "The installer stopped before it finished; PIKA keeps the version it had. "
           "Details are in ~/.pika/update.log.")
    write_json(RESULT, {"version": version, "ok": ok, "rebuilt": rebuilt, "message": msg,
                        "finished": now(), "seen": False})
    if ok:
        NOTE.unlink(missing_ok=True)
        for old in WORK.glob("pika-*.tar.gz"):
            old.unlink(missing_ok=True)
        notify("PIKA updated to " + version,
               "macOS will ask again for Microphone and Screen Recording when you next start listening."
               if rebuilt else "Open PIKA to see what's new.")
    else:
        notify("PIKA update didn't finish", "PIKA still works on the version you had.")
    RUNNING.unlink(missing_ok=True)
    log(f"update to {version}: {'done' if ok else 'failed (installer exit ' + rc + ')'}"
        + (", app rebuilt" if rebuilt else ""))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--finished"] and len(a) == 5:
        finished(*a[1:])
    else:
        print(json.dumps(dict(view(), installed=installed()), indent=1))
