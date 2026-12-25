#!/usr/bin/env python3
"""Generate or verify the input manifest of the Linux Apple build (2.INIX-012).

  inputs.py generate [--out docs/research/artifacts/inix-012-inputs.json] [--cache FILE]
  inputs.py verify   [--manifest docs/research/artifacts/inix-012-inputs.json] [--cache FILE] [--trees]
(--out and --manifest default to that committed manifest; $INIX_DATA overrides the .data folder.)
  inputs.py --self-test

Every entry has id, role, version, source_url, pin (commit, tag or digest), sha256 and sha256_kind:
  file  sha256 of the file bytes
  git-commit  upstream source pinned by tag commit only (no sha256; the commit id is content-addressed)
  tree  sha256 over "relpath NUL (sha256 | L:linktarget) LF" for every file in sorted walk order, the format of
        scripts/sdk/sdkextract.py tree_hash (so the SDK entries equal the INIX-006 inspect.json hashes); `.git` is skipped.
Paths in the manifest are relative to $DATA (the iNIX .data folder), $HOME or the repository. Tree hashes are slow and are
cached in --cache (keyed by path, size and mtime of the root entries); `verify` checks files always and trees with --trees.
"""
import argparse, concurrent.futures as cf, hashlib, json, os, platform, subprocess, sys

DATA = os.environ.get("INIX_DATA", os.path.expanduser("~/.inix"))
HOME = os.path.expanduser("~")
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DL = "$DATA/downloads"
SW = f"{DL}/swift-6.4.1"
CIRRUS = "https://ghcr.io/v2/cirruslabs/macos-tahoe-xcode (tag 27)"


def real(p): return p.replace("$DATA", DATA).replace("$HOME", HOME).replace("$REPO", REPO)


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""): h.update(b)
    return h.hexdigest()


def tree_hash(root):
    files = []
    for d, dirs, fs in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x != ".git")
        files += [os.path.join(d, f) for f in sorted(fs)]
    def one(p): return "L:" + os.readlink(p) if os.path.islink(p) else sha_file(p)
    with cf.ThreadPoolExecutor(12) as ex: vals = list(ex.map(one, files))
    h = hashlib.sha256()
    for p, v in zip(files, vals): h.update(f"{os.path.relpath(p, root)}\0{v}\n".encode())
    return h.hexdigest(), len(files)


def git(path, *a): return subprocess.run(["git", "-C", real(path), *a], capture_output=True, text=True).stdout.strip()


def cmd1(*a):
    p = subprocess.run(list(a), capture_output=True, text=True); return (p.stdout or p.stderr).splitlines()[0].strip() if (p.stdout or p.stderr) else ""


