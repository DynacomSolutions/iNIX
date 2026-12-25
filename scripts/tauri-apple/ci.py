#!/usr/bin/env python3
"""10.INIX-745: Tauri macOS .app bundles on Linux.

  ci.py cli --version V --home DIR       make sure Rust is there (PATH's cargo, else Rust 1.99.0 from a pinned rustup-init under DIR/rust, as
                                         scripts/cargo-apple/ci.py does) and build the patched tauri-cli V (build.sh) as DIR/tauri-V/cargo-tauri;
                                         prints KEY=VALUE lines (INIX_TAURI_BIN, INIX_TAURI_SHIMS, and CARGO_HOME, RUSTUP_HOME, INIX_RUST_BIN when
                                         it installed Rust) for the consumer setup action
  ci.py selftest                         `cli` with a stand-in for Rust and build.sh that prints to stdout as rustup does: stdout must stay
                                         KEY=VALUE lines only
  ci.py smoke --cli BIN --probe DIR --product NAME --target T --work DIR
                                         10.INIX-795: `BIN build --ci --target T --bundles app` of the Tauri project DIR (src-tauri), ad hoc signed;
                                         the .app must have the identifier, a macOS Mach-O of T's arch, an ad hoc signature with the hardened runtime
                                         and the entitlements, and sealed resources (no Mac record: another tauri-cli major)
  ci.py probe --oracle JSON --work DIR [--out results.json]
                                         `cargo tauri build --target T --bundles app` of examples/tauri-apple-probe for aarch64-apple-darwin
                                         with the tauri-cli on PATH, ad hoc signed, then compare.py diff of each .app with
                                         the Mac build of the same commit in JSON (mac_oracle.sh). Exit 1 when an area differs that EXPECT does
                                         not list. Needs the cargo-apple variables (setup components rust, tauri).
  ci.py resign --work DIR --app-dir DIR  10.INIX-802: on copies of the probe apps that `probe` built under --app-dir (aarch64), the
                                         `codesign` stand-in on PATH (INIX_RCODESIGN set) signs with allow-jit and then again without
                                         --entitlements: every slice must end with no entitlements and no DER entitlements, as Apple codesign
                                         --force, for the bare executable and the .app. A control shows rcodesign alone keeps allow-jit.
  ci.py install --work DIR --hfs-tools DIR [--cargo-target DIR] [--out results.json]
                                         10.INIX-755: install the probe as a user installs a Tauri macOS app, without a Mac. `cargo tauri build --bundles app`
                                         with createUpdaterArtifacts and a throwaway minisign key writes APP.app.tar.gz and its .sig; the signature must
                                         verify with minisign.py against the key of plugins.updater.pubkey, an altered archive and another key's signature
                                         must be refused; the archive unpacked with `tar` must equal the built .app; `codesign --verify --deep --strict`
                                         must accept it and refuse an altered resource; a dmg of the .app (dist.py dmg with the tools of dist.py hfs-tools, as consumers make it)
                                         attached by the Linux route of attach726.py must hold the same files and pass the same verify.
  ci.py launch --work DIR --hfs-tools DIR [--cargo-target DIR] [--only targz,dmg] [--require start|webview] [--seconds N] [--out results.json]
                                         10.INIX-924: the probe of examples/tauri-apple-probe/run-report.rs (src/main.rs of a copy; the shipped probe is unchanged) is built
                                         as in `install`, installed from the tar.gz and from the dmg, and started under dxrun (lshost and machbroker, as the
                                         14.INIX-814 gate runs wkprobe). With --inix-report it prints wk: created, setup, start, finish and js: Tauri made its
                                         window and WebView, the page loaded and its script ran. Needs setup components swift rust tauri dxrun.
  ci.py launch-selftest                  offline: the verdict on those lines accepts a full run and refuses each shortfall
  ci.py update --work DIR [--cargo-target DIR] [--only good,tampered,...] [--seconds N] [--out results.json]
                                         10.INIX-928: the installed probe updates itself under dxrun, as tauri-plugin-updater does. The run variant (run-report.rs with
                                         run-update.rs) is built as 0.1.0 and 0.2.0 with createUpdaterArtifacts and a throwaway key; 0.1.0, installed from its tar.gz, runs
                                         with --inix-update against a local server (127.0.0.1): it checks, downloads, verifies the minisign signature against its own
                                         plugins.updater.pubkey, replaces its bundle and starts 0.2.0, which finds its setting. A flipped byte in the archive and a
                                         signature of another key are refused at run time, the bundle unchanged. Needs setup components swift rust tauri dxrun.
  ci.py update-selftest                  offline: the verdict on the lines of the update driver accepts a full run and refuses each shortfall
  ci.py ios --oracle JSON --work DIR [--out results.json]
                                         10.INIX-781: Tauri iOS of examples/tauri-ios-probe with the cargo-tauri on PATH (setup components tauri,
                                         xcodeproj): `ios init --ci`, then `ios build --ci --target aarch64` unsigned, whose .xcarchive must equal the
                                         Mac build of the same commit (mac_oracle_ios.sh) apart from EXPECT_IOS; then signed with a throwaway CA
                                         (fake_apple.py: IOS_CERTIFICATE, IOS_MOBILE_PROVISION with an App Store profile), whose .ipa must carry the
                                         distribution signature, the profile and get-task-allow=false, beta-reports-active=true in the XML and DER
                                         entitlements; with a development profile instead the export must refuse.
"""
import argparse, importlib.util, json, os, plistlib, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
PROBE = os.path.join(REPO, "examples", "tauri-apple-probe", "src-tauri")
TARGETS = ("aarch64-apple-darwin",)   # 10.INIX-919: arm64 macOS only; smoke refuses x86_64 and universal targets
# Linux build vs the Mac build of the same probe commit (examples/tauri-apple-probe/mac-oracle.json); every other area must be equal
EXPECT = {
    "macho.dylib_order": "ld64.lld writes the LC_LOAD_DYLIB commands in another order than Apple's ld; symbols bind by library ordinal",
    "signature.page_size": "rcodesign 0.29 hashes 4096-byte pages; Apple codesign uses 16384 on arm64. Both verify; the consumer release jobs "
                           "re-sign with rcodesign on the Mac too, so their shipped apps have 4096",
}


def _cargo_apple_ci():
    spec = importlib.util.spec_from_file_location("cargo_apple_ci", os.path.join(REPO, "scripts", "cargo-apple", "ci.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


ENV_LINE = re.compile(r"^[A-Z_][A-Z0-9_]*=[^\n]*$")


def _rust_and_build(home, version):
    """Rust (if missing) and build.sh; returns (rust env additions, tauri-cli folder). INIX_TAURI_SELFTEST replaces both with a stand-in
    that prints rustup's own stdout line, as rustup-init and `rustup target add` do."""
    out = os.path.join(home, f"tauri-{version}")
    if os.environ.get("INIX_TAURI_SELFTEST"):
        subprocess.run(["sh", "-c", "echo '  1.99.0-x86_64-unknown-linux-gnu installed - rustc 1.99.0 (b940084d7 2026-09-28)'"], check=True)
        return {"CARGO_HOME": os.path.join(home, "rust", "cargo"), "RUSTUP_HOME": os.path.join(home, "rust", "rustup")}, out
    env = _cargo_apple_ci().rust(home)          # {} when PATH's cargo is used
    subprocess.run(["sh", os.path.join(HERE, "build.sh"), version, out], check=True, env={**os.environ, **env})
    return env, out


def cli(a):
    # setup.sh writes this command's stdout to $GITHUB_ENV, so stdout carries only KEY=VALUE lines. Child programs (rustup-init,
    # `rustup target add`, cargo) inherit fd 1, so it points at stderr while they run (10.INIX-780: rustup's "installed - rustc" line
    # broke the env file command).
    sys.stdout.flush()
    real = os.dup(1); os.dup2(2, 1)
    try:
        env, out = _rust_and_build(a.home, a.version)
    finally:
        sys.stdout.flush(); os.dup2(real, 1); os.close(real)
    lines = [f"INIX_TAURI_BIN={out}", f"INIX_TAURI_SHIMS={os.path.join(HERE, 'bin')}"]
    if env:
        lines += [f"CARGO_HOME={env['CARGO_HOME']}", f"RUSTUP_HOME={env['RUSTUP_HOME']}", f"INIX_RUST_BIN={os.path.join(env['CARGO_HOME'], 'bin')}"]
    bad = [l for l in lines if not ENV_LINE.match(l)]
    if bad:
        sys.exit(f"tauri-apple: not KEY=VALUE: {bad}")
    print("\n".join(lines))
    return 0


def selftest(a):
    """`ci.py cli` in a child with the stand-in: its stdout must be KEY=VALUE lines only (fails on the 10.INIX-780 behaviour)."""
    import tempfile
    with tempfile.TemporaryDirectory() as home:
        r = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "cli", "--version", "0.0.0", "--home", home],
                           capture_output=True, text=True, env={**os.environ, "INIX_TAURI_SELFTEST": "1"})
    lines = r.stdout.splitlines()
    bad = [l for l in lines if not ENV_LINE.match(l)]
    ok = r.returncode == 0 and lines and not bad and "installed - rustc" in r.stderr and any(l.startswith("INIX_TAURI_BIN=") for l in lines)
    sample = ("dyld chained import[0]\n  lib_ordinal = 3 (CFNetwork)\n  weak_import = 0\n  name_offset = 0 (_NSHTTPCookieName)\n"
              "Bind table:\nsegment  section            address    type       addend dylib            symbol\n"
              "__DATA_CONST __got              0x100004008 pointer         0 CFNetwork        _OBJC_CLASS_$_NSHTTPCookie\n"
              "__DATA __la_symbol_ptr  0x100008000 pointer         0 libSystem        _abort\n")
    pb = parse_bindings(sample)
    pok = pb == {"CFNetwork": ["_NSHTTPCookieName", "_OBJC_CLASS_$_NSHTTPCookie"], "libSystem": ["_abort"]} and _short("/usr/lib/libiconv.2.dylib") == "libiconv.2"
    print(f"tauri-apple selftest: binding parser {'PASS' if pok else 'FAIL'}: {pb}")
    ok = ok and pok
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, "System", "Library", "CoreServices"))
        json.dump({"Version": "27.1"}, open(os.path.join(t, "SDKSettings.json"), "w"))
        plistlib.dump({"ProductBuildVersion": "24A94232"}, open(os.path.join(t, "System", "Library", "CoreServices", "SystemVersion.plist"), "wb"))
        old = os.environ.get("INIX_SDK_IPHONEOS"); os.environ["INIX_SDK_IPHONEOS"] = t
        sv = ios_sdk_version(); os.environ["INIX_SDK_IPHONEOS"] = os.path.join(t, "none"); sn = ios_sdk_version()
        if old is None: os.environ.pop("INIX_SDK_IPHONEOS")
        else: os.environ["INIX_SDK_IPHONEOS"] = old
    sok = sv == ("27.1", "24A94232") and sn == (None, None)
    print(f"tauri-apple selftest: iPhoneOS SDK version reader {'PASS' if sok else 'FAIL'}: {sv} {sn}")
    ok = ok and sok
    print(f"tauri-apple selftest: {'PASS' if ok else 'FAIL'}: rc={r.returncode}, {len(lines)} stdout lines, not KEY=VALUE: {bad}")
    return 0 if ok else 1


