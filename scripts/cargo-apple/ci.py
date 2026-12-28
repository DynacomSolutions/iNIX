#!/usr/bin/env python3
"""10.INIX-744: the Rust Apple-targets lane. Builds examples/cargo-apple-probe (tokio, a cc-crate C dependency, Core Foundation and objc2)
with `cargo test` for aarch64-apple-darwin, aarch64-apple-ios and aarch64-apple-ios-sim on Linux through
scripts/cargo-apple/env.sh, checks each test binary's Mach-O platform, runs the darwin and iOS-simulator binaries under dxrun through
the Cargo runner when a Darwin root is present, and compares every run with the committed Mac results (mac-oracle.json, from mac_oracle.sh).

  python3 -I scripts/cargo-apple/ci.py --downloads DIR --work DIR [--out results.json] [--triples T1,T2]

13.INIX-905: --triples runs only the named triples (default: all), so that CI can run the macOS triple and the iOS pair as parallel jobs.

DIR/llvm-23.1.3 gives clang and ld64.lld, DIR/xcode-27-cirrus the SDKs (scripts/ci/xcode-inputs.sh). Rust comes from PATH when it is
1.99.0, else a pinned rustup-init installs it under WORK/rust. DXRUN, DXROOT (and QEMU) as for scripts/darwinuser/run.sh; SIMROOT the iOS
RuntimeRoot. In a pod the consumer entry's dxrun component sets them (10.INIX-760 DXROOT, 10.INIX-761 SIMROOT). Without them the run is
reported as skipped and only the build and platform checks gate (consumer-setup.yml requires both runs EQ).
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
CRATE = os.path.join(REPO, "examples", "cargo-apple-probe")
RUST = "1.99.0"
RUSTUP = "1.29.3"
RUSTUP_SHA = {"x86_64": "b1c8cb14e30889e7e2999e6b69e62d9e9b9ffc0f4df8180564d306d9680e6c55",
              "aarch64": "9f608c142e0e38a78957d0661ba1dfaf0b6fb37184cfaa4b9a0aa57af6184282"}
TRIPLES = {  # triple: (expected Mach-O platform, runs here)
    "aarch64-apple-darwin": ("macos", True),
    "aarch64-apple-ios": ("ios", False),             # no iOS device runtime
    "aarch64-apple-ios-sim": ("iossimulator", True),
}
TEST_RE = re.compile(r"^test (\S+) \.\.\. (ok|FAILED|ignored)\s*$")


def log(*a):
    print(*a, flush=True)


def rust(work):
    """(env additions) so that cargo and rustc 1.99.0 with the three targets are on PATH."""
    cargo = shutil.which("cargo")
    if cargo:
        v = subprocess.run([cargo, "--version"], capture_output=True, text=True).stdout
        if v.startswith("cargo " + RUST) and shutil.which("rustup"):
            subprocess.run(["rustup", "target", "add", *TRIPLES], check=True)
            return {}
    home = os.path.join(work, "rust")
    env = {"RUSTUP_HOME": os.path.join(home, "rustup"), "CARGO_HOME": os.path.join(home, "cargo")}
    bin_ = os.path.join(env["CARGO_HOME"], "bin")
    env["PATH"] = bin_ + os.pathsep + os.environ["PATH"]
    if not os.path.exists(os.path.join(bin_, "cargo")):
        arch = os.uname().machine
        arch = {"arm64": "aarch64", "amd64": "x86_64"}.get(arch, arch)
        if arch not in RUSTUP_SHA:
            sys.exit(f"no pinned rustup-init for {arch}")
        url = f"https://static.rust-lang.org/rustup/archive/{RUSTUP}/{arch}-unknown-linux-gnu/rustup-init"
        os.makedirs(home, exist_ok=True)
        init = os.path.join(home, "rustup-init")
        data = urllib.request.urlopen(url, timeout=300).read()
        got = hashlib.sha256(data).hexdigest()
        if got != RUSTUP_SHA[arch]:
            sys.exit(f"rustup-init sha256 {got} != {RUSTUP_SHA[arch]}")
        with open(init, "wb") as f:
            f.write(data)
        os.chmod(init, 0o755)
        subprocess.run([init, "-y", "--no-modify-path", "--profile", "minimal", "--default-toolchain", RUST,
                        *sum((["--target", t] for t in TRIPLES), [])], check=True, env={**os.environ, **env})
    return env


def cargo_env(downloads, base):
    llvm = os.path.join(downloads, "llvm-23.1.3", "LLVM-23.1.3-Linux-X64", "bin")
    env = {**base, "INIX_DOWNLOADS": downloads}
    if os.path.isdir(llvm):
        env.setdefault("INIX_CLANG", os.path.join(llvm, "clang"))
        env.setdefault("INIX_LD64_LLD", os.path.join(llvm, "ld64.lld"))
    out = subprocess.run(["sh", os.path.join(HERE, "env.sh")], capture_output=True, text=True, env=env)
    if out.returncode:
        sys.exit(out.stderr)
    for line in out.stdout.splitlines():
        m = re.match(r"export (\w+)='([^']*)'(:\"\$PATH\")?$", line)
        if not m:
            sys.exit(f"env.sh: unexpected line {line!r}")
        env[m[1]] = m[2] + (os.pathsep + env["PATH"] if m[3] else "")
    return env


def platform(objdump, path):
    """the Mach-O platform of PATH: LC_BUILD_VERSION, else LC_VERSION_MIN_* (low deployment targets)."""
    t = subprocess.run([objdump, "--macho", "--private-headers", path], capture_output=True, text=True).stdout
    m = re.search(r"cmd LC_BUILD_VERSION.*?platform (\w+)", t, re.S)
    if m:
        return m[1]
    m = re.search(r"cmd LC_VERSION_MIN_(\w+)", t)
    return {"MACOSX": "macos", "IPHONEOS": "ios"}.get(m[1], m[1]) if m else None


def parse(text):
    r = {}
    for line in text.splitlines():
        m = TEST_RE.match(line)
        if m:
            r[m[1]] = m[2]
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--downloads", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--out")
    ap.add_argument("--triples", default=",".join(TRIPLES))
    a = ap.parse_args()
    want_triples = a.triples.split(",")
    if any(t.startswith("x86_64-apple-") for t in want_triples):
        sys.exit("cargo-apple: x86_64 Apple targets are not supported: iNIX builds arm64 only (use aarch64-apple-darwin, aarch64-apple-ios or aarch64-apple-ios-sim)")
    unknown = [t for t in want_triples if t not in TRIPLES]
    if unknown:
        sys.exit(f"unknown triple {unknown}, known: {', '.join(TRIPLES)}")
    os.makedirs(a.work, exist_ok=True)
    env = cargo_env(a.downloads, {**os.environ, **rust(a.work)})
    env.setdefault("CARGO_TARGET_DIR", os.path.join(a.work, "target"))
    env.setdefault("CARGO_APPLE_TIMEOUT", "600")
    objdump = os.path.join(os.path.dirname(env["CARGO_APPLE_CLANG"]), "llvm-objdump")
    objdump = objdump if os.path.exists(objdump) else shutil.which("llvm-objdump")
    oracle = json.load(open(os.path.join(CRATE, "mac-oracle.json")))
    res, ok = {"rust": RUST, "triples": {}}, True
    for t, (plat, runs) in TRIPLES.items():
        if t not in want_triples:
            continue
        r = res["triples"][t] = {}
        p = subprocess.run(["cargo", "test", "--locked", "--target", t, "--no-run", "--message-format=json-render-diagnostics"],
                           cwd=CRATE, env=env, capture_output=True, text=True)
        exes = [json.loads(l)["executable"] for l in p.stdout.splitlines()
                if l.startswith("{") and json.loads(l).get("executable")]
        r["build"] = "ok" if p.returncode == 0 and exes else "FAILED"
        r["platforms"] = sorted({platform(objdump, e) or "?" for e in exes})
        if r["build"] != "ok" or r["platforms"] != [plat]:
            log(p.stderr[-4000:])
            log(f"{t}: build {r['build']}, platforms {r['platforms']} (want {plat})")
            ok = False
            continue
        log(f"{t}: build ok, {len(exes)} test binaries, platform {plat}")
        if not runs:
            r["run"] = "not run here (build only)"
            continue
        missing = [v for v in ("DXRUN", "DXROOT") + (("SIMROOT",) if t.endswith("-sim") else ()) if not env.get(v)]
        if missing:
            r["run"] = "skipped: " + ", ".join(missing) + " not set"
            log(f"{t}: {r['run']}")
            continue
        p = subprocess.run(["cargo", "test", "--locked", "--target", t, "--", "--test-threads=1"], cwd=CRATE, env=env,
                           capture_output=True, text=True)
        tests = parse(p.stdout)
        r["tests"] = tests
        want = oracle["triples"].get(t, {}).get("tests")
        r["run"] = "EQ" if want and tests == want else "NE"
        log(f"{t}: cargo test rc {p.returncode}, {sum(v == 'ok' for v in tests.values())}/{len(tests)} ok, vs Mac {r['run']}")
        if r["run"] != "EQ":
            log(p.stdout[-4000:], p.stderr[-4000:])
            for k in sorted(set(tests) | set(want or {})):
                if tests.get(k) != (want or {}).get(k):
                    log(f"  {k}: linux {tests.get(k)} mac {(want or {}).get(k)}")
            ok = False
        if t == "aarch64-apple-darwin":
            # 10.INIX-823: dxrun knows a peer by its file, not its name. The peer tests again under a copy of dxrun with another name, and
            # with the child on a second copy (DXRUN_SELF: what dxrun starts a Darwin child with), which only the ELF note names a dxrun
            cp = [os.path.join(a.work, f"dxrun-renamed-{k}") for k in "ab"]
            for c in cp:
                shutil.copy2(env["DXRUN"], c)
            for name, extra in (("renamed", {"DXRUN": cp[0]}), ("two copies", {"DXRUN": cp[0], "DXRUN_SELF": cp[1]})):
                p = subprocess.run(["cargo", "test", "--locked", "--target", t, "--test", "csops_peer", "--test", "process", "--",
                                    "--test-threads=1"], cwd=CRATE, env={**env, **extra}, capture_output=True, text=True)
                tr = parse(p.stdout)
                bad = sorted(k for k, v in tr.items() if v != "ok" and k != "csops_peer_child_waits")
                r[f"dxrun {name}"] = "ok" if p.returncode == 0 and tr and not bad else "FAILED: " + ", ".join(bad or ["no tests"])
                log(f"{t}: peer tests under dxrun {name}: {r[f'dxrun {name}']}")
                if r[f"dxrun {name}"] != "ok":
                    log(p.stdout[-3000:], p.stderr[-3000:])
                    ok = False
        # 10.INIX-831: tests/wsysrace.rs once more with dxrun's test knob, which raises a signal inside a wait's last window (the Mac has
        # no such knob: there the tests are "ignored", as in the run above). Every case must pass. darwin only: the window is dxrun's own code,
        # the same for both triples, and simrun.sh starts a simulator process with a clean environment (as simctl spawn), without the knob.
        if t != "aarch64-apple-darwin":
            continue
        p = subprocess.run(["cargo", "test", "--locked", "--target", t, "--test", "wsysrace"], cwd=CRATE,
                           env={**env, "DXRUN_TEST_WSYS_RAISE": "30", "CARGO_APPLE_PROBE_WSYS": "1"}, capture_output=True, text=True)
        w = r["wsysrace"] = parse(p.stdout)
        log(f"{t}: wsysrace with the knob: {sum(v == 'ok' for v in w.values())}/{len(w)} ok")
        if not w or any(v != "ok" for v in w.values()):
            log(p.stdout[-4000:], p.stderr[-4000:])
            ok = False
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1, sort_keys=True)
    log(json.dumps(res, indent=1, sort_keys=True))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
