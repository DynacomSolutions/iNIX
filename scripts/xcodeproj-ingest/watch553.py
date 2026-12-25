#!/usr/bin/env python3
"""3.INIX-553: build the two-target WatchKit fixture (examples/xcodeproj-watch) on Linux and compare the WatchApp bundle with Xcode's.

  watch553.py build --lane 26|27 --work WORK --sdks SDKS [--cells C,...]
  watch553.py compare --linux WORK --oracle 26=LOG --oracle 27=LOG [--xcode-sdks 26=PLATFORMS --xcode-sdks 27=PLATFORMS] --out JSON
  watch553.py --self-test

build: per cell (watchsimulator or watchos, signed ad hoc or unsigned) to_pif.py writes the PIF (host, `python3 -I`, parse only) and
swbuild_sandboxed.sh runs `swbuild build` in sandbox.sh (bubblewrap, no network, unprivileged), with the environment it documents (SWBUILD, DEV,
HOSTBIN, INIX_RCODESIGN, INIX_BITCODE_STRIP, INIX_VIRAPTOR_ACTOOL, XCODE_VERSION_PLIST). DEV and SDKS belong to the lane: the Xcode 26 or Xcode 27 SDKs.
Writes WORK/<lane>/<cell>/{p,dd,build.log,files.txt,stub.json}. files.txt has the oracle's format: `D path`, `F path sha256 size`, `L path -> target`.
compare: reads the `=====BEGIN name=====` blocks of oracle553.sh job logs (xcodebuild-oracle, suite watch553) and, per lane and cell, compares the bundle's
paths, the `_WatchKitStub/WK` and main executable bytes, and lists every other file whose bytes differ, each with the reason recorded in REASONS.
"""
import argparse, base64, gzip, hashlib, json, os, re, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
FX = os.path.join(REPO, "examples", "xcodeproj-watch")
CELLS = {"watchsimulator-adhoc": ("arm64-apple-watchos-simulator", True), "watchsimulator-unsigned": ("arm64-apple-watchos-simulator", False),
         "watchos-adhoc": ("arm64_32-apple-watchos", True), "watchos-unsigned": ("arm64_32-apple-watchos", False)}
STUB, MAIN = "./_WatchKitStub/WK", "./WatchApp"
# Files whose bytes may differ from Xcode's, and why. Anything not here that differs is a failure.
REASONS = {
    "./PlugIns/WatchExt.appex/WatchExt": "the extension binary: Linux swiftc and ld64.lld, not Apple's swiftc and ld (code, LC_UUID, linker version); out of scope of the stub copy",
    "./PlugIns/WatchExt.appex/Info.plist": "the extension Info.plist: DT* keys and BuildMachineOSBuild come from the build host (compared key by key in the report)",
    "./Info.plist": "the app Info.plist: DT* keys and BuildMachineOSBuild come from the build host (compared key by key in the report)",
    "./_CodeSignature/CodeResources": "seals the extension's bytes, which differ (see WatchExt)",
    "./PlugIns/WatchExt.appex/_CodeSignature/CodeResources": "seals Info.plist, which differs in host keys",
    "./WatchApp@adhoc": "ad hoc signature of the main executable: rcodesign, not Apple codesign; the CodeDirectory hashes the sealed resources, which differ",
    "./PlugIns/WatchExt.appex/WatchExt@adhoc": "the extension binary and its ad hoc signature",
}


# Info.plist keys that may differ, and why (anything else that differs is a failure).
INFO_KEYS = {
    "BuildMachineOSBuild": "the macOS build of the build host; Xcode alone writes it (as in 3.INIX-537)",
}  # UIDeviceFamily of device builds was allowed here until Swift Build patch 0015 (3.INIX-567) gave the synthesized SDK its DeviceFamilies
# Xcode refusals of a cell, matched on its diagnostics, and why the Linux build of that cell has no oracle.
REFUSED = {
    "has entitlements that require signing with a development certificate":
        "Xcode refuses an ad hoc (CODE_SIGN_IDENTITY=-) device build of a watchOS app, Debug and Release (3.INIX-567, oracle567.sh section B). "
        "Since 3.INIX-567 to_pif.py refuses it on Linux with Xcode's message; the stub bytes are compared in the unsigned device cell",
}