BIND_ROW = re.compile(r"^\S+\s+\S+\s+0x[0-9a-f]+\s+\S+\s+-?\d+\s+(\S+)\s+(\S+)\s*$")
CHAINED_LIB = re.compile(r"^\s+lib_ordinal = \d+ \((.+)\)\s*$")
CHAINED_SYM = re.compile(r"^\s+name_offset = \d+ \((.+)\)\s*$")


def parse_bindings(text):
    """10.INIX-782: {library short name: sorted symbols} from llvm-objdump --macho --chained-fixups and/or --bind/--lazy-bind output"""
    out, lib = {}, None
    for l in text.splitlines():
        m = CHAINED_LIB.match(l)
        if m:
            lib = m.group(1); continue
        m = CHAINED_SYM.match(l)
        if m:
            if lib: out.setdefault(lib, set()).add(m.group(1))
            lib = None; continue
        m = BIND_ROW.match(l)
        if m:
            out.setdefault(m.group(1), set()).add(m.group(2))
    return {k: sorted(v) for k, v in out.items()}


def _short(path):
    n = path.rsplit("/", 1)[-1]
    return n[:-6] if n.endswith(".dylib") else n


def binding_note(app, rel, cpu, only_l, only_m, cap=40):
    """10.INIX-782: after a macho.dylibs DIFF, the symbols the Linux binary binds to each library only it loads. Never raises."""
    try:
        tool = os.path.join(os.environ["INIX_LLVM_BIN"], "llvm-objdump") if os.environ.get("INIX_LLVM_BIN") else shutil.which("llvm-objdump")
        if not tool or not os.path.exists(tool):
            print("      (no llvm-objdump: INIX_LLVM_BIN unset and none on PATH; cannot list bindings)"); return
        exe = os.path.join(app, rel)
        text = ""
        for flags in (["--chained-fixups"], ["--bind", "--lazy-bind", "--weak-bind"]):
            r = subprocess.run([tool, "--macho", "--arch", cpu, *flags, exe], capture_output=True, text=True, timeout=120)
            text += r.stdout
        got = parse_bindings(text)
        for d in only_l:
            n = _short(d); syms = got.get(n, [])
            more = f", ... ({len(syms)} symbols)" if len(syms) > cap else f" ({len(syms)} symbols)"
            print(f"      bound to {n}: {', '.join(syms[:cap]) or 'no symbols'}" + (more if syms else ""))
        for d in only_m:
            print(f"      {_short(d)}: only on the Mac; the oracle JSON has no bindings")
    except Exception as e:
        print(f"      (binding note failed: {e})")


def probe(a):
    sys.path.insert(0, HERE)
    import compare
    with open(a.oracle) as f:
        oracle = json.load(f)
    res = {"oracle": {k: oracle.get(k) for k in ("macos", "xcode", "tauri_cli", "rustc")}, "targets": {}}
    ver = subprocess.run(["cargo-tauri", "--version"], capture_output=True, text=True, check=True).stdout.strip()
    res["tauri_cli"] = ver
    if oracle.get("tauri_cli") and not ver.endswith(" " + oracle["tauri_cli"]):
        sys.exit(f"tauri-cli on PATH is {ver}; the Mac record used {oracle['tauri_cli']}")
    fail = False
    for t in TARGETS:
        env = {**os.environ, "APPLE_SIGNING_IDENTITY": "-", "CARGO_TARGET_DIR": os.path.join(a.work, "target")}
        print(f"== cargo tauri build --target {t} --bundles app", flush=True)
        r = subprocess.run(["cargo-tauri", "build", "--ci", "--target", t, "--bundles", "app"], cwd=PROBE, env=env)
        if r.returncode:
            res["targets"][t] = {"build": "FAILED"}; fail = True; continue
        app = os.path.join(a.work, "target", t, "release", "bundle", "macos", "TauriAppleProbe.app")
        mine = compare._jsonable(compare.manifest(app))
        with open(os.path.join(a.work, f"{t}.json"), "w") as f:
            json.dump(mine, f, indent=1, sort_keys=True)
        print(f"== {t}: Linux vs Mac", flush=True)
        rc = compare.diff(mine, oracle["apps"][t]["manifest"], EXPECT, note=lambda k, c, l, m: binding_note(app, k, c, l, m))
        res["targets"][t] = {"build": "ok", "compare": "EQUAL" if rc == 0 else "DIFF"}
        fail |= rc != 0
    res["result"] = "DIFF" if fail else "EQUAL"
    if a.out:
        with open(a.out, "w") as f:
            json.dump(res, f, indent=1, sort_keys=True)
    print(json.dumps(res, indent=1, sort_keys=True))
    return 1 if fail else 0


def smoke(a):
    if a.target in ("x86_64-apple-darwin", "universal-apple-darwin"):
        sys.exit("tauri-apple: x86_64 macOS is not supported: iNIX makes arm64 macOS apps only (use aarch64-apple-darwin)")
    sys.path.insert(0, HERE)
    import compare
    env = {**os.environ, "APPLE_SIGNING_IDENTITY": "-", "CARGO_TARGET_DIR": os.path.join(a.work, "target")}
    ver = subprocess.run([a.cli, "--version"], capture_output=True, text=True, check=True).stdout.strip()
    print(f"== {ver}: build --target {a.target} --bundles app in {a.probe}", flush=True)
    subprocess.run([a.cli, "build", "--ci", "--target", a.target, "--bundles", "app"], cwd=a.probe, env=env, check=True)
    app = os.path.join(a.work, "target", a.target, "release", "bundle", "macos", a.product + ".app")
    m = compare._jsonable(compare.manifest(app))
    info = m["info_plist"] or {}
    exe = "Contents/MacOS/" + str(info.get("CFBundleExecutable"))
    with open(os.path.join(a.probe, "tauri.conf.json")) as f:
        conf = json.load(f)
    want_cpu = {"aarch64-apple-darwin": ["arm64"]}[a.target]
    sl = m["macho"].get(exe) or []
    checks = {
        "Info.plist CFBundleIdentifier": info.get("CFBundleIdentifier") == conf["identifier"],
        "main binary is a macOS Mach-O of the target arch": [x["cpu"] for x in sl] == want_cpu and all(x["platform"] == "macos" for x in sl),
        "ad hoc signature with the hardened runtime": bool(sl) and all((x["signature"] or {}).get("flag_names") == ["adhoc", "runtime"] for x in sl),
        "entitlements signed in": bool(sl) and all((x["signature"] or {}).get("entitlements") for x in sl),
        "sealed resources": bool(m["sealed"] and m["sealed"]["files2"]),
    }
    for k, v in checks.items():
        print(("PASS " if v else "FAIL ") + k)
    print(json.dumps({"tauri_cli": ver, "target": a.target, "slices": [{k: x[k] for k in ("cpu", "platform", "minos", "sdk")} for x in sl]}, sort_keys=True))
    return 0 if all(checks.values()) else 1


def _app_files(app):
    """{relative path: sha256, or '-> target' for a symlink} of a bundle's files, and whether the main executable is executable."""
    import hashlib
    out = {}
    for dp, dn, fn in os.walk(app):
        for n in sorted(dn + fn):
            q = os.path.join(dp, n)
            rel = os.path.relpath(q, app)
            if os.path.islink(q):
                out[rel] = "-> " + os.readlink(q)
            elif os.path.isfile(q):
                with open(q, "rb") as f:
                    out[rel] = hashlib.sha256(f.read()).hexdigest()
    return out


def _tool(cmd, **kw):
    print("== " + " ".join(cmd), flush=True)
    return subprocess.run(cmd, **kw)


