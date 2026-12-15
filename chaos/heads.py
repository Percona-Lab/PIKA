#!/usr/bin/env python3
"""Draw PIKA's fixed headings in Ardela Edge as SVG outlines, so the public package
ships pictures of a few words, never the font file. Writes ui/heads.js.

    python3 chaos/heads.py            (needs ui/fonts/ArdelaEdge-Bold.ttf, kept out of the public package)
"""
import json, struct, sys
from pathlib import Path

H = Path(__file__).resolve().parent.parent
FONT = H / "ui/fonts/ArdelaEdge-Bold.ttf"
OUT = H / "ui/heads.js"
WORDS = ["PIKA", "Advice from Claude", "Finished lines", "History", "Live words", "Set up PIKA",
         "Up next", "Tomorrow", "Meeting brief", "What it does", "Set up", "What's new", "Help"]
TRACK = -0.02                                   # the brand's headline tracking, in em

d = FONT.read_bytes()
tables = {}
for i in range(struct.unpack_from(">H", d, 4)[0]):
    tag, _, off, ln = struct.unpack_from(">4sIII", d, 12 + 16 * i)
    tables[tag.decode()] = (off, ln)
def T(t): return tables[t][0]
upm = struct.unpack_from(">H", d, T("head") + 18)[0]
loc_long = struct.unpack_from(">h", d, T("head") + 50)[0]
nglyphs = struct.unpack_from(">H", d, T("maxp") + 4)[0]
nhm = struct.unpack_from(">H", d, T("hhea") + 34)[0]

def advance(g):
    return struct.unpack_from(">H", d, T("hmtx") + 4 * min(g, nhm - 1))[0]

# cmap: format 4 (BMP)
cmap = {}
c0 = T("cmap")
for i in range(struct.unpack_from(">H", d, c0 + 2)[0]):
    pid, eid, off = struct.unpack_from(">HHI", d, c0 + 4 + 8 * i)
    st = c0 + off
    if struct.unpack_from(">H", d, st)[0] != 4: continue
    segx2 = struct.unpack_from(">H", d, st + 6)[0]; n = segx2 // 2
    ends = struct.unpack_from(f">{n}H", d, st + 14)
    starts = struct.unpack_from(f">{n}H", d, st + 16 + segx2)
    deltas = struct.unpack_from(f">{n}h", d, st + 16 + 2 * segx2)
    roff_at = st + 16 + 3 * segx2
    roffs = struct.unpack_from(f">{n}H", d, roff_at)
    for k in range(n):
        for c in range(starts[k], ends[k] + 1):
            if c == 0xFFFF: continue
            if roffs[k] == 0: g = (c + deltas[k]) & 0xFFFF
            else:
                a = roff_at + 2 * k + roffs[k] + 2 * (c - starts[k])
                g = struct.unpack_from(">H", d, a)[0]
                if g: g = (g + deltas[k]) & 0xFFFF
            cmap.setdefault(c, g)
    break

def loca(g):
    if loc_long: return struct.unpack_from(">II", d, T("loca") + 4 * g)
    a, b = struct.unpack_from(">HH", d, T("loca") + 2 * g); return a * 2, b * 2

def contours(g):
    a, b = loca(g)
    if a == b: return []
    p = T("glyf") + a
    nc = struct.unpack_from(">h", d, p)[0]
    if nc < 0:                                    # composite: components with x/y offsets
        out, q = [], p + 10
        while True:
            flags, gi = struct.unpack_from(">HH", d, q); q += 4
            if flags & 1: dx, dy = struct.unpack_from(">hh", d, q); q += 4
            else: dx, dy = struct.unpack_from(">bb", d, q); q += 2
            if flags & 8: q += 2
            elif flags & 0x40: q += 4
            elif flags & 0x80: q += 8
            out += [[(x + dx, y + dy, on) for x, y, on in c] for c in contours(gi)]
            if not flags & 0x20: return out
    ends = struct.unpack_from(f">{nc}H", d, p + 10)
    npts = ends[-1] + 1
    q = p + 10 + 2 * nc
    q += 2 + struct.unpack_from(">H", d, q)[0]
    flags = []
    while len(flags) < npts:
        f = d[q]; q += 1; flags.append(f)
        if f & 8:
            r = d[q]; q += 1; flags += [f] * r
    xs, ys = [], []
    for arr, short, same in ((xs, 2, 16), (ys, 4, 32)):
        v = 0
        for f in flags:
            if f & short:
                dv = d[q]; q += 1; v += dv if f & same else -dv
            elif not f & same:
                v += struct.unpack_from(">h", d, q)[0]; q += 2
            arr.append(v)
    out, s = [], 0
    for e in ends:
        out.append([(xs[i], ys[i], flags[i] & 1) for i in range(s, e + 1)]); s = e + 1
    return out

# GPOS pair kerning (PairPos 1 and 2, XAdvance only), through Extension lookups too
def coverage(o):
    fmt = struct.unpack_from(">H", d, o)[0]; m = {}
    if fmt == 1:
        n = struct.unpack_from(">H", d, o + 2)[0]
        for i, g in enumerate(struct.unpack_from(f">{n}H", d, o + 4)): m[g] = i
    else:
        n = struct.unpack_from(">H", d, o + 2)[0]
        for i in range(n):
            s, e, si = struct.unpack_from(">HHH", d, o + 4 + 6 * i)
            for g in range(s, e + 1): m[g] = si + g - s
    return m