def sha(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()


def tree(app):
    out = []
    for dp, dns, fns in os.walk(app):
        for n in sorted(dns + fns):
            p = os.path.join(dp, n); r = "./" + os.path.relpath(p, app)
            if os.path.islink(p): out.append(f"L {r} -> {os.readlink(p)}")
            elif os.path.isdir(p): out.append(f"D {r}")
            else: out.append(f"F {r} {sha(p)} {os.path.getsize(p)}")
    return sorted(["D ."] + out, key=lambda l: l.split(" ")[1])


def fat_info(path):
    """Slices of a universal or thin Mach-O: [(cputype, cpusubtype, offset, size, align)] and, per slice, LC_BUILD_VERSION and LC_UUID."""
    d = open(path, "rb").read()
    if struct.unpack(">I", d[:4])[0] == 0xCAFEBABE:
        n = struct.unpack(">I", d[4:8])[0]; ent = [struct.unpack(">IIIII", d[8 + 20 * i:28 + 20 * i]) for i in range(n)]
    else: ent = [(None, None, 0, len(d), None)]
    res = []
    for cpu, sub, off, size, align in ent:
        s = d[off:off + size]; magic = struct.unpack("<I", s[:4])[0]; hs = 32 if magic == 0xFEEDFACF else 28
        c, sb, ft, ncmds = struct.unpack("<IIII", s[4:20]); o = hs; bv = uuid = None
        for _ in range(ncmds):
            cmd, cs = struct.unpack("<II", s[o:o + 8])
            if cmd == 0x32: bv = dict(zip(("platform", "minos", "sdk"), struct.unpack("<III", s[o + 8:o + 20])))
            if cmd == 0x1B: uuid = s[o + 8:o + 24].hex().upper()
            if cmd in (0x24, 0x25, 0x2F, 0x30): bv = dict(zip(("version_min_cmd", "minos", "sdk"), (cmd, *struct.unpack("<II", s[o + 8:o + 16]))))
            o += cs
        res.append({"cputype": c, "cpusubtype": sb, "offset": off, "size": size, "align": align, "filetype": ft, "build_version": bv, "uuid": uuid})
    return res


def build(a):
    env = os.environ
    for k in ("SWBUILD", "DEV", "HOSTBIN", "INIX_RCODESIGN", "INIX_BITCODE_STRIP", "INIX_VIRAPTOR_ACTOOL", "XCODE_VERSION_PLIST"):
        if not env.get(k): sys.exit(f"watch553: {k} is not set (see swbuild_sandboxed.sh)")
    cells = a.cells.split(",") if a.cells else list(CELLS)
    ro = [FX, a.sdks, *a.ro]
    res = {}
    for c in cells:
        triple, signed = CELLS[c]
        w = os.path.join(a.work, a.lane, c); os.makedirs(w, exist_ok=True)
        extra = [] if signed else ["--setting", "CODE_SIGNING_ALLOWED=NO", "--setting", "CODE_SIGNING_REQUIRED=NO", "--identity", ""]
        r = subprocess.run(["python3", "-I", os.path.join(HERE, "to_pif.py"), "--project", os.path.join(FX, "Watch.xcodeproj"), "--target", "WatchApp", "--config", "Debug",
                            "--sdk-manifest", os.path.join(a.sdks, "darwin.artifactbundle", "swift-sdk.json"), "--triple", triple, "--host-swift-bin", env["HOSTBIN"],
                            "--out", os.path.join(w, "p"), *extra], cwd="/", capture_output=True, text=True)
        if r.returncode: res[c] = {"status": "refused", "reason": (r.stderr.strip().splitlines() or ["?"])[-1]}; continue
        log = os.path.join(w, "build.log")
        r = subprocess.run([os.path.join(HERE, "swbuild_sandboxed.sh"), os.path.join(w, "p"), "WatchApp", os.path.join(w, "dd"), log, *ro], capture_output=True, text=True)
        apps = [os.path.join(dp, "WatchApp.app") for dp, dns, _ in os.walk(os.path.join(w, "dd", "Products")) if "WatchApp.app" in dns]
        row = {"status": "built" if r.returncode == 0 and apps else "failed", "rc": r.returncode}
        if apps:
            open(os.path.join(w, "files.txt"), "w").write("\n".join(tree(apps[0])) + "\n")
            row["app"] = apps[0]
            row["stub"] = {b: fat_info(os.path.join(apps[0], b)) for b in ("WatchApp", "_WatchKitStub/WK") if os.path.isfile(os.path.join(apps[0], b))}
        if row["status"] != "built":
            sys.path.insert(0, HERE)
            row["errors"] = [l for l in open(log, errors="replace").read().splitlines() if '"kind":"error"' in l.replace(" ", "")][:8]
            # 9.INIX-585: a CI pod failed with no error records; keep the last log lines and stderr so the job log says why
            row["tail"] = ([l for l in open(log, errors="replace").read().splitlines() if l.strip()][-6:] if os.path.exists(log) else []) + [r.stderr[-400:]]
        res[c] = row
        print(a.lane, c, row["status"], *([f"rc {row['rc']}", *(row.get("errors") or row.get("tail", []))] if row["status"] != "built" else []), flush=True)
    json.dump(res, open(os.path.join(a.work, a.lane, "build.json"), "w"), indent=1)


def blocks(log):
    """{name: text} of the =====BEGIN name===== ... =====END name===== blocks of a GitHub job log (timestamps stripped)."""
    out, cur, buf = {}, None, []
    for l in open(log, errors="replace").read().splitlines():
        l = re.sub(r"^.*?\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z ?", "", l)
        m = re.match(r"=====BEGIN (.+)=====$", l)
        if m: cur, buf = m.group(1), []; continue
        if cur and l == f"=====END {cur}=====": out[cur] = "\n".join(buf).rstrip("\n"); cur = None; continue
        if cur is not None: buf.append(l)
    return out


def parse_files(text):
    return {l.split(" ")[1]: l for l in text.splitlines() if l.strip()}


def compare_cell(lin, mac, signed):
    """lin, mac: {path: line}. Returns (path differences, byte differences with reasons, unexplained)."""
    paths = {"only_linux": sorted(set(lin) - set(mac)), "only_xcode": sorted(set(mac) - set(lin))}
    kind = lambda l: l.split(" ")[0]
    paths["kind_differs"] = sorted(p for p in set(lin) & set(mac) if kind(lin[p]) != kind(mac[p]))
    bytes_ = []
    for p in sorted(set(lin) & set(mac)):
        if kind(lin[p]) != "F" or kind(mac[p]) != "F": continue
        ls, ms = lin[p].split(" ")[2], mac[p].split(" ")[2]
        if ls == ms: continue
        key = p + "@adhoc" if signed and p + "@adhoc" in REASONS else p
        bytes_.append({"path": p, "linux": ls, "xcode": ms, "reason": REASONS.get(key)})
    unexplained = bool(paths["only_linux"] or paths["only_xcode"] or paths["kind_differs"]) or any(b["reason"] is None for b in bytes_)
    return paths, bytes_, unexplained


def compare(a):
    lanes = dict(o.split("=", 1) for o in a.oracle)
    rep = {"schema": "inix-553-watchkit-stub-v1", "lanes": {}}
    ok = True
    for lane, log in sorted(lanes.items()):
        b = blocks(log)
        bj = json.load(open(os.path.join(a.linux, lane, "build.json")))
        L = rep["lanes"][lane] = {"xcode": b.get("xcodebuild-version.txt", "").split("\n")[0], "cells": {}}
        for c, (triple, signed) in CELLS.items():
            sdk = c.split("-")[0]
            mac_files = b.get(f"{c}-files.txt")
            row = L["cells"][c] = {"linux_status": bj.get(c, {}).get("status"), "xcode_rc": b.get(f"{c}-rc.txt"), "sdk_stub": b.get(f"sdk-{sdk}-WK.txt", "").split("\n")[0][:64]}
            lf = os.path.join(a.linux, lane, c, "files.txt")
            if not mac_files and row["xcode_rc"] and row["xcode_rc"] != "rc=0":
                # Xcode refused the cell: no bundle to compare. Linux must refuse it too, with Xcode's messages (3.INIX-567); the reason is in REFUSED.
                diag = b.get(f"{c}-diagnostics.txt", "")
                xmsg = sorted({re.sub(r" \(in target '[^']*' from project '[^']*'\)$", "", re.sub(r"^.*?: error: ", "", l)) for l in diag.splitlines() if "error:" in l})
                lreason = bj.get(c, {}).get("reason") or ""
                row.update(verdict="both-refused" if row["linux_status"] == "refused" and xmsg and all(m in lreason for m in xmsg) else "xcode-refused",
                           xcode_diagnostics=xmsg, linux_reason=lreason, reason=next((v for k, v in REFUSED.items() if k in diag), None))
                ok &= row["reason"] is not None and row["verdict"] == "both-refused"; continue
            if not mac_files or not os.path.isfile(lf):
                row["verdict"] = "missing"; ok = False; continue
            lin, mac = parse_files(open(lf).read()), parse_files(mac_files)
            paths, bytes_, unexplained = compare_cell(lin, mac, signed)
            stub_l, stub_m = lin.get(STUB, "").split(" ")[2:3], mac.get(STUB, "").split(" ")[2:3]
            main_l, main_m = lin.get(MAIN, "").split(" ")[2:3], mac.get(MAIN, "").split(" ")[2:3]
            row.update(paths=paths, bytes_differ=bytes_, stub_equal=bool(stub_l) and stub_l == stub_m, main_equal=bool(main_l) and main_l == main_m,
                       linux_stub=stub_l, xcode_stub=stub_m, n_paths=len(lin))
            if not signed and f"{c}-_WatchKitStub_WK.gz.b64" in b:  # unsigned: the stub bytes are in the log; check the decoded size and hash too
                mac_bytes = gzip.decompress(base64.b64decode(b[f"{c}-_WatchKitStub_WK.gz.b64"]))
                row["xcode_stub_bytes_sha256"] = hashlib.sha256(mac_bytes).hexdigest()
            for k in ("Info.json", "ext-Info.json"):
                mj = b.get(f"{c}-{k}")
                lp = os.path.join(bj[c]["app"], "Info.plist" if k == "Info.json" else "PlugIns/WatchExt.appex/Info.plist") if bj.get(c, {}).get("app") else None
                if mj and lp and os.path.isfile(lp):
                    import plistlib
                    lpl, mpl = plistlib.load(open(lp, "rb")), json.loads(mj)
                    row[k.replace(".json", "_keys_differ")] = {x: [lpl.get(x), mpl.get(x)] for x in sorted(set(lpl) | set(mpl)) if lpl.get(x) != mpl.get(x)}
            gaps = [{"key": k, "file": f, "linux": v[0], "xcode": v[1], "reason": INFO_KEYS.get(k)} for f in ("Info_keys_differ", "ext-Info_keys_differ") for k, v in row.get(f, {}).items()]
            row["info_gaps"] = gaps
            row["verdict"] = "equal" if not unexplained and row["stub_equal"] and (signed or row["main_equal"]) and all(g["reason"] for g in gaps) else "differs"
            ok &= row["verdict"] == "equal"
        # Apple lipo -extract with several architectures (oracle553.sh probes) against the Linux stand-in on the same SDK stub
        xs = dict(o.split("=", 1) for o in a.xcode_sdks).get(lane)
        L["lipo_probes"] = {}
        for name, text in sorted(b.items()):
            m = re.match(r"lipo-(watchsimulator|watchos)-(.+)\.txt$", name)
            if not m or not xs: continue
            plat = {"watchsimulator": "WatchSimulator", "watchos": "WatchOS"}[m.group(1)]
            stub = os.path.join(xs, f"{plat}.platform/Developer/SDKs/{plat}.sdk/Library/Application Support/WatchKit/WK")
            want = re.search(r"^([0-9a-f]{64}) ", text, re.M)
            with tempfile.TemporaryDirectory() as t:
                out = os.path.join(t, "o")
                r = subprocess.run(["python3", "-I", os.path.join(REPO, "scripts/swiftbuild/standins/lipo.py"), stub, "-output", out, *[y for x in m.group(2).split(",") for y in ("-extract", x)]], capture_output=True, text=True,
                                   env={**os.environ, "INIX_XCODE_VERSION": f"{lane}.0"})  # the lane's lipo (x86 alignment, standins/lipo.py)
                got = sha(out) if r.returncode == 0 else None
            L["lipo_probes"][m.group(2) + "@" + m.group(1)] = {"xcode": want.group(1) if want else None, "linux": got, "equal": bool(want) and got == want.group(1)}
            ok &= bool(want) and got == want.group(1)
    rep["gate"] = "pass" if ok else "fail"
    json.dump(rep, open(a.out, "w"), indent=1)
    for lane, L in rep["lanes"].items():
        for k, v in L.get("lipo_probes", {}).items(): print(f"Xcode {lane} lipo -extract {k}: {'byte-equal' if v['equal'] else 'DIFFERS'}")
        for c, r in L["cells"].items():
            if r["verdict"] in ("xcode-refused", "both-refused"):
                print(f"Xcode {lane} {c}: Xcode refused ({'; '.join(r['xcode_diagnostics'])[:160]}): {'Linux refused with the same messages' if r['verdict'] == 'both-refused' else 'LINUX DID NOT REFUSE ALIKE'}, "
                      f"{'reason recorded' if r['reason'] else 'NO REASON'}"); continue
            print(f"Xcode {lane} {c}: {r['verdict']} (stub {'byte-equal' if r.get('stub_equal') else 'DIFFERS'}, {len(r.get('bytes_differ', []))} other files differ, paths "
                  f"{'equal' if r.get('paths') and not any(r['paths'].values()) else r.get('paths')})")
    print("gate:", rep["gate"])
    return 0 if ok else 1


def self_test():
    with tempfile.TemporaryDirectory() as t:
        log = os.path.join(t, "log")
        open(log, "w").write("2026-10-30T01:02:03.4567890Z =====BEGIN a-files.txt=====\n2026-10-30T01:02:03.4567890Z D .\n2026-10-30T01:02:03.4567890Z F ./WatchApp ab 3\n"
                             "2026-10-30T01:02:03.4567890Z \n2026-10-30T01:02:03.4567890Z =====END a-files.txt=====\n")
        assert blocks(log) == {"a-files.txt": "D .\nF ./WatchApp ab 3"}, blocks(log)
        app = os.path.join(t, "A.app"); os.makedirs(app + "/_WatchKitStub"); open(app + "/WatchApp", "wb").write(b"x"); open(app + "/_WatchKitStub/WK", "wb").write(b"x")
        os.symlink("WatchApp", app + "/link")
        tr = tree(app)
        assert tr[0] == "D ." and tr[1].startswith("F ./WatchApp ") and "L ./link -> WatchApp" in tr and "D ./_WatchKitStub" in tr, tr
        lin = parse_files("\n".join(tr)); mac = dict(lin)
        assert compare_cell(lin, mac, False) == ({"only_linux": [], "only_xcode": [], "kind_differs": []}, [], False)
        mac["./Info.plist"] = "F ./Info.plist cd 4"; mac[MAIN] = "F ./WatchApp ee 1"
        paths, b, bad = compare_cell(lin, mac, True)
        assert paths["only_xcode"] == ["./Info.plist"] and b[0]["reason"] == REASONS["./WatchApp@adhoc"] and bad
        _, b, bad = compare_cell(lin, {k: v for k, v in mac.items() if k != "./Info.plist"}, False)
        assert b[0]["reason"] is None and bad  # an unsigned main executable must be byte-equal: no reason covers it
        # fat_info on a synthetic universal file with one arm64 slice carrying LC_BUILD_VERSION and LC_UUID
        cmds = struct.pack("<IIIIII", 0x32, 24, 9, 0x1b0000, 0x1b0000, 0) + struct.pack("<II", 0x1B, 24) + bytes(range(16))
        sl = struct.pack("<IIIIIIII", 0xFEEDFACF, 0x0100000C, 0, 2, 2, len(cmds), 0, 0) + cmds
        f = os.path.join(t, "fat"); open(f, "wb").write(struct.pack(">IIIIIII", 0xCAFEBABE, 1, 0x0100000C, 0, 0x4000, len(sl), 14) + b"\0" * (0x4000 - 28) + sl)
        i = fat_info(f)[0]
        assert i["offset"] == 0x4000 and i["build_version"] == {"platform": 9, "minos": 0x1b0000, "sdk": 0x1b0000} and i["uuid"] == bytes(range(16)).hex().upper(), i
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test(); sys.exit(0)
    ap = argparse.ArgumentParser(); ap.add_argument("cmd", choices=["build", "compare"]); ap.add_argument("--lane"); ap.add_argument("--work"); ap.add_argument("--sdks")
    ap.add_argument("--cells"); ap.add_argument("--ro", action="append", default=[]); ap.add_argument("--linux"); ap.add_argument("--oracle", action="append", default=[]); ap.add_argument("--xcode-sdks", action="append", default=[]); ap.add_argument("--out")
    a = ap.parse_args()
    sys.exit(build(a) if a.cmd == "build" else compare(a))
