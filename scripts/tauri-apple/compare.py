#!/usr/bin/env python3
"""10.INIX-745: compare a Linux-built Tauri .app with a Mac-built one. Python standard library only, so the Mac oracle runs the same code.

  compare.py manifest APP [-o FILE]           JSON facts of one bundle: files (type, mode, sha256 of non-code files), Info.plist,
                                              every Mach-O's slices (cpu, filetype, LC_BUILD_VERSION, dylibs, rpaths) and code signature
                                              (CodeDirectory version, flags, identifier, team, hash type, runtime, entitlements, CMS or ad hoc),
                                              and the sealed resource list of _CodeSignature/CodeResources
  compare.py diff LINUX MAC [--expect K=WHY] [--extra-dylib NAME]   each of LINUX and MAC is an APP or a manifest JSON; prints every difference as
                                              SAME/DIFF per area and exits 1 when an area differs that no --expect names. --expect takes an
                                              area key (for example signature.cms or macho.sdk) and the reason it may differ.
"""
import argparse, hashlib, json, os, plistlib, stat, struct, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bundle"))
import common  # noqa: E402  scripts/bundle/common.py: Mach-O reader

PLATFORM = {1: "macos", 2: "ios", 6: "maccatalyst", 7: "iossimulator"}
LC_CODE_SIGNATURE = 0x1D


