#!/usr/bin/env python3 -I
"""Native Linux `metal` stand-in backed by scripts/appletools/msl.py (no Wine, no metal.exe).

Supports the invocations Swift Build and inix-xcodebuild emit:
  metal --version | -v
  metal -c [options] X.metal -o X.air [-MF X.d]
  metal [options] X.metal -o default.metallib
  metal [options] A.air ... -o default.metallib
"""
import base64, errno, hashlib, json, os, pathlib, re, shutil, stat, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
APPLETOOLS = os.path.normpath(os.path.join(HERE, "../../appletools"))
if APPLETOOLS not in sys.path:
    sys.path.insert(0, APPLETOOLS)

import metal as M, msl, mslparse, reflect

VERSION_STRING = "Apple metal version 32023.921 (metalfe-32023.921.6)"
SIDECAR_SUFFIX = ".inix.metallib"
SHADER_CACHE_ENV = "INIX_METAL_SHADER_CACHE"


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _normalize_cache_flags(argv):
    """Extract compiler flags that affect compilation output (excluding paths/depfiles)."""
    drop_with_val = {"-o", "-MF", "-MT", "-MQ"}
    keep = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in drop_with_val:
            i += 2
            continue
        if a.startswith("-o") and len(a) > 2:
            i += 1
            continue
        if a.startswith("-"):
            keep.append(a)
        i += 1
    return keep


CACHE_COMPILER_MODULES = (
    ("standin_metal", os.path.realpath(__file__)),
    ("metal", os.path.join(APPLETOOLS, "metal.py")),
    ("msl", os.path.join(APPLETOOLS, "msl.py")),
    ("mslparse", os.path.join(APPLETOOLS, "mslparse.py")),
    ("reflect", os.path.join(APPLETOOLS, "reflect.py")),
    ("bcw", os.path.join(APPLETOOLS, "bcw.py")),
    ("llir", os.path.join(APPLETOOLS, "llir.py")),
    ("bitcode", os.path.join(APPLETOOLS, "bitcode.py")),
    ("airv29", os.path.join(APPLETOOLS, "airv29.py")),
)


def _compiler_module_hashes():
    hashes = {}
    for name, path in CACHE_COMPILER_MODULES:
        with open(path, "rb") as fh:
            hashes[name] = _sha256(fh.read())
    return hashes


def shader_cache_key(
    source,
    platform,
    osver=None,
    *,
    src_name="",
    compile_only=False,
    driver_name=None,
    flags=(),
):
    """Compute a deterministic content-addressed SHA-256 key for a Metal shader compile."""
    src_bytes = source.encode("utf-8") if isinstance(source, str) else source
    payload = json.dumps(
        {
            "version": VERSION_STRING,
            "compiler_modules": _compiler_module_hashes(),
            "source_sha256": _sha256(src_bytes),
            "src_name": src_name or "",
            "platform": platform or "",
            "osver": str(osver) if osver is not None else "",
            "mode": "air" if compile_only else "metallib",
            "driver": driver_name or "",
            "flags": list(flags),
        },
        sort_keys=True,
    ).encode("utf-8")
    return _sha256(payload)


def _read_regular_bytes(path):
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode):
        raise OSError(f"not a regular file: {path}")
    with open(path, "rb") as fh:
        return fh.read()


