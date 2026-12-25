#!/usr/bin/env python3
"""10.INIX-521: Xcode release intake kit. One command on Linux for a new Xcode version.

  python3 -I scripts/intake/intake.py run --version 27.1 --out DIR [--lane stable|beta] [--tag TAG] [--steps S,S,...] [--build PARTS] [--save-baseline]
  python3 -I scripts/intake/intake.py --self-test

Steps (default: all, in this order; every step's wall time goes to DIR/timings.json):
  pin      resolve the Cirrus tag to its manifest digest and write DIR/pin.json (the PINS entry INIX-518 pastes into scripts/sdk/xcode_images.py; pins are not moved here)
  fetch    read the SDKs and the tool bundles from the image (fetch.py)
  drift    compare them with the committed baseline of the pinned release (baselines/) and write DIR/drift.json and DIR/drift.md;
           then the tool-hash gate (gate.py, 9.INIX-586): a component whose binaries are not those of a fitted build in fits.json is REFUSED
           (exit 1), naming the tool and the re-fit command scripts/sdk/refit.py diff (INIX-587); DIR/gate.json holds the per-file detail
  rebase   do the patches for swift-build, SwiftPM, lld, clang (arm64e.x1) and compiler-rt still apply to the newest upstream tag (rebase.py check)
  build    with --build PARTS: rebuild those patched tools on the new tag (rebase.py build)
The baseline is `baselines/<pinned version>-sdk.json.gz` (SDK headers, TBDs, Swift interfaces, from the pinned tree) and `-tools.json` (component bundles). --save-baseline
writes the candidate as the baseline of its own version. Lanes: stable takes --version; beta takes the newest *-beta/-rc tag above the stable pin, or --tag.
No schedule, no cron: this is run by hand or by the xcode-intake workflow_dispatch.
9.INIX-643: there is no Mac step. The `oracles` and `collect` steps, scripts/intake/oracles.json and oracles.py are gone: a new release is decided by the
tool-hash gate and a re-fit review on Linux (refit.py diff and asm, Apple's own tools of the candidate under scripts/darwinuser/dxrun), never by a Mac run.
"""
import argparse, gzip, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "sdk"))
import fetch, gate, rebase, sdkdrift, xcode_images  # noqa: E402

BASE = os.path.join(HERE, "baselines")
ORDER = ["pin", "fetch", "drift", "rebase", "build"]


def stable_pin():
    """The stable toolchain pin and its version: xcode-27-cirrus is tag 27, i.e. Xcode 27.0."""
    p = xcode_images.PINS["xcode-27-cirrus"]
    return p["tag"] if "." in p["tag"] else p["tag"] + ".0"


def tag_for(version):
    return version[:-2] if version.endswith(".0") else version


def newest_beta(tags, stable):
    """Newest -beta or -rc tag that is above the stable version (27-beta-6 is below 27.0: not newer)."""
    sv = tuple(int(x) for x in stable.split(".")); best = None
    for t in tags:
        m = re.fullmatch(r"(\d+(?:\.\d+)*)-(beta|rc)(?:-(\d+))?", t)
        if not m: continue
        v = tuple(int(x) for x in m.group(1).split(".")); v += (0,) * (len(sv) - len(v))
        if v > sv and (best is None or (v, m.group(2) == "rc", int(m.group(3) or 0)) > best[0]):
            best = ((v, m.group(2) == "rc", int(m.group(3) or 0)), t)
    return best[1] if best else None


def compare_tools(base, cand):
    """Per component: files whose bytes changed, version fields that moved, files added or missing."""
    rep = {}
    for comp in sorted(set(base) | set(cand)):
        b, c = base.get(comp, {}), cand.get(comp, {})
        ch, ver = [], []
        for f in sorted(set(b) | set(c)):
            x, y = b.get(f), c.get(f)
            if x == y: continue
            if x is None or y is None or x.get("missing") != y.get("missing"):
                ch.append({"file": f, "change": "added" if x is None else "removed or missing"}); continue
            if x.get("sha256") != y.get("sha256") or x.get("size") != y.get("size"):
                ch.append({"file": f, "change": "bytes", "size": [x.get("size"), y.get("size")]})
            nb = lambda d: {k: v for k, v in (d or {}).items() if k != "DTXcodeBuild"}  # every bundle of a new Xcode build carries the new DTXcodeBuild; only a moved version is a version change
            if nb(x.get("fields")) != nb(y.get("fields")) or x.get("string") != y.get("string"):
                ver.append({"file": f, "from": nb(x.get("fields")) or x.get("string"), "to": nb(y.get("fields")) or y.get("string")})
        rep[comp] = {"status": "drift" if ch or ver else "same", "files": len(c), "changed": ch, "versions": ver}
    return rep


