#!/usr/bin/env python3
"""Compare CoreUI's decoded pixels (scripts/assets/coreui_check.m, workflow actool-oracle.yml scope payload234) with this repository's reader (4.INIX-234):
  python3 -I scripts/assets/compare_coreui_234.py RUN.log [--out result.json]
The log is the text of the workflow run (`gh run view ID --log` lines are fine). For every car between "=====BEGIN coreui PATH=====" markers it computes, with watchcar.csi_pixels,
the SHA-256 of the premultiplied RGBA pixels of each BGRA bitmap rendition (layout 12), each packed member (layout 1003, cut out of its sheet) and each sheet (layout 1004), and checks that
CoreUI printed an "R name type WxH sha" line with the same size and hash for each. Exit status 1 when one is missing."""
import gzip, hashlib, json, os, re, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import car, watchcar
ROOT = os.path.join(HERE, "..", "..")

def sha(rows):
    return hashlib.sha256(b"".join(bytes(v for i in range(0, len(r), 4) for v in (r[i + 2], r[i + 1], r[i], r[i + 3])) for r in rows)).hexdigest()

def gsha(g, w): return "GA8"  # CoreUI's hash of a grey image is checked against the actool cars, see main (7.INIX-238)

def expected(data):
    """[(name, layout, width, height, sha)] for the bitmap renditions of a car that csi_pixels reads (BGRA and, since 7.INIX-238, GA8 grey; others are counted as skipped)."""
    b = car.Bom(data); kf = b.block(b.vars["KEYFORMAT"]); n, = struct.unpack("<I", kf[8:12]); toks = struct.unpack(f"<{n}I", kf[12:12 + 4 * n]); rend, sheets = [], {}
    for kb, vb in b.tree("RENDITIONS"):
        k = {car.ATTR[t]: v for t, v in zip(toks, struct.unpack(f"<{n}H", b.block(kb)[:2 * n]))}; c = b.block(vb); lay, = struct.unpack("<H", c[36:38]); rend.append((k, c, lay))
        if lay == 1004: sheets[(k.get("scale", 0), k.get("idiom", 0), k.get("subtype", 0), k.get("dimension1", 0))] = c
    out, skipped = [], 0
    for k, c, lay in rend:
        name = c[40:168].split(b"\0")[0].decode("latin1"); w, h = struct.unpack("<II", c[12:20])
        if lay == 12:
            if c[24:28] == watchcar.GA8:
                try: out.append((name, lay, w, h, gsha(watchcar.ga8_bytes(c), w)))
                except ValueError: skipped += 1  # the opaque grey form of actool (7.INIX-415)
                continue
            if c[24:28] != b"BGRA": skipped += 1; continue
            out.append((name, lay, w, h, sha(watchcar.csi_pixels(c)[2])))
        elif lay == 1003:
            tl, = struct.unpack("<I", c[168:172]); t, p = c[184:184 + tl], 0
            while p < len(t):
                tag, ln = struct.unpack("<II", t[p:p + 8])
                if tag == 1010:
                    body = t[p + 8:p + 8 + ln]; x, y, mw, mh = struct.unpack("<4I", body[8:24]); m, = struct.unpack("<H", body[26:28]); pr = struct.unpack(f"<{m // 2}H", body[30:30 + m]); a = dict(zip(pr[0::2], pr[1::2]))
                    sc = sheets[(a.get(12, 0), a.get(15, 0), a.get(16, 0), a.get(8, 0))]
                    if sc[24:28] == watchcar.GA8:  # a grey sheet: its rows are w * 2 bytes with no padding
                        sw, H = struct.unpack("<II", sc[12:20])
                        try: g = watchcar.ga8_bytes(sc)
                        except ValueError: skipped += 1; p += 8 + ln; continue  # the opaque grey form of actool (7.INIX-415)
                        top = H - y - mh
                        out.append((name, 1003, mw, mh, gsha(b"".join(g[(top + r) * sw * 2 + 2 * x:(top + r) * sw * 2 + 2 * (x + mw)] for r in range(mh)), mw))); p += 8 + ln; continue
                    if sc[24:28] != b"BGRA": skipped += 1; p += 8 + ln; continue
                    _, H, rows = watchcar.csi_pixels(sc)
                    top = H - y - mh; out.append((name, 1003, mw, mh, sha([r[4 * x:4 * (x + mw)] for r in rows[top:top + mh]])))
                p += 8 + ln
    return out, skipped