def compile_source_cached(
    source,
    platform,
    src_name,
    *,
    compile_only=False,
    driver_name=None,
    osver=None,
    flags=(),
    cache_dir=None,
):
    """Compile MSL source using `cache_dir` (content-addressed) when provided.

    Returns `(cache_key, hit, result)` where:
      - `result` for `compile_only=True` is `(air_bytes, sidecar_bytes)`.
      - `result` for `compile_only=False` is `(air_bytes, lib_bytes)`.
    Tampered or corrupt cache entries are treated as misses and cleanly rebuilt.
    """
    mode = "air" if compile_only else "metallib"
    key = shader_cache_key(
        source,
        platform,
        osver,
        src_name=src_name,
        compile_only=compile_only,
        driver_name=driver_name,
        flags=flags,
    )
    corrupt_entry = False
    if cache_dir:
        entry = os.path.join(cache_dir, key)
        meta_path = os.path.join(entry, "manifest.json")
        air_path = os.path.join(entry, "shader.air")
        second_name = "shader.inix.metallib" if compile_only else "default.metallib"
        second_path = os.path.join(entry, second_name)
        try:
            if os.path.exists(meta_path) and os.path.exists(air_path) and os.path.exists(second_path):
                meta = json.loads(_read_regular_bytes(meta_path).decode("utf-8"))
                air = _read_regular_bytes(air_path)
                second = _read_regular_bytes(second_path)
                expected_second_key = "sidecar_sha256" if compile_only else "lib_sha256"
                if (
                    isinstance(meta, dict)
                    and meta.get("key") == key
                    and meta.get("mode") == mode
                    and meta.get("air_sha256") == _sha256(air)
                    and meta.get(expected_second_key) == _sha256(second)
                ):
                    return key, True, (air, second)
                corrupt_entry = True
            elif os.path.lexists(entry):
                corrupt_entry = True
        except (OSError, ValueError, KeyError, TypeError):
            corrupt_entry = True

    if compile_only:
        air, funcs, refls, ov_maj = msl.compile_unit_native(
            source, platform, src_name, driver=False, osver=osver, include_reflection=True
        )
        sidecar_data = {
            "platform": platform,
            "osver": ov_maj,
            "funcs": [
                {
                    "name": f["name"],
                    "type": f["type"],
                    "bitcode": base64.b64encode(f["bitcode"]).decode("ascii"),
                    "consts": f.get("consts"),
                    "stage_in": f.get("stage_in"),
                    "layer": f.get("layer"),
                    "reflection": base64.b64encode(r).decode("ascii") if r is not None else None,
                }
                for f, r in zip(funcs, refls)
            ],
        }
        second = json.dumps(sidecar_data).encode("utf-8")
    else:
        drv = (driver_name, None) if driver_name else None
        air, second = msl.compile_library_native(source, platform, src_name, driver=drv, osver=osver)

    if cache_dir:
        tmp = None
        stale = None
        try:
            os.makedirs(cache_dir, exist_ok=True)
            entry = os.path.join(cache_dir, key)
            tmp = tempfile.mkdtemp(prefix=key + ".", dir=cache_dir)
            second_name = "shader.inix.metallib" if compile_only else "default.metallib"
            second_key = "sidecar_sha256" if compile_only else "lib_sha256"
            with open(os.path.join(tmp, "shader.air"), "wb") as af:
                af.write(air)
            with open(os.path.join(tmp, second_name), "wb") as sf:
                sf.write(second)
            manifest = {
                "key": key,
                "mode": mode,
                "air_sha256": _sha256(air),
                second_key: _sha256(second),
            }
            with open(os.path.join(tmp, "manifest.json"), "w", encoding="utf-8") as mf:
                json.dump(manifest, mf, sort_keys=True)
            if corrupt_entry:
                stale = tmp + ".stale"
                try:
                    os.replace(entry, stale)
                except OSError:
                    stale = None
            try:
                os.replace(tmp, entry)
                tmp = None
            except OSError as exc:
                if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY, errno.EISDIR):
                    raise
                # Another process installed this content-addressed entry concurrently.
        except OSError:
            pass
        finally:
            if tmp is not None:
                shutil.rmtree(tmp, ignore_errors=True)
            if stale is not None:
                shutil.rmtree(stale, ignore_errors=True)
    return key, False, (air, second)

