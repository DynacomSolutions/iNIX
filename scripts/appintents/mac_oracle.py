#!/usr/bin/env python3
"""5.INIX-252, macOS VM only (workflow xcode-bundles-oracle.yml, scope appintents-ext): ask Apple's own tools about the Linux-linked SysCaps app and Widget App Intents extension.

  mac_oracle.py --zips examples/appintents-ext --out OUT_DIR [--only macosx,iphonesimulator]
Per platform, each step is allowed to fail and its output is the evidence; results go to the log between INIX-252 markers (artifacts do not register on mac-vm-apple).
 1. xcodebuild builds the same sources (scripts/appintents/ext_project.py) unsigned; Xcode's appintentsmetadataprocessor writes the reference Metadata.appintents.
 2. The same Apple appintentsmetadataprocessor command line is replayed with the Linux-linked executable and the Linux swiftc .swiftconstvalues; its output is
    compared with the stand-in's Metadata.appintents that sits in the zip, and both with Xcode's.
 3. macOS: the Linux-linked app is ad hoc signed, registered with LaunchServices and pluginkit, and Shortcuts' ToolKit database is searched for the intents.
    iOS simulator: the Linux-linked app is installed on a booted simulator.
Standard library only, Python 3.9 compatible.
"""
import argparse, glob, hashlib, json, os, plistlib, re, shlex, shutil, subprocess, sys, time, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); sys.path.insert(0, HERE)
from check import check  # before ext_project, which puts scripts/bundle (another check.py) on sys.path
import ext_project

BID = ext_project.BUNDLE_ID


def sh(argv, cwd=None, timeout=1800):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, cwd=cwd, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:  # missing tool or timeout: the text is the evidence
        return 127, str(e)


def marker(name, text):
    print("=====INIX-252-BEGIN %s=====" % name); print(text); print("=====INIX-252-END %s=====" % name, flush=True)


def load(md, name="extract.actionsdata"):
    return json.load(open(os.path.join(md, name)))


def diff(a, b, path=""):
    """Paths where two JSON values differ (at most 40), as `path: a != b`."""
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a: out.append("%s/%s: only in second" % (path, k))
            elif k not in b: out.append("%s/%s: only in first" % (path, k))
            else: out += diff(a[k], b[k], "%s/%s" % (path, k))
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        if path.endswith("resolvableInputTypes"):  # a set: Apple's tool writes its members in a different order on every run
            a, b = [sorted(x, key=lambda v: json.dumps(v, sort_keys=True)) for x in (a, b)]
        for n, (x, y) in enumerate(zip(a, b)): out += diff(x, y, "%s[%d]" % (path, n))
    elif a != b:
        out.append("%s: %s != %s" % (path, json.dumps(a)[:80], json.dumps(b)[:80]))
    return out[:40]


def summary(d):
    return {k: len(d.get(k) or []) for k in ("actions", "entities", "queries", "enums", "autoShortcuts")}


def processor_lines(log):
    """Command lines of Apple's appintentsmetadataprocessor in an xcodebuild log: list of argv lists."""
    out = []
    for line in log.splitlines():
        if "appintentsmetadataprocessor" in line and "--module-name" in line:
            try:
                a = shlex.split(line.strip())
            except ValueError:
                continue
            i = next((n for n, x in enumerate(a) if x.endswith("appintentsmetadataprocessor")), None)
            if i is not None: out.append(a[i:])
    return out


def opt(argv, name, value=None):
    """Value of --name, or replace it."""
    i = argv.index(name)
    if value is None: return argv[i + 1]
    argv[i + 1] = value


def xcode_build(tid, work, res):
    out = os.path.join(work, "proj"); d = ext_project.write(out, tid); dest = ext_project.PLATFORMS[tid][0]; dd = os.path.join(work, "dd", tid)
    rc, log = sh(["xcodebuild", "-project", f"{d}/AIExt.xcodeproj", "-scheme", "SysCaps", "-configuration", "Release", "-destination", dest, "-derivedDataPath", dd,
                  "CODE_SIGNING_ALLOWED=NO", "build"], timeout=2400)
    open(os.path.join(work, f"build-{tid}.log"), "w").write(log)
    res["xcode_build"] = {"exit": rc, "tail": log.strip().splitlines()[-6:] if rc else []}
    if rc:
        marker("build-fail-" + tid, "\n".join(log.splitlines()[-60:]))
    return dd, log


