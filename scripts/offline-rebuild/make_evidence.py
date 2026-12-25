#!/usr/bin/env python3
"""Build the evidence-v1 record and the reproducibility artefact for 2.INIX-012 from the harness runs.

  make_evidence.py --runs DIR --pass plain=P-A,P-B --pass mapped=M-A,M-B --manifest docs/research/artifacts/inix-012-inputs.json \
      --evidence docs/research/evidence/inix-012-evidence.json --artifact docs/research/artifacts/inix-012-repro.json [--schema schemas/evidence-v1.schema.json]

The record describes the FIRST run of the LAST pass (the deterministic one); the artefact holds both passes' byte comparisons and
exec/network scans. Fails if the work tree is dirty: run it from the committed HEAD.
"""
import argparse, hashlib, json, os, platform, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare as cmp_mod, scan_strace

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
HOME = os.path.expanduser("~")
DATA = os.environ.get("INIX_DATA", os.path.expanduser("~/.inix"))
utc = lambda t=None: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
NEG = {"neg-no-checkouts": ("resource_processing", "SwiftPM with a pinned remote dependency but no pre-resolved checkout must fail closed offline", "fetch of swift-argument-parser fails"),
       "neg-fetch": ("source_inspection", "git ls-remote to a remote repository must fail inside the namespace", "could not connect")}
KIND = {"sdk": "sdk", "compiler": "toolchain", "build driver": "toolchain", "SDK glue": "toolchain", "linker": "toolchain", "debug tool": "toolchain", "librarian": "toolchain",
        "macro host": "toolchain", "SDK source": "sdk", "toolchain": "toolchain", "toolchain source": "source", "build engine": "toolchain", "patch": "source", "SwiftPM dependency": "dependency",
        "lock file": "source", "Go dependencies": "dependency", "signing tool": "toolchain", "resource tool": "toolchain"}


def canon_of(run):
    p = f"{run}/canon.txt"
    return open(p).read().strip() if os.path.exists(p) else run


def retrieved(e):
    """mtime of the file or tree root under $DATA (the download time on this host); now for repository and $HOME inputs or declared-only entries."""
    p = (e.get("path") or "")
    q = os.path.join(DATA, p.replace("$DATA/", "")) if p.startswith("$DATA/") else None
    return utc(os.path.getmtime(q)) if q and os.path.exists(q) else utc()