_VERSION_MIN_FLAGS = (
    ("-miphonesimulator-version-min=", "iphonesimulator27"),
    ("-mios-simulator-version-min=", "iphonesimulator27"),
    ("-mios-version-min=", "iphoneos27"),
    ("-miphoneos-version-min=", "iphoneos27"),
    ("-mtvsimulator-version-min=", "appletvsimulator27"),
    ("-mtvos-simulator-version-min=", "appletvsimulator27"),
    ("-mappletvsimulator-version-min=", "appletvsimulator27"),
    ("-mtvos-version-min=", "appletvos27"),
    ("-mappletvos-version-min=", "appletvos27"),
    ("-mxrsimulator-version-min=", "xrsimulator27"),
    ("-mxros-simulator-version-min=", "xrsimulator27"),
    ("-mvisionos-simulator-version-min=", "xrsimulator27"),
    ("-mxros-version-min=", "xros27"),
    ("-mvisionos-version-min=", "xros27"),
    ("-mmacosx-version-min=", "macosx27"),
    ("-mmacos-version-min=", "macosx27"),
)


def _target_from_argv(argv):
    """Return (platform, osver_str) parsed from argv, or (None, None) if no target flag was passed."""
    triple = ""
    min_plat = None
    min_ver = None
    for i, a in enumerate(argv):
        if a == "-target" and i + 1 < len(argv):
            triple = argv[i + 1].lower()
        elif a.startswith("-target="):
            triple = a.split("=", 1)[1].lower()
        else:
            for prefix, plat in _VERSION_MIN_FLAGS:
                if a.startswith(prefix):
                    min_plat = plat
                    min_ver = a[len(prefix):] or None
                    break
    if not triple and not min_plat:
        return None, None
    m = re.search(r"(?:macosx|macos|ios|tvos|xros|visionos)(\d+(?:\.\d+)*)", triple)
    osver = min_ver or (m.group(1) if m else None)
    # Check -target for macabi / simulator BEFORE falling back to -m*-version-min=.
    if "macabi" in triple:
        maj = int(osver.split(".")[0]) if osver else 26
        return ("maccatalyst27d27" if maj >= 27 else "maccatalyst27"), osver
    if "simulator" in triple:
        if "tvos" in triple or min_plat in ("appletvos27", "appletvsimulator27"):
            return "appletvsimulator27", osver
        if "xros" in triple or "visionos" in triple or min_plat in ("xros27", "xrsimulator27"):
            return "xrsimulator27", osver
        return "iphonesimulator27", osver
    if min_plat:
        return min_plat, osver
    if "ios" in triple:
        return "iphoneos27", osver
    if "tvos" in triple:
        return "appletvos27", osver
    if "xros" in triple or "visionos" in triple:
        return "xros27", osver
    return "macosx27", osver


def _parse_args(argv):
    compile_only = False
    out_path = None
    dep_path = None
    inputs = []
    skip = {"-o", "-MF", "-MT", "-MQ", "-isysroot", "-target", "-I", "-F", "-D", "-U", "-std", "-x", "-include", "-sdk", "-N"}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "-c":
            compile_only = True
        elif a == "-o" and i + 1 < len(argv):
            out_path = argv[i + 1]; i += 1
        elif a.startswith("-o") and len(a) > 2:
            out_path = a[2:]
        elif a == "-MF" and i + 1 < len(argv):
            dep_path = argv[i + 1]; i += 1
        elif a in skip and i + 1 < len(argv):
            i += 1
        elif a.startswith("-"):
            pass
        else:
            inputs.append(a)
        i += 1
    return compile_only, out_path, dep_path, inputs


def _write_depfile(dep_path, out_path, src_paths):
    os.makedirs(os.path.dirname(os.path.abspath(dep_path)), exist_ok=True)
    with open(dep_path, "w") as f:
        f.write(f"{out_path}: {' '.join(src_paths)}\n")