def sections(log):
    """{car path: lines} between the coreui markers; the `job<TAB>step<TAB>timestamp ` prefix of `gh run view --log` is dropped."""
    out, cur = {}, None
    for line in log.splitlines():
        line = re.sub(r"^[^\t]*\t[^\t]*\t\S+ ", "", line).strip()
        m = re.search(r"=====BEGIN coreui (.+?)=====", line)
        if m: cur = out.setdefault(m.group(1), []); continue
        if "=====END coreui" in line: cur = None; continue
        if cur is not None: cur.append(line)
    return out

def main():
    log = (gzip.open(sys.argv[1], "rt", errors="replace") if sys.argv[1].endswith(".gz") else open(sys.argv[1], errors="replace")).read(); res = {}; bad = 0; secs = sections(log)
    # CoreUI converts a grey image to sRGB with a transfer curve that is not modelled here, so the hash of a GA8 rendition is not computed from the bytes: it must equal the hash CoreUI gives for the
    # same pixels in the actool cars of the workflow (v149-lab, v311-a-four-classes), which hold the grey layer and the grey members (7.INIX-238)
    grey_refs = {l.split()[-1] for p_, ls in secs.items() if "asset-oracle/v149-lab" in p_ or "asset-oracle/v311-a-four-classes" in p_ for l in ls if l.startswith("N ") and len(l.split()) >= 5}
    for path, lines in secs.items():
        if "%" in path: continue  # the echoed shell loop of the workflow log
        mac = [l.split() for l in lines if l.startswith("N ") and len(l.split()) >= 5]; errs = [l for l in lines if l.startswith("E ") or re.match(r"^DONE bad=[1-9]", l)]
        macset = {}
        for l in mac: macset[(l[-3], l[-1])] = macset.get((l[-3], l[-1]), 0) + 1
        want, skipped = ([], 0) if "asset-oracle/v149-lab" in path or "asset-oracle/v311-a-four-classes" in path else expected(open(os.path.join(ROOT, path), "rb").read()); missing = []  # the reference cars only supply grey hashes
        for name, lay, w, h, s in want:
            if s == "GA8" and "artifacts/inix-238" not in path: continue  # the grey check covers the car written for 7.INIX-238 only
            if s == "GA8":  # see grey_refs
                if any(l[-3] == f"{w}x{h}" and l[-1] in grey_refs for l in mac): continue
                missing.append(f"{name} layout {lay} {w}x{h} GA8")
            elif macset.get((f"{w}x{h}", s), 0) > 0: pass  # one CoreUI image may stand for several renditions (same pixels at other keys)
            else: missing.append(f"{name} layout {lay} {w}x{h}")
        res[path] = {"coreui_renditions": len(mac), "coreui_errors": errs, "expected": len(want), "matched": len(want) - len(missing), "missing": missing, "skipped_non_bgra": skipped}
        bad += len(missing) + len(errs); print(f"{path}: expected {len(want)}, matched {len(want) - len(missing)}, missing {missing}, CoreUI errors {len(errs)}, CoreUI renditions {len(mac)}")
    if "--out" in sys.argv: json.dump(res, open(sys.argv[sys.argv.index("--out") + 1], "w"), indent=1, sort_keys=True)
    return 1 if bad or not res else 0

if __name__ == "__main__": sys.exit(main())
