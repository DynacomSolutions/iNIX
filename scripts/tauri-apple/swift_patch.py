#!/usr/bin/env python3
"""10.INIX-781: the Swift half of a Tauri iOS build on a Linux host.

On a Mac the build scripts of tauri (the "Tauri" Swift package, mobile/ios-api), tauri-plugin (each plugin's ios/ package) and tauri-utils
(link_apple_library: swift-rs runs `swift build --sdk --triple` and links the static library) build and link the Swift code for an iOS target.
All three gate that code on the build host (#[cfg(target_os = "macos")]), so a Linux host links an app with no Swift in it (undefined
init_plugin_*, register_plugin, ...). This script copies the consumer's own locked versions of the three crates from the cargo registry,
widens only those host gates to Linux, and writes a cargo config with a [patch.crates-io] for them:

  swift_patch.py --manifest-path src-tauri/Cargo.toml --out DIR       prints DIR/inix-cargo.toml

scripts/tauri-apple/bin/xcodebuild runs it before the build, into gen/apple/.tauri (Tauri's own scratch folder); the patched cargo-mobile2
passes the file to the iOS `cargo build` with --config (scripts/tauri-apple/patch.py). Cargo writes the patch into Cargo.lock, so the stand-in
puts the consumer's Cargo.lock back after each build. swift-rs itself is not gated: it finds the SDK with `xcrun` (scripts/cargo-apple/bin/xcrun)
and compiles with the `swift` on PATH (the setup action's Swift toolchain).
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, tomllib

GATE = 'cfg(target_os = "macos")'
WIDE = 'cfg(any(target_os = "macos", target_os = "linux"))'
# crate -> files whose host gates are widened; and a line each file must hold (the edit is refused if the crate's source moved)
EDITS = {
    "tauri": {"build.rs": 'tauri_utils::build::link_apple_library("Tauri"'},
    "tauri-plugin": {"src/build/mobile.rs": "tauri_utils::build::link_apple_library(", "Cargo.toml": "[target.'cfg(target_os = \"macos\")'.dependencies.plist]"},
    "tauri-utils": {"src/build.rs": "pub fn link_apple_library(", "Cargo.toml": "[target.'cfg(target_os = \"macos\")'.dependencies.swift-rs]"},
}
REGISTRY = ("registry+https://github.com/rust-lang/crates.io-index", "sparse+https://index.crates.io/")


def die(msg):
    sys.exit(f"swift_patch: {msg}")


def lock_path(manifest):
    r = subprocess.run(["cargo", "locate-project", "--workspace", "--message-format", "plain", "--manifest-path", manifest], capture_output=True, text=True)
    if r.returncode: die(f"cargo locate-project: {r.stderr.strip()}")
    return os.path.join(os.path.dirname(r.stdout.strip()), "Cargo.lock")


def registry_src(name, ver):
    home = os.environ.get("CARGO_HOME") or os.path.join(os.path.expanduser("~"), ".cargo")
    hits = sorted(glob.glob(os.path.join(home, "registry", "src", "*", f"{name}-{ver}")))
    return hits[0] if hits else None


def patch_crate(name, ver, src, out):
    dst = os.path.join(out, f"{name}-{ver}")
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst, symlinks=True, ignore=shutil.ignore_patterns(".cargo-checksum.json", ".cargo-ok", "target"))
    for rel, must in EDITS[name].items():
        p = os.path.join(dst, rel); s = open(p).read()
        if must not in s: die(f"{name} {ver}: {rel} has no {must!r}; this version is not served (patch {__file__})")
        n = s.count(GATE)
        if not n: die(f"{name} {ver}: {rel} has no {GATE}")
        open(p, "w").write(s.replace(GATE, WIDE))
    return dst


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--manifest-path", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args()
    lock = lock_path(a.manifest_path)
    if not os.path.isfile(lock): die(f"{lock}: no Cargo.lock (run the build once on the host, or commit the lock)")
    pkgs = tomllib.load(open(lock, "rb")).get("package", [])
    want = {}
    for p in pkgs:
        if p["name"] in EDITS and p.get("source", "") in REGISTRY:
            if p["name"] in want and want[p["name"]] != p["version"]: die(f"{lock} locks two versions of {p['name']}")
            want[p["name"]] = p["version"]
    if "tauri" not in want: die(f"{lock} locks no crates.io tauri")
    if any(registry_src(n, v) is None for n, v in want.items()):
        r = subprocess.run(["cargo", "fetch", "--manifest-path", a.manifest_path], capture_output=True, text=True)
        if r.returncode: die(f"cargo fetch: {r.stderr.strip()[-400:]}")
    os.makedirs(a.out, exist_ok=True)
    pdir = os.path.join(os.path.abspath(a.out), "inix-patches"); os.makedirs(pdir, exist_ok=True)
    lines = ["# 10.INIX-781 (scripts/tauri-apple/swift_patch.py): Swift build of tauri, tauri-plugin and tauri-utils on a Linux host", "[patch.crates-io]"]
    for n, v in sorted(want.items()):
        src = registry_src(n, v) or die(f"{n} {v} is not in the cargo registry after cargo fetch")
        lines.append(f"{n} = {{ path = {json.dumps(patch_crate(n, v, src, pdir))} }}")
    cfg = os.path.join(os.path.abspath(a.out), "inix-cargo.toml")
    open(cfg, "w").write("\n".join(lines) + "\n")
    print(cfg)


if __name__ == "__main__":
    main()