def _thin_parts(d):
    if d[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        wide = d[3] == 0xbf; n = struct.unpack(">I", d[4:8])[0]; sz = 32 if wide else 20
        for i in range(n):
            e = d[8 + i * sz:8 + (i + 1) * sz]
            off, size = (struct.unpack(">QQ", e[8:24]) if wide else struct.unpack(">II", e[8:16]))
            yield d[off:off + size]
    else:
        yield d


def code_signature(m):
    """the embedded signature of one thin Mach-O, as facts that do not depend on the bytes signed"""
    if m[:4] != b"\xcf\xfa\xed\xfe":
        return None
    ncmds = struct.unpack("<I", m[16:20])[0]; p = 32; sig = None
    for _ in range(ncmds):
        cmd, size = struct.unpack("<2I", m[p:p + 8])
        if cmd == LC_CODE_SIGNATURE:
            off, sz = struct.unpack("<2I", m[p + 8:p + 16]); sig = m[off:off + sz]
        p += size
    if sig is None:
        return {"signed": False}
    magic, _, count = struct.unpack(">3I", sig[:12])
    if magic != 0xfade0cc0:
        return {"signed": False, "error": f"superblob magic {magic:#x}"}
    out = {"signed": True, "slots": [], "cms": None, "entitlements": None, "der_entitlements": False, "requirements_len": None}
    for i in range(count):
        typ, off = struct.unpack(">2I", sig[12 + 8 * i:20 + 8 * i])
        bmagic, blen = struct.unpack(">2I", sig[off:off + 8]); blob = sig[off:off + blen]
        out["slots"].append(typ)
        if typ == 0:
            out.update(_code_directory(blob))
        elif typ == 2:
            out["requirements_len"] = blen
        elif typ == 5:
            out["entitlements"] = plistlib.loads(blob[8:]) if blen > 8 else {}
        elif typ == 7:
            out["der_entitlements"] = True
        elif typ == 0x10000:
            out["cms"] = "adhoc (empty)" if blen <= 8 else "present"
        elif 0x1000 <= typ < 0x1005:
            out.setdefault("alternate_cd_hash_types", []).append(_code_directory(blob)["hash_type"])
    out["slots"].sort()
    return out


def _code_directory(b):
    magic, length, version, flags, hash_off, ident_off, nspecial, ncode, limit, hsize, htype, platform, pshift = struct.unpack(">9I4B", b[:40])
    o = {"cd_version": hex(version), "flags": flags, "identifier": b[ident_off:].split(b"\0")[0].decode(), "special_slots": nspecial,
         "hash_type": {1: "sha1", 2: "sha256"}.get(htype, htype), "page_size": 1 << pshift if pshift else 0, "team": None}
    if version >= 0x20200:
        team_off = struct.unpack(">I", b[48:52])[0]
        if team_off:
            o["team"] = b[team_off:].split(b"\0")[0].decode()
    if version >= 0x20400:
        o["exec_seg_flags"] = struct.unpack(">Q", b[80:88])[0]
    if version >= 0x20500:
        rt = struct.unpack(">I", b[88:92])[0]
        o["runtime"] = f"{rt >> 16}.{(rt >> 8) & 255}.{rt & 255}"
    names = {0x10000: "runtime", 0x2: "adhoc", 0x20000: "linker-signed", 0x800: "library-validation", 0x200: "kill", 0x400: "hard"}
    o["flag_names"] = sorted(n for bit, n in names.items() if flags & bit)
    return o


def manifest(app):
    app = os.path.abspath(app)
    files = {}; machos = {}
    for root, dirs, names in os.walk(app):
        dirs.sort()
        for n in sorted(dirs + names):
            full = os.path.join(root, n); rel = os.path.relpath(full, app); st = os.lstat(full)
            if stat.S_ISLNK(st.st_mode):
                files[rel] = {"type": "link", "target": os.readlink(full)}
            elif stat.S_ISDIR(st.st_mode):
                files[rel] = {"type": "dir"}
            else:
                with open(full, "rb") as f:
                    d = f.read()
                e = {"type": "file", "exec": bool(st.st_mode & 0o111)}
                if common.slices(full):
                    e["type"] = "macho"
                    sl = []
                    for i, (part, (cpu, uuid, ft)) in enumerate(zip(_thin_parts(d), common.slices(full))):
                        mi = common.macho(full, i)
                        sl.append({"cpu": cpu, "filetype": ft, "platform": PLATFORM.get(mi["platform"], mi["platform"]), "minos": mi["minos"],
                                   "sdk": mi["sdk"], "dylibs": mi["deps"], "rpaths": mi["rpaths"], "signature": code_signature(part)})
                    machos[rel] = sl
                elif rel.endswith("_CodeSignature/CodeResources") or rel == "Contents/CodeResources":
                    e["sha256"] = None   # depends on the signed bytes; the sealed file list is compared below
                else:
                    e["sha256"] = hashlib.sha256(d).hexdigest()
                files[rel] = e
    # macOS bundles keep these under Contents/; iOS bundles at the top (10.INIX-781)
    top = os.path.join(app, "Contents") if os.path.isdir(os.path.join(app, "Contents")) else app
    info = None; ip = os.path.join(top, "Info.plist")
    if os.path.exists(ip):
        with open(ip, "rb") as f:
            info = plistlib.load(f)
    sealed = None; cr = os.path.join(top, "_CodeSignature", "CodeResources")
    if os.path.exists(cr):
        with open(cr, "rb") as f:
            c = plistlib.load(f)
        sealed = {"files": sorted(c.get("files", {})), "files2": sorted(c.get("files2", {})), "rules": sorted(c.get("rules", {})),
                  "rules2": sorted(c.get("rules2", {}))}
    return {"app": os.path.basename(app), "files": files, "info_plist": info, "macho": machos, "sealed": sealed}


def _load(x):
    if os.path.isdir(x):
        return manifest(x)
    with open(x) as f:
        return json.load(f)


def _jsonable(v):
    return json.loads(json.dumps(v, default=lambda o: o.isoformat() if hasattr(o, "isoformat") else repr(o)))


def diff(a, b, expect, extra_dylibs=(), note=None):
    """extra_dylibs: library names (the framework or dylib file name) the Linux binary may load beyond the Mac one; any other difference
    in the library set still fails. note (10.INIX-782): optional callback (file, cpu, only_linux, only_mac) whose printing follows a failing
    macho.dylibs line; diagnostic only"""
    rows = []   # (area key, same?, detail)
    def add(key, va, vb, detail=None):
        same = va == vb
        rows.append((key, same, detail or ("" if same else f"linux={json.dumps(va, sort_keys=True)[:300]} mac={json.dumps(vb, sort_keys=True)[:300]}")))
    fa, fb = a["files"], b["files"]
    add("layout", sorted(fa), sorted(fb), None if sorted(fa) == sorted(fb) else f"only linux: {sorted(set(fa) - set(fb))} only mac: {sorted(set(fb) - set(fa))}")
    common_files = sorted(set(fa) & set(fb))
    add("file.types", {k: (fa[k]["type"], fa[k].get("exec"), fa[k].get("target")) for k in common_files},
        {k: (fb[k]["type"], fb[k].get("exec"), fb[k].get("target")) for k in common_files})
    hashed = [k for k in common_files if fa[k].get("sha256") and fb[k].get("sha256")]
    bad = [k for k in hashed if fa[k]["sha256"] != fb[k]["sha256"]]
    rows.append(("file.contents", not bad, f"{len(hashed)} non-code files, differ: {bad}" if bad else f"{len(hashed)} non-code files equal"))
    ia, ib = _jsonable(a["info_plist"]), _jsonable(b["info_plist"])
    keys = sorted(set(ia or {}) | set(ib or {}))
    dk = [k for k in keys if (ia or {}).get(k) != (ib or {}).get(k)]
    rows.append(("info_plist", not dk, f"{len(keys)} keys equal" if not dk else "; ".join(f"{k}: linux={(ia or {}).get(k)!r} mac={(ib or {}).get(k)!r}" for k in dk)))
    for k in sorted(set(a["macho"]) | set(b["macho"])):
        sa, sb = a["macho"].get(k), b["macho"].get(k)
        if sa is None or sb is None:
            rows.append((f"macho", False, f"{k}: only on {'mac' if sa is None else 'linux'}")); continue
        add("macho.slices", [s["cpu"] for s in sa], [s["cpu"] for s in sb], None)
        for x, y in zip(sa, sb):
            t = f"{k} [{x['cpu']}]"
            for f in ("filetype", "platform", "minos", "sdk", "rpaths"):
                key = f"macho.{f}"
                same = x[f] == y[f]
                rows.append((key, same, f"{t}: {x[f]}" if same else f"{t}: linux={x[f]} mac={y[f]}"))
            # the set of libraries; their load-command order is the linker's (two-level namespace binds each symbol to its library)
            only_l = sorted(set(x["dylibs"]) - set(y["dylibs"])); only_m = sorted(set(y["dylibs"]) - set(x["dylibs"]))
            allowed = [d for d in only_l if d.rsplit("/", 1)[-1] in extra_dylibs]
            same = not only_m and len(allowed) == len(only_l)
            rows.append(("macho.dylibs", same, (f"{t}: {len(y['dylibs'])} libraries" + (f", plus allowed {allowed}" if allowed else "")) if same else
                         f"{t}: only linux {only_l} only mac {only_m}", (k, x["cpu"], only_l, only_m)))
            rows.append(("macho.dylib_order", x["dylibs"] == y["dylibs"], f"{t}: same order" if x["dylibs"] == y["dylibs"] else f"{t}: same libraries, other load order"))
            ga, gb = x["signature"] or {}, y["signature"] or {}
            for f in ("signed", "identifier", "flag_names", "hash_type", "page_size", "team", "entitlements", "der_entitlements", "slots", "cms",
                      "runtime", "exec_seg_flags", "special_slots", "cd_version", "requirements_len", "alternate_cd_hash_types"):
                va, vb = _jsonable(ga.get(f)), _jsonable(gb.get(f))
                same = va == vb
                rows.append((f"signature.{f}", same, f"{t}: {va}" if same else f"{t}: linux={va} mac={vb}"))
    ca, cb = a.get("sealed"), b.get("sealed")
    if ca or cb:
        for f in ("files", "files2", "rules", "rules2"):
            va, vb = (ca or {}).get(f), (cb or {}).get(f)
            same = va == vb
            rows.append((f"sealed.{f}", same, f"{len(va or [])} entries" if same else f"only linux: {sorted(set(va or []) - set(vb or []))} only mac: {sorted(set(vb or []) - set(va or []))}"))
    fail = False
    for key, same, detail, *more in rows:
        if same:
            print(f"SAME  {key:28} {detail}")
        elif key in expect:
            print(f"EXPECTED {key:25} {detail}  ({expect[key]})")
        else:
            print(f"DIFF  {key:28} {detail}"); fail = True
            if more and note:   # 10.INIX-782: which symbols bind to the extra libraries
                try:
                    note(*more[0])
                except Exception as e:
                    print(f"      (binding note failed: {e})")
    print("RESULT:", "DIFF" if fail else "EQUAL (apart from the expected differences listed)")
    return 1 if fail else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("manifest"); m.add_argument("app"); m.add_argument("-o")
    d = sub.add_parser("diff"); d.add_argument("linux"); d.add_argument("mac"); d.add_argument("--expect", action="append", default=[])
    d.add_argument("--extra-dylib", action="append", default=[], help="a library name the Linux binary may load in addition")
    a = ap.parse_args()
    if a.cmd == "manifest":
        s = json.dumps(_jsonable(manifest(a.app)), indent=1, sort_keys=True)
        if a.o:
            with open(a.o, "w") as f:
                f.write(s + "\n")
        else:
            print(s)
        return 0
    exp = {}
    for e in a.expect:
        k, _, why = e.partition("="); exp[k] = why or "expected"
    return diff(_load(a.linux), _load(a.mac), exp, a.extra_dylib)


if __name__ == "__main__":
    sys.exit(main())