def one(tid, a, work):
    res = {"platform": tid}; mac = tid == "macosx"; t0 = time.time()
    zp = os.path.join(a.zips, tid + ".zip"); res["linux_zip_sha256"] = hashlib.sha256(open(zp, "rb").read()).hexdigest()
    lin = os.path.join(work, "linux", tid); shutil.rmtree(lin, ignore_errors=True); os.makedirs(lin)
    zipfile.ZipFile(zp).extractall(lin)
    for r, _, fs in os.walk(lin):
        for f in fs:  # zipfile drops the mode
            if f in ("SysCaps", "Widget"): os.chmod(os.path.join(r, f), 0o755)
    app = os.path.join(lin, "SysCaps.app"); base = app + ("/Contents" if mac else ""); appex = base + "/PlugIns/Widget.appex"
    exes = {"app": base + ("/MacOS/SysCaps" if mac else "/SysCaps"), "widget": appex + ("/Contents/MacOS/Widget" if mac else "/Widget")}
    if mac and not os.path.exists(exes["widget"]): exes["widget"] = appex + "/Widget"
    res["linux_check"] = {k: check(app if k == "app" else appex, exes[k]) for k in exes}
    ours = {}
    for k, root in (("app", app), ("widget", appex)):
        md = [m for m in (f"{root}/Metadata.appintents", f"{root}/Contents/Resources/Metadata.appintents") if os.path.isdir(m)]
        ours[k] = md[0] if md else None
    res["linux_metadata"] = {k: (summary(load(v)) if v else None) for k, v in ours.items()}

    # 3 (first, so that Xcode's own build products cannot be what Shortcuts indexes): registration / installation of the Linux-linked app
    res["register"] = register(tid, app, appex, work)

    # 1. Xcode reference
    dd, log = xcode_build(tid, work, res)
    ref = {}
    for k, suffix in (("app", ".app/"), ("widget", ".appex/")):
        c = [m for m in glob.glob(os.path.join(dd, "Build", "Products", "**", "Metadata.appintents"), recursive=True)
             if (".appex/" in m) == (k == "widget") and "SysCaps.app" in m]
        ref[k] = c[0] if c else None
    res["xcode_metadata"] = {k: (summary(load(v)) if v else None) for k, v in ref.items()}
    for k in ref:
        if ref[k]:
            marker("xcode-%s-%s.actionsdata" % (tid, k), json.dumps(load(ref[k]), indent=1, sort_keys=True))
            marker("xcode-%s-%s.version.json" % (tid, k), json.dumps(load(ref[k], "version.json"), sort_keys=True))
    res["stand_in_vs_xcode"] = {k: (diff(load(ref[k]), load(ours[k])) if ref[k] and ours[k] else "missing") for k in ours}

    # 2. Apple's processor on the Linux-linked artefacts: the Xcode command line, with the Linux executable and the Linux compiler's const values swapped in.
    res["replay"] = {}
    cmds = processor_lines(log); marker("processor-commands-" + tid, "\n".join(" ".join(shlex.quote(x) for x in c)[:3500] for c in cmds))
    for k, mod in (("app", "SysCaps"), ("widget", "Widget")):
        c = next((x for x in cmds if opt(x, "--module-name") == mod), None)
        if not c:
            res["replay"][k] = "no processor command for module " + mod + " in the Xcode log"; continue
        c = list(c); o = os.path.join(work, "replay", tid, k); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
        # The committed const values name their sources as $SRC/<module>/<file>; the processor wants those files, so point them at the project copies (same bytes).
        cv = os.path.join(o, mod + ".swiftconstvalues")
        open(cv, "w").write(open(os.path.join(a.zips, "constvalues", tid, mod + ".swiftconstvalues")).read().replace("$SRC/", os.path.join(work, "proj", tid) + "/"))
        lists = [c[n + 1] for n, x in enumerate(c) if x == "--swift-const-vals-list"]
        for n, lst in enumerate(lists):  # Xcode lists one file per architecture; Linux built arm64 only
            open(lst, "w").write(cv + "\n" if n == 0 else "")
        opt(c, "--output", o); opt(c, "--binary-file", exes[k])
        rc, txt = sh(c)
        got = glob.glob(os.path.join(o, "**", "Metadata.appintents"), recursive=True)
        r = {"exit": rc, "output": txt.strip()[-400:], "metadata": None}
        if got:
            d = load(got[0]); r["metadata"] = summary(d)
            r["apple_vs_stand_in"] = diff(d, load(ours[k])) if ours[k] else "missing"
            r["apple_vs_xcode"] = diff(d, load(ref[k])) if ref[k] else "missing"
            marker("replay-%s-%s.actionsdata" % (tid, k), json.dumps(d, indent=1, sort_keys=True))
        res["replay"][k] = r

    res["seconds"] = int(time.time() - t0)
    return res