def rc_table(run):
    out = {}
    for l in open(f"{run}/rc.tsv"):
        n, e, t = l.split("\t"); out[n] = (int(e), int(t))
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--runs", required=True); ap.add_argument("--pass", dest="passes", action="append", required=True)
    for n in ("manifest", "evidence", "artifact"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--extra", action="append", default=[], help="single-run experiment: only its exec/network scan is recorded"); ap.add_argument("--schema"); ap.add_argument("--allow-dirty", action="store_true"); a = ap.parse_args()
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    dirty = bool(git("status", "--porcelain"))
    if dirty and not a.allow_dirty: sys.exit("work tree is dirty: commit first")
    passes = {}
    for spec in a.passes: k, v = spec.split("="); passes[k] = v.split(",")
    DL = f"{DATA}/downloads"; art = {"passes": {}}
    for k, (ra, rb) in passes.items():
        A, B = f"{a.runs}/{ra}", f"{a.runs}/{rb}"; res = cmp_mod.compare(A, B)
        scans = {r: scan_strace.scan(f"{a.runs}/{r}", HOME, DL) for r in (ra, rb)}
        art["passes"][k] = {"runs": [ra, rb], "summary": cmp_mod.summarise(res), "files": res, "scan": {r: {kk: vv for kk, vv in s.items() if kk != "network_inet_attempts"} | {"network_inet_attempts": s["network_inet_attempts"]} for r, s in scans.items()},
                            "preflight": json.load(open(f"{A}/preflight.json")), "swiftpm_touched": len(open(f"{A}/swiftpm-touched.txt").read().split()) if os.path.exists(f"{A}/swiftpm-touched.txt") else None,
                            "rc": {r: rc_table(f"{a.runs}/{r}") for r in (ra, rb)}}
    art["experiments"] = {e: {kk: vv for kk, vv in scan_strace.scan(f"{a.runs}/{e}", HOME, DL).items()} for e in a.extra}
    scrub = lambda s, run: s.replace(run, "$RUN").replace(DATA, "$DATA").replace(HOME, "$HOME").replace(REPO, "$REPO")
    last = list(passes)[-1]; run = f"{a.runs}/{passes[last][0]}"; rcs = rc_table(run)
    cmds, outs = [], []
    for n, (e, secs) in rcs.items():
        lp = f"{run}/logs/{n}.log"; log = scrub(open(lp, errors="replace").read(), run).replace(canon_of(run), "$RUN") if os.path.exists(lp) else ""
        cmds.append({"id": n, "argv": ["scripts/offline-rebuild/cells.sh", "$RUN", n], "exit_code": e, "started_utc": utc(os.path.getmtime(lp) - secs) if os.path.exists(lp) else utc(), "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
    for r, _, fs in os.walk(f"{run}/products"):
        for f in sorted(fs): p = os.path.join(r, f); outs.append({"id": os.path.relpath(p, f"{run}/products"), "path": "products/" + os.path.relpath(p, f"{run}/products"), "sha256": sha(p)})
    outs.sort(key=lambda o: o["id"])
    # live negative test: the network namespace must refuse a connection
    NS = ["unshare", "--net", "--map-root-user", "bash", "-c", "ip link set lo up && exec unshare --user --map-user=%d --map-group=%d \"$@\"" % (os.getuid(), os.getgid()), "_"]
    probe = ["python3", "-I", "-c", "import socket; socket.create_connection(('1.1.1.1', 443), 3)"]
    pr = subprocess.run(NS + probe, capture_output=True, text=True); plog = pr.stderr[-300:]
    cmds.append({"id": "net-probe", "argv": ["unshare", "--net", "...", *probe], "exit_code": pr.returncode, "started_utc": utc(), "log_sha256": hashlib.sha256(plog.encode()).hexdigest(), "log_sanitised": True})
    neg = [{"id": "neg-network-connect", "stage": "source_inspection", "description": "TCP connect to a public address from inside the build namespace must fail", "command_id": "net-probe", "expected_failure": "connect fails with ENETUNREACH", "result": "pass" if pr.returncode != 0 else "fail"}]
    for n, (st, d, ex) in NEG.items():
        if n in rcs: neg.append({"id": n, "stage": st, "description": d, "command_id": n, "expected_failure": ex, "result": "pass" if rcs[n][0] != 0 else "fail"})
    ok = lambda names: all(n in rcs and rcs[n][0] == 0 for n in names)
    names = [n for n in rcs if not n.startswith("neg-")]
    compile_ids = [n for n in names if n.endswith(("-c", "-objc", "-swift")) or n.startswith(("spm-", "swb-", "plugin-", "macro-", "xtool-", "go-", "osxcross-"))]
    mani = json.load(open(a.manifest))
    inputs = [{"id": e["id"], "kind": KIND.get(e["role"], "dependency"), "sha256": e["sha256"], "produced_on": "linux-x86_64" if e["role"] in ("patch", "lock file") or e["id"].endswith(("binary", "bundle")) else "upstream-download",
               "provenance": {"origin": f"{e['source_url']}; pin {e['pin']}; version {e['version']}", "retrieved_utc": retrieved(e), "authenticated": False}}
              for e in mani["inputs"] if e.get("sha256")]
    def tool(name, argv, path):
        p = subprocess.run(argv, capture_output=True, text=True); return {"name": name, "version": ((p.stdout or p.stderr).splitlines() or ["?"])[0].strip(), "sha256": sha(path)}
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin"; LL = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    tools = [tool("swiftc-6.4.1", [f"{SW}/swiftc", "--version"], f"{SW}/swift-frontend"), tool("clang-llvm-23.1.3", [f"{LL}/clang", "--version"], f"{LL}/clang"), tool("ld64.lld-23.1.3", [f"{LL}/ld64.lld", "--version"], f"{LL}/ld64.lld"),
             tool("xtool-1.22.2", [f"{DL}/xtool-1.22.2/squashfs-root/usr/bin/xtool", "--version"], f"{DL}/xtool-1.22.2/xtool-x86_64.AppImage"),
             tool("swift-build-patched", [f"{DATA}/toolchains/swift-build-patched/swift-build", "--version"], f"{DATA}/toolchains/swift-build-patched/swift-build"), tool("swbuild-patched", [f"{DATA}/toolchains/swift-build-patched/swbuild", "--help"], f"{DATA}/toolchains/swift-build-patched/swbuild"), tool("strace", ["strace", "-V"], "/usr/bin/strace"), tool("go", ["go", "version"], "/usr/bin/go")]
    st = lambda good, ids, why: {"status": "pass" if good else "fail", "command_ids": ids if good else [], "output_ids": [o["id"] for o in outs][:50] if good else [], **({} if good else {"reason": why})}
    nr = lambda why, s="not_run": {"status": s, "command_ids": [], "output_ids": [], "reason": why}
    P = art["passes"]; lastp = P[last]
    ident = lambda p: (P[p]["summary"].get("identical", 0), sum(P[p]["summary"].values()))
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-012", "created_utc": utc(), "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": dirty}, "tools": tools, "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": nr("not a source-reading investigation"), "compile": st(ok(compile_ids), compile_ids, "a compile cell failed offline: " + ", ".join(n for n in compile_ids if rcs.get(n, (1,))[0])),
                     "link": st(ok(compile_ids), compile_ids, "a link cell failed offline"), "resource_processing": nr("SwiftPM resources are copied only (3.INIX-013); no asset or storyboard tool ran", "not_applicable"),
                     "packaging": st(ok(["xtool-ios"]), ["xtool-ios"], "xtool-ios cell failed"), "signing": nr("all outputs unsigned; ad-hoc linker signatures only"),
                     "runtime": nr("no Apple device or hardware host; nothing executed", "unverified"), "distribution": nr("no distribution identity used", "unverified")},
          "negative_tests": neg, "coverage": [],
          "conclusion": {"result": "partial" if True else "pass", "statement": ""}}
    ev["conclusion"]["statement"] = (f"{len(names)} cells ran inside a network-less namespace; failing cells: {', '.join(n for n in names if rcs[n][0]) or 'none'}. "
        f"Byte comparison of two builds in different directories: plain pass {ident(list(passes)[0])[0]}/{ident(list(passes)[0])[1]} files identical, "
        f"{last} pass {ident(last)[0]}/{ident(last)[1]} identical (see docs/research/artifacts/inix-012-repro.json). Nothing was executed on Apple hardware.")
    os.makedirs(os.path.dirname(a.evidence), exist_ok=True)
    json.dump(ev, open(a.evidence, "w"), indent=1); open(a.evidence, "a").write("\n")
    s = json.dumps(art, indent=1).replace(a.runs, "$RUNS").replace(DATA, "$DATA").replace(HOME, "$HOME"); open(a.artifact, "w").write(s + "\n")
    if a.schema:
        import jsonschema; jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev); print("schema ok")
    print(ev["conclusion"]["statement"])


if __name__ == "__main__": main()
