#!/usr/bin/env python3
"""Build pika.tar.gz from the live files, then the single-file CHAOS page."""
import base64, datetime, json, gzip, hashlib, io, pathlib, re, sys, tarfile
HOME = pathlib.Path.home()
H = HOME / ".pika"
OUT = H / "chaos/build"; OUT.mkdir(exist_ok=True)
SKIP = re.compile(r"(\.DS_Store|\.bak\d*|__pycache__|\.pyc)$")

files = [("install.sh", H / "chaos/pkg/install.sh"), ("README.md", H / "chaos/pkg/README.md"),
         ("skill/SKILL.md", H / "skill/SKILL.md"),
         ("VERSION", H / "VERSION"), ("CHANGELOG.json", H / "CHANGELOG.json"),
         ("LICENSE", H / "LICENSE"), ("NOTICE", H / "NOTICE")]
for n in ("capture.py", "server.py", "sessions.py", "archive.py", "retention.py", "optout_gateway.py", "claude_account.py", "zoom_import.py", "advise-feed.py", "advisor.py", "connectors.py", "usage.py", "search.py", "mcp_server.py", "names.py", "register_mcp.py", "vocabulary.py", "updater.py", "card.py", "tasks.py", "embed.swift", "system-audio.swift", "meeting-watch.swift", "zoom-speakers.swift", "pika-access.swift", "zoom-shot.swift", "pika-calendar.swift",
          "pika-app.swift", "install-app.sh"):
    files.append((f"bin/{n}", H / "bin" / n))
import subprocess
subprocess.run([sys.executable, str(H / "chaos/heads.py")], check=True)      # headings as outlines, so the font stays out
for p in sorted((H / "ui").rglob("*")):
    if p.name.startswith("ArdelaEdge"): continue                                # licensed to Percona: never in the public package
    if p.is_file() and not SKIP.search(p.name):
        files.append((f"ui/{p.relative_to(H / 'ui')}", p))

buf = io.BytesIO()
with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz, tarfile.open(fileobj=gz, mode="w") as tar:
    for name, src in files:
        data = src.read_bytes()
        ti = tarfile.TarInfo("pika/" + name); ti.size = len(data); ti.mtime = 0
        ti.mode = 0o755 if name.endswith(".sh") else 0o644
        tar.addfile(ti, io.BytesIO(data))
pkg = OUT / "pika.tar.gz"; pkg.write_bytes(buf.getvalue())

b64 = lambda p: base64.b64encode(p.read_bytes()).decode()
logo = (H / "ui/assets/logo/percona-logo.svg").read_text()
logo = re.sub(r'\swidth="[^"]*"|\sheight="[^"]*"', "", logo, count=2)
logo = logo.replace("<svg ", '<svg role="img" aria-label="Percona" ', 1)
sha = hashlib.sha256(pkg.read_bytes()).hexdigest()
version = (H / "VERSION").read_text().strip()
changelog = json.loads((H / "CHANGELOG.json").read_text())
if changelog[0]["version"] != version: sys.exit(f"CHANGELOG.json starts at {changelog[0]['version']}, VERSION is {version}")
# The PIKA app reads this block to tell people about updates. "</" is escaped
# so changelog text can never close the <script> element.
manifest = json.dumps({"latest": version, "sha256": sha, "size": pkg.stat().st_size,
                       "changelog": changelog}, ensure_ascii=False).replace("</", "<\\/")
def esc(t):
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def nice_date(d):
    try:
        return datetime.date.fromisoformat(d).strftime("%b %-d, %Y")
    except ValueError:
        return esc(d)

def headline(t):
    """A short line for a change: its own name (before the colon), else its first sentence, cut."""
    h = t.split(":", 1)[0].strip() if ":" in t[:90] else t.split(". ")[0].strip()
    return h if len(h) <= 90 else h[:85].rsplit(" ", 1)[0] + "…"