def sdk_summary(rep):
    """Collapse the per-SDK comparison to one row per class (headers, tbd, swiftinterface, settings)."""
    cls = {}
    for sdk, r in rep.items():
        if r.get("status") in ("added", "removed"):
            for k in ("headers", "tbd", "swiftinterface", "settings"): cls.setdefault(k, []).append(f"{sdk}: {r['status']}")
            continue
        for u in r["units_added"] + r["units_removed"]:
            cls.setdefault("units", []).append(f"{sdk}: {u}")
        for u, ks in r["units_changed"].items():
            for k in ks: cls.setdefault(k, []).append(f"{sdk}: {u}")
    return {k: {"status": "drift", "units": v[:200], "count": len(v)} for k, v in cls.items()}


def markdown(rep):
    L = [f"# Xcode {rep['version']} intake ({rep['lane']} lane)", "", f"Candidate image `{rep['pin']['tag']}` {rep['pin']['manifest']} ; baseline = the pinned release {rep['baseline']}.", ""]
    L += ["| Component | Result | Detail |", "|---|---|---|"]
    for name, r in rep["components"].items():
        L.append(f"| {name} | {r['status']} | {r.get('detail', '')} |")
    L += ["", "## Steps", "", "| Step | Seconds |", "|---|---|"] + [f"| {k} | {v} |" for k, v in rep["timings"].items()]
    return "\n".join(L) + "\n"


