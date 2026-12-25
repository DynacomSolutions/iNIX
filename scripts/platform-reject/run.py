#!/usr/bin/env python3
"""6.INIX-034: consolidated platform-rejection suite. Reuses the negatives of the 6.INIX-029 to 033 labs (their committed evidence, never repeated), runs the
probes that add the missing kinds (matrix.PROBES) against the stable (Xcode 27.1 image) SDKs, asserts one specific diagnostic per negative and writes an evidence-v1 record.
Nothing is executed on Apple hardware.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
    python3 -I scripts/platform-reject/run.py --downloads DIR --work DIR --repo REPO --out evidence.json [--schema FILE]
"""
import argparse, hashlib, json, os, platform, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import matrix

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
STAGE = {"swiftc": "compile", "clang-cc": "compile", "clang-link": "link", "standin": "resource_processing"}
OBJS = {"tv": ("arm64-apple-tvos27.0", "AppleTVOS"), "ios": ("arm64-apple-ios27.0", "iPhoneOS"), "mac": ("arm64-apple-macos27.0", "MacOSX")}


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "work", "repo", "out"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--schema")
    a = ap.parse_args()
    DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    sdk = lambda n: n if n.startswith("/") else f"{DL}/xcode-27-cirrus/sdks/{n}.platform/Developer/SDKs/{n}.sdk"
    shutil.rmtree(W, ignore_errors=True)
    for d in ("logs", "o", "src"):
        os.makedirs(f"{W}/{d}")
    scrub = lambda s: s.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")
    cmds, outs, neg = [], [], []

    def run(cid, argv):
        t = now()
        p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=1800, cwd=W)
        log = scrub(p.stdout + p.stderr)
        open(f"{W}/logs/{cid}.log", "w").write(log)
        cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
        outs.append({"id": f"{cid}-log", "path": f"logs/{cid}.log", "sha256": sha(f"{W}/logs/{cid}.log")})
        print(f"{cid}: exit {p.returncode}", flush=True)
        return p, log

    # Minimal Swift resource dir (as scripts/tvos-lab/run.py).
    RES = f"{W}/swift-res/lib/swift"
    os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    for n, t in matrix.SRC.items():
        open(f"{W}/src/{n}", "w").write(t)
    open(f"{W}/src/m.c", "w").write("int main(void) { return 0; }\n")

    # Setup objects, one per platform, for the link probes.
    ok_setup = True
    for k, (triple, s) in OBJS.items():
        p, _ = run(f"setup-object-{k}", [f"{LLVM}/clang", "-target", triple, "-isysroot", sdk(s), "-c", f"{W}/src/m.c", "-o", f"{W}/o/{k}.o"])
        ok_setup = ok_setup and p.returncode == 0

    for pr in matrix.PROBES:
        s = sdk(pr["sdk"]) if "sdk" in pr else None
        flags = [f.replace("{sdk}", s or "") for f in pr.get("flags", [])]
        if pr["tool"] == "swiftc":
            res = [] if pr.get("real_resource_dir") else ["-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include", "-Xcc", f"-fmodules-cache-path={W}/cmc"]
            argv = [f"{SW}/bin/swiftc", "-target", pr["triple"], "-sdk", s, *res, "-module-cache-path", f"{W}/mc", "-swift-version", "6", "-parse-as-library", *flags,
                    "-c", f"{W}/src/{pr['src']}", "-o", f"{W}/o/{pr['id']}.o"]
        elif pr["tool"] == "clang-cc":
            argv = [f"{LLVM}/clang", "-target", pr["triple"], "-isysroot", s, "-fmodules", f"-fmodules-cache-path={W}/cmc", "-fobjc-arc", "-c", f"{W}/src/{pr['src']}", "-o", f"{W}/o/{pr['id']}.o"]
        elif pr["tool"] == "clang-link":
            argv = [f"{LLVM}/clang", "-target", pr["triple"], "-isysroot", s, f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", *[f"{W}/o/{o}.o" for o in pr["objs"]],
                    "-framework", "Foundation", *[x for f in pr.get("frameworks", []) for x in ("-framework", f)], "-o", f"{W}/o/{pr['id']}.out"]
        else:
            argv = [x.replace("{repo}", REPO).replace("{w}", W) for x in pr["argv"]]
        p, log = run(pr["id"], argv)
        if pr.get("control"):
            neg.append({"id": pr["id"], "stage": STAGE[pr["tool"]], "description": f"control: the same {pr['platform']} input without the fault must succeed", "command_id": pr["id"],
                        "expected_failure": "none (exit 0 required)", "result": "pass" if p.returncode == 0 else "fail"})
        else:
            neg.append({"id": pr["id"], "stage": STAGE[pr["tool"]], "description": f"{pr['kind']} on {pr['platform']}", "command_id": pr["id"],
                        "expected_failure": " | ".join(pr["expect"]), "result": "pass" if p.returncode != 0 and all(e in log for e in pr["expect"]) else "fail"})

    # The macOS extension-unsafe cell is not applicable only while the SDK declares no such AppKit API.
    mac = sdk("MacOSX")
    p, _ = run("check-macos-appkit-extension-unavailable", ["grep", "-rl", "EXTENSION_UNAVAILABLE", f"{mac}/System/Library/Frameworks/AppKit.framework/Headers"])
    macok = p.returncode == 1  # grep: 1 means no match

    led = matrix.ledger(f"{REPO}/docs/research/evidence")
    cover = matrix.merged(led)
    gaps = matrix.gaps(cover)
    json.dump({"ledger": led, "covered": cover, "not_applicable": {f"{p}/{k}": v for (p, k), v in matrix.NOT_APPLICABLE.items()}, "gaps": gaps}, open(f"{W}/matrix.json", "w"), indent=1)
    outs.append({"id": "matrix", "path": "matrix.json", "sha256": sha(f"{W}/matrix.json")})
    allok = ok_setup and macok and not gaps and all(n["result"] == "pass" for n in neg)

    cl = lambda pred: [c["id"] for c in cmds if pred(c["id"]) and c["exit_code"] == 0]
    St = lambda ids, why: {"status": "pass", "command_ids": ids, "output_ids": [i + "-log" for i in ids]} if allok and ids else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why}
    ns = lambda why, st="not_run": {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    ctl = {p["id"] for p in matrix.PROBES if p.get("control")}
    inputs = []
    insp = {e["sdk"].split("/")[0].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    for n in ("AppleTVOS", "iPhoneOS", "MacOSX"):
        inputs.append({"id": f"{n.lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[n], "produced_on": "linux-x86_64",
                       "provenance": {"origin": "Xcode 27.1 (27A9275) SDK extracted from the public third-party Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md); sha256 is the SDK tree hash from inspect.json",
                                      "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}})
    h = hashlib.sha256()
    for f in sorted(os.listdir(REPO + "/docs/research/evidence")):
        if f.split("-evidence")[0] in matrix.LAB_EVIDENCE.values():
            h.update(open(f"{REPO}/docs/research/evidence/{f}", "rb").read())
    inputs.append({"id": "lab-evidence-029-033", "kind": "fixture", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "docs/research/evidence/inix-029..033-evidence.json (file contents in name order): the lab negatives reused by the matrix", "retrieved_utc": now(), "authenticated": False}})
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    tool = lambda name, argv, path: {"name": name, "version": next(iter((subprocess.run(argv, capture_output=True, text=True, env=env).stdout or "?").splitlines()), "?").strip(), "sha256": sha(path)}
    reused = sum(len(v) for d in led.values() for v in d.values())
    probes = [p for p in matrix.PROBES if not p.get("control")]
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-034", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                    tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": St(["check-macos-appkit-extension-unavailable"] if macok else [], "the macOS extension-unsafe cell is no longer not-applicable"),
                     "compile": St(cl(lambda i: i.startswith("setup-object") or i in ctl and i.startswith("eu-")), "a setup object or compile control failed"),
                     "link": St(cl(lambda i: i == "wt-tvos-link-control"), "the link control failed"),
                     "resource_processing": St(cl(lambda i: i == "mr-ios-ibtool-control"), "the resource control failed"),
                     "packaging": ns("no bundle is assembled here; the bundle-level negatives are the labs' (reused from their evidence)"),
                     "signing": ns("no signing in this suite; the signing negatives belong to 6.INIX-030 and 6.INIX-032"),
                     "runtime": ns("no Apple device or simulator host; nothing executed", "unverified"),
                     "distribution": ns("no distribution identity or service used", "unverified")},
          "negative_tests": neg, "coverage": [],
          "conclusion": {"result": "pass" if allok else "fail",
                         "statement": f"{len(matrix.PLATFORMS)} lab families x {len(matrix.KINDS)} kinds of platform-specific rejection: every cell is covered or recorded not applicable ({len(matrix.NOT_APPLICABLE)}), gaps {gaps}. "
                                      f"{reused} distinct lab negatives are reused from the 6.INIX-029 to 033 evidence; {len(probes)} new probes and {len(ctl)} controls ran against the stable (Xcode 27.1 image) SDKs, each asserting its own diagnostic. Nothing was executed on Apple hardware."}}
    json.dump(ev, open(a.out, "w"), indent=1)
    open(a.out, "a").write("\n")
    if a.schema:
        import jsonschema
        jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev)
        print("schema ok")
    print("negatives:", [(n["id"], n["result"]) for n in neg]); print("gaps:", gaps); print("ALL OK" if allok else "NOT ALL OK")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