SIMS = {"iphonesimulator": ("iOS", "iPhone", "com.apple.shortcuts"), "watchsimulator": ("watchOS", "Apple Watch", "com.apple.NanoShortcuts"), "xrsimulator": ("visionOS", "Apple Vision Pro", "com.apple.shortcuts")}
NEEDLES = tuple(("%s.%s" % (BID, n)).encode() for n in ("OpenNoteIntent", "ShowNoteIntent", "NoteEntity", "ProbeConfigIntent")) + (BID.encode(),)  # Apple's Notes has its own NoteEntity


def toolkit_hits(files, extra=()):
    """Which needles occur in the ToolKit database files (and WAL), per file; extra needles name the Linux bundle path."""
    out = []
    for f in files:
        if os.path.isfile(f):
            data = open(f, "rb").read()
            out += ["%s: %s" % (re.sub(r"-v61-[0-9A-F-]+", "", os.path.basename(f)), n.decode()) for n in NEEDLES + tuple(extra) if n in data]
    return out


def sqlite_rows(db):
    """Rows of Apple's ToolKit database that name the probe (sqlite3 .dump, filtered); truncated, as evidence of which table holds them."""
    rc, o = sh(["sh", "-c", "sqlite3 -readonly '%s' .dump | grep -a -F 'uk.co.dynacom.inix.syscaps' | cut -c1-260 | head -40" % db])
    return o.strip().splitlines()