def install(a):
    """10.INIX-755: what a user does with a released Tauri macOS app, on Linux: the updater archive and its signature, the tar.gz install, the dmg."""
    import tarfile
    sys.path.insert(0, HERE)
    import compare, minisign
    target = "aarch64-apple-darwin"
    work = os.path.abspath(a.work)
    cargo_target = os.path.abspath(a.cargo_target or os.path.join(work, "target"))
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(os.path.join(work, "keys"))
    keys = {}
    for name in ("release", "other"):
        path = os.path.join(work, "keys", name)
        _tool(["cargo-tauri", "signer", "generate", "--ci", "-f", "-w", path, "-p", ""], check=True, stdout=subprocess.DEVNULL)
        keys[name] = path
    pub = open(keys["release"] + ".pub").read().strip()
    conf = {"bundle": {"createUpdaterArtifacts": True},
            "plugins": {"updater": {"pubkey": pub, "endpoints": ["https://updates.invalid/{{target}}/{{current_version}}"]}}}
    env = {**os.environ, "APPLE_SIGNING_IDENTITY": "-", "CARGO_TARGET_DIR": cargo_target,
           "TAURI_SIGNING_PRIVATE_KEY": open(keys["release"]).read().strip(), "TAURI_SIGNING_PRIVATE_KEY_PASSWORD": ""}
    _tool(["cargo-tauri", "build", "--ci", "--target", target, "--bundles", "app", "--config", json.dumps(conf)], cwd=PROBE, env=env, check=True)
    bundle = os.path.join(cargo_target, target, "release", "bundle", "macos")
    app = os.path.join(bundle, "TauriAppleProbe.app")
    tgz = app + ".tar.gz"
    print("bundle folder: " + ", ".join(sorted(os.listdir(bundle))), flush=True)
    if not (os.path.isdir(app) and os.path.isfile(tgz) and os.path.isfile(tgz + ".sig")):
        print("FAIL the build did not write the .app, the .app.tar.gz and the .sig")
        return 1
    checks = {}

    # 1. the updater archive and its signature, as tauri-plugin-updater checks them
    data = open(tgz, "rb").read()
    sig = open(tgz + ".sig").read()
    checks["updater archive: signature verifies with plugins.updater.pubkey"] = minisign.verify(pub, sig, data)[0]
    i = len(data) // 2
    ok, why = minisign.verify(pub, sig, data[:i] + bytes([data[i] ^ 1]) + data[i + 1:])
    print(f"altered archive: {why}")
    checks["updater archive: an altered archive is refused"] = not ok
    other = os.path.join(work, "other.tar.gz")
    shutil.copy(tgz, other)
    _tool(["cargo-tauri", "signer", "sign", "-f", keys["other"], "-p", "", other], check=True, stdout=subprocess.DEVNULL)
    ok, why = minisign.verify(pub, open(other + ".sig").read(), data)
    print(f"signature of another key: {why}")
    checks["updater archive: a signature of another key is refused"] = not ok
    checks["updater archive: the signature of the other key verifies with its own key"] = minisign.verify(open(keys["other"] + ".pub").read(), open(other + ".sig").read(), data)[0]

    # 2. install from the tar.gz, as `tar -xzf APP.app.tar.gz -C /Applications`
    inst = os.path.join(work, "install", "Applications")
    os.makedirs(inst)
    _tool(["tar", "-xzf", tgz, "-C", inst], check=True)
    top = sorted(os.listdir(inst))
    print(f"unpacked: {top}")
    checks["tar.gz install: the archive holds TauriAppleProbe.app only"] = top == ["TauriAppleProbe.app"]
    got = os.path.join(inst, "TauriAppleProbe.app")
    built, unpacked = compare._jsonable(compare.manifest(app)), compare._jsonable(compare.manifest(got))
    checks["tar.gz install: the unpacked app equals the built app (layout, modes, files, Mach-O, signature)"] = compare.diff(unpacked, built, {}) == 0

    # 3. codesign --verify --deep --strict, as update-smoke.sh does after each install
    r = _tool(["codesign", "--verify", "--deep", "--strict", got])
    checks["tar.gz install: codesign --verify --deep --strict accepts the app"] = r.returncode == 0
    broken = os.path.join(work, "broken", "TauriAppleProbe.app")
    shutil.copytree(got, broken, symlinks=True)
    with open(os.path.join(broken, "Contents", "Resources", "NOTICE.txt"), "ab") as f:
        f.write(b"altered\n")
    r = _tool(["codesign", "--verify", "--deep", "--strict", broken])
    checks["tar.gz install: codesign --verify refuses an app with an altered resource"] = r.returncode != 0
    info = plistlib.load(open(os.path.join(got, "Contents", "Info.plist"), "rb"))
    checks["tar.gz install: Info.plist names the version and the executable"] = (
        info.get("CFBundleShortVersionString") == "0.1.0" and os.access(os.path.join(got, "Contents", "MacOS", str(info.get("CFBundleExecutable"))), os.X_OK))

    # 4. install from a dmg, as `hdiutil attach -nobrowse -readonly -mountpoint MNT disk.dmg`. The dmg is made by the distribution route of consumers
    # (scripts/distribute/dist.py dmg: pure HFS+ UDIF, apps link), which needs the HFS+ tools of `dist.py hfs-tools`.
    hfs = a.hfs_tools
    checks["dmg: the HFS+ tools are available (--hfs-tools)"] = bool(hfs) and os.path.isdir(hfs)
    if checks["dmg: the HFS+ tools are available (--hfs-tools)"]:
        dmg = os.path.join(work, "disk.dmg")
        dist = os.path.join(REPO, "scripts", "distribute", "dist.py")
        r = _tool([sys.executable, "-I", dist, "dmg", "--app", app, "--out", dmg, "--hfs-tools", hfs, "--volname", "TauriAppleProbe", "--applications-link"])
        checks["dmg: dist.py dmg writes the image"] = r.returncode == 0 and os.path.isfile(dmg)
        mnt = os.path.join(work, "dmg")
        att = os.path.join(REPO, "scripts", "gatekeeper", "attach726.py")
        r = _tool([sys.executable, "-I", att, "attach", dmg, mnt]) if os.path.isfile(dmg) else None
        checks["dmg: attach (Linux route) mounts the image"] = r is not None and r.returncode == 0
        if r is not None and r.returncode == 0:
            try:
                names = sorted(os.listdir(mnt))
                print(f"volume: {names}")
                checks["dmg: the volume holds TauriAppleProbe.app and the /Applications link"] = names == ["Applications", "TauriAppleProbe.app"] and os.path.islink(os.path.join(mnt, "Applications"))
                vapp = os.path.join(mnt, "TauriAppleProbe.app")
                want, have = _app_files(app), _app_files(vapp)
                bad = sorted(k for k in set(want) | set(have) if want.get(k) != have.get(k))
                print(f"files in the app {len(want)}, on the volume {len(have)}, different: {bad[:10]}")
                checks["dmg: the app on the volume has the same files, bytes and links"] = not bad
                r = _tool(["codesign", "--verify", "--deep", "--strict", vapp])
                checks["dmg: codesign --verify --deep --strict accepts the app on the volume"] = r.returncode == 0
                vinfo = plistlib.load(open(os.path.join(vapp, "Contents", "Info.plist"), "rb"))
                checks["dmg: the app on the volume is version 0.1.0"] = vinfo.get("CFBundleShortVersionString") == "0.1.0"
            finally:
                _tool([sys.executable, "-I", att, "detach", mnt])
    for k, v in checks.items():
        print(("PASS " if v else "FAIL ") + k)
    res = {"checks": checks, "result": "PASS" if all(checks.values()) else "FAIL"}
    if a.out:
        with open(a.out, "w") as f:
            json.dump(res, f, indent=1, sort_keys=True)
    return 0 if all(checks.values()) else 1


RUN_REPORT = os.path.join(REPO, "examples", "tauri-apple-probe", "run-report.rs")
RUN_UPDATE = os.path.join(REPO, "examples", "tauri-apple-probe", "run-update.rs")
# 10.INIX-928: what run-update.rs uses beyond the probe's own crates: the crate tauri-plugin-updater verifies with (no dependencies) and flate2 (in the probe's Cargo.lock already)
RUN_DEPS = 'minisign-verify = "=0.2.5"\nflate2 = "1.1"\n'


def _run_variant(work):
    """src-tauri of a copy of the probe whose src/main.rs is run-report.rs (it prints what its WebView does, and runs the update driver of
    run-update.rs, src/update.rs, with --inix-update). The shipped probe stays as the Mac built it."""
    dst = os.path.join(work, "probe-run")
    shutil.copytree(os.path.dirname(PROBE), dst, ignore=shutil.ignore_patterns("target", "gen", "run-report.rs", "run-update.rs"))
    shutil.copy(RUN_REPORT, os.path.join(dst, "src-tauri", "src", "main.rs"))
    shutil.copy(RUN_UPDATE, os.path.join(dst, "src-tauri", "src", "update.rs"))
    toml = os.path.join(dst, "src-tauri", "Cargo.toml")
    text = open(toml).read()
    if 'serde_json = "1"\n' not in text:
        sys.exit("run variant: the probe's Cargo.toml has no serde_json line to put the update driver's crates after")
    with open(toml, "w") as f:
        f.write(text.replace('serde_json = "1"\n', 'serde_json = "1"\n' + RUN_DEPS, 1))
    return os.path.join(dst, "src-tauri")


def wk_lines(text):
    """The `wk:` lines of an app's output, in order."""
    return [l.strip() for l in text.splitlines() if l.startswith("wk: ")]


def wk_verdict(lines):
    """[(check, ok)] for the lines of a run of the report variant: the order created, setup, start, finish, js; and a title and a width in the js line."""
    kinds = [l.split()[1] for l in lines if len(l.split()) > 1]
    first = {k: kinds.index(k) for k in ("created", "setup", "start", "finish", "js") if k in kinds}
    out = [(f"wk: {k}", k in first) for k in ("created", "setup", "start", "finish", "js")]
    out.append(("wk: the lines come in the order created, setup, start, finish, js",
                len(first) == 5 and [first[k] for k in ("created", "setup", "start", "finish", "js")] == sorted(first.values())))
    js = [l for l in lines if l.startswith("wk: js ")]
    parts = js[0].split() if js else []
    out.append(("wk: js reports the page title and a width above 0 (the page's script ran and the WebView laid the page out)",
                len(parts) == 4 and parts[2] == "tauri-apple-probe" and parts[3].isdigit() and int(parts[3]) > 0))
    out.append(("wk: no failure line (timeout, fail, webcontent)", not any(re.match(r"wk: (timeout|fail|webcontent)", l) for l in lines)))
    return out


