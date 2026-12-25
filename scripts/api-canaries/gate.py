#!/usr/bin/env python3 -I
"""Latest-SDK acceptance gate (5.INIX-028).

  python3 -I scripts/api-canaries/gate.py check --binary EXE --platform ios [--floor 27.0] [--results run-results.json]
  python3 -I scripts/api-canaries/gate.py --self-test

Reads the LC_BUILD_VERSION of a thin 64-bit Mach-O and its defined symbols. Fails (exit 1) when the platform
differs, the recorded SDK version is below the floor, a canary symbol for the platform is missing, or (with
--results) a canary has no recorded availability text matching its expectation. Floors come from
examples/api-canaries/canaries.json (copied from the platform matrix) and --floor overrides them.
"""
import argparse, json, os, re, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
MANIFEST = os.path.join(ROOT, "examples/api-canaries/canaries.json")
PLATFORM_IDS = {"macos": 1, "ios": 2, "tvos": 3, "watchos": 4, "xros": 11}
LC_SYMTAB, LC_BUILD_VERSION = 0x2, 0x32


def vtuple(s):
    return tuple(int(x) for x in (s.split(".") + ["0", "0"])[:3])


def parse_macho(data):
    """Return (platform_id, minos, sdk, defined_symbols) of a thin little-endian Mach-O: 64-bit, or 32-bit (arm64_32)."""
    magic = struct.unpack_from("<I", data)[0] if len(data) >= 4 else 0
    if len(data) < 32 or magic not in (0xFEEDFACF, 0xFEEDFACE):
        raise ValueError("not a thin little-endian Mach-O")
    wide = magic == 0xFEEDFACF
    ncmds = struct.unpack_from("<I", data, 16)[0]
    off, bv, syms = (32 if wide else 28), None, set()
    ver = lambda v: (v >> 16, (v >> 8) & 0xFF, v & 0xFF)
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, off)
        if cmd == LC_BUILD_VERSION:
            p, minos, sdk = struct.unpack_from("<III", data, off + 8)
            bv = (p, ver(minos), ver(sdk))
        elif cmd == LC_SYMTAB:
            symoff, nsyms, stroff, strsize = struct.unpack_from("<IIII", data, off + 8)
            strtab = data[stroff:stroff + strsize]
            for i in range(nsyms):
                strx, ntype = struct.unpack_from("<IB", data, symoff + (16 if wide else 12) * i)
                if ntype & 0x01 and (ntype & 0x0E) == 0x0E:  # N_EXT and N_SECT: defined, external
                    syms.add(strtab[strx:strtab.index(b"\0", strx)].decode().lstrip("_"))
        off += size
    if bv is None:
        raise ValueError("no LC_BUILD_VERSION")
    return bv[0], bv[1], bv[2], syms


def check(data, platform, manifest, floor=None, results=None):
    """Return a list of failure strings; empty means the gate passes."""
    errs = []
    plat = manifest["platforms"][platform]
    floor = floor or plat["sdk_floor"]
    try:
        pid, minos, sdk, syms = parse_macho(data)
    except (ValueError, struct.error) as e:
        return [f"unreadable Mach-O: {e}"]
    if pid != PLATFORM_IDS[platform]:
        errs.append(f"LC_BUILD_VERSION platform {pid}, expected {PLATFORM_IDS[platform]} ({platform})")
    if sdk < vtuple(floor):
        errs.append(f"SDK {'.'.join(map(str, sdk[:2]))} is below the {plat['label']} floor {floor}")
    for c in manifest["canaries"]:
        if c["symbol"] not in syms:
            errs.append(f"canary {c['id']} missing (symbol {c['symbol']})")
        if results is not None:
            r = results.get(c["id"], {})
            if not r.get("availability") or c["availability_expect"] not in r["availability"]:
                errs.append(f"canary {c['id']}: no recorded availability containing '{c['availability_expect']}'")
    return errs