def register(tid, app, appex, work):
    r = {}
    try:
        r["runtimes"] = sorted({x["name"] for x in json.loads(sh(["xcrun", "simctl", "list", "-j", "runtimes"])[1]).get("runtimes", []) if x.get("isAvailable")})
    except ValueError:
        r["runtimes"] = "simctl list failed"
    if tid == "macosx":
        tk = lambda: sorted(glob.glob(os.path.expanduser("~/Library/Shortcuts/ToolKit/Tools-*")))
        r["toolkit_hits_before"] = toolkit_hits(tk())
        rc, o = sh(["codesign", "--force", "--deep", "--sign", "-", app]); r["codesign"] = {"exit": rc, "output": o.strip()[-200:]}
        rc, o = sh(["codesign", "--verify", "--deep", "--strict", "--verbose=2", app]); r["codesign_verify"] = {"exit": rc, "output": o.strip()[-300:]}
        lsr = "/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
        r["lsregister"] = sh([lsr, "-f", "-R", "-trusted", app])[0]
        r["pluginkit_add"] = sh(["pluginkit", "-a", appex])[0]
        for _ in range(12):  # linkd indexes registered apps in the background
            time.sleep(10)
            hits = toolkit_hits(tk(), (("linux/%s/SysCaps.app" % tid).encode(),))
            if any(h.endswith(BID + ".ProbeConfigIntent") for h in hits): break
        r["toolkit_files"] = [os.path.basename(f) for f in tk()]
        r["toolkit_hits"] = hits
        dbs = [f for f in tk() if f.endswith(".sqlite")]
        r["toolkit_rows"] = sqlite_rows(dbs[0]) if dbs else []
        rc, o = sh(["pluginkit", "-m", "-A", "-D", "-v", "-i", BID + ".widget"]); r["pluginkit_match"] = {"exit": rc, "output": o.strip()[-400:], "registered": (BID + ".widget") in o}
        r["log_linkd"] = sh(["sh", "-c", "log show --last 5m --style compact --predicate 'process == \"linkd\" AND eventMessage CONTAINS \"uk.co.dynacom\"' | tail -n 12 | cut -c1-300"])[1].strip().splitlines()
    elif tid in SIMS:
        osn, dev, _ = SIMS[tid]
        rc, o = sh(["xcrun", "simctl", "list", "-j", "runtimes"])
        try:
            rts = [x for x in json.loads(o)["runtimes"] if x.get("isAvailable") and x["name"].startswith(osn)]
        except Exception:
            rts = []
        if not rts:
            r["note"] = "no %s simulator runtime" % osn; return r
        rt = rts[-1]; types = [t for t in rt.get("supportedDeviceTypes", []) if t["name"].startswith(dev)]
        u = sh(["xcrun", "simctl", "create", "inix-252", types[-1]["identifier"], rt["identifier"]])[1].strip(); r["device"] = rt["name"] + " " + types[-1]["name"]
        data = os.path.expanduser("~/Library/Developer/CoreSimulator/Devices/%s/data" % u)
        tk = lambda: sorted(f for f in glob.glob(data + "/Library/Shortcuts/ToolKit/*") if os.path.isfile(f))
        try:
            # Every simulator call has a timeout: a hung simctl once cost the whole job.
            sh(["xcrun", "simctl", "boot", u], timeout=300); rc, o = sh(["xcrun", "simctl", "bootstatus", u, "-b"], timeout=600); r["bootstatus"] = rc
            r["toolkit_hits_before"] = toolkit_hits(tk())
            r["codesign"] = sh(["codesign", "--force", "--deep", "--sign", "-", app])[0]
            rc, o = sh(["xcrun", "simctl", "install", u, app], timeout=300); r["install"] = {"exit": rc, "output": o.strip()[-300:]}
            rc, o = sh(["xcrun", "simctl", "listapps", u], timeout=120); r["listapps_has_app"] = BID in o
            rc, o = sh(["xcrun", "simctl", "spawn", u, "pluginkit", "-m", "-A", "-D", "-v", "-i", BID + ".widget"], timeout=120); r["pluginkit_match"] = {"exit": rc, "output": o.strip()[-400:], "registered": (BID + ".widget") in o}
            for n in range(2):  # launching Shortcuts starts siriactionsd's indexing of the installed apps
                r["launch_shortcuts"] = sh(["xcrun", "simctl", "launch", u, SIMS[tid][2]], timeout=90)[0]
                if r["launch_shortcuts"] == 0: break
                sh(["xcrun", "simctl", "terminate", u, SIMS[tid][2]], timeout=60)
            for n in range(24):  # indexing is lazy: wait up to 4 minutes, and start Shortcuts again after 80 s and 160 s
                time.sleep(10)
                hits = toolkit_hits(tk())
                if any(h.endswith(BID + ".ProbeConfigIntent") for h in hits): break
                if n in (7, 15) and tid != "watchsimulator":
                    sh(["xcrun", "simctl", "terminate", u, SIMS[tid][2]], timeout=60); sh(["xcrun", "simctl", "launch", u, SIMS[tid][2]], timeout=90)
            r["toolkit_files"] = [os.path.basename(f) for f in tk()]; r["toolkit_hits"] = hits
            dbs = [f for f in tk() if f.endswith(".sqlite")]
            r["toolkit_rows"] = sqlite_rows(dbs[0]) if dbs else []
            r["log_linkd"] = sh(["sh", "-c", "xcrun simctl spawn %s log show --last 5m --style compact --predicate 'eventMessage CONTAINS \"uk.co.dynacom\"' | tail -n 12 | cut -c1-300" % u], timeout=120)[1].strip().splitlines()
        finally:
            sh(["xcrun", "simctl", "shutdown", u], timeout=120); sh(["xcrun", "simctl", "delete", u], timeout=120)
    return r


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--zips", required=True); ap.add_argument("--out", required=True); ap.add_argument("--only", default="")
    a = ap.parse_args(); a.zips = os.path.abspath(a.zips); work = os.path.abspath(a.out); os.makedirs(work, exist_ok=True)
    out = {"host": sh(["sw_vers", "-productVersion"])[1].strip(), "xcode": sh(["xcodebuild", "-version"])[1].replace("\n", " ").strip(), "platforms": {}}
    for tid in ext_project.PLATFORMS:
        if a.only and tid not in a.only.split(","): continue
        try:
            out["platforms"][tid] = one(tid, a, work)
        except Exception as e:
            out["platforms"][tid] = {"error": repr(e)[:400]}
        marker("partial-" + tid, json.dumps(out["platforms"][tid], indent=1, sort_keys=True))
    marker("result.json", json.dumps(out, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