def ver_block(v, new=False):
    feats, fixes = v.get("features", []), v.get("fixes", [])
    short = v.get("short") or [headline(f) for f in feats] + ["Fix: " + headline(f) for f in fixes]
    tag = '<span class="tag-new">latest</span>' if new else ""
    more = bool(v.get("short")) or len(short) > 5 or short != list(feats) + ["Fix: " + f for f in fixes]
    full = "".join(f"<li>{esc(f)}</li>" for f in feats) + "".join(f'<li><b>Fix:</b> {esc(f)}</li>' for f in fixes)
    return (f'<div class="ver"><h3>Version {esc(v["version"])} {tag}<span class="dt">{nice_date(v.get("date", ""))}</span></h3>'
            f'<ul class="short">{"".join(f"<li>{esc(h)}</li>" for h in short[:5])}</ul>'
            + (f'<details class="full"><summary></summary><ul>{full}</ul></details>' if more else "") + "</div>")

whatsnew = '<div class="versions">' + ver_block(changelog[0], True) + "</div>"
if len(changelog) > 1:
    whatsnew += ('<details class="more"><summary>Earlier versions</summary><div class="versions">'
                 + "".join(ver_block(v) for v in changelog[1:]) + "</div></details>")

subs = {
    "ARDELA": b64(H / "ui/fonts/ArdelaEdge-Bold.woff2"),
    "POPPINS_LIGHT": b64(H / "ui/fonts/Poppins-Light.ttf"),
    "POPPINS_SEMIBOLD": b64(H / "ui/fonts/Poppins-SemiBold.ttf"),
    "LOGO": logo.strip(),
    "ICON_SVG": (H / "ui/icons/favicon.svg").read_text().strip(),
    "FAVICON": b64(H / "ui/icons/favicon.svg"),
    "TOUCH_ICON": b64(H / "ui/icons/apple-touch-icon.png"),
    "PKG": b64(pkg),
    "SHA": sha,
    "VERSION": version,
    "MANIFEST": manifest,
    "WHATSNEW": whatsnew,
    "MARK": b64(H / "ui/assets/logo/mountain-mark-white.svg"),
    "SIZE": f"{pkg.stat().st_size // 1024} KB",
    "DATE": datetime.date.today().isoformat(),
    "GOAT_JS": (H / "ui/percona-goat.js").read_text(),  # last: inlined unchanged
}
html = (H / "chaos/page.template.html").read_text()
for k, v in subs.items():
    html = html.replace("{{" + k + "}}", v)
left = re.findall(r"\{\{[A-Z_]+\}\}", html)
if left: sys.exit(f"unfilled: {left}")
page = H / "chaos/pika.html"; page.write_text(html)
# The public release's version list: the same block the page carries, as its own file.
(H / "chaos/build/latest.json").write_text(json.dumps({"latest": version, "sha256": sha, "size": pkg.stat().st_size,
                                                       "changelog": changelog}, ensure_ascii=False))
print(f"{pkg}  {pkg.stat().st_size // 1024} KB  {len(files)} files  sha256={sha}")
print(f"{page}  {len(html) // 1024} KB")

# PIKA stats: live numbers come from CHAOS in the viewer's browser; releases are baked in here.
rel = [{"version": c["version"], "date": c.get("date", "")} for c in changelog if c.get("date")]
stats = (H / "chaos/stats.template.html").read_text()
for k, v in {"RELEASES_JSON": json.dumps(rel).replace("</", "<\\/"),
             "LATEST": esc(rel[0]["version"]) if rel else "",
             "LATEST_DATE": esc(rel[0]["date"]) if rel else "",
             "RELEASES_N": str(len(rel)),
             "FIRST_DATE": esc(rel[-1]["date"]) if rel else "",
             # feedback rows, read from the sheet on this Mac by Claude ("refresh feedback"); private page only
             "FEEDBACK_JSON": ((H / "chaos/feedback.cache.json").read_text().strip() if (H / "chaos/feedback.cache.json").exists()
                               else "null").replace("</", "<\\/"),
             # the feedback sheet's id lives only on this Mac (not in the public repo); the stats page is private
             "FEEDBACK_SHEET": re.sub(r"[^A-Za-z0-9_-]", "", (json.loads((H / "chaos/feedback.local.json").read_text())
                                       if (H / "chaos/feedback.local.json").exists() else {}).get("sheet", ""))}.items():
    stats = stats.replace("{{" + k + "}}", v)
left = re.findall(r"\{\{[A-Z_]+\}\}", stats)
if left: sys.exit(f"stats unfilled: {left}")
(H / "chaos/stats.html").write_text(stats)
print(f"{H / 'chaos/stats.html'}  {len(rel)} releases")