def entries():
    """(id, role, version, source_url, pin, path, kind, used_by)"""
    E = []; add = lambda *x: E.append(x)
    B = "$HOME/.swiftpm/swift-sdks/darwin.artifactbundle"
    ALL = "direct cells, SwiftPM cells"
    add("swift-toolchain-archive", "compiler", "6.4.1", "https://download.swift.org/swift-6.4.1-release/ubuntu2404/swift-6.4.1-RELEASE/swift-6.4.1-RELEASE-ubuntu24.04.tar.gz", "swift-6.4.1-RELEASE", f"{SW}/swift-6.4.1-RELEASE-ubuntu24.04.tar.gz", "file", "all Swift cells (acquisition)")
    add("swift-toolchain-signature", "compiler", "6.4.1", "same URL plus .sig", "PGP detached signature", f"{SW}/swift-6.4.1-RELEASE-ubuntu24.04.tar.gz.sig", "file", "acquisition check")
    add("swift-toolchain-tree", "compiler", "6.4.1", "extracted from swift-toolchain-archive", "swift-6.4.1-RELEASE", f"{SW}/swift-6.4.1-RELEASE-ubuntu24.04", "tree", "swiftc, swift-build, swift-frontend, lld, clang headers")
    add("llvm-archive", "compiler", "23.1.3", "https://github.com/llvm/llvm-project/releases/tag/llvmorg-23.1.3 (asset LLVM-23.1.3-Linux-X64.tar.zst; exact asset URL not recorded at download time)", "llvmorg-23.1.3", f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64.tar.zst", "file", "acquisition")
    add("llvm-tree", "compiler", "23.1.3", "extracted from llvm-archive", "llvmorg-23.1.3", f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64", "tree", "clang, ld64.lld, llvm-objdump in direct cells")
    add("xtool-appimage", "build driver", "1.22.2", "https://github.com/xtool-org/xtool/releases/download/1.22.2/xtool-x86_64.AppImage", "tag 1.22.2", f"{DL}/xtool-1.22.2/xtool-x86_64.AppImage", "file", "xtool-ios cell")
    add("xtool-extracted-tree", "build driver", "1.22.2", "extracted from the AppImage (squashfs)", "tag 1.22.2", f"{DL}/xtool-1.22.2/squashfs-root", "tree", "xtool-ios cell")
    add("darwin-swift-sdk-bundle", "SDK glue", "xtool darwinTools=1.1.0 oam=1.3.0", "built locally by `xtool sdk build` from the Xcode 27.0 SDKs, installed with `xtool sdk install --slim`, then given the Swift 6.4.1 clang resource headers by `scripts/swift-sdk/fix_clang_headers.py --replace` (2.INIX-425)", "darwin-sdk-version.txt: epoch=3,darwinTools=1.1.0,oam=1.3.0", B, "tree", "SwiftPM cells, xtool-ios, macro fixture (read-only)")
    add("ld64.lld-llvm-21.1.6", "linker", "LLD 21.1.6", "https://github.com/xtool-org/darwin-tools-linux-llvm/releases/tag/v1.1.0 (downloaded by `xtool sdk build`; asset name not recorded)", "darwinTools 1.1.0", f"{B}/toolset/bin/orig/ld64.lld", "file", "SwiftPM and xtool links")
    add("dsymutil", "debug tool", "darwinTools 1.1.0", "https://github.com/xtool-org/darwin-tools-linux-llvm/releases/tag/v1.1.0", "darwinTools 1.1.0", f"{B}/toolset/bin/dsymutil", "file", "xtool (not invoked by the offline cells unless the log shows it)")
    add("llvm-lib", "librarian", "darwinTools 1.1.0", "https://github.com/xtool-org/darwin-tools-linux-llvm/releases/tag/v1.1.0", "darwinTools 1.1.0", f"{B}/toolset/bin/llvm-lib", "file", "static libraries")
    add("openapplemacros-server", "macro host", "oam 1.3.0", "https://github.com/xtool-org/OpenAppleMacros/releases/tag/v1.3.0 (downloaded by `xtool sdk build`; asset name not recorded)", "oam 1.3.0", f"{B}/OpenAppleMacrosServer", "file", "macro cells (non-Apple macros)")
    add("cirrus-image-manifest", "SDK source", "Xcode 27.0 (27A266a)", CIRRUS, "OCI manifest, see inix-006", f"{DL}/xcode-27-cirrus/manifest.json", "file", "SDK provenance")
    import_inspect = json.load(open(real(f"{DL}/xcode-27-cirrus/inspect.json")))
    for e in import_inspect:
        n = e["sdk"].split("/")[0].replace(".platform", "")
        add(f"xcode-27.0-{n.lower()}-sdk", "SDK", "27.0", CIRRUS + ", extracted per docs/research/inix-006-sdk-extraction.md", f"inspect.json tree_sha256 {e['tree_sha256'][:12]}", f"{DL}/xcode-27-cirrus/sdks/{e['sdk']}", "tree", ALL if n in ("MacOSX", "iPhoneOS", "iPhoneSimulator") else "direct cells")
    add("osxcross", "toolchain", "27d21e4", "https://github.com/tpoechtrager/osxcross", "27d21e4977c9751d01199c7a226a6faf494c3dd9", f"{DL}/osxcross-27d21e4", "tree", "osxcross cells")
    add("osxcross-macosx27-sdk-tarball", "SDK", "27.0 (Command Line Tools pkg)", "built from the INIX-006 CLT extraction", "MacOSX27.0.sdk.tar.gz", f"{DL}/osxcross-27d21e4/tarballs/MacOSX27.0.sdk.tar.gz", "file", "osxcross build")
    for n, u, c in (("cctools-port", "https://github.com/tpoechtrager/cctools-port.git", None), ("apple-libtapi", "https://github.com/tpoechtrager/apple-libtapi.git", None), ("xar", "https://github.com/tpoechtrager/xar.git", None)):
        add(f"osxcross-dep-{n}", "toolchain source", "git HEAD", u, git(f"{DL}/osxcross-27d21e4/build/{n}", "rev-parse", "HEAD"), f"{DL}/osxcross-27d21e4/build/{n}", "tree", "osxcross build")
    TC = "$DATA/toolchains/swift-build-patched"
    # Pristine upstream sources are pinned by tag commit (content-addressed); the patches, the build script and the resolved dependency pins are files below.
    add("swift-build-source", "build engine source", "swift-6.4.1-RELEASE", "https://github.com/swiftlang/swift-build", "495f7280b7d9a2eba9230d016c1b3d97bd10b2a6", None, "git-commit", "patched swift-build driver and swbuild (swb cell)")
    add("swiftpm-source", "build engine source", "swift-6.4.1-RELEASE", "https://github.com/swiftlang/swift-package-manager", "f0065c5a061542acce0f3aa6394cc77c726c6577", None, "git-commit", "patched swift-build driver (swb cell)")
    for p in sorted(os.listdir(f"{REPO}/scripts/swiftbuild/patches")):
        add(f"patch-{p[:4]}", "patch", "3.INIX-077" if int(p[:4]) < 9 else "3.INIX-227" if int(p[:4]) < 11 else "3.INIX-397" if int(p[:4]) == 11 else "8.INIX-220" if int(p[:4]) == 12 else "2.INIX-420", "this repository", p, f"$REPO/scripts/swiftbuild/patches/{p}", "file", "patched swift-build driver" + ("" if p.startswith("0003") else " and swbuild") + (" (not in the installed driver, 2.INIX-407)" if int(p[:4]) == 12 else ""))
    add("swift-build-driver-resolved", "lock file", "Package.resolved", "root Package.resolved of the 3.INIX-077 SwiftPM tree; every dependency pinned by commit", "swift-build-driver.Package.resolved", "$REPO/scripts/swiftbuild/swift-build-driver.Package.resolved", "file", "build_driver.sh (--force-resolved-versions)")
    add("swift-build-driver-build-script", "build recipe", "2.INIX-385", "this repository", "build_driver.sh", "$REPO/scripts/swiftbuild/build_driver.sh", "file", "rebuilds the driver twice from the pins above, in different folders at one mounted path")
    add("swbuild-resolved", "lock file", "Package.resolved", "what `swift package resolve` gave for swift-build on 2026-10-23 (the tag has none); every dependency pinned by commit", "swbuild.Package.resolved", "$REPO/scripts/swiftbuild/swbuild.Package.resolved", "file", "build_swbuild.sh (--force-resolved-versions)")
    add("swbuild-build-script", "build recipe", "INIX-420", "this repository", "build_swbuild.sh", "$REPO/scripts/swiftbuild/build_swbuild.sh", "file", "rebuilds swbuild and SWBBuildServiceBundle twice from the pins above, in different folders at one mounted path")
    add("patched-swift-build-driver", "build engine", "6.4.1 + patches 0001 to 0013", "built by build_driver.sh with PATCH_MAX=0013 (2.INIX-385, 2.INIX-407, INIX-420); builds bit-identical at any WORK path", "toolchains/swift-build-patched/swift-build", f"{TC}/swift-build", "file", "swb cell (SwiftPM --build-system swiftbuild)")
    add("patched-swbuild", "build engine", "6.4.1 + patches 0001, 0002, 0004 to 0010 and 0013", "built by build_swbuild.sh from swift-build-source and the patches (3.INIX-227, INIX-420); two builds identical", "toolchains/swift-build-patched/swbuild", f"{TC}/swbuild", "file", "e2e_*.sh (swbuild build); not run by the offline cells")
    add("patched-swbuild-service-bundle", "build engine", "6.4.1 + patches 0001, 0002, 0004 to 0010 and 0013", "built with swbuild by build_swbuild.sh (3.INIX-227, INIX-420); swbuild looks for it beside itself", "toolchains/swift-build-patched/SWBBuildServiceBundle", f"{TC}/SWBBuildServiceBundle", "file", "swbuild")
    S = "$DATA/toolchains/offline-rebuild/deps"  # 2.INIX-385: scratch/inix-012/deps was pruned (cluster 287); re-acquired here, tree hashes equal the 2.INIX-012 ones
    add("swift-syntax", "SwiftPM dependency", "604.0.0", "https://github.com/swiftlang/swift-syntax.git", "050f1a346fbbac0ca2cfb15a95274f7bd1cf0ccf", f"{S}/plugin/checkouts/swift-syntax", "tree", "plugin-host cell (macro plugin)")
    add("swift-argument-parser", "SwiftPM dependency", "1.5.0", "https://github.com/apple/swift-argument-parser.git", "41982a3656a71c768319979febd796c6fd111d5c", f"{S}/sample/checkouts/swift-argument-parser", "tree", "swiftpm-sample cells")
    add("swiftpm-sample-resolved", "lock file", "Package.resolved", "produced by `swift package resolve` in acquire.sh", "pins swift-argument-parser 1.5.0", f"{S}/sample/Package.resolved", "file", "swiftpm-sample cells")
    add("macro-plugin-resolved", "lock file", "Package.resolved", "scripts/apple-macros/Package.resolved", "pins swift-syntax 604.0.0", "$REPO/scripts/apple-macros/Package.resolved", "file", "plugin-host cell")
    add("macro-plugin-prebuilt", "macro host", "3.INIX-085 build", "built from scripts/apple-macros (cell plugin-host rebuilds it)", "scratch/inix-085/plugin-build", "$DATA/scratch/inix-085/plugin-build/release/AppleMacrosPlugin", "file", "reference only")
    add("go-mod", "Go dependencies", "go 1.20 directive", "this repository", "go.mod", "$REPO/go.mod", "file", "go-cli cell")
    add("go-sum", "Go dependencies", "all module hashes (h1:)", "this repository; each line pins a module by content hash", "go.sum", "$REPO/go.sum", "file", "go-cli cell")
    add("go-module-cache", "Go dependencies", "fetched by acquire.sh", "https://proxy.golang.org", "verified against go.sum by the go tool", f"{S}/gomod", "tree", "go-cli cell (GOPROXY=off)")
    for n, u in (("rcodesign", "https://github.com/indygreg/apple-platform-rs/releases/tag/apple-codesign%2F0.29.0"), ):
        add("compiler-rt-shim-source", "source", "3.INIX-028 shim", "this repository", "weak __isPlatformVersionAtLeast", "$REPO/examples/apple-macros/Sources/CompilerRTShim/shim.c", "file", "iOS link cells (Darwin compiler-rt is absent from the Linux toolchain)")
    GO = f"{DL}/go-1.26.5"
    add("go-toolchain-archive", "compiler", "go1.26.5", "https://go.dev/dl/go1.26.5.linux-amd64.tar.gz", "sha256 declared in .github/workflows/ci.yml (GO_SHA256)", f"{GO}/go1.26.5.linux-amd64.tar.gz", "file", "go-cli cell (acquisition)")
    add("go-toolchain-tree", "compiler", "go1.26.5", "extracted from go-toolchain-archive", "go1.26.5", f"{GO}/tree/go", "tree", "go-cli cell (go, compile, link, asm from GOROOT)")
    add("rcodesign-0.29.0", "signing tool", "0.29.0", u, "apple-codesign-0.29.0-x86_64-unknown-linux-musl", f"{DL}/rcodesign-0.29.0/apple-codesign-0.29.0-x86_64-unknown-linux-musl.tar.gz", "file", "not used by these cells (unsigned outputs)")
    add("assetkit-source", "resource tool", "e763558", "https://github.com/xtool-org/AssetKit", "e763558", f"{DL}/assetkit-e763558/source.tar.gz", "file", "not used by these cells")
    return E


def python_deps():
    mods = {}
    for m in ("jsonschema", "boto3", "pbxproj"):
        p = subprocess.run([sys.executable, "-I", "-c", f"import importlib.metadata as m; print(m.version('{m}' if '{m}' != 'pbxproj' else 'pbxproj'))"], capture_output=True, text=True)
        mods[m] = p.stdout.strip() or "not installed"
    return mods


def host_tools():
    out = {}
    for n, a in (("python3", ["python3", "--version"]), ("go", ["go", "version"]), ("git", ["git", "--version"]), ("strace", ["strace", "-V"]), ("unshare", ["unshare", "--version"]),
                 ("systemd-run", ["systemd-run", "--version"]), ("bash", ["bash", "--version"]), ("ldd", ["ldd", "--version"]), ("sha256sum", ["sha256sum", "--version"]), ("gcc", ["gcc", "--version"]), ("cmake", ["cmake", "--version"]), ("make", ["make", "--version"]), ("ld.gold", ["ld.gold", "--version"])):
        out[n] = cmd1(*a)
    return out


def generate(cache_path, out):
    cache = json.load(open(cache_path)) if cache_path and os.path.exists(cache_path) else {}
    res = []
    for (i, role, ver, url, pin, path, kind, used) in entries():
        if kind == "git-commit":
            res.append({"id": i, "role": role, "version": ver, "source_url": url, "pin": pin, "path": None, "sha256": None, "sha256_kind": kind, "used_by": used}); continue
        if kind == "declared":
            res.append({"id": i, "role": role, "version": ver, "source_url": url, "pin": pin, "path": None, "sha256": path[7:], "sha256_kind": "declared", "used_by": used}); continue
        rp = real(path)
        if not os.path.exists(rp): res.append({"id": i, "role": role, "version": ver, "source_url": url, "pin": pin, "path": path, "sha256": None, "sha256_kind": kind, "used_by": used, "status": "missing"}); continue
        if kind == "file": h, n = sha_file(rp), 1
        else:
            st = os.stat(rp); key = f"{rp}:{st.st_mtime_ns}"
            if key not in cache: print("tree", i, flush=True); cache[key] = tree_hash(rp)
            h, n = cache[key]
            if cache_path: json.dump(cache, open(cache_path, "w"))
        res.append({"id": i, "role": role, "version": ver, "source_url": url, "pin": pin, "path": path, "sha256": h, "sha256_kind": kind, "files": n, "used_by": used})
    m = {"schema": "inix-012-inputs-v1", "host_tools_not_in_manifest": host_tools(), "python_dependencies": python_deps(), "inputs": res}
    json.dump(m, open(out, "w"), indent=1); open(out, "a").write("\n"); return m


def fetch_missing(rp, sha256):
    """10.INIX-946: a file under the downloads folder that is missing is fetched from INIX_DOWNLOADS_HOST (checked against its manifest sha256); an unreachable or unset host leaves it missing."""
    dl = os.path.join(DATA, "downloads") + os.sep
    if not rp.startswith(dl): return rp
    sys.path.insert(0, os.path.join(REPO, "scripts", "lib")); import downloads
    try: return downloads.resolve(rp[len(dl):], root=dl.rstrip(os.sep), sha256=sha256)
    except SystemExit as x: print(x, file=sys.stderr); return rp


def verify(manifest, cache_path, trees):
    m = json.load(open(manifest)); bad = []
    cache = json.load(open(cache_path)) if cache_path and os.path.exists(cache_path) else {}
    for e in m["inputs"]:
        if e["sha256_kind"] in ("declared", "git-commit"): continue
        rp = real(e["path"])
        if e["sha256_kind"] == "file" and not os.path.exists(rp): rp = fetch_missing(rp, e["sha256"])
        if e.get("status") == "missing" or not os.path.exists(rp): bad.append((e["id"], "missing")); continue
        if e["sha256_kind"] == "file": got = sha_file(rp)
        elif trees: got = tree_hash(rp)[0]
        else: continue
        if got != e["sha256"]: bad.append((e["id"], "sha256 differs"))
    return bad


def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(f"{t}/a/b"); open(f"{t}/a/b/f", "w").write("x"); os.symlink("b/f", f"{t}/a/l")
        h1 = tree_hash(f"{t}/a"); h2 = tree_hash(f"{t}/a"); assert h1 == h2 and h1[1] == 2
        open(f"{t}/a/b/f", "w").write("y"); assert tree_hash(f"{t}/a")[0] != h1[0]
        assert sha_file(f"{t}/a/b/f") == hashlib.sha256(b"y").hexdigest()
        # 2.INIX-385: a git-commit entry has no path and no sha256; verify skips it and still flags a changed file
        json.dump({"inputs": [{"id": "src", "sha256_kind": "git-commit", "path": None, "sha256": None}, {"id": "f", "sha256_kind": "file", "path": f"{t}/a/b/f", "sha256": hashlib.sha256(b"y").hexdigest()}]}, open(f"{t}/m.json", "w"))
        assert verify(f"{t}/m.json", None, False) == []
        open(f"{t}/a/b/f", "w").write("z"); assert verify(f"{t}/m.json", None, False) == [("f", "sha256 differs")]
    print("inputs self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("cmd", nargs="?"); ap.add_argument("--out"); ap.add_argument("--manifest"); ap.add_argument("--cache"); ap.add_argument("--trees", action="store_true"); ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    # 2.INIX-407: --manifest/--out defaulted to None and crashed json.load/open with a TypeError; default to the committed manifest.
    MF = os.path.join(REPO, "docs/research/artifacts/inix-012-inputs.json"); a.manifest = a.manifest or MF; a.out = a.out or MF
    if a.self_test: self_test(); sys.exit(0)
    if a.cmd == "generate": m = generate(a.cache, a.out); print(len(m["inputs"]), "entries", sum(1 for e in m["inputs"] if e.get("status") == "missing"), "missing")
    elif a.cmd == "verify":
        bad = verify(a.manifest, a.cache, a.trees); print("verify:", "ok" if not bad else bad); sys.exit(1 if bad else 0)
    else: ap.error("generate | verify | --self-test")
