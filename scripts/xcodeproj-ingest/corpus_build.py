#!/usr/bin/env python3
"""3.INIX-537: build every application target of the pinned real-project corpus (3.INIX-520) on Linux, and record built, refused or failed.

  corpus_build.py PINS.json SRCROOT OUT --sdks SDKS --pkgs PKGDIR [--artifacts DIR] [--only SUBSTRING ...] [--ro DIR ...]
Env as swbuild_sandboxed.sh (SWBUILD, DEV, HOSTBIN, INIX_RCODESIGN, INIX_BITCODE_STRIP, INIX_VIRAPTOR_ACTOOL, XCODE_VERSION_PLIST) plus SWIFT_BUILD_BIN
(the patched SwiftPM driver, for the package PIF). SRCROOT/<name> holds each pin (untrusted). On the host only this script, ingest.py and to_pif.py
read the projects (`python3 -I`, cwd /), and remote package pins are fetched with `git` (no manifest is evaluated on the host). Everything that
evaluates or runs project code (SwiftPM manifests, Run Script phases, the compilers) runs in sandbox.sh: no network, unprivileged.
SwiftPM binary targets (4.INIX-554) are found in the manifest text (binary_artifacts.py), downloaded on the host into --artifacts
(default PKGDIR.artifacts) when their sha256 is the manifest checksum, and handed to the sandboxed SwiftPM as its binary artefact cache.

Per application target: the platform comes from the target's SDKs (iOS, tvOS and watchOS apps are built for the simulator, macOS natively);
targets with package products first get a SwiftPM PIF of their packages (wrapper root package with every local package of the pin and every
pin of Package.resolved as path dependencies, so a path package overrides the same-identity URL); then to_pif.py, then swbuild in the sandbox.
Writes OUT/corpus-build.json and OUT/<slug>/<target>/{p,dd,build.log}. The shared steps are in sandboxed_build.py; build_project.py (`inix build`) builds one target the same way.

4.INIX-574: a pin's `generated_inputs` (pins.json) are files the project needs but does not commit (NetNewsWire `SecretKey.swift`, wikipedia-ios
`OpenSourceDebug.xcconfig`). Each entry names the project's own documented generator (`run`, argv from the pin root), where the project documents
it (`documented`) and its `outputs`. The generator runs in sandbox.sh with the pin root on a writable layer that lands in OUT/gen/<pin>/<n>/upper;
only the declared outputs (regular files) are copied from there into the pin, before ingest. An entry with `refuse` instead refuses the pin (or
the xcodeproj paths in its `projects`) with that reason. Remote package pins are cached per revision (sandboxed_build.prefetch).
"""
import hashlib, json, os, shutil, stat, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ingest  # noqa: E402
from sandboxed_build import APPS, errors, find_products, package_pif, product_name, run, target_sdks, triple_for, workspace_projects  # noqa: E402  (shared with build_project.py, 3.INIX-555)

a = sys.argv[1:]
pins, srcroot, out = a[:3]
opt = lambda n: a[a.index(n) + 1] if n in a else None
multi = lambda n: [a[i + 1] for i, x in enumerate(a) if x == n]
SDKS, PKGS, ONLY, RO = opt("--sdks"), opt("--pkgs"), multi("--only"), multi("--ro")
ARTS = opt("--artifacts") or PKGS.rstrip("/") + ".artifacts"
MANIFEST = os.path.join(SDKS, "darwin.artifactbundle", "swift-sdk.json")


def workspace_of(xcodeproj):
    """3.INIX-567: a workspace beside or above the project that lists it (Kingfisher.xcworkspace lists Kingfisher.xcodeproj and the demo
    project), so to_pif.py adds the sibling projects and Xcode's implicit dependencies; None without one. Only the workspace file is parsed."""
    import to_pif
    d = os.path.dirname(xcodeproj)
    for up in (d, os.path.dirname(d)):
        for w in sorted(os.path.join(up, e) for e in os.listdir(up) if e.endswith(".xcworkspace")):
            try: listed = [os.path.abspath(x) for x in to_pif.workspace_projects(w)]
            except Exception: continue  # an unreadable workspace file: no workspace
            if os.path.abspath(xcodeproj) in listed and len(listed) > 1: return w
    return None


def generate(pin, root, rel):
    """4.INIX-574: run the pin's documented generators in the sandbox and copy their declared outputs into the pin; (records, None) or (None, reason).
    An entry with `projects` applies only to those xcodeproj paths of the pin."""
    recs = []
    for i, g in enumerate(pin.get("generated_inputs") or []):
        if "projects" in g and rel not in g["projects"]: continue
        if "refuse" in g: return None, "generated input not available: " + g["refuse"]
        gw = os.path.join(out, "gen", pin["name"], str(i)); shutil.rmtree(gw, ignore_errors=True); os.makedirs(os.path.join(gw, "home"))
        up = os.path.join(gw, "upper")
        try: r = run([os.path.join(HERE, "sandbox.sh"), os.path.join(gw, "home"), *RO, "--overlay-into", up, os.path.join(gw, "work"), root, "--",
                      "env", "-C", root, "PATH=/usr/bin", *g["run"]], timeout=600)
        except subprocess.TimeoutExpired:  # 4.INIX-608: a generator that does not exit is that pin's refusal, not the end of the corpus run
            return None, "generator %s did not exit within 600 s" % " ".join(g["run"])
        open(os.path.join(gw, "run.log"), "w").write(r.stdout + r.stderr)
        if r.returncode: return None, "generator %s failed (rc %d): %s" % (" ".join(g["run"]), r.returncode, (r.stdout + r.stderr).strip()[-200:])
        for o in g["outputs"]:
            src, dst = os.path.join(up, o), os.path.join(root, o)
            if os.path.isabs(o) or ".." in o.split("/"): return None, "generated output outside the pin: " + o
            if not os.path.lexists(src) or not stat.S_ISREG(os.lstat(src).st_mode): return None, "generator %s did not write %s as a regular file" % (" ".join(g["run"]), o)
            if not os.path.realpath(os.path.dirname(dst)).startswith(os.path.realpath(root) + os.sep): return None, "generated output leaves the pin: " + o
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.lexists(dst): os.unlink(dst)
            shutil.copyfile(src, dst)
            recs.append({"path": o, "sha256": hashlib.sha256(open(dst, "rb").read()).hexdigest(), "run": g["run"], "documented": g["documented"]})
    return recs, None