def synth(platform_id, sdk, symbols, wide=True):
    """Build a minimal Mach-O image for the self-test."""
    strtab = b"\0" + b"".join(("_" + s).encode() + b"\0" for s in symbols)
    idx, pos = [], 1
    for s in symbols:
        idx.append(pos); pos += len(s) + 2
    nl = b"".join(struct.pack("<IBBHQ" if wide else "<IBBHI", i, 0x0F, 1, 0, 0x1000) for i in idx)
    enc = lambda v: (v[0] << 16) | (v[1] << 8) | v[2]
    bvc = struct.pack("<IIIIII", LC_BUILD_VERSION, 24, platform_id, enc((17, 0, 0)), enc(sdk), 0)
    hdr_len = (32 if wide else 28) + len(bvc) + 24
    symc = struct.pack("<IIIIII", LC_SYMTAB, 24, hdr_len, len(symbols), hdr_len + len(nl), len(strtab))
    head = struct.pack("<IiiIIIII", 0xFEEDFACF, 0x0100000C, 0, 2, 2, len(bvc) + len(symc), 0, 0) if wide else struct.pack("<IiiIIII", 0xFEEDFACE, 0x0200000C, 1, 2, 2, len(bvc) + len(symc), 0)
    return head + bvc + symc + nl + strtab


def self_test():
    m = json.load(open(MANIFEST))
    allsyms = [c["symbol"] for c in m["canaries"]]
    res = {c["id"]: {"availability": c["availability_expect"]} for c in m["canaries"]}
    ok = synth(2, (27, 0, 0), allsyms)
    def expect(label, errs, want):
        if (want is None) != (not errs) or (want and not any(want in e for e in errs)):
            sys.exit(f"self-test FAIL: {label}: wanted {want!r}, got {errs}")
        print(f"self-test ok: {label}")
    expect("27.0 binary passes with floor 27.0", check(ok, "ios", m, "27.0", res), None)
    expect("27.0 binary fails with floor 27.1", check(ok, "ios", m, "27.1", res), "below the iOS floor 27.1")
    expect("manifest iOS floor 27.1 rejects a 27.0 binary", check(ok, "ios", m), "below the iOS floor 27.1")
    expect("27.1 binary passes the manifest floor", check(synth(2, (27, 1, 0), allsyms), "ios", m, None, res), None)
    expect("old SDK 26.0 fails", check(synth(2, (26, 0, 0), allsyms), "ios", m, "27.0"), "below")
    expect("missing canary fails", check(synth(2, (27, 0, 0), allsyms[1:]), "ios", m, "27.0"), f"canary {m['canaries'][0]['id']} missing")
    expect("no canaries at all fails", check(synth(2, (27, 0, 0), []), "ios", m, "27.0"), "missing")
    expect("wrong platform fails", check(ok, "tvos", m, "27.0"), "platform 2, expected 3")
    expect("missing availability record fails", check(ok, "ios", m, "27.0", {}), "no recorded availability")
    expect("32-bit arm64_32 binary passes with floor 27.0", check(synth(4, (27, 0, 0), allsyms, wide=False), "watchos", m, "27.0", res), None)
    expect("32-bit binary with a missing canary fails", check(synth(4, (27, 0, 0), allsyms[1:], wide=False), "watchos", m, "27.0"), f"canary {m['canaries'][0]['id']} missing")
    expect("garbage fails", check(b"\x7fELF" + bytes(40), "ios", m, "27.0"), "unreadable")
    mt = open(os.path.join(ROOT, m["matrix"]), encoding="utf-8").read()
    for pid, p in m["platforms"].items():
        row = re.search(r"^\| " + p["matrix_row"] + r" \| ([0-9.]+)", mt, re.M)
        if not row or vtuple(row.group(1)) != vtuple(p["sdk_floor"]):
            sys.exit(f"self-test FAIL: floor for {pid} ({p['sdk_floor']}) differs from the platform matrix ({row and row.group(1)})")
    print("self-test ok: floors equal the platform matrix section 2.2")
    print("self-test passed")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("check")
    c.add_argument("--binary", required=True); c.add_argument("--platform", required=True, choices=sorted(PLATFORM_IDS))
    c.add_argument("--floor"); c.add_argument("--results"); c.add_argument("--manifest", default=MANIFEST)
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.cmd != "check":
        ap.error("use 'check' or --self-test")
    errs = check(open(a.binary, "rb").read(), a.platform, json.load(open(a.manifest)), a.floor, json.load(open(a.results)) if a.results else None)
    for e in errs:
        print("GATE FAIL:", e)
    if errs:
        sys.exit(1)
    print(f"GATE PASS: {a.binary} ({a.platform}, floor {a.floor or 'manifest'})")


if __name__ == "__main__":
    main()