def wshost_exit(text):
    """10.INIX-930: the exit code of the app that wshost spawned, from `wshost: client exited status 0xS after N WindowServer requests`.
    S is a wait status: the code is S >> 8, or 128 + the signal when a signal ended it. None when the line is missing."""
    m = re.search(r"^wshost: client exited status 0x([0-9a-f]+) after \d+ WindowServer requests\s*$", text, re.M)
    if not m:
        return None
    st = int(m.group(1), 16)
    return st >> 8 if st & 0x7f == 0 else 128 + (st & 0x7f)


def _build_wshost(work):
    """10.INIX-930: compile scripts/darwinuser/ws752/wshost.c for macOS arm64 into WORK/wshost (once per run)."""
    out = os.path.join(work, "wshost")
    if os.path.isfile(out) and os.access(out, os.X_OK):
        return out
    for v in ("INIX_CLANG", "INIX_SDK_MACOSX"):
        if not os.environ.get(v):
            sys.exit(f"launch: set {v} (setup components: swift rust tauri dxrun)")
    src = os.path.join(REPO, "scripts", "darwinuser", "ws752", "wshost.c")
    _tool([os.environ["INIX_CLANG"], "--target=arm64-apple-macos13.0", "-isysroot", os.environ["INIX_SDK_MACOSX"],
           "-fuse-ld=lld", "-O1", "-Wall", "-Wno-deprecated-declarations", "-o", out, src], check=True)
    return out


def _private_dxroot(src, dst):
    """Per-run private DXROOT: symlinks to SRC's top-level entries, and a private writable var/folders so shared DXROOT is never mutated."""
    shutil.rmtree(dst, ignore_errors=True)
    os.makedirs(dst)
    for n in os.listdir(src):
        if n != "var":
            os.symlink(os.path.join(src, n), os.path.join(dst, n))
    sv = os.path.realpath(os.path.join(src, "var"))
    dv = os.path.join(dst, "var")
    os.makedirs(dv)
    if os.path.isdir(sv):
        for n in os.listdir(sv):
            s, d = os.path.join(sv, n), os.path.join(dv, n)
            if n in ("protected", "folders"):
                shutil.copytree(s, d, symlinks=True)
            else:
                os.symlink(s, d)
        for dp, dn, fn in os.walk(dv):
            for q in dn + fn:
                p = os.path.join(dp, q)
                if not os.path.islink(p):
                    os.chmod(p, os.stat(p).st_mode | 0o200)
    return dst


def _launch_under_dxrun(exe, work, tag, seconds=170, args=None, limit=280, with_wshost=False):
    """Run EXE --inix-report (or ARGS) under dxrun with lshost and machbroker. When WITH_WSHOST is true (10.INIX-930), lshost runs
    Apple's LaunchServices and CoreServices daemons (lsjobs.py) and wshost serves WindowServer and CARenderServer for the app so Tauri
    can create its window and WebView. LIMIT is the run.sh time limit in seconds. Returns (exit code, output text)."""
    for v in ("DXRUN", "DXROOT", "INIX_MACHBROKER", "INIX_LSHOST_MACOS"):
        if not os.environ.get(v):
            sys.exit(f"launch: set {v} (setup components: swift rust tauri dxrun)")
    run = os.environ.get("INIX_DARWIN_RUN") or os.path.join(REPO, "scripts", "darwinuser", "run.sh")
    ls = os.environ["INIX_LSHOST_MACOS"]
    home = os.path.join(work, "home-" + tag)
    tmp = os.path.join(work, "tmp-" + tag)
    os.makedirs(home, exist_ok=True); os.makedirs(tmp, exist_ok=True)
    app_args = args if args is not None else [f"--inix-report={seconds}"]
    env = {**os.environ, "MACHBROKER": os.environ["INIX_MACHBROKER"], "LSHOST_QUIET": "1", "HOME": home, "TMPDIR": tmp}
    if with_wshost:
        wshost = _build_wshost(work)
        dxroot = os.environ["DXROOT"]
        if not os.path.isdir(os.path.join(dxroot, "var")):
            sys.exit(f"launch: DXROOT has no /var: {dxroot}")
        priv_root = _private_dxroot(dxroot, os.path.join(work, "dxroot-" + tag))
        wsdir = os.path.join(REPO, "scripts", "darwinuser", "ws752")
        if wsdir not in sys.path:
            sys.path.insert(0, wsdir)
        import lsjobs, mac688
        jobs = lsjobs.jobs_of(priv_root)
        jargv = []
        for i, j in enumerate(jobs):
            jargv += (["--"] if i else []) + j["argv"]
        # coreservicesd requires fresh per-user cache dirs inside the private DXROOT (never mutate the shared DXROOT)
        rf = os.path.join(priv_root, "var", "folders", "zz", "zyxvpxvq6csfxvn_n0000000000000")
        for d in ("0", "T", "C"):
            cs_dir = os.path.join(rf, d, "com.apple.coreservicesd")
            shutil.rmtree(cs_dir, ignore_errors=True)
            os.makedirs(cs_dir, mode=0o700, exist_ok=True)
        env["DXROOT"] = priv_root
        env.update(mac688.lshost_env(jobs))
        env["DXRUN_TASKTOKENS"] = "1"
        env["DXRUN_LAUNCHD"] = f"{ls},{wshost}"
        cmd = ["timeout", "-k", "5", str(limit + 10), "sh", os.path.join(REPO, "scripts", "darwinuser", "broker.sh"),
               "sh", run, str(limit), ls, *jargv, "--", wshost, exe, *app_args]
    else:
        env["DXRUN_LAUNCHD"] = ls
        cmd = ["timeout", "-k", "5", str(limit + 10), "sh", os.path.join(REPO, "scripts", "darwinuser", "broker.sh"),
               "sh", run, str(limit), ls, exe, *app_args]
    print("== " + " ".join(cmd), flush=True)
    r = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    log = os.path.join(work, f"run-{tag}.txt")
    with open(log, "w") as f:
        f.write(r.stdout)
    print(f"run {tag}: rc {r.returncode}, output {len(r.stdout)} bytes in {log}; last lines:\n" + "\n".join(r.stdout.splitlines()[-12:]), flush=True)
    return r.returncode, r.stdout


def launch(a):
    """10.INIX-924: start the installed probe under dxrun and see its WebView load a page, from the tar.gz install and from the dmg."""
    sys.path.insert(0, HERE)
    import minisign
    target = "aarch64-apple-darwin"
    work = os.path.abspath(a.work)
    cargo_target = os.path.abspath(a.cargo_target or os.path.join(work, "target"))
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(os.path.join(work, "keys"))
    key = os.path.join(work, "keys", "release")
    _tool(["cargo-tauri", "signer", "generate", "--ci", "-f", "-w", key, "-p", ""], check=True, stdout=subprocess.DEVNULL)
    pub = open(key + ".pub").read().strip()
    conf = {"bundle": {"createUpdaterArtifacts": True},
            "plugins": {"updater": {"pubkey": pub, "endpoints": ["https://updates.invalid/{{target}}/{{current_version}}"]}}}
    env = {**os.environ, "APPLE_SIGNING_IDENTITY": "-", "CARGO_TARGET_DIR": cargo_target,
           "TAURI_SIGNING_PRIVATE_KEY": open(key).read().strip(), "TAURI_SIGNING_PRIVATE_KEY_PASSWORD": ""}
    src = _run_variant(work)
    _tool(["cargo-tauri", "build", "--ci", "--target", target, "--bundles", "app", "--config", json.dumps(conf)], cwd=src, env=env, check=True)
    bundle = os.path.join(cargo_target, target, "release", "bundle", "macos")
    app = os.path.join(bundle, "TauriAppleProbe.app")
    tgz = app + ".tar.gz"
    checks = {}
    checks["build: the .app, the .app.tar.gz and the .sig exist"] = os.path.isdir(app) and os.path.isfile(tgz) and os.path.isfile(tgz + ".sig")
    if not all(checks.values()):
        print("FAIL the build did not write the .app, the .app.tar.gz and the .sig")
        return 1
    checks["updater archive: the signature verifies"] = minisign.verify(pub, open(tgz + ".sig").read(), open(tgz, "rb").read())[0]
    if a.build_only:
        return 0 if all(checks.values()) else 1
    only = [s for s in (a.only or "targz,dmg").split(",") if s]
    sources = {}
    inst = os.path.join(work, "install", "Applications")
    os.makedirs(inst)
    _tool(["tar", "-xzf", tgz, "-C", inst], check=True)
    sources["targz"] = (os.path.join(inst, "TauriAppleProbe.app"), None)
    if "dmg" in only and a.hfs_tools and os.path.isdir(a.hfs_tools):
        dmg = os.path.join(work, "disk.dmg")
        r = _tool([sys.executable, "-I", os.path.join(REPO, "scripts", "distribute", "dist.py"), "dmg", "--app", app, "--out", dmg, "--hfs-tools", a.hfs_tools,
                   "--volname", "TauriAppleProbe", "--applications-link"])
        mnt = os.path.join(work, "dmg")
        att = os.path.join(REPO, "scripts", "gatekeeper", "attach726.py")
        if r.returncode == 0 and _tool([sys.executable, "-I", att, "attach", dmg, mnt]).returncode == 0:
            sources["dmg"] = (os.path.join(mnt, "TauriAppleProbe.app"), att)
    try:
        for tag in only:
            if tag not in sources:
                checks[f"{tag}: the install is there"] = False
                continue
            bundle_dir = sources[tag][0]
            checks[f"{tag}: codesign --verify --deep --strict accepts the app"] = _tool(["codesign", "--verify", "--deep", "--strict", bundle_dir]).returncode == 0
            exe = os.path.join(bundle_dir, "Contents", "MacOS", "tauri-apple-probe")
            rc, text = _launch_under_dxrun(exe, work, tag, a.seconds, limit=max(280, a.seconds + 160), with_wshost=True)
            lines = wk_lines(text)
            print(f"{tag}: " + " | ".join(lines))
            checks[f"{tag}: the app starts under dxrun (main runs: wk: created)"] = "wk: created" in lines
            ws = [l for l in text.splitlines() if "com.apple.windowserver.active" in l]
            print(f"{tag}: the app asked for com.apple.windowserver.active {len(ws)} times; first: {ws[0] if ws else '-'}")
            client_rc = wshost_exit(text)
            if a.require == "webview":
                checks[f"{tag}: the app exits 0 after its page script ran"] = rc == 0 and client_rc == 0
                for name, ok in wk_verdict(lines):
                    checks[f"{tag}: {name}"] = ok
            else:
                for name, ok in wk_verdict(lines):
                    print(f"INFO (not gated, --require start) {tag}: {name}: {'yes' if ok else 'no'}")
    finally:
        if "dmg" in sources:
            _tool([sys.executable, "-I", sources["dmg"][1], "detach", sources["dmg"][0].rsplit("/", 1)[0]])
    for k, v in checks.items():
        print(("PASS " if v else "FAIL ") + k)
    res = {"checks": checks, "result": "PASS" if all(checks.values()) else "FAIL"}
    if a.out:
        with open(a.out, "w") as f:
            json.dump(res, f, indent=1, sort_keys=True)
    return 0 if all(checks.values()) else 1


