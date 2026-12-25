#!/usr/bin/env python3 -I
"""INIX-054: what simulator material exists on disk, and for which CPU (read-only probe).

  python3 -I scripts/sim-x86-linux/probe.py OUT.json [--downloads DIR]
  python3 -I scripts/sim-x86-linux/probe.py --self-test

Reads the Xcode 27 Cirrus SDK and platform trees; runs nothing from them.
"""
import json, os, re, shutil, struct, sys, tempfile

CPU = {0x01000007: "x86_64", 0x0100000C: "arm64", 0x00000007: "i386", 0x01000017: "metal-air", 0x0200000C: "arm64_32"}
NAMES = re.compile(r"dyld_sim|launchd_sim|CoreSimulator|SimulatorKit|SpringBoard|\.simruntime$|^RuntimeRoot$")
NEEDS = re.compile(rb"_(?:bootstrap_\w+|xpc_\w+|mach_msg\w*|voucher_\w+)")
SIMS = ["iPhoneSimulator", "AppleTVSimulator", "WatchSimulator", "XRSimulator"]


def archs(path):
    """CPU names of a Mach-O file (thin or fat), or None if it is not one."""
    with open(path, "rb") as f:
        return archs_f(f)


def archs_f(f):
    """Same, from a file object positioned at the file start (INIX-441: runtime images are read in place)."""
    if True:
        h = f.read(8)
        if h[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
            n = struct.unpack(">I", h[4:])[0]
            if n > 16:
                return None
            sz = 32 if h[3] == 0xBF else 20
            out = []
            for _ in range(n):
                ct, st = struct.unpack(">II", f.read(8))
                f.read(sz - 8)
                name = CPU.get(ct, hex(ct))
                out.append("arm64e" if name == "arm64" and (st & 0xFFFFFF) == 2 else name)
            return out
        if h[:4] in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
            return [CPU.get(struct.unpack("<I", h[4:])[0], "other")]
    return None


def scan(root):
    hist, names, total = {}, [], 0
    for d, _, fs in os.walk(root):
        for n in fs:
            p = os.path.join(d, n)
            if os.path.islink(p):
                continue
            if NAMES.search(n):
                names.append(os.path.relpath(p, root))
            try:
                a = archs(p)
            except OSError:
                continue
            if a:
                total += 1
                k = "+".join(sorted(a))
                hist[k] = hist.get(k, 0) + 1
    return {"macho_files": total, "arch_sets": dict(sorted(hist.items())), "service_name_hits": sorted(names)}


def tbd_targets(path):
    for line in open(path, encoding="utf-8", errors="replace"):
        if line.startswith("targets:"):
            return line.split("[", 1)[1].split("]")[0].replace(" ", "").split(",")
    return []


def probe(dl):
    cx = os.path.join(dl, "xcode-27-cirrus")
    res = {"schema": "inix-054-v1", "sdk_source": "xcode-27-cirrus (Xcode 27.0 SDKs)", "platforms": {}}
    for s in SIMS:
        sdk = os.path.join(cx, "sdks", s + ".platform/Developer/SDKs", s + ".sdk")
        tr = os.path.join(sdk, "sbin/launchd_sim_trampoline")
        e = {"sdk_present": os.path.isdir(sdk)}
        if os.path.isfile(tr):
            blob = open(tr, "rb").read()
            e["launchd_sim_trampoline_archs"] = archs(tr)
            e["trampoline_imports"] = sorted({m.decode() for m in NEEDS.findall(blob)})
        tbd = os.path.join(sdk, "usr/lib/libSystem.tbd")
        e["libSystem_tbd_targets"] = tbd_targets(tbd) if os.path.isfile(tbd) else None
        e["sdk_scan"] = scan(sdk) if e["sdk_present"] else None
        pdev = os.path.join(cx, "platform-dev/Platforms", s + ".platform/Developer")
        e["platform_dev_scan"] = scan(pdev) if os.path.isdir(pdev) else None
        res["platforms"][s] = e
    res["host"] = {k: shutil.which(k) for k in ("darling", "qemu-system-aarch64", "qemu-aarch64")}
    res["host"]["dev_kvm"] = os.path.exists("/dev/kvm")
    P = res["platforms"].values()
    res["verdict"] = {
        "runtime_images_on_disk": any(p["sdk_scan"] and p["sdk_scan"]["service_name_hits"] and
                                      any(re.search(r"dyld_sim|CoreSimulator|SimulatorKit|SpringBoard|simruntime", h) for h in p["sdk_scan"]["service_name_hits"]) for p in P),
        "x86_64_slice_in_any_service_binary": any("x86_64" in (p.get("launchd_sim_trampoline_archs") or []) for p in P),
        "x86_64_in_sdk_tbd_stubs": all("x86_64-" in ",".join(p["libSystem_tbd_targets"] or []) for p in P if p["sdk_present"]),
    }
    return res


def self_test():
    with tempfile.TemporaryDirectory() as t:
        thin = os.path.join(t, "thin")
        open(thin, "wb").write(b"\xcf\xfa\xed\xfe" + struct.pack("<I", 0x01000007) + b"\0" * 24)
        fat = os.path.join(t, "fat")
        open(fat, "wb").write(b"\xca\xfe\xba\xbe" + struct.pack(">I", 2) + struct.pack(">IIIII", 0x0100000C, 0, 0, 0, 0) + struct.pack(">IIIII", 0x0100000C, 2, 0, 0, 0))
        junk = os.path.join(t, "launchd_sim")
        open(junk, "wb").write(b"text _xpc_create_from_plist")
        tbd = os.path.join(t, "x.tbd")
        open(tbd, "w").write("targets:  [ x86_64-ios-simulator, arm64-ios-simulator ]\n")
        assert archs(thin) == ["x86_64"], archs(thin)
        assert archs(fat) == ["arm64", "arm64e"], archs(fat)
        assert archs(junk) is None
        assert tbd_targets(tbd) == ["x86_64-ios-simulator", "arm64-ios-simulator"]
        s = scan(t)
        assert s["macho_files"] == 2 and s["arch_sets"] == {"arm64+arm64e": 1, "x86_64": 1}, s
        assert s["service_name_hits"] == ["launchd_sim"], s
        assert NEEDS.findall(open(junk, "rb").read()) == [b"_xpc_create_from_plist"]
    print("sim-x86-linux self-test: 5 checks ok")


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        self_test()
        sys.exit(0)
    dl = os.environ.get("INIX_DOWNLOADS", os.path.expanduser("~/.inix/downloads"))
    if "--downloads" in sys.argv:
        dl = sys.argv[sys.argv.index("--downloads") + 1]
    r = probe(dl)
    json.dump(r, open(sys.argv[1], "w"), indent=1, sort_keys=True)
    print(json.dumps(r["verdict"]))