def _link_airs(tool, air_paths, out_path, platform, osver, driver=False):
    funcs = []
    refls = []
    inferred_plat = None
    inferred_osver = None
    for p in air_paths:
        sidecar = p + SIDECAR_SUFFIX
        if not os.path.isfile(sidecar):
            print(f"{tool}: error: cannot link {p} natively without compile metadata ({SIDECAR_SUFFIX})", file=sys.stderr)
            return 1
        with open(sidecar, "r", encoding="utf-8") as sf:
            sc = json.load(sf)
        if inferred_plat is None:
            inferred_plat = sc.get("platform")
        if inferred_osver is None:
            inferred_osver = sc.get("osver")
        for f in sc.get("funcs", []):
            funcs.append({
                "name": f["name"],
                "type": f["type"],
                "bitcode": base64.b64decode(f["bitcode"]),
                "consts": [tuple(c) for c in f["consts"]] if f.get("consts") else None,
                "stage_in": [tuple(s) for s in f["stage_in"]] if f.get("stage_in") else None,
                "layer": f.get("layer"),
            })
            if driver:
                if f.get("reflection") is None:
                    print(f"{tool}: error: missing driver reflection for function {f['name']} in {p}", file=sys.stderr)
                    return 1
                refls.append(base64.b64decode(f["reflection"]))
    if not funcs:
        print(f"{tool}: error: no Metal functions found in inputs", file=sys.stderr)
        return 1
    plat = platform or inferred_plat or "macosx27"
    ov_raw = osver if osver is not None else inferred_osver
    ov_maj = int(str(ov_raw).split(".")[0]) if ov_raw is not None else None
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    drv = (os.path.basename(out_path), refls, None) if driver else None
    lib = M.pack_multi(funcs, plat, driver=drv, osver=ov_maj)
    with open(out_path, "wb") as of:
        of.write(lib)
    return 0


def main(tool, argv):
    if "--version" in argv or "-v" in argv:
        print(VERSION_STRING)
        return 0
    compile_only, out_path, dep_path, inputs = _parse_args(argv)
    if not inputs:
        print(f"{tool}: error: no input files", file=sys.stderr)
        return 1
    if not out_path:
        print(f"{tool}: error: missing -o output path", file=sys.stderr)
        return 1
    platform, osver = _target_from_argv(argv)
    if tool == "metallib" or (not compile_only and all(p.endswith(".air") for p in inputs)):
        return _link_airs(tool, inputs, out_path, platform, osver, driver=(tool == "metal"))
    metal_inputs = [p for p in inputs if p.endswith(".metal")]
    if len(metal_inputs) != 1:
        print(f"{tool}: error: native Metal stand-in expects one .metal input per compile (got {len(metal_inputs)})", file=sys.stderr)
        return 1
    src_path = metal_inputs[0]
    plat = platform or "macosx27"
    cache_dir = os.environ.get(SHADER_CACHE_ENV, "") or None
    cache_flags = _normalize_cache_flags(argv)
    driver_name = None if compile_only else os.path.basename(out_path)
    try:
        with open(src_path, "r", encoding="utf-8") as sf:
            source = sf.read()
        _, _, (air, second) = compile_source_cached(
            source,
            plat,
            os.path.basename(src_path),
            compile_only=compile_only,
            driver_name=driver_name,
            osver=osver,
            flags=cache_flags,
            cache_dir=cache_dir,
        )
    except (OSError, msl.Unsupported, mslparse.ParseError, reflect.Unsupported) as e:
        print(f"{tool}: error: {e}", file=sys.stderr)
        return 1
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    if compile_only:
        with open(out_path, "wb") as of:
            of.write(air)
        with open(out_path + SIDECAR_SUFFIX, "wb") as sf:
            sf.write(second)
        if dep_path:
            _write_depfile(dep_path, out_path, [src_path])
    else:
        with open(out_path, "wb") as of:
            of.write(second)
    return 0