def launch_selftest(a):
    """10.INIX-924 / 10.INIX-930, offline: the verdict on the lines of the report variant (run-report.rs) accepts a full run and refuses each way a run can fall short."""
    good = ["wk: created", "wk: setup", "wk: start tauri://localhost/", "wk: finish tauri://localhost/", "wk: js tauri-apple-probe 640"]
    good_noslash = ["wk: created", "wk: setup", "wk: start tauri://localhost", "wk: finish tauri://localhost", "wk: js tauri-apple-probe 624"]
    def verdict(lines): return all(v for _, v in wk_verdict(wk_lines("\n".join(["noise"] + lines + ["more noise"]))))
    cases = [("a full run", verdict(good), True), ("a full run (no trailing slash)", verdict(good_noslash), True),
             ("no js line", verdict(good[:4]), False), ("js before finish", verdict(good[:3] + [good[4], good[3]]), False),
             ("width 0", verdict(good[:4] + ["wk: js tauri-apple-probe 0"]), False), ("another title", verdict(good[:4] + ["wk: js other 640"]), False),
             ("a timeout line", verdict(good + ["wk: timeout"]), False), ("no start line", verdict(good[:2] + good[3:]), False), ("no lines", verdict([]), False),
             ("wshost exit 0", wshost_exit("wshost: client exited status 0x0 after 481 WindowServer requests\n") == 0, True),
             ("wshost exit 4", wshost_exit("wshost: client exited status 0x400 after 12 WindowServer requests\n") == 4, True),
             ("wshost signal 5", wshost_exit("wshost: client exited status 0x85 after 138 WindowServer requests\n") == 133, True),
             ("wshost exit missing", wshost_exit("no exit line\n") is None, True)]
    bad = [n for n, got, want in cases if got != want]
    print(f"tauri-apple launch selftest: {len(cases) - len(bad)} of {len(cases)} cases {'PASS' if not bad else 'FAIL ' + str(bad)}")
    return 0 if not bad else 1


# 10.INIX-928: the update driver (examples/tauri-apple-probe/run-update.rs): the installed probe checks a local update server, downloads, verifies and replaces itself.
UPDATE_NAME = "TauriAppleProbe"


def lshost_exit(text):
    """The exit code of the program that lshost spawned, from its `lshost: spawned EXE pid N` and `lshost: service pid N exited status 0xS` lines (run.sh itself
    exits 0 whatever the program did): S is a wait status, the code is S >> 8, 128 + the signal when a signal ended it. None when a line is missing."""
    m = re.search(r"^lshost: spawned .* pid (\d+)\s*$", text, re.M)
    if not m:
        return None
    e = re.search(r"^lshost: service pid %s exited status 0x([0-9a-f]+)\s*$" % m.group(1), text, re.M)
    if not e:
        return None
    st = int(e.group(1), 16)
    return st >> 8 if st & 0x7f == 0 else 128 + (st & 0x7f)


def update_lines(text):
    """The `update:` lines of the app's output (the old version's and the new version's), in order."""
    return [l.strip()[len("update: "):] for l in text.splitlines() if l.startswith("update: ")]


def update_verdict(scenario, rc, lines, old, new):
    """[(check, ok)] for one run of the installed old version against the update server. Scenarios: good (an update that must be installed and started),
    tampered and wrongkey (an archive whose bytes or whose signature's key is wrong: refused, bundle unchanged), uptodate (the endpoint announces the installed
    version) and nocontent (the endpoint answers 204): nothing to do."""
    def has(prefix): return any(l.startswith(prefix) for l in lines)
    def pos(prefix): return next((i for i, l in enumerate(lines) if l.startswith(prefix)), None)
    out = [(f"the old version reports its own version ({old})", f"current {old}" in lines)]
    if scenario == "good":
        order = [pos(x) for x in (f"current {old}", f"available {new}", "downloaded ", "signature ok", "unpacked ", f"installed {new} in ", "start ", f"running {new}")]
        out += [(f"update: the lines come in the order current {old}, available {new}, downloaded, signature ok, unpacked, installed, start, running {new}",
                 None not in order and order == sorted(order)),
                ("update: the new version runs and the app exits 0", rc == 0 and f"running {new}" in lines),
                ("update: a setting written by the old version is still there for the new one", has('settings kept {"theme":"dark"}')),
                ("update: no refusal or failure line", not any(l.startswith(("refused", "failed", "settings lost")) for l in lines))]
    elif scenario in ("tampered", "wrongkey"):
        out += [(f"update: the update is announced and downloaded ({new})", f"available {new}" in lines and has("downloaded ")),
                ("update: the signature is refused (exit 5)", rc == 5 and has("refused: signature: ")),
                ("update: nothing is unpacked, installed or started", not any(l.startswith(("signature ok", "unpacked ", "installed ", "start ", "running ")) for l in lines))]
    elif scenario == "uptodate":
        out += [("update: the endpoint's version is not newer, nothing is downloaded and the app exits 0",
                 rc == 0 and has("none (") and not has("downloaded ") and not has("installed "))]
    elif scenario == "nocontent":
        out += [("update: the endpoint answers 204, nothing is downloaded and the app exits 0", rc == 0 and "none (204)" in lines and not has("downloaded "))]
    return out


def update_selftest(a):
    """Offline: the verdict on the lines of the update driver accepts a full run and refuses each way a run can fall short."""
    g = ["current 0.1.0", 'settings written {"theme":"dark"}', "check http://127.0.0.1:1/good/darwin/aarch64/0.1.0", "available 0.2.0", "downloaded 10 bytes",
         "signature ok", "unpacked 9 files", "installed 0.2.0 in /x/A.app", "start /x/A.app/Contents/MacOS/a", "running 0.2.0", 'settings kept {"theme":"dark"}']
    r = ["current 0.1.0", "available 0.2.0", "downloaded 10 bytes", "refused: signature: Signature verification failed"]
    def ok(scn, rc, lines): return all(v for _, v in update_verdict(scn, rc, lines, "0.1.0", "0.2.0"))
    cases = [("a good update", ok("good", 0, g), True),
             ("good: the new version never ran", ok("good", 0, g[:9]), False),
             ("good: the setting is lost", ok("good", 0, g[:10] + ["settings lost: x"]), False),
             ("good: installed before the signature check", ok("good", 0, g[:5] + [g[7], g[5]] + g[6:7] + g[8:]), False),
             ("good: exit 6", ok("good", 6, g), False),
             ("good: a failure line", ok("good", 0, g + ["failed: x"]), False),
             ("a refused update", ok("tampered", 5, r), True),
             ("refused: exit 0", ok("tampered", 0, r), False),
             ("refused: but installed", ok("wrongkey", 5, r + ["installed 0.2.0 in /x/A.app"]), False),
             ("refused: but the new version started", ok("wrongkey", 5, r + ["running 0.2.0"]), False),
             ("refused: nothing downloaded", ok("tampered", 5, r[:2] + r[3:]), False),
             ("up to date", ok("uptodate", 0, ["current 0.1.0", "none (0.1.0 is not newer than 0.1.0)"]), True),
             ("up to date: downloaded", ok("uptodate", 0, ["current 0.1.0", "none (0.1.0 is not newer than 0.1.0)", "downloaded 1 bytes"]), False),
             ("204", ok("nocontent", 0, ["current 0.1.0", "none (204)"]), True),
             ("204: exit 6", ok("nocontent", 6, ["current 0.1.0", "none (204)"]), False),
             ("no output", ok("good", 0, []), False)]
    sp = "lshost: spawned /x/A.app/Contents/MacOS/a pid 77\n"
    cases += [("exit code 0", lshost_exit(sp + "lshost: service pid 77 exited status 0x0\n") == 0, True),
              ("exit code 5", lshost_exit(sp + "lshost: service pid 77 exited status 0x500\n") == 5, True),
              ("killed by signal 9", lshost_exit(sp + "lshost: service pid 77 exited status 0x9\n") == 137, True),
              ("another pid's exit line", lshost_exit(sp + "lshost: service pid 78 exited status 0x0\n") is None, True),
              ("no exit line", lshost_exit(sp) is None, True), ("no spawn line", lshost_exit("lshost: service pid 77 exited status 0x0\n") is None, True)]
    bad = [n for n, got, want in cases if got != want]
    print(f"tauri-apple update selftest: {len(cases) - len(bad)} of {len(cases)} cases {'PASS' if not bad else 'FAIL ' + str(bad)}")
    return 0 if not bad else 1


def _flip(data):
    """data with one bit of its middle byte flipped"""
    i = len(data) // 2
    return data[:i] + bytes([data[i] ^ 1]) + data[i + 1:]