res = []
for pin in json.load(open(pins))["projects"]:
    gens = {}
    for rel in pin["projects"]:
        slug = (pin["name"] + "__" + rel).replace("/", "_").replace(" ", "_")
        if ONLY and not any(o in slug for o in ONLY): continue
        xp = os.path.join(srcroot, pin["name"], rel)
        key = tuple(i for i, g in enumerate(pin.get("generated_inputs") or []) if "projects" not in g or rel in g["projects"])
        if key not in gens: gens[key] = generate(pin, os.path.join(srcroot, pin["name"]), rel)  # each generator runs once per corpus run
        gen = gens[key]
        if gen[1]: res.append({"slug": slug, "project": pin["name"], "xcodeproj": rel, "target": None, "status": "refused", "reason": gen[1]}); continue
        try: plan = ingest.ingest(xp)
        except OSError as e:
            res.append({"slug": slug, "target": None, "status": "refused", "reason": f"ingest: a file the project needs is not there: {e.filename}"}); continue
        except Exception as e:  # 4.INIX-574: a project the parser cannot read is that project's refusal, not the end of the corpus run
            res.append({"slug": slug, "target": None, "status": "refused", "reason": f"ingest: {type(e).__name__}: {e}"[:300]}); continue
        for t in plan["projects"][0]["targets"]:
            if t.get("product_type") not in APPS: continue
            sdks = target_sdks(t)
            row = {"slug": slug, "project": pin["name"], "xcodeproj": rel, "target": t["name"], "kind": APPS[t["product_type"]], "sdks": sorted(sdks)}
            if gen[0]: row["generated_inputs"] = gen[0]
            res.append(row)
            triple = triple_for(sdks)
            if not triple: row.update(status="refused", reason="no platform to build for: " + ", ".join(sorted(sdks))); continue
            row["triple"] = triple
            work = os.path.join(out, slug, t["name"].replace("/", "_").replace(" ", "_")); os.makedirs(work, exist_ok=True)
            extra = []
            if t["package_products"]:
                pif, err = package_pif(work, os.path.join(srcroot, pin["name"]), xp, triple, SDKS, PKGS, RO, srcroot, ARTS)
                if err: row.update(status="failed", stage="packages", reason=err); continue
                extra = ["--packages", pif]
                row["binary_artifacts"] = sorted(os.listdir(os.path.join(work, "pkg", "cache", "artifacts")))
            wsp = workspace_of(xp)
            if wsp: extra += ["--workspace", wsp]; row["workspace"] = os.path.relpath(wsp, os.path.join(srcroot, pin["name"]))
            r = run(["python3", "-I", os.path.join(HERE, "to_pif.py"), "--project", xp, "--target", t["name"], "--config", "Debug", "--sdk-manifest", MANIFEST,
                     "--triple", triple, "--host-swift-bin", os.environ["HOSTBIN"], "--out", os.path.join(work, "p"), *extra,
                     *sum((["--workspace-project", w] for w in workspace_projects(xp)), [])], cwd="/", timeout=600)
            if r.returncode:
                row.update(status="refused", reason=(r.stderr.strip().splitlines() or ["?"])[-1]); continue
            row["to_pif"] = r.stdout.strip()
            log = os.path.join(work, "build.log")
            pkg_ro = [os.path.join(work, "pkg")] if os.path.isdir(os.path.join(work, "pkg")) else []  # SwiftPM's scratch: the extracted binary artefacts the package PIF points at
            r = run([os.path.join(HERE, "swbuild_sandboxed.sh"), os.path.join(work, "p"), t["name"], os.path.join(work, "dd"), log, srcroot, SDKS, *RO, PKGS, *pkg_ro,
                     "--overlay", os.path.join(srcroot, pin["name"])], timeout=5500)  # 4.INIX-554: Run Scripts may write into the sources, on a throwaway layer
            apps = find_products(os.path.join(work, "dd"), product_name(os.path.join(work, "p"), t["name"]))
            row["product"] = apps[0] if apps else None
            if r.returncode == 0 and apps: row["status"] = "built"
            else: row.update(status="failed", stage="build", rc=r.returncode, errors=(["timed out after 5400 s"] if r.returncode == 124 else []) + (errors(log)[:12] if os.path.exists(log) else [r.stderr[-400:]]))
            print(slug, t["name"], row["status"], (row.get("errors") or [""])[0][:200], flush=True)
json.dump({"schema": "xcodeproj-corpus-build-v1", "results": res}, open(os.path.join(out, "corpus-build.json"), "w"), indent=1)
for r in res: print("%-55s %-28s %-8s %s" % (r["slug"][:55], (r["target"] or "")[:28], r["status"], (r.get("reason") or (r.get("errors") or [""])[0])[:160]))