def classdef(o):
    fmt = struct.unpack_from(">H", d, o)[0]; m = {}
    if fmt == 1:
        s, n = struct.unpack_from(">HH", d, o + 2)
        for i, c in enumerate(struct.unpack_from(f">{n}H", d, o + 6)): m[s + i] = c
    else:
        n = struct.unpack_from(">H", d, o + 2)[0]
        for i in range(n):
            s, e, c = struct.unpack_from(">HHH", d, o + 4 + 6 * i)
            for g in range(s, e + 1): m[g] = c
    return m
def vsize(f): return 2 * bin(f & 0xFF).count("1")
def xadv(o, f):                                    # XAdvance is bit 2; skip XPlacement/YPlacement first
    if not f & 4: return 0
    skip = 2 * bin(f & 3).count("1")
    return struct.unpack_from(">h", d, o + skip)[0]
KERN = []
if "GPOS" in tables:
    g0 = T("GPOS"); ll = g0 + struct.unpack_from(">H", d, g0 + 8)[0]
    for i in range(struct.unpack_from(">H", d, ll)[0]):
        lo = ll + struct.unpack_from(">H", d, ll + 2 + 2 * i)[0]
        ltype, _, nsub = struct.unpack_from(">HHH", d, lo)
        for j in range(nsub):
            so = lo + struct.unpack_from(">H", d, lo + 6 + 2 * j)[0]; lt = ltype
            if lt == 9: lt = struct.unpack_from(">H", d, so + 2)[0]; so += struct.unpack_from(">I", d, so + 4)[0]
            if lt == 2: KERN.append(so)
def kern(a, b):
    for so in KERN:
        fmt, co, f1, f2 = struct.unpack_from(">HHHH", d, so)
        cov = coverage(so + co)
        if a not in cov: continue
        if fmt == 1:
            ps = so + struct.unpack_from(">H", d, so + 10 + 2 * cov[a])[0]
            n = struct.unpack_from(">H", d, ps)[0]; rec = 2 + vsize(f1) + vsize(f2)
            for k in range(n):
                if struct.unpack_from(">H", d, ps + 2 + rec * k)[0] == b:
                    return xadv(ps + 4 + rec * k, f1)
        else:
            c1o, c2o, n1, n2 = struct.unpack_from(">HHHH", d, so + 8)
            c1, c2 = classdef(so + c1o).get(a, 0), classdef(so + c2o).get(b, 0)
            rec = vsize(f1) + vsize(f2)
            v = xadv(so + 16 + (c1 * n2 + c2) * rec, f1)
            if v: return v
    return 0

def path_of(word):
    gl = [cmap.get(ord(ch), 0) for ch in word.upper()]
    x, parts = 0, []
    for i, g in enumerate(gl):
        for c in contours(g):
            pts = [(x + px, -py, on) for px, py, on in c]
            if not pts: continue
            # start on an on-curve point (or the midpoint of two off-curve ones)
            k = next((n for n, p in enumerate(pts) if p[2]), None)
            if k is None:
                a, b = pts[0], pts[1]; pts = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, 1)] + pts[1:] + [pts[0]]
            else:
                pts = pts[k:] + pts[:k]
            seg = [f"M{pts[0][0]:.0f} {pts[0][1]:.0f}"]
            pending = None
            for p in pts[1:] + [pts[0]]:
                if p[2]:
                    seg.append(f"Q{pending[0]:.0f} {pending[1]:.0f} {p[0]:.0f} {p[1]:.0f}" if pending else f"L{p[0]:.0f} {p[1]:.0f}")
                    pending = None
                else:
                    if pending:
                        mx, my = (pending[0] + p[0]) / 2, (pending[1] + p[1]) / 2
                        seg.append(f"Q{pending[0]:.0f} {pending[1]:.0f} {mx:.0f} {my:.0f}")
                    pending = p
            if pending: seg.append(f"Q{pending[0]:.0f} {pending[1]:.0f} {pts[0][0]:.0f} {pts[0][1]:.0f}")
            parts.append("".join(seg) + "Z")
        x += advance(g) + (kern(g, gl[i + 1]) if i + 1 < len(gl) else 0) + (TRACK * upm if i + 1 < len(gl) else 0)
    return "".join(parts), x

asc = struct.unpack_from(">h", d, T("hhea") + 4)[0]
heads = {}
for w in WORDS:
    p, width = path_of(w)
    heads[w.upper()] = {"d": p, "w": round(width)}
cap = struct.unpack_from(">h", d, T("OS/2") + 88)[0] if tables["OS/2"][1] >= 96 else int(upm * .7)
js = ("/* PIKA headings drawn in Ardela Edge (pictures of these words only, not the font). Made by chaos/heads.py. */\n"
      f"window.PIKA_HEADS = {{upm: {upm}, cap: {cap}, words: {json.dumps(heads, separators=(',', ':'))}}};\n")
OUT.write_text(js)
print(f"{OUT}  {len(heads)} headings  {len(js) // 1024} KB  kerning lookups: {len(KERN)}")
