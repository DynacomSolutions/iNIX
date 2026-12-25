#!/usr/bin/env python3
"""Read the Apple-side run of 7.INIX-239 (workflow actool-oracle.yml, scope radiosity239, step `CoreUI`) and compare the tvOS cars written on Linux with actool's (7.INIX-239):
  python3 -I scripts/assets/compare_coreui_239.py RUN.log [--out result.json]
For each catalogue NAME with a car in docs/research/artifacts/inix-239/NAME.car (Linux) and out/NAME/car/Assets.car (actool) it checks that CoreUI loaded both without an error
(`DONE bad=0`, no `E` line) and lists the same named images (name, size, scale), and compares the decoded 480x320 blurred image (coreui_check.m COREUI_PIXELS=480x320, premultiplied
RGBA) of the two: mean and largest absolute difference per channel in 8 bit levels. Exit status 1 when a car fails to load. The log is the text of the workflow run."""
import gzip, base64, json, re, sys

def sections(log):
    out, cur = {}, None
    for line in log.splitlines():
        line = re.sub(r"^[^\t]*\t[^\t]*\t\S+ ", "", line).rstrip().replace("﻿", "")
        m = re.search(r"=====BEGIN coreui (.+?)=====", line)
        if m: cur = out.setdefault(m.group(1), []) if "%" not in m.group(1) else None; continue
        if "=====END coreui" in line: cur = None; continue
        if cur is not None: cur.append(line)
    return out

def parse(lines):
    pix, cur, named, bad, done = None, None, [], 0, None
    for l in lines:
        if l.startswith("PIXELS 480x320"): cur = []
        elif l == "ENDPIXELS": s = re.sub(r"[^A-Za-z0-9+/]", "", "".join(cur)); pix = base64.b64decode(s[:len(s) // 4 * 4]); cur = None
        elif cur is not None: cur.append(l)
        elif l.startswith("N "): named.append(l.rsplit(" ", 1)[0])  # drop the digest: decoded pixels differ between the writers
        elif l.startswith("E "): bad += 1
        elif l.startswith("DONE bad="): done = int(l[9:])
    return {"pixels": pix, "named": sorted(named), "errors": bad, "done_bad": done}

def main(argv):
    log = (gzip.open(argv[0], "rt", errors="replace") if argv[0].endswith(".gz") else open(argv[0], errors="replace")).read(); sec = sections(log); res, ok = {}, True
    for path, lines in sec.items():
        m = re.match(r"docs/research/artifacts/inix-239/(.+)\.car$", path)
        if not m or f"out/{m.group(1)}/car/Assets.car" not in sec: continue
        mine, ref = parse(lines), parse(sec[f"out/{m.group(1)}/car/Assets.car"])
        r = {"coreui_errors_linux": mine["errors"], "coreui_done_bad_linux": mine["done_bad"], "coreui_errors_actool": ref["errors"], "named_images_equal": mine["named"] == ref["named"], "named_images": len(mine["named"])}
        if mine["pixels"] and ref["pixels"] and len(mine["pixels"]) == len(ref["pixels"]):
            a, b = mine["pixels"], ref["pixels"]
            r["decoded_480x320"] = {c: {"mean_abs": round(sum(abs(a[i] - b[i]) for i in range(k, len(a), 4)) / (len(a) // 4), 3), "max_abs": max(abs(a[i] - b[i]) for i in range(k, len(a), 4))} for k, c in enumerate("RGBA")}
        else: r["decoded_480x320"] = None
        ok &= mine["errors"] == 0 and mine["done_bad"] == 0 and ref["done_bad"] == 0 and r["named_images_equal"]
        res[m.group(1)] = r
    ok &= bool(res)
    if "--out" in argv: json.dump({"ok": ok, "cars": res}, open(argv[argv.index("--out") + 1], "w"), indent=1, sort_keys=True)
    print(json.dumps({"ok": ok, "cars": res}, indent=1, sort_keys=True)); return 0 if ok else 1

if __name__ == "__main__": sys.exit(main(sys.argv[1:]) if len(sys.argv) > 1 else sys.exit(__doc__))