def self_test():
    repo = os.path.normpath(os.path.join(HERE, "../../.."))
    shader = os.path.join(repo, "examples/ios-ipados-lab/Resources/Lab.metal")
    with tempfile.TemporaryDirectory() as d:
        assert main("metal", ["--version"]) == 0
        assert subprocess.run([sys.executable, "-I", os.path.join(HERE, "metallib.py"), "--version"], check=False).returncode == 0
        # 1. Target parsing: simulator/macabi in -target win over -m*-version-min=, and deployment version is preserved.
        assert _target_from_argv(["-mios-version-min=17.0", "-target", "air64-apple-ios17.0-simulator"]) == ("iphonesimulator27", "17.0")
        assert _target_from_argv(["-mios-version-min=26.0", "-target", "air64-apple-ios26.0-macabi"]) == ("maccatalyst27", "26.0")
        assert _target_from_argv(["-mmacosx-version-min=14.0"]) == ("macosx27", "14.0")
        assert _target_from_argv(["foo.air", "-o", "out.metallib"]) == (None, None)

        # 2. -c + driver link preserves deployment version and driver reflection sections (HDYN/RLST/UUID).
        air = os.path.join(d, "Lab.air")
        dep = os.path.join(d, "Lab.d")
        lib = os.path.join(d, "default.metallib")
        assert main("metal", ["-c", "-mios-version-min=17.0", "-target", "air64-apple-ios17.0", shader, "-o", air, "-MF", dep]) == 0
        assert os.path.isfile(air) and os.path.isfile(air + SIDECAR_SUFFIX) and os.path.isfile(dep)
        assert main("metal", ["-mios-version-min=17.0", "-target", "air64-apple-ios17.0", air, "-o", lib]) == 0
        raw_lib = open(lib, "rb").read()
        parsed = M.parse(raw_lib)
        assert parsed["os"] == 0x82 and parsed["os_version"] == 17
        assert {f["name"] for f in parsed["functions"]} == {"lab_fill", "lab_vertex"}
        assert b"HDYN" in raw_lib and b"RLST" in raw_lib and b"UUID" in raw_lib and b"RBUF" in raw_lib

        # 3. metallib without -target preserves platform/osver from the input .air sidecar.
        lib_tool = os.path.join(d, "tool.metallib")
        assert main("metallib", [air, "-o", lib_tool]) == 0
        parsed_tool = M.parse(open(lib_tool, "rb").read())
        assert parsed_tool["os"] == 0x82 and parsed_tool["os_version"] == 17

        # 4. macOS deployment version (14.0) and Mac Catalyst direct build.
        mac_lib = os.path.join(d, "mac.metallib")
        assert main("metal", ["-mmacosx-version-min=14.0", shader, "-o", mac_lib]) == 0
        parsed_mac = M.parse(open(mac_lib, "rb").read())
        assert parsed_mac["os"] == 0x81 and parsed_mac["os_version"] == 14
        lib2 = os.path.join(d, "direct.metallib")
        assert main("metal", ["-target", "air64-apple-ios27.0-macabi", shader, "-o", lib2]) == 0
        parsed_cat = M.parse(open(lib2, "rb").read())
        assert parsed_cat["os"] == 0x86 and parsed_cat["os_version"] == 27

        # 5. Function constants metadata (CNST) preserved across -c + link.
        fconst = os.path.join(repo, "examples/metal-wine-corpus/fconst.metal")
        assert os.path.isfile(fconst), f"missing {fconst}"
        fc_air = os.path.join(d, "fconst.air")
        fc_lib = os.path.join(d, "fconst.metallib")
        assert main("metal", ["-c", "-target", "air64-apple-ios27.0", fconst, "-o", fc_air]) == 0
        assert main("metal", ["-target", "air64-apple-ios27.0", fc_air, "-o", fc_lib]) == 0
        assert b"CNST" in open(fc_lib, "rb").read()

        # 6. Negative: unsupported shader fails cleanly.
        bad = os.path.join(d, "bad.metal")
        open(bad, "w").write("kernel void unsupported_fn(texture3d<float> t [[texture(0)]]) {}\n")
        assert main("metal", ["-c", bad, "-o", os.path.join(d, "bad.air")]) == 1
    print("metal stand-in self-test ok")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        sys.exit(self_test())
    if sys.argv[1:2] == ["--as-metallib"]:
        sys.exit(main("metallib", sys.argv[2:]))
    sys.exit(main("metal", sys.argv[1:]))