def run(a):
    out = os.path.abspath(a.out); os.makedirs(out, exist_ok=True)
    steps = a.steps.split(",") if a.steps else [s for s in ORDER if s != "build" or a.build]
    bad = [s for s in steps if s not in ORDER]
    if bad: raise SystemExit(f"unknown step {', '.join(bad)} (steps: {', '.join(ORDER)}; 9.INIX-643 removed the Mac oracle steps)")
    tf = os.path.join(out, "timings.json"); timings = json.load(open(tf)) if os.path.exists(tf) else {}  # a resumed run (--steps drift,rebase) keeps the earlier steps' times
    res, T = {}, {}
    stable = stable_pin(); lane = a.lane
    pr = {}
    def timed(name, fn):
        t0 = time.time(); r = fn(); timings[name] = round(time.time() - t0, 1); json.dump(timings, open(os.path.join(out, "timings.json"), "w"), indent=1); return r
    tags = None
    if lane == "beta" and not a.tag:
        sys.path.insert(0, os.path.join(HERE, "..", "ci")); import xcode_newer
        tags = xcode_newer.tags(); a.tag = newest_beta(tags, stable)
        if not a.tag: print(f"beta lane: no -beta or -rc Cirrus tag above {stable}; image steps are skipped, the upstream rebase check still runs")
    tag = a.tag or tag_for(a.version)
    image = not (lane == "beta" and not a.tag)
    if "pin" in steps and image:
        pr = timed("pin", lambda: fetch.pin(tag)); json.dump(pr, open(os.path.join(out, "pin.json"), "w"), indent=1)
        print(f"pin {pr['name']} {pr['manifest']} layers={pr['layers']} matches_committed={pr['matches_committed']}")
    elif os.path.exists(os.path.join(out, "pin.json")):
        pr = json.load(open(os.path.join(out, "pin.json")))
    comp = {}
    if "fetch" in steps and image:
        st = timed("fetch", lambda: fetch.extract(pr, os.path.join(out, "x"), a.layer_cache, a.layers)); print("fetch", json.dumps(st))
        timings["fetch-detail"] = st
    if "drift" in steps and image:
        def drift():
            bsdk, btools = os.path.join(BASE, f"xcode-{stable}-sdk.json.gz"), os.path.join(BASE, f"xcode-{stable}-tools.json")
            sdk = sdkdrift.fingerprint(os.path.join(out, "x", "sdks"))
            tools = json.load(open(os.path.join(out, "x", "tools.json")))["tools"]
            sd = sdk_summary(sdkdrift.compare(sdkdrift.load(bsdk), sdk))
            if not os.path.exists(btools) and a.version != stable: raise SystemExit(f"no tools baseline {btools}: run the pinned release {stable} first")
            if not os.path.exists(btools): json.dump(tools, open(btools, "w"), indent=1, sort_keys=True); print("bootstrapped", btools)  # first run: the tools baseline is read from the pinned image itself
            td = compare_tools(json.load(open(btools)), tools)
            for kind, path, save in (("sdk", f"xcode-{a.version}-sdk.json.gz", lambda p: sdkdrift.save(p, sdk)), ("tools", f"xcode-{a.version}-tools.json", lambda p: json.dump(tools, open(p, "w"), indent=1, sort_keys=True))):
                p = os.path.join(BASE, path)  # after the comparison, and never over an existing baseline: a pinned release must not become its own reference
                if a.save_baseline and not os.path.exists(p): os.makedirs(BASE, exist_ok=True); save(p); print("saved baseline", p)
            rows = {f"SDK {k}": {"status": "same", "detail": ""} for k in ("headers", "tbd", "swiftinterface", "settings")}
            for k, r in sd.items():
                rows[f"SDK {k}"] = {"status": r["status"], "detail": f"{r['count']} units, first: {'; '.join(r['units'][:3])}"}
            for name in [c for c in fetch.COMPONENTS if c != "xcode"] + ["xcode"]:
                r = td.get(name, {"status": "not read", "files": 0, "changed": [], "versions": []}); vv = lambda d: "/".join(str(d[k]) for k in ("CFBundleShortVersionString", "CFBundleVersion", "ProductBuildVersion") if k in d) if isinstance(d, dict) else d
                lab = lambda f: next((p for p in reversed(f.split("/")) if p.endswith((".framework", ".ideplugin", ".app"))), f.split("/")[-1])  # the bundle a plist belongs to (9.INIX-586: was the "A" of Versions/A)
                v = "; ".join(f"{lab(x['file'])} {vv(x['from'])} -> {vv(x['to'])}" for x in r["versions"][:4])
                rows[name] = {"status": r["status"], "detail": f"{len(r['changed'])} of {r['files']} files differ in bytes" + (f"; version moved: {v}" if v else "; no version number moved")}
            pin_ok = {"status": "same" if pr.get("matches_committed") else ("no committed pin" if pr.get("matches_committed") is None else "DRIFT"),
                      "detail": f"registry {pr.get('manifest', '')[:19]} vs committed {str(pr.get('committed_manifest'))[:19]}"}
            g = gate.check(tools, json.load(open(gate.FITS))); json.dump(g, open(os.path.join(out, "gate.json"), "w"), indent=1)
            rows.update({f"Gate: {c}": {"status": r["status"], "detail": r["detail"]} for c, r in g.items()})
            return {"Pin digest": pin_ok, **rows}, {"sdk": sd, "tools": td, "gate": g}
        comp, raw = timed("drift", drift); json.dump(raw, open(os.path.join(out, "drift-raw.json"), "w"), indent=1)
    if "rebase" in steps:
        rb = timed("rebase-check", lambda: rebase.check(os.path.join(a.work or out, "rebase"), lane if lane == "beta" else "stable", a.swift_tag, a.llvm_tag))
        json.dump(rb, open(os.path.join(out, "rebase.json"), "w"), indent=1); T["rebase"] = rb
        for n, c in rb["components"].items():
            comp[f"Patches: {n}"] = {"status": "same" if not c.get("broken") and not c.get("error") and c.get("new_tag") else ("drift" if c.get("broken") else "n/a"),
                                      "detail": f"{c['pinned_tag']} -> {c.get('new_tag')}; " + (f"no longer apply: {', '.join(c['broken'])}" if c.get("broken") else f"{c['patches']} patches apply" if c.get("new_tag") else "no newer tag in this lane") + (f"; ERROR {c['error'][:80]}" if c.get("error") else "")}
    if "build" in steps and a.build:
        rb = T.get("rebase") or json.load(open(os.path.join(out, "rebase.json")))
        c = rb["components"]; st, lt = c["swift-build"]["new_tag"], c["lld"]["new_tag"]  # build() only runs the parts build_plan lets through
        bp = rebase.build_plan(a.build.split(","), rb)
        bl = timed("rebuild", lambda: rebase.build(os.path.join(a.work or out, "build"), [p for p, w in bp.items() if not w], st, lt, a.data))
        bl.update({p: {"exit": None, "seconds": 0, "skipped": w} for p, w in bp.items() if w})
        json.dump(bl, open(os.path.join(out, "rebuild.json"), "w"), indent=1)
        for n, r in bl.items(): comp[f"Rebuild: {n}"] = {"status": "skipped" if r.get("skipped") else ("same" if r["exit"] == 0 else "FAILED"), "detail": r.get("skipped") or f"{r['seconds']} s on {lt if n in ('lld', 'clang-x1') else st}" + (f" ({r['source_commit'][:12]})" if r.get("source_commit") else "")}
    rep = {"version": a.version, "lane": lane, "pin": {k: pr.get(k) for k in ("tag", "manifest")}, "baseline": stable, "components": comp, "timings": {k: v for k, v in timings.items() if not isinstance(v, dict)}}
    json.dump(rep, open(os.path.join(out, "drift.json"), "w"), indent=1); open(os.path.join(out, "drift.md"), "w").write(markdown(rep))
    print(markdown(rep))
    return 1 if any(r["status"] in ("FAILED", "REFUSED") for r in comp.values()) else 0