class UpdateServer:
    """The local update server: per scenario an endpoint (/SCENARIO/darwin/aarch64/CURRENT_VERSION, JSON as tauri-plugin-updater reads it, or 204) and the archive
    (/SCENARIO/dl/NAME.app.tar.gz). `log` lists the paths that were asked for. Listens on 127.0.0.1 only, on a free port."""

    def __init__(self, scenarios):
        import http.server, threading
        self.log = []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *x): pass

            def do_GET(self):
                outer.log.append(self.path)
                parts = self.path.strip("/").split("/")
                sc = outer.scenarios.get(parts[0])
                body, ctype, status = b"", "text/plain", 404
                if sc and parts[1:3] == ["darwin", "aarch64"] and len(parts) == 4:
                    if sc.get("nocontent"):
                        status = 204
                    else:
                        status, ctype = 200, "application/json"
                        body = json.dumps({"version": sc["version"], "notes": "iNIX probe update", "pub_date": "2026-11-26T00:00:00Z",
                                           "platforms": {"darwin-aarch64": {"signature": sc["signature"], "url": f"http://127.0.0.1:{outer.port}/{parts[0]}/dl/{UPDATE_NAME}.app.tar.gz"}}}).encode()
                elif sc and parts[1] == "dl" and len(parts) == 3 and not sc.get("nocontent"):
                    status, ctype, body = 200, "application/gzip", sc["archive"]
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if status != 204:
                    self.wfile.write(body)

        self.scenarios = scenarios
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *x):
        self.httpd.shutdown()
        self.httpd.server_close()


def update(a):
    """10.INIX-928: what tauri-plugin-updater does for an installed app, under dxrun. The run variant of the probe (run-report.rs and run-update.rs) is built as
    version 0.1.0 and as 0.2.0 (createUpdaterArtifacts, a throwaway minisign key). Each scenario installs 0.1.0 from its tar.gz and runs it with
    --inix-update against a local server (127.0.0.1): good (0.2.0 signed by the app's key: installed, started, setting kept, the bundle on disk equals the 0.2.0
    build and passes codesign --verify), tampered (a flipped byte in the archive) and wrongkey (the signature of another key): refused, the bundle unchanged,
    uptodate and nocontent: nothing to do."""
    sys.path.insert(0, HERE)
    import compare, minisign
    target = "aarch64-apple-darwin"
    work = os.path.abspath(a.work)
    cargo_target = os.path.abspath(a.cargo_target or os.path.join(work, "target"))
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(os.path.join(work, "keys"))
    keys = {}
    for name in ("release", "other"):
        keys[name] = os.path.join(work, "keys", name)
        _tool(["cargo-tauri", "signer", "generate", "--ci", "-f", "-w", keys[name], "-p", ""], check=True, stdout=subprocess.DEVNULL)
    pub = open(keys["release"] + ".pub").read().strip()
    src = _run_variant(work)
    env = {**os.environ, "APPLE_SIGNING_IDENTITY": "-", "CARGO_TARGET_DIR": cargo_target,
           "TAURI_SIGNING_PRIVATE_KEY": open(keys["release"]).read().strip(), "TAURI_SIGNING_PRIVATE_KEY_PASSWORD": ""}
    bundle = os.path.join(cargo_target, target, "release", "bundle", "macos")
    built = {}
    for ver in ("0.1.0", "0.2.0"):
        conf = {"version": ver, "bundle": {"createUpdaterArtifacts": True},
                "plugins": {"updater": {"pubkey": pub, "endpoints": ["https://updates.invalid/{{target}}/{{current_version}}"]}}}
        _tool(["cargo-tauri", "build", "--ci", "--target", target, "--bundles", "app", "--config", json.dumps(conf)], cwd=src, env=env, check=True)
        keep = os.path.join(work, "built-" + ver)
        os.makedirs(keep)
        app = os.path.join(keep, UPDATE_NAME + ".app")
        shutil.copytree(os.path.join(bundle, UPDATE_NAME + ".app"), app, symlinks=True)
        shutil.copy(os.path.join(bundle, UPDATE_NAME + ".app.tar.gz"), keep)
        shutil.copy(os.path.join(bundle, UPDATE_NAME + ".app.tar.gz.sig"), keep)
        built[ver] = {"app": app, "tgz": os.path.join(keep, UPDATE_NAME + ".app.tar.gz")}
    old, new = "0.1.0", "0.2.0"
    checks = {}
    new_tgz = open(built[new]["tgz"], "rb").read()
    new_sig = open(built[new]["tgz"] + ".sig").read().strip()
    checks["build: both versions have an .app, an .app.tar.gz and a .sig"] = all(os.path.isdir(b["app"]) and os.path.isfile(b["tgz"] + ".sig") for b in built.values())
    checks["build: the 0.2.0 signature verifies with the app's key"] = minisign.verify(pub, new_sig, new_tgz)[0]
    other = os.path.join(work, "other.app.tar.gz")
    shutil.copy(built[new]["tgz"], other)
    _tool(["cargo-tauri", "signer", "sign", "-f", keys["other"], "-p", "", other], check=True, stdout=subprocess.DEVNULL)
    other_sig = open(other + ".sig").read().strip()
    checks["build: the signature of the other key does not verify with the app's key"] = not minisign.verify(pub, other_sig, new_tgz)[0]
    scenarios = {"good": {"version": new, "signature": new_sig, "archive": new_tgz},
                 "tampered": {"version": new, "signature": new_sig, "archive": _flip(new_tgz)},
                 "wrongkey": {"version": new, "signature": other_sig, "archive": new_tgz},
                 "uptodate": {"version": old, "signature": new_sig, "archive": new_tgz},
                 "nocontent": {"nocontent": True}}
    todo = [s for s in (a.only or ",".join(scenarios)).split(",") if s]
    if not (os.path.isdir(built[old]["app"]) and os.path.isdir(built[new]["app"])):
        print("FAIL the build did not write the apps")
        return 1
    v1_files = _app_files(built[old]["app"])
    v2_files = _app_files(built[new]["app"])
    with UpdateServer(scenarios) as srv:
        for sc in todo:
            inst = os.path.join(work, "install-" + sc, "Applications")
            os.makedirs(inst)
            _tool(["tar", "-xzf", built[old]["tgz"], "-C", inst], check=True)
            app = os.path.join(inst, UPDATE_NAME + ".app")
            before = _app_files(app)
            checks[f"{sc}: the installed 0.1.0 is the 0.1.0 build"] = before == v1_files
            exe = os.path.join(app, "Contents", "MacOS", "tauri-apple-probe")
            srv.log.clear()
            endpoint = f"http://127.0.0.1:{srv.port}/{sc}/{{{{target}}}}/{{{{arch}}}}/{{{{current_version}}}}"
            _, text = _launch_under_dxrun(exe, work, "u-" + sc, args=[f"--inix-update={endpoint}"], limit=a.seconds)
            rc = lshost_exit(text)
            lines = update_lines(text)
            print(f"{sc}: the app exited {rc}; server saw {srv.log}\n" + "\n".join("  update: " + l for l in lines))
            for name, ok in update_verdict(sc, rc, lines, old, new):
                checks[f"{sc}: {name}"] = ok
            asked = f"/{sc}/darwin/aarch64/{old}"
            checks[f"{sc}: the app asked the endpoint with its own version ({asked})"] = asked in srv.log
            dl = f"/{sc}/dl/{UPDATE_NAME}.app.tar.gz"
            want_dl = sc in ("good", "tampered", "wrongkey")
            checks[f"{sc}: the archive was {'downloaded' if want_dl else 'not asked for'}"] = (dl in srv.log) == want_dl
            top = sorted(os.listdir(inst))
            checks[f"{sc}: no staging or backup folder is left beside the app"] = top == [UPDATE_NAME + ".app"]
            after = _app_files(app)
            info = plistlib.load(open(os.path.join(app, "Contents", "Info.plist"), "rb")) if os.path.isfile(os.path.join(app, "Contents", "Info.plist")) else {}
            if sc == "good":
                checks["good: the bundle on disk has the files of the 0.2.0 build"] = after == v2_files
                checks["good: Info.plist says 0.2.0"] = info.get("CFBundleShortVersionString") == new
                got = compare._jsonable(compare.manifest(app))
                want = compare._jsonable(compare.manifest(built[new]["app"]))
                checks["good: the replaced bundle equals the 0.2.0 build (layout, modes, Mach-O, signature)"] = compare.diff(got, want, {}) == 0
            else:
                checks[f"{sc}: the bundle is unchanged (the files of the 0.1.0 build)"] = after == before
                checks[f"{sc}: Info.plist still says 0.1.0"] = info.get("CFBundleShortVersionString") == old
            checks[f"{sc}: codesign --verify --deep --strict accepts the bundle"] = _tool(["codesign", "--verify", "--deep", "--strict", app]).returncode == 0
    for k, v in checks.items():
        print(("PASS " if v else "FAIL ") + k)
    res = {"checks": checks, "result": "PASS" if all(checks.values()) else "FAIL"}
    if a.out:
        with open(a.out, "w") as f:
            json.dump(res, f, indent=1, sort_keys=True)
    return 0 if all(checks.values()) else 1


IOS_PROBE = os.path.join(REPO, "examples", "tauri-ios-probe")
IOS_BUNDLE_ID = "dev.inix.tauri-ios-probe"
# Linux .xcarchive vs the Mac one of the same probe commit (examples/tauri-ios-probe/mac-oracle.json); every other area must be equal
EXPECT_IOS = {
    "macho.dylib_order": EXPECT["macho.dylib_order"],
    "info_plist": "only BuildMachineOSBuild (no Mac builds it), DTXcode and DTXcodeBuild (the setup action's Xcode metadata is 27.1 27A9275, "
                  "the Mac runner's Xcode 27.0 27A266a) and the SDK keys (IOS_SDK_DIFF): ios() checks that no other key differs",
    "macho.sdk": "the setup action's bundle has the iPhoneOS 27.1 SDK, the Mac runner's Xcode 27.0 the iPhoneOS 27.0 SDK: ios() checks that the "
                 "Linux value is the bundle SDK's own version (SDKSettings.json)",
    "file.contents": "Info.plist (the keys above), and what actool and ibtool write (Assets.car, the AppIcon PNGs, LaunchScreen.storyboardc/Info.plist): "
                     "viraptor-actool and iNIX's ibtool, not Apple's; ios() checks the set of files",
}
IOS_INFO_DIFF = {"BuildMachineOSBuild", "DTXcode", "DTXcodeBuild"}
# the SDK the app is built against: the bundle's iPhoneOS SDK (27.1, 24A94232), not the Mac runner's (27.0, 24A430); ios() checks the values
IOS_SDK_DIFF = {"DTPlatformBuild", "DTPlatformVersion", "DTSDKBuild", "DTSDKName"}
IOS_TOOL_FILES = {"Info.plist", "Assets.car", "AppIcon60x60@2x.png", "AppIcon76x76@2x~ipad.png", "LaunchScreen.storyboardc/Info.plist"}


