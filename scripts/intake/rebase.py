#!/usr/bin/env python3
"""10.INIX-521: do our patches still apply to a newer upstream tag, and (with --build) do the patched tools still build?

  python3 -I scripts/intake/rebase.py check --work DIR [--lane stable|beta] [--swift-tag T] [--llvm-tag T] [--out FILE]
  python3 -I scripts/intake/rebase.py build --work DIR [--parts swift-build,lld,clang-x1,compiler-rt] [--swift-tag T] [--llvm-tag T] [--out FILE]
  python3 -I scripts/intake/rebase.py --self-test

`check`: per component a shallow, blob-less, sparse clone of the pinned tag (the control, which must apply cleanly) and of the newer tag, then every patch in order
with `git apply`. A failing patch is applied with --reject so later patches still get a verdict; the report names the files and counts the rejected hunks.
`build`: runs the existing build scripts against the newer tag (scripts/swiftbuild, scripts/llvm-x1, scripts/compilerrt, scripts/lld-arm64e through a retargeted
copy, so its CI cache key does not change) and records the wall time of each. Only parts whose patches all apply are built.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
S = os.path.dirname(HERE)  # scripts/
GH = "https://github.com/"
LLVM, SWIFT_LLVM = GH + "llvm/llvm-project", GH + "swiftlang/llvm-project"
sp = lambda *p: sorted(glob.glob(os.path.join(S, *p)))
SWB = [p for p in sp("swiftbuild", "patches", "*.patch") if not os.path.basename(p).startswith(("0003-", "0020-"))]  # 0003, 0020: swift-package-manager
# name: repo, pinned tag, track (which newer tag to compare), sparse paths, patches
COMPONENTS = {
    "swift-build": dict(repo=GH + "swiftlang/swift-build", pin="swift-6.4.1-RELEASE", track="swift", sparse=None, patches=SWB),
    "swiftpm": dict(repo=GH + "swiftlang/swift-package-manager", pin="swift-6.4.1-RELEASE", track="swift", sparse=None, patches=sp("swiftbuild", "patches", "0003-*.patch") + sp("swiftbuild", "patches", "0020-*.patch")),
    "lld": dict(repo=LLVM, pin="llvmorg-23.1.3", track="llvm", sparse=["lld", "cmake", "third-party", "llvm/include/llvm/BinaryFormat", "llvm/utils/FileCheck"],
                patches=[os.path.join(S, "lld-arm64e", "lld-arm64e.patch"), os.path.join(S, "lld-arm64e", "lld-arm64_32.patch"), os.path.join(S, "lld-arm64e", "lld-reexport-order.patch")]),
    "clang-x1": dict(repo=LLVM, pin="llvmorg-23.1.3", track="llvm", sparse=None, patch_paths=True, patches=[os.path.join(S, "llvm-x1", "x1.patch")]),
    "compiler-rt": dict(repo=SWIFT_LLVM, pin="swift-6.4.1-RELEASE", track="swift", sparse=["compiler-rt", "cmake", "llvm/cmake"], patches=sp("compilerrt", "patches", "*.patch")),
}


def sh(argv, cwd=None, check=True, env=None):
    r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, env=env)
    if check and r.returncode:
        raise RuntimeError(f"{' '.join(argv)[:200]}: {r.stderr.strip()[-400:]}")
    return r


def tags(repo):
    out = sh(["git", "ls-remote", "--tags", repo]).stdout
    return {l.split("refs/tags/")[1].replace("^{}", ""): l.split()[0] for l in out.splitlines()}  # annotated tags: the peeled commit comes last and wins


def vkey(t):
    return tuple(int(x) for x in re.findall(r"\d+", t))


def newer(lane, track, pin, all_tags):
    """Newest tag above the pin. stable: swift-X.Y[.Z]-RELEASE or llvmorg-X.Y.Z. beta: swift-X.Y.x-DEVELOPMENT-SNAPSHOT-DATE-a, or an llvmorg rc/init tag."""
    if track == "swift":
        rx = r"swift-\d+(\.\d+)*-RELEASE" if lane == "stable" else r"swift-\d+(\.\d+)*\.x-DEVELOPMENT-SNAPSHOT-\d{4}-\d\d-\d\d-a"
    else:
        rx = r"llvmorg-\d+\.\d+\.\d+" if lane == "stable" else r"llvmorg-\d+\.\d+\.\d+(-rc\d+)?"
    c = [t for t in all_tags if re.fullmatch(rx, t) and vkey(t) > vkey(pin)]
    return max(c, key=lambda t: (vkey(t), t)) if c else None


def patch_paths(patches):
    """Select both sides of each diff. Fall back to a full tree for quoted paths."""
    paths = set()
    for patch in patches:
        with open(patch) as source:
            for line in source:
                if not line.startswith("diff --git "):
                    continue
                match = re.fullmatch(r"diff --git a/([\w./+-]+) b/([\w./+-]+)\n?", line)
                if not match:
                    return None
                paths.update("/" + path for path in match.groups())
    return sorted(paths) or None


def checkout(repo, tag, sparse, dest):
    shutil.rmtree(dest, ignore_errors=True); os.makedirs(dest)
    sh(["git", "init", "-q", dest]); sh(["git", "remote", "add", "origin", repo], dest)
    sh(["git", "config", "advice.detachedHead", "false"], dest)
    if sparse:
        sh(["git", "sparse-checkout", "set", "--no-cone", *[p if p.startswith("/") else f"/{p}/" for p in sparse]], dest)
    sh(["git", "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", "tag", tag], dest)
    sh(["git", "checkout", "-q", tag], dest)
    return sh(["git", "rev-parse", "HEAD"], dest).stdout.strip()


def apply_all(tree, patches):
    res = []
    for p in patches:
        n = os.path.basename(p)
        if sh(["git", "apply", "--check", p], tree, check=False).returncode == 0:
            sh(["git", "apply", p], tree); res.append({"patch": n, "status": "applies"}); continue
        r = sh(["git", "apply", "--reject", p], tree, check=False)
        files = sorted(set(re.findall(r"^error: patch failed: (.+?):\d+", r.stderr, re.M)) | set(re.findall(r"^error: (.+?): patch does not apply", r.stderr, re.M)) | set(re.findall(r"^error: (.+?): No such file", r.stderr, re.M)))
        m = re.findall(r"with (\d+) reject", r.stderr)
        res.append({"patch": n, "status": "no longer applies", "files": files, "rejected_hunks": sum(map(int, m)) if m else None, "error": next((l for l in r.stderr.splitlines() if l.startswith("error:")), "")[:200]})
    return res


def check(work, lane, swift_tag=None, llvm_tag=None):
    t = {"swift": tags(GH + "swiftlang/swift-build"), "llvm": tags(LLVM)}
    new = {"swift": swift_tag, "llvm": llvm_tag}
    out = {"lane": lane, "components": {}}
    for name, c in COMPONENTS.items():
        t0 = time.time(); tag = new[c["track"]] or newer(lane, c["track"], c["pin"], t[c["track"]])
        row = {"repo": c["repo"], "pinned_tag": c["pin"], "new_tag": tag, "patches": len(c["patches"])}
        try:
            d = os.path.join(work, name)
            sparse = patch_paths(c["patches"]) if c.get("patch_paths") else c["sparse"]
            row["pinned_commit"] = checkout(c["repo"], c["pin"], sparse, d + "-pin")
            row["control"] = apply_all(d + "-pin", c["patches"])
            if tag:
                row["new_commit"] = checkout(c["repo"], tag, sparse, d + "-new")
                row["result"] = apply_all(d + "-new", c["patches"])
                row["broken"] = [r["patch"] for r in row["result"] if r["status"] != "applies"]
            else:
                row["note"] = "no newer tag in this lane"
        except RuntimeError as e:
            row["error"] = str(e)
        row["seconds"] = round(time.time() - t0, 1); out["components"][name] = row
    return out


def retarget_lld(work, commit):
    """lld-arm64e/build.sh pins its commit inline and is part of the lld CI cache key, so run a copy with the new commit."""
    src = open(os.path.join(S, "lld-arm64e", "build.sh")).read()
    new = re.sub(r"C=[0-9a-f]{40}", "C=" + commit, src, count=1).replace('HERE=$(dirname "$(realpath "$0")")', f"HERE={S}/lld-arm64e")
    assert new != src and commit in new
    p = os.path.join(work, "lld-build.sh"); open(p, "w").write(new); return p


NEEDS = {"swift-build": ["swift-build"], "swift-build-driver": ["swift-build", "swiftpm"], "lld": ["lld"], "clang-x1": ["clang-x1"], "compiler-rt": ["compiler-rt"]}


def build_plan(parts, report):
    """{part: None to build, or the reason it is skipped}: a part needs a newer tag and every one of its patches applying."""
    out = {}
    for p in parts:
        why = [f"{c}: no newer tag" if not report["components"][c].get("new_tag") else f"{c}: {', '.join(report['components'][c]['broken'])} no longer applies"
               for c in NEEDS[p] if not report["components"][c].get("new_tag") or report["components"][c].get("broken") or report["components"][c].get("error")]
        out[p] = "; ".join(why) or None
    return out


def build(work, parts, swift_tag, llvm_tag, data):
    """Rebuild on the new tags. data = the .data/<org>/<repo> tree with downloads/ (LLVM 23.1.3 install, Swift 6.4.1, Xcode SDKs)."""
    dl = os.path.join(data, "downloads"); llvm_inst = os.path.join(dl, "llvm-23.1.3", "LLVM-23.1.3-Linux-X64")
    scope = ["systemd-run", "--user", "--scope", "-p", "IOWeight=10"] if shutil.which("systemd-run") else []
    llvm_commit = tags(LLVM)[llvm_tag] if llvm_tag else None; out = {}
    env = dict(os.environ, D=data)
    jobs = {
        "swift-build": lambda: [*scope, "bash", os.path.join(S, "swiftbuild", "build_swbuild.sh"), os.path.join(work, "swb"), os.path.join(work, "swb-out")],
        "swift-build-driver": lambda: [*scope, "bash", os.path.join(S, "swiftbuild", "build_driver.sh"), os.path.join(work, "drv"), os.path.join(work, "drv-out")],
        "lld": lambda: [*scope, "sh", retarget_lld(work, llvm_commit), os.path.join(work, "lld"), llvm_inst],
        "clang-x1": lambda: [*scope, "sh", os.path.join(S, "llvm-x1", "build.sh"), os.path.join(work, "x1"), llvm_inst, os.path.join(work, "x1-install")],
        "compiler-rt": lambda: [*scope, "bash", os.path.join(S, "compilerrt", "build_compiler_rt.sh"), data, os.path.join(work, "crt")],
    }
    envs = {"swift-build": {"SWIFT_TAG": swift_tag, "BUILDS": "1"}, "swift-build-driver": {"SWIFT_TAG": swift_tag, "BUILDS": "1"},
            "clang-x1": {"LLVM_COMMIT": llvm_commit}, "compiler-rt": {"PINS_ENV": os.path.join(work, "crt-pins.env")}, "lld": {}}
    if "compiler-rt" in parts:  # pins.env with the new swift-llvm tag and commit
        pins = open(os.path.join(HERE, "..", "compilerrt", "pins.env")).read()
        c = tags(SWIFT_LLVM)[swift_tag]
        pins = re.sub(r"^LLVM_TAG=.*$", f"LLVM_TAG={swift_tag}", pins, flags=re.M); pins = re.sub(r"^LLVM_COMMIT=.*$", f"LLVM_COMMIT={c}", pins, flags=re.M)
        os.makedirs(work, exist_ok=True); open(os.path.join(work, "crt-pins.env"), "w").write(pins)
    for p in parts:
        t0 = time.time(); log = os.path.join(work, f"build-{p}.log"); os.makedirs(work, exist_ok=True)
        r = subprocess.run(jobs[p](), env={**env, **envs[p]}, stdout=open(log, "w"), stderr=subprocess.STDOUT)
        src = {"lld": "lld/src", "clang-x1": "x1/src", "compiler-rt": "crt/src/llvm-project"}.get(p)  # the version string of lld comes from the prebuilt LLVM it links; the checkout commit is the evidence
        commit = sh(["git", "rev-parse", "HEAD"], os.path.join(work, src), check=False).stdout.strip() if src else None
        out[p] = {"source_commit": commit, "exit": r.returncode, "seconds": round(time.time() - t0, 1), "log": log, "tail": open(log).read().strip().splitlines()[-3:]}
    return out


def self_test():
    ts = ["swift-6.4.1-RELEASE", "swift-6.4.2-RELEASE", "swift-6.5-RELEASE", "swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-10-23-a", "swift-6.5.x-DEVELOPMENT-SNAPSHOT-2026-10-01-a", "swift-DEVELOPMENT-SNAPSHOT-2026-10-17-a"]
    assert newer("stable", "swift", "swift-6.4.1-RELEASE", ts) == "swift-6.5-RELEASE"
    assert newer("beta", "swift", "swift-6.4.1-RELEASE", ts) == "swift-6.5.x-DEVELOPMENT-SNAPSHOT-2026-10-01-a"
    assert newer("stable", "swift", "swift-6.5-RELEASE", ts) is None
    ls = ["llvmorg-23.1.3", "llvmorg-23.1.4", "llvmorg-23.1.10", "llvmorg-24.1.0-rc1", "llvmorg-24-init"]
    assert newer("stable", "llvm", "llvmorg-23.1.3", ls) == "llvmorg-23.1.10" and newer("beta", "llvm", "llvmorg-23.1.3", ls) == "llvmorg-24.1.0-rc1"
    import tempfile
    d = tempfile.mkdtemp(); sh(["git", "init", "-q", d]); open(d + "/f", "w").write("a\nb\nc\n"); sh(["git", "-c", "user.name=t", "-c", "user.email=t@t", "add", "f"], d)
    open(d + "/ok.patch", "w").write("--- a/f\n+++ b/f\n@@ -1,3 +1,3 @@\n a\n-b\n+B\n c\n")
    open(d + "/bad.patch", "w").write("--- a/f\n+++ b/f\n@@ -1,3 +1,3 @@\n a\n-zzz\n+B\n c\n")
    r = apply_all(d, [d + "/ok.patch", d + "/bad.patch"])
    assert r[0]["status"] == "applies" and r[1]["status"] == "no longer applies" and r[1]["files"] == ["f"], r
    rep = {"components": {c: {"new_tag": "t", "broken": []} for c in COMPONENTS}}; rep["components"]["swiftpm"]["new_tag"] = None; rep["components"]["lld"]["broken"] = ["x.patch"]
    bp = build_plan(["swift-build", "swift-build-driver", "lld", "clang-x1"], rep); assert bp["swift-build"] is None and bp["clang-x1"] is None and "swiftpm: no newer tag" in bp["swift-build-driver"] and "x.patch" in bp["lld"], bp
    clang_paths = patch_paths(COMPONENTS["clang-x1"]["patches"])
    assert "/llvm/lib/Target/AArch64/AArch64FrameLowering.cpp" in clang_paths
    assert "/llvm/" not in clang_paths
    assert len(SWB) == 19 and all(os.path.exists(p) for c in COMPONENTS.values() for p in c["patches"]) and len(COMPONENTS["compiler-rt"]["patches"]) == 3
    shutil.rmtree(d); print("rebase self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("cmd", nargs="?", choices=["check", "build"]); ap.add_argument("--work"); ap.add_argument("--lane", default="stable", choices=["stable", "beta"])
    ap.add_argument("--swift-tag"); ap.add_argument("--llvm-tag"); ap.add_argument("--parts", default="swift-build,swift-build-driver,lld,clang-x1,compiler-rt"); ap.add_argument("--out")
    ap.add_argument("--data", default=os.environ.get("INIX_DATA", os.path.expanduser("~/.inix"))); ap.add_argument("--self-test", action="store_true"); a = ap.parse_args()
    if a.self_test: self_test(); sys.exit(0)
    if a.cmd == "check": res = check(a.work, a.lane, a.swift_tag, a.llvm_tag)
    elif a.cmd == "build": res = build(a.work, a.parts.split(","), a.swift_tag, a.llvm_tag, a.data)
    else: sys.exit(__doc__)
    js = json.dumps(res, indent=1); open(a.out, "w").write(js + "\n") if a.out else print(js)