def self_test():
    assert newest_beta(["27", "27-beta-4", "27-beta-6", "27.1", "latest"], "27.0") is None
    assert newest_beta(["27", "27.1", "27.2-beta", "27.2-beta-2", "27.2-rc", "28-beta"], "27.0") == "28-beta"
    assert newest_beta(["27.2-beta", "27.2-beta-2", "27.2-rc"], "27.1") == "27.2-rc" and tag_for("27.0") == "27" and tag_for("27.1") == "27.1"
    b = {"actool": {"A": {"sha256": "1", "size": 1, "fields": {"CFBundleVersion": "9"}}, "B": {"sha256": "2", "size": 1}}}
    c = {"actool": {"A": {"sha256": "3", "size": 1, "fields": {"CFBundleVersion": "10"}}, "B": {"sha256": "2", "size": 1}}}
    r = compare_tools(b, c)["actool"]; assert r["status"] == "drift" and [x["file"] for x in r["changed"]] == ["A"] and r["versions"][0]["to"] == {"CFBundleVersion": "10"}
    c2 = {"actool": {"A": {"sha256": "3", "size": 1, "fields": {"CFBundleVersion": "9", "DTXcodeBuild": "new"}}, "B": b["actool"]["B"]}}
    assert compare_tools({"actool": {"A": {"sha256": "1", "size": 1, "fields": {"CFBundleVersion": "9", "DTXcodeBuild": "old"}}, "B": b["actool"]["B"]}}, c2)["actool"]["versions"] == []
    assert compare_tools(b, b)["actool"]["status"] == "same"
    assert sdk_summary({"X.sdk": {"status": "same", "units": 1, "units_added": [], "units_removed": [], "units_changed": {}}}) == {}
    assert stable_pin() == "27.0"
    gate.self_test()
    # 9.INIX-643: no Mac path is left in the intake, not even as a fallback
    assert not {"oracles", "collect"} & set(ORDER) and not any(os.path.exists(os.path.join(HERE, f)) for f in ("oracles.json", "oracles.py"))
    for wf in ("xcode-intake.yml", "xcode-intake-beta.yml"):
        t = open(os.path.join(HERE, "..", "..", ".github", "workflows", wf)).read()
        assert not re.search(r"oracles\.(py|json)|ORACLE_REF|actions: write|gh workflow run|inputs\.ref\b|^ +ref:|mac-vm|apple-xcode", t, re.M), f"{wf} still dispatches a Mac run"
    print("intake self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("cmd", nargs="?", choices=["run"]); ap.add_argument("--version"); ap.add_argument("--out"); ap.add_argument("--lane", default="stable", choices=["stable", "beta"])
    ap.add_argument("--tag"); ap.add_argument("--steps"); ap.add_argument("--build"); ap.add_argument("--save-baseline", action="store_true"); ap.add_argument("--layer-cache")
    ap.add_argument("--layers", type=int, default=6); ap.add_argument("--work"); ap.add_argument("--swift-tag"); ap.add_argument("--llvm-tag")
    ap.add_argument("--data", default=os.environ.get("INIX_DATA", os.path.expanduser("~/.inix"))); ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test: self_test()
    elif a.cmd == "run": sys.exit(run(a))
    else: sys.exit(__doc__)