def der_entitlements(exe):
    """The DER entitlements blob (code signature slot 7) of a thin Mach-O, decoded: [APPLICATION 16] { INTEGER 1, [CONTEXT 16] { SEQUENCE {
    UTF8String key, value } ... } } (scripts/swiftbuild/standins/derq.py writes the same form); None when the signature has no such slot."""
    import struct
    m = open(exe, "rb").read()
    if m[:4] != b"\xcf\xfa\xed\xfe": return None
    ncmds = struct.unpack("<I", m[16:20])[0]; p = 32; sig = None
    for _ in range(ncmds):
        cmd, size = struct.unpack("<2I", m[p:p + 8])
        if cmd == 0x1d: off, sz = struct.unpack("<2I", m[p + 8:p + 16]); sig = m[off:off + sz]
        p += size
    if sig is None: return None
    count = struct.unpack(">I", sig[8:12])[0]
    for i in range(count):
        typ, off = struct.unpack(">2I", sig[12 + 8 * i:20 + 8 * i])
        if typ == 7:
            blen = struct.unpack(">I", sig[off + 4:off + 8])[0]; der = sig[off + 8:off + blen]; break
    else:
        return None
    def tlv(b, i):
        tag, n = b[i], b[i + 1]; i += 2
        if n & 0x80: k = n & 0x7f; n = int.from_bytes(b[i:i + k], "big"); i += k
        return tag, b[i:i + n], i + n
    def items(b):
        i = 0
        while i < len(b): t, v, i = tlv(b, i); yield t, v
    def val(t, v):
        if t == 0x01: return v != b"\x00"
        if t == 0x02: return int.from_bytes(v, "big", signed=True)
        if t == 0x0C: return v.decode()
        if t == 0x30: return [val(*x) for x in items(v)]
        if t == 0xB0: return {kv[0][1].decode(): val(*kv[1]) for kv in (list(items(v2)) for _, v2 in items(v))}
        raise ValueError(f"DER entitlements: tag {t:#x}")
    t, body, _ = tlv(der, 0)
    if t != 0x70: raise ValueError(f"DER entitlements: outer tag {t:#x}")
    parts = list(items(body))
    return val(*parts[1])


def ios_sdk_version():
    """(Version, ProductBuildVersion) of the setup action's iPhoneOS SDK (INIX_SDK_IPHONEOS), or (None, None)"""
    sdk = os.environ.get("INIX_SDK_IPHONEOS") or ""
    try:
        v = json.load(open(os.path.join(sdk, "SDKSettings.json"))).get("Version")
        b = plistlib.load(open(os.path.join(sdk, "System", "Library", "CoreServices", "SystemVersion.plist"), "rb")).get("ProductBuildVersion")
        return v, b
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None, None


def ios(a):
    import base64, glob, plistlib, shutil, zipfile
    sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(REPO, "scripts", "signing"))
    import compare, fake_apple
    with open(a.oracle) as f:
        oracle = json.load(f)
    res = {"oracle": {k: oracle.get(k) for k in ("macos", "xcode", "tauri_cli", "rustc")}, "checks": {}}
    fails = []
    def ok(name, cond, detail=""):
        res["checks"][name] = bool(cond); print(("PASS " if cond else "FAIL ") + name + (f": {detail}" if detail and not cond else ""), flush=True)
        if not cond: fails.append(name)
    ver = subprocess.run(["cargo-tauri", "--version"], capture_output=True, text=True, check=True).stdout.strip(); res["tauri_cli"] = ver
    if oracle.get("tauri_cli") and not ver.endswith(" " + oracle["tauri_cli"]):
        sys.exit(f"tauri-cli on PATH is {ver}; the Mac record used {oracle['tauri_cli']}")
    work = os.path.abspath(a.work); shutil.rmtree(work, ignore_errors=True); os.makedirs(work)
    src = os.path.join(work, "probe"); shutil.copytree(IOS_PROBE, src, ignore=shutil.ignore_patterns("target", "gen", "mac-oracle.json"))
    st = os.path.join(src, "src-tauri"); gen = os.path.join(st, "gen", "apple")
    # a job-local HOME holds the keychains and the profiles; Rust stays where the job has it
    real_home = os.path.expanduser("~"); home = os.path.join(work, "home"); os.makedirs(home)
    env = {**os.environ, "HOME": home, "INIX_REUSE_DD": "1", "CARGO_HOME": os.environ.get("CARGO_HOME") or os.path.join(real_home, ".cargo"),
           "RUSTUP_HOME": os.environ.get("RUSTUP_HOME") or os.path.join(real_home, ".rustup")}
    # cargo-tauri filters the environment before xcodebuild. Add the opt-in to a job-local copy so the stand-in sees it too.
    inix_env = env.get("TAURI_INIX_ENV")
    if inix_env and os.path.isfile(inix_env):
        local_inix_env = os.path.join(work, "tauri-inix.env")
        shutil.copyfile(inix_env, local_inix_env)
        with open(local_inix_env, "a") as f: f.write("export INIX_REUSE_DD=1\n")
        env["TAURI_INIX_ENV"] = local_inix_env
    for k in ("IOS_CERTIFICATE", "IOS_CERTIFICATE_PASSWORD", "APPLE_DEVELOPMENT_TEAM"): env.pop(k, None)
    def tauri(*args, e=env):
        print("== cargo tauri " + " ".join(args), flush=True)
        p = subprocess.Popen(["cargo-tauri", *args], cwd=st, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        logs = []
        for line in p.stdout:
            sys.stdout.write(line); sys.stdout.flush()
            m = re.search(r"Swift Build log: (\S+)", line)
            if m: logs.append(m.group(1))
        rc = p.wait()
        # a failed build: the job log gets the end of the Swift Build log, which stays on the runner
        for lg in dict.fromkeys(logs) if rc else ():
            try: tail = open(lg, errors="replace").read().splitlines()[-120:]
            except OSError as x: tail = [f"(cannot read: {x})"]
            print(f"== last {len(tail)} lines of {lg}\n" + "\n".join(tail), flush=True)
        return rc
    ok("tauri ios init --ci", tauri("ios", "init", "--ci") == 0)
    if a.phase in ("all", "archive"):
        # 1. unsigned: the archive is made, the export finds no identity and refuses (as Xcode does)
        tauri("ios", "build", "--ci", "--target", "aarch64")
        arcs = glob.glob(os.path.join(gen, "build", "*.xcarchive"))
        ok("unsigned build makes the .xcarchive", len(arcs) == 1, str(arcs))
        if arcs:
            arc = arcs[0]
            files = sorted(os.path.relpath(os.path.join(r, n), arc) for r, ds, ns in os.walk(arc) for n in ds + ns)
            ok(".xcarchive file list equals the Mac's", files == sorted(oracle["archive_files"]),
               f"only linux {sorted(set(files) - set(oracle['archive_files']))} only mac {sorted(set(oracle['archive_files']) - set(files))}")
            info = plistlib.load(open(os.path.join(arc, "Info.plist"), "rb")); mi = dict(oracle["archive_info"])
            for d in (info, mi): d.pop("CreationDate", None)
            ok(".xcarchive Info.plist equals the Mac's (apart from CreationDate)", compare._jsonable(info) == compare._jsonable(mi), f"linux {info} mac {mi}")
            app = glob.glob(os.path.join(arc, "Products", "Applications", "*.app"))[0]
            mine = compare._jsonable(compare.manifest(app))
            with open(os.path.join(work, "ios-app.json"), "w") as f:
                json.dump(mine, f, indent=1, sort_keys=True)
            print("== .app in the archive: Linux vs Mac", flush=True)
            ok("archived .app equals the Mac's apart from EXPECT_IOS", compare.diff(mine, oracle["app"], EXPECT_IOS, note=lambda k, c, l, m: binding_note(app, k, c, l, m)) == 0)
            mf, of = mine["files"], oracle["app"]["files"]
            differ = {k for k in set(mf) & set(of) if mf[k].get("sha256") and mf[k].get("sha256") != of[k].get("sha256")}
            ok("only the Xcode-tool files differ in content", differ <= IOS_TOOL_FILES, str(sorted(differ - IOS_TOOL_FILES)))
            li, mi2 = mine["info_plist"] or {}, oracle["app"]["info_plist"] or {}
            dk = {k for k in set(li) | set(mi2) if li.get(k) != mi2.get(k)}
            ok("Info.plist differs only in " + ", ".join(sorted(IOS_INFO_DIFF | IOS_SDK_DIFF)), dk <= IOS_INFO_DIFF | IOS_SDK_DIFF,
               str(sorted(dk - IOS_INFO_DIFF - IOS_SDK_DIFF)))
            # the SDK keys and LC_BUILD_VERSION's sdk must name the setup action's iPhoneOS SDK itself
            sv, sb = ios_sdk_version()
            want = {"DTSDKName": f"iphoneos{sv}", "DTPlatformVersion": sv, "DTSDKBuild": sb, "DTPlatformBuild": sb}
            got = {k: li.get(k) for k in want}; exe = li.get("CFBundleExecutable")
            msdk = [x.get("sdk") for x in mine["macho"].get(exe) or []]
            ok("SDK keys and the Mach-O sdk are the bundle's iPhoneOS SDK", sv and sb and got == want and msdk and set(msdk) == {sv},
               f"bundle {sv} {sb}; Info.plist {got}; Mach-O sdk {msdk}")
    if a.phase in ("all", "sign", "refuse"):
        # 2. signed: a throwaway distribution identity through IOS_CERTIFICATE (tauri-cli imports it with `security`), an App Store profile installed
        F = fake_apple.FakeAppleService(os.path.join(work, "ca")); n, cert = F.new_identity("distribution", "iNIX Tauri")
        pw = "inix-781-throwaway"; os.environ["INIX_781_P12PW"] = pw; p12 = os.path.join(work, "dist.p12"); F.export_p12(n, p12, "INIX_781_P12PW", legacy=True)
        wwdr = os.path.join(work, "wwdr"); os.makedirs(wwdr)
        subprocess.run(["openssl", "x509", "-in", F.p("wwdr.pem"), "-outform", "DER", "-out", os.path.join(wwdr, "AppleWWDRCA-throwaway.cer")], check=True)
        store = F.download_profile(IOS_BUNDLE_ID, "distribution", cert, name="iNIX Tauri Store", entitlements={"beta-reports-active": True, "get-task-allow": False})
        b64 = lambda f: base64.b64encode(open(f, "rb").read()).decode()
        senv = {**env, "IOS_CERTIFICATE": b64(p12), "IOS_CERTIFICATE_PASSWORD": pw, "IOS_MOBILE_PROVISION": b64(store),
                "INIX_EXPORT_APPLE_ROOT": F.root, "INIX_EXPORT_WWDR": wwdr}
        if a.phase in ("all", "sign"):
            shutil.rmtree(os.path.join(gen, "build"), ignore_errors=True)
            rc = tauri("ios", "build", "--ci", "--target", "aarch64", "--export-method", "app-store-connect", e=senv)
            ipas = glob.glob(os.path.join(gen, "build", "**", "*.ipa"), recursive=True)
            ok("signed build with app-store-connect makes the .ipa", rc == 0 and len(ipas) == 1, f"rc={rc} {ipas}")
            if ipas:
                x = os.path.join(work, "ipa"); zipfile.ZipFile(ipas[0]).extractall(x)
                papp = glob.glob(os.path.join(x, "Payload", "*.app"))[0]
                m = compare._jsonable(compare.manifest(papp)); exe = (m["info_plist"] or {}).get("CFBundleExecutable")
                sig = ((m["macho"].get(exe) or [{}])[0].get("signature") or {})
                ents, der = sig.get("entitlements") or {}, der_entitlements(os.path.join(papp, exe)) or {}
                ok("DER entitlements equal the XML ones", ents and der == ents, f"xml {ents} der {der}")
                ok("signed by the distribution identity's team", sig.get("team") == F.TEAM, str(sig.get("team")))
                ok("embedded.mobileprovision is the App Store profile", os.path.isfile(os.path.join(papp, "embedded.mobileprovision")) and
                   open(os.path.join(papp, "embedded.mobileprovision"), "rb").read() == open(store, "rb").read())
                for kind, e in (("XML", ents), ("DER", der)):
                    ok(f"{kind} entitlements: get-task-allow false", e.get("get-task-allow") is False, str(e.get("get-task-allow")))
                    ok(f"{kind} entitlements: beta-reports-active true", e.get("beta-reports-active") is True, str(e.get("beta-reports-active")))
                    ok(f"{kind} entitlements: application-identifier", e.get("application-identifier") == f"{F.TEAM}.{IOS_BUNDLE_ID}", str(e.get("application-identifier")))
                r = subprocess.run([os.environ.get("INIX_RCODESIGN", "rcodesign"), "verify", os.path.join(papp, exe)], capture_output=True, text=True)
                ok("rcodesign verify of the executable", r.returncode == 0, (r.stdout + r.stderr).strip()[-300:])
        if a.phase in ("all", "refuse"):
            # 3. only a development profile: the App Store export must refuse (no profile allows the distribution of this app)
            F.register_device("00008110-00000000000000E1", "Lab device")
            dev = F.download_profile(IOS_BUNDLE_ID, "development", cert, udids=["00008110-00000000000000E1"], name="iNIX Tauri Dev")
            shutil.rmtree(os.path.join(gen, "build"), ignore_errors=True)
            shutil.rmtree(os.path.join(home, "Library", "MobileDevice"), ignore_errors=True)
            rc = tauri("ios", "build", "--ci", "--target", "aarch64", "--export-method", "app-store-connect", e={**senv, "IOS_MOBILE_PROVISION": b64(dev)})
            arcs = glob.glob(os.path.join(gen, "build", "*.xcarchive"))
            ipas = glob.glob(os.path.join(gen, "build", "**", "*.ipa"), recursive=True)
            ok("with a development profile the App Store export refuses", rc != 0 and len(arcs) == 1 and not ipas, f"rc={rc} archives={arcs} ipas={ipas}")
    res["result"] = "FAIL" if fails else "PASS"
    if a.out:
        with open(a.out, "w") as f:
            json.dump(res, f, indent=1, sort_keys=True)
    print(json.dumps(res, indent=1, sort_keys=True))
    return 1 if fails else 0


def resign(a):
    sys.path.insert(0, HERE)
    import compare
    rc = os.environ.get("INIX_RCODESIGN", "rcodesign")
    os.makedirs(a.work, exist_ok=True)
    jit = os.path.join(a.work, "jit.entitlements.plist")
    with open(jit, "wb") as f:
        plistlib.dump({"com.apple.security.cs.allow-jit": True}, f)
    checks = {}

    def slices(exe):
        with open(exe, "rb") as f:
            return [compare.code_signature(m) or {"signed": False} for m in compare._thin_parts(f.read())]

    def with_jit(sl):
        return bool(sl) and all(s.get("signed") and s.get("entitlements") == {"com.apple.security.cs.allow-jit": True} for s in sl)

    def without(sl):
        return bool(sl) and all(s.get("signed") and "adhoc" in s.get("flag_names", []) and s.get("entitlements") is None
                                and s.get("der_entitlements") is False and 5 not in s["slots"] and 7 not in s["slots"] for s in sl)

    for t in TARGETS:
        src = os.path.join(a.app_dir, "target", t, "release", "bundle", "macos", "TauriAppleProbe.app")
        with open(os.path.join(src, "Contents", "Info.plist"), "rb") as f:
            name = plistlib.load(f)["CFBundleExecutable"]
        w = os.path.join(a.work, t); shutil.rmtree(w, ignore_errors=True); os.makedirs(w)
        bare = os.path.join(w, name); shutil.copy2(os.path.join(src, "Contents", "MacOS", name), bare)
        app = os.path.join(w, "TauriAppleProbe.app"); shutil.copytree(src, app, symlinks=True)
        appexe = os.path.join(app, "Contents", "MacOS", name)
        for label, path, exe in (("executable", bare, bare), (".app", app, appexe)):
            subprocess.run(["codesign", "--force", "-s", "-", "--options", "runtime", "--entitlements", jit, path], check=True)
            checks[f"{t} {label}: signed with allow-jit"] = with_jit(slices(exe))
            subprocess.run(["codesign", "--force", "-s", "-", path], check=True)
            checks[f"{t} {label}: re-sign without --entitlements drops them"] = without(slices(exe))
        checks[f"{t} .app: CodeResources after the re-sign"] = os.path.isfile(os.path.join(app, "Contents", "_CodeSignature", "CodeResources"))
        # control: what rcodesign alone does (the behaviour the stand-in undoes)
        subprocess.run(["codesign", "--force", "-s", "-", "--options", "runtime", "--entitlements", jit, bare], check=True)
        subprocess.run([rc, "sign", "--shallow", bare], check=True)
        checks[f"{t} control: rcodesign alone keeps the entitlements"] = with_jit(slices(bare))
    for k, v in checks.items():
        print(("PASS " if v else "FAIL ") + k)
    print(json.dumps({"checks": checks, "result": "PASS" if all(checks.values()) else "FAIL"}, indent=1, sort_keys=True))
    return 0 if all(checks.values()) else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cli"); c.add_argument("--version", required=True); c.add_argument("--home", required=True)
    p = sub.add_parser("probe"); p.add_argument("--oracle", required=True); p.add_argument("--work", required=True); p.add_argument("--out")
    i = sub.add_parser("ios"); i.add_argument("--oracle", required=True); i.add_argument("--work", required=True); i.add_argument("--out")
    i.add_argument("--phase", choices=("all", "archive", "sign", "refuse"), default="all")
    sub.add_parser("selftest")
    r = sub.add_parser("resign"); r.add_argument("--work", required=True); r.add_argument("--app-dir", required=True)
    n = sub.add_parser("install"); n.add_argument("--work", required=True); n.add_argument("--hfs-tools"); n.add_argument("--cargo-target"); n.add_argument("--out")
    u = sub.add_parser("launch"); u.add_argument("--work", required=True); u.add_argument("--hfs-tools"); u.add_argument("--cargo-target"); u.add_argument("--out"); u.add_argument("--only"); u.add_argument("--require", choices=("start", "webview"), default="webview"); u.add_argument("--seconds", type=int, default=170)
    u.add_argument("--build-only", action="store_true")
    sub.add_parser("launch-selftest")
    sub.add_parser("update-selftest")
    d = sub.add_parser("update"); d.add_argument("--work", required=True); d.add_argument("--cargo-target"); d.add_argument("--out"); d.add_argument("--only"); d.add_argument("--seconds", type=int, default=120)
    k = sub.add_parser("smoke")
    for o in ("--cli", "--probe", "--product", "--target", "--work"):
        k.add_argument(o, required=True)
    a = ap.parse_args()
    return {"cli": cli, "probe": probe, "selftest": selftest, "resign": resign, "smoke": smoke, "ios": ios, "install": install, "launch": launch, "launch-selftest": launch_selftest,
            "update": update, "update-selftest": update_selftest}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
