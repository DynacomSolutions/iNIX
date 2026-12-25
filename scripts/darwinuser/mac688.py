#!/usr/bin/env python3
"""10.INIX-688: dxrun's host-side launchd bootstrap stand-in, and the macOS/Catalyst app launch under it on Linux.

dxrun (scripts/darwinuser/dxrun) now answers a standalone macOS process's libxpc/bootstrap look-ups itself, as a
launchd stand-in on the host side: with DXRUN_BOOTSTRAP_SELF=1 and no broker, dxrun owns the task's
TASK_BOOTSTRAP_PORT and replies to every xpc_pipe look-up and check-in with launchd's "no such service" (error 3),
carrying the `rec_execcnt` and `req_pid` keys libxpc requires (the wire shape of scripts/darwinuser/fixtures/lshost.c).

This answers the first experiment 10.INIX-678 left open: "no such service" is *not* enough for the AppKit/SwiftUI
macOS app, nor for the Catalyst app. Both still abort in start-up, now at a daemon the stand-in cannot be:
  - MacLab (AppKit/SwiftUI): SIGABRT in HIServices' _RegisterApplication, run once (dispatch_once) from GetCurrentProcess when
    AppKit first asks for the menu bar: the app's LaunchServices registration, after its look-ups of
    com.apple.coreservices.launchservicesd and com.apple.lsd.modifydb get "no such service".
  - CatalystLab (sandboxed): libsystem_secinit calls abort_with_payload "Failed to look up com.apple.secinitd.
    Session shutting down?" when the stand-in answers the com.apple.secinitd look-up with "no such service".
A Mac keeps both alive (run 41030117653; inix-526) because its launchd runs those daemons. The jobs mode below runs
Apple's own daemons as lshost jobs; both apps then stop one step further in, at coreservicesd: secinitd (Catalyst) and
lsd (MacLab) abort in CarbonCore's _CARBONCORE__ABORTING_BECAUSE_THIS_PROCESS_COULD_NOT_CHECKIN_WITH_CORESERVICESD, as
coreservicesd's answer to their session check-in carries no session. So the cells stay refused.

  mac688.py selftest                 offline: the stand-in reply the C builds has launchd's shape and keys; the
                                     committed records say refused with the daemon that blocks each app
  mac688.py launch ZIP WORK [--alive S] [--no-entitlements] [--rcodesign BIN] [--expect pass|refused]
                                     run the app under dxrun with DXRUN_BOOTSTRAP_SELF=1 (env DXRUN, DXROOT); require
                                     it to still abort before S s (default 25), and record which look-ups dxrun
                                     answered and where the app stopped. Prints a JSON record. --no-entitlements
                                     ad-hoc re-signs with an empty entitlement set first (rcodesign; INIX_RCODESIGN or
                                     --rcodesign), as the Mac's `codesign -f -s -` drops entitlements, so a sandboxed
                                     macOS app reaches AppKit/HIServices instead of stopping at libsystem_secinit.
  mac688.py jobs KIND ZIP WORK [--alive S] [--no-entitlements] [--rcodesign BIN] [--expect pass|refused]
                                     KIND catalyst, catalyst-trustd or maclab: run Apple's own daemons from the Darwin root as launchd jobs
                                     of lshost (scripts/darwinuser/fixtures/lshost.c) under machbroker, each from its job
                                     plist in the root (Program/ProgramArguments, MachServices; a LaunchDaemons job runs as
                                     root), then the app as their client (env DXRUN, DXROOT, MACHBROKER, LSHOST). Records
                                     which names the jobs checked in, which job died, the abort reasons and the
                                     frame-pointer chains at abort (DXRUN_BT at __pthread_kill), and the app's lifecycle:
                                     SIGTERM after S s if it is still alive. catalyst-trustd (10.INIX-729) adds trustd's
                                     daemon and agent, for a Developer ID app (scripts/gatekeeper/live726.py launch).
                                     MAC688_LOG=FILE keeps the run's whole output; DXRUN_TASKTOKENS (and DXRUN_TASKPORTS,
                                     DXRUN_TRACE, DXRUN_LOG) are handed on to dxrun when set (10.INIX-708).
                                     LSHOST is lshost built for macOS: clang --target=arm64-apple-macos15.0 -isysroot SDK
                                     -fuse-ld=lld -O1 -o lshost scripts/darwinuser/fixtures/lshost.c
  mac688.py prepare ROOT HOME        write what the daemons need into a private Darwin root (cp -al of the shared one, as
                                     it adds a user database): root's /var/folders entry and /etc/master.passwd, passwd and
                                     group naming the user that runs dxrun, with HOME
  mac688.py compare DIR              the committed records in DIR say refused with the captured reason; for
                                     docs/research/artifacts/inix-708 and inix-711 (DXRUN_TASKTOKENS=1): MacLab passes, Catalyst
                                     is refused (708: at containermanagerd's container query; 711: at the container's sandbox extension);
                                     inix-713: both pass (dxrun's Sandbox extension stand-in; the catalyst jobs add launchservicesd
                                     and lsd)

Runs Apple binaries only as black boxes: nothing is disassembled, decompiled or patched."""
import glob, json, os, plistlib, re, shutil, struct, subprocess, sys, tempfile, time, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
RECORDS = REPO + "/docs/research/artifacts/inix-688/standin"
SECINIT = "Failed to look up com.apple.secinitd"
JOBS_RECORDS = ("lifecycle-catalyst-jobs.json", "lifecycle-maclab-jobs.json")


def env():
    keep = ("PATH", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "DXRUN", "DXROOT")
    e = {k: os.environ[k] for k in keep if k in os.environ}
    e["HOME"] = tempfile.gettempdir()
    e["DXRUN_BOOTSTRAP_SELF"] = "1"  # dxrun owns the bootstrap port and answers the look-ups (10.INIX-688); the
                                     # stand-in and abort_with_payload already log to stderr without the (slow) syscall trace
    return e


def unpack(z, work):
    os.makedirs(work, exist_ok=True)
    with zipfile.ZipFile(z) as f: f.extractall(work)
    app = [os.path.join(work, x) for x in os.listdir(work) if x.endswith(".app")][0]
    for r, _, fs in os.walk(app):  # zipfile drops the mode bits
        for x in fs:
            p = os.path.join(r, x)
            if open(p, "rb").read(4) in (b"\xca\xfe\xba\xbe", b"\xcf\xfa\xed\xfe"): os.chmod(p, 0o755)
    return app


def blocked_on(services, out):
    """Where the app stopped, from what dxrun observed: the secinitd abort reason, or the LaunchServices look-up."""
    m = re.search(re.escape(SECINIT) + r"[^\n]*", out)
    if m: return "libsystem_secinit: " + m.group(0)
    if "com.apple.coreservices.launchservicesd" in services:
        return "HIServices _RegisterApplication (LaunchServices registration; look-up com.apple.coreservices.launchservicesd)"
    return "SIGABRT in start-up"


def classify(rec, alive):
    """pass: still running after `alive` s and ended by SIGTERM; refused: the app aborted by itself first."""
    return "pass" if rec.get("alive_after_s") == alive and rec.get("term_exit") is not None else "refused"


def rcodesign(a):
    if a: return a
    if os.environ.get("INIX_RCODESIGN"): return os.environ["INIX_RCODESIGN"]
    d = os.environ.get("INIX_DOWNLOADS", "")
    for c in (f"{d}/rcodesign-0.29.0/apple-codesign-0.29.0-x86_64-unknown-linux-musl/rcodesign", shutil.which("rcodesign") or ""):
        if c and os.access(c, os.X_OK): return c
    sys.exit("no rcodesign: pass --rcodesign or set INIX_RCODESIGN")


def launch(z, work, alive, expect, noent=False, rc=None):
    app = unpack(z, work)
    info = plistlib.load(open(app + "/Contents/Info.plist", "rb"))
    if noent:  # the Mac's `codesign -f -s -` drops the entitlements; rcodesign keeps them unless given an empty set
        e = os.path.join(work, "empty.plist"); plistlib.dump({}, open(e, "wb"))
        subprocess.run([rcodesign(rc), "sign", "-e", e, app], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    exe = app + "/Contents/MacOS/" + info["CFBundleExecutable"]
    t0 = time.time()
    p = subprocess.Popen(["sh", HERE + "/run.sh", str(alive + 60), exe], env=env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    rec = {"artefact": os.path.basename(z), "bundle_id": info["CFBundleIdentifier"], "window_s": alive,
           "entitlements": "dropped" if noent else "as signed",
           "stand_in": "dxrun DXRUN_BOOTSTRAP_SELF=1 (host-side launchd bootstrap, answers 'no such service')"}
    try:
        p.wait(timeout=alive)
        rec.update(exited_by_itself_after_s=round(time.time() - t0, 1), exit=p.returncode)
    except subprocess.TimeoutExpired:
        rec["alive_after_s"] = alive
        p.terminate()
        try: rec["term_exit"] = p.wait(timeout=30)
        except subprocess.TimeoutExpired: p.kill(); p.wait(); rec["term_exit"] = None
    out = p.stdout.read()
    services = sorted({m.group(1) for m in re.finditer(r'bootstrap look-up "([^"]*)"', out) if m.group(1)})
    rec["bootstrap_lookups_answered"] = len(re.findall(r"bootstrap look-up ", out))
    rec["services_looked_up"] = services
    rec["blocked_on"] = blocked_on(services, out)
    rec["lifecycle"] = classify(rec, alive)
    rec["output_tail"] = [l for l in out.splitlines() if l][-6:]
    print(json.dumps(rec, indent=1))
    if expect: return 0 if rec["lifecycle"] == expect else 1
    return 0 if rec["lifecycle"] == "pass" else 1


# 10.INIX-688: the daemons a Mac's launchd runs for each app, as job plists of the Darwin root (scripts/darwinuser/root/system.txt
# fetches them). In command order: a name two plists list goes to the first (the per-user agent before the system daemon, as the
# app's per-user launchd domain shadows the system one).
JOBS = {
    "catalyst": ["/System/Library/LaunchAgents/com.apple.secinitd.plist",           # the app sandbox (libsystem_secinit)
                 "/System/Library/LaunchAgents/com.apple.containermanagerd.plist",  # its data container, proxied to
                 "/System/Library/LaunchDaemons/com.apple.containermanagerd.system.plist",
                 "/System/Library/LaunchDaemons/com.apple.coreservicesd.plist",     # secinitd's file attributes (CarbonCore)
                 "/System/Library/LaunchDaemons/com.apple.bsd.dirhelper.plist",     # coreservicesd's /var/folders
                 # 10.INIX-713: once its sandbox extension is consumed, the app looks up com.apple.lsd.mapdb and
                 # com.apple.lsd.modifydb and aborts (SIGABRT) about 13 s in when neither is served; a Mac's launchd runs both
                 "/System/Library/LaunchDaemons/com.apple.coreservices.launchservicesd.plist",
                 "/System/Library/LaunchAgents/com.apple.lsd.plist"],
    "maclab": ["/System/Library/LaunchDaemons/com.apple.coreservicesd.plist",
               "/System/Library/LaunchDaemons/com.apple.coreservices.launchservicesd.plist",  # HIServices' app registration
               "/System/Library/LaunchAgents/com.apple.lsd.plist",
               "/System/Library/LaunchDaemons/com.apple.bsd.dirhelper.plist"],
}
# 10.INIX-729: a Developer ID (notarised) app checks its CMS signature through trustd at start-up (secinit -67061 without it,
# 10.INIX-726); an ad hoc app has no CMS. The catalyst set plus trustd's daemon (as _trustd, not root) and its per-user agent.
JOBS["catalyst-trustd"] = JOBS["catalyst"] + ["/System/Library/LaunchDaemons/com.apple.trustd.plist",
                                              "/System/Library/LaunchAgents/com.apple.trustd.agent.plist"]
SYS_FOLDER = "var/folders/zz/zyxvpxvq6csfxvn_n0000000000000"  # root's per-user folder (confstr _CS_DARWIN_USER_DIR) on a Mac


def job_of(plist_bytes, path):
    d = plistlib.loads(plist_bytes)
    argv = list(d.get("ProgramArguments") or [d["Program"]])
    if d.get("Program"): argv[0] = d["Program"]
    return {"plist": path, "label": d.get("Label", ""), "argv": argv, "names": list(d.get("MachServices", {})),
            "root": "/LaunchDaemons/" in path and d.get("UserName", "root") == "root"}


def lshost_env(jobs):
    """lshost's settings for JOBS: every MachServices name served, each name checked in only by the job that owns it."""
    owner = {}
    for i, j in enumerate(jobs):
        for n in j["names"]: owner.setdefault(n, i)
    names = sorted(owner)
    by = {}
    for n in names: by.setdefault(owner[n], []).append(n)
    return {"LSHOST_SERVICES": str(len(jobs)), "LSHOST_AFTER": str(len(jobs)), "LSHOST_DELAY": "5",
            "LSHOST_NAMES": ",".join(n + "$" for n in names),
            "LSHOST_CHECKIN": ",".join(f"{i}=" + "|".join(v) for i, v in sorted(by.items())),
            "DXRUN_ROOT_PROGS": ",".join(sorted({j["argv"][0] for j in jobs if j["root"]}))}


ROOT_FILES = ("etc/master.passwd", "etc/passwd", "etc/group", SYS_FOLDER + "/C/com.apple.coreservicesd")


def prepare_root(root, home):
    """What a Mac has before its daemons start: root's per-user folder (coreservicesd and dirhelper use it, and check that it is
    root's), and a user database with the user that runs dxrun (coreservicesd reads /etc/master.passwd when opendirectoryd does
    not answer). Only files that are missing are written. A private root only (cp -al of the shared one): the user database
    changes what getpwuid answers every other program run in that root."""
    for d in ("0", "T", "C", "C/com.apple.coreservicesd", "T/com.apple.coreservicesd", "0/com.apple.coreservicesd"):
        os.makedirs(os.path.join(root, SYS_FOLDER, d), mode=0o700, exist_ok=True)
    os.makedirs(os.path.join(root, "etc"), exist_ok=True)
    u, g = os.getuid(), os.getgid()
    files = {"etc/master.passwd": f"root:*:0:0::0:0:System Administrator:/var/root:/bin/sh\nuser:*:{u}:{g}::0:0:user:{home}:/bin/sh\n",
             "etc/passwd": f"root:*:0:0:System Administrator:/var/root:/bin/sh\nuser:*:{u}:{g}:user:{home}:/bin/sh\n",
             "etc/group": f"wheel:*:0:root\nstaff:*:20:root\nuser:*:{g}:\n"}
    for f, t in files.items():
        if not os.path.exists(os.path.join(root, f)): open(os.path.join(root, f), "w").write(t)


def read_log(out, jobs, exe):
    """The facts of an lshost run: what each job and the app did, from lshost's and dxrun's own lines."""
    pids, app_pid = {}, None
    for m in re.finditer(r"lshost: spawned (\S+) pid (\d+)", out):
        if m.group(1) == exe: app_pid = int(m.group(2))
        else: pids.setdefault(int(m.group(2)), m.group(1))
    exits = [{"program": pids.get(int(m.group(1)), "?"), "status": m.group(2)} for m in re.finditer(r"lshost: service pid (\d+) exited status (\S+)", out)]
    app_exit = re.search(r"lshost: pid %d exited status (\S+)" % (app_pid or -1), out)
    return {"jobs": [{"program": j["argv"][0], "plist": j["plist"], "as_root": j["root"], "mach_services": len(j["names"])} for j in jobs],
            "checked_in": sorted(set(re.findall(r'lshost: check-in "([^"]+)"', out))),
            "looked_up_and_served": sorted(set(re.findall(r'lshost: look-up "([^"]+)"', out))),
            "unknown_names": sorted(set(re.findall(r'lshost: unknown "([^"]+)"', out))),
            "service_exits": exits, "app_pid": app_pid, "app_exit_status": app_exit.group(1) if app_exit else None,
            "abort_reasons": sorted(set(m.group(1) for m in re.finditer(r"abort_with_payload [^\n]*?reason=([^\n]*)", out))),
            "abort_backtraces": [l.split("lr ", 1)[1].strip() for l in out.splitlines() if l.startswith("dxrun: bt of 328: lr ")]}


def symbolise(root, bts, frames=12):
    """Name each return address of the abort backtraces (address - 4, the call) from the shared cache's symbol tables, with
    scripts/darwinuser/simsym.py (CACHE.map and LC_SYMTAB only); [] when the root has no cache map."""
    cache = os.path.join(root, "System/Library/dyld/dyld_shared_cache_arm64e")
    if not os.path.isfile(cache + ".map") or not bts: return []
    out = []
    for bt in bts:
        addrs = [hex(int(x, 16) - 4) for x in bt.split()[:frames] if int(x, 16) > 0x180000000]
        r = subprocess.run([sys.executable, "-I", HERE + "/simsym.py", cache] + addrs, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=600)
        out.append([l.split(" ", 1)[1] for l in r.stdout.splitlines() if " " in l])
    return out


def abort_site(frames):
    """The first frame above libsystem's abort machinery: where the process decided to abort."""
    for f in frames:
        if not f.startswith(("libsystem_", "libdispatch")): return f.split("+")[0]
    return None


def jobs_blocked_on(rec):
    died = [e for e in rec["service_exits"] if e["status"] not in ("0x0", "0xf", "0x8f")]
    sites = [x for x in (abort_site(f) for f in rec.get("abort_frames", [])) if x]
    parts = [f"{os.path.basename(e['program'])} died (wait status {e['status']})" for e in died]
    parts += ["abort in " + x for x in dict.fromkeys(sites)]
    parts += ["app: " + r for r in rec["abort_reasons"]]
    if not parts and rec["app_pid"] is None: parts = ["the app never started: a job did not check in"]
    if not parts and rec.get("app_exit_status"): parts = [f"the app exited by itself (wait status {rec['app_exit_status']})"]
    return "; ".join(parts) or "SIGABRT in start-up"


DX_OPTS = ("DXRUN_TASKTOKENS", "DXRUN_TASKPORTS", "DXRUN_TRACE", "DXRUN_LOG", "OS_ACTIVITY_DT_MODE")


def jobs_run(kind, z, work, alive, expect, noent=False, rc=None):
    import signal, threading
    for v in ("DXRUN", "DXROOT", "MACHBROKER", "LSHOST"):
        if not os.environ.get(v): sys.exit(f"mac688 jobs: set {v}")
    root = os.environ["DXROOT"]
    jobs = []
    for pl in JOBS[kind]:
        f = os.path.join(root, pl.lstrip("/"))
        if not os.path.isfile(f): sys.exit(f"mac688 jobs: the root has no {pl} (scripts/darwinuser/root/system.txt)")
        jobs.append(job_of(open(f, "rb").read(), pl))
    app = z if os.path.isdir(z) else unpack(z, work)  # 10.INIX-726: an .app directory runs where it is (a mounted dmg)
    info = plistlib.load(open(app + "/Contents/Info.plist", "rb"))
    if noent:
        e = os.path.join(work, "empty.plist"); plistlib.dump({}, open(e, "wb"))
        subprocess.run([rcodesign(rc), "sign", "-e", e, app], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    exe = app + "/Contents/MacOS/" + info["CFBundleExecutable"]
    miss = [f for f in ROOT_FILES if not os.path.exists(os.path.join(root, f))]
    if miss: sys.exit(f"mac688 jobs: {root} lacks {', '.join(miss)}: run `mac688.py prepare ROOT HOME` on a private root first")
    home = [l.split(":")[8] for l in open(os.path.join(root, "etc/master.passwd")) if l.count(":") >= 9 and l.split(":")[2] == str(os.getuid())]
    home, tmp = (home[0] if home else os.path.join(work, "home")), os.path.join(work, "tmp")
    os.makedirs(home, exist_ok=True); os.makedirs(tmp, exist_ok=True)
    argv = [os.environ["LSHOST"]]
    for i, j in enumerate(jobs): argv += (["--"] if i else []) + j["argv"]
    argv += ["--", exe]
    e = {k: os.environ[k] for k in ("PATH", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "DXRUN", "DXROOT", "MACHBROKER") if k in os.environ}
    e.update({k: v for k, v in os.environ.items() if k in DX_OPTS})  # opt-in dxrun settings (10.INIX-708: DXRUN_TASKTOKENS)
    e.update(lshost_env(jobs), HOME=home, TMPDIR=tmp, DXRUN_LAUNCHD=os.environ["LSHOST"], LSHOST_QUIET="1", DXRUN_BT="328")
    budget = alive + 240
    p = subprocess.Popen(["sh", HERE + "/broker.sh", "sh", HERE + "/run.sh", str(budget)] + argv, env=e, cwd=REPO,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    lines = []; started = threading.Event()
    def pump():
        for l in p.stdout:
            lines.append(l)
            if l.startswith("lshost: spawned " + exe + " "): started.set()
    th = threading.Thread(target=pump, daemon=True); th.start()
    rec = {"kind": kind, "artefact": os.path.basename(z), "bundle_id": info["CFBundleIdentifier"], "window_s": alive,
           "entitlements": "dropped" if noent else "as signed",
           "stand_in": "lshost + machbroker: Apple's daemons from the Darwin root as launchd jobs, from their plists"}
    t0 = time.time()
    while not started.is_set() and p.poll() is None and time.time() - t0 < budget: started.wait(1)
    app_pid = None
    if started.is_set():
        m = re.search(r"lshost: spawned " + re.escape(exe) + r" pid (\d+)", "".join(lines)); app_pid = int(m.group(1))
        t1 = time.time(); gone = "lshost: pid %d exited" % app_pid
        while time.time() - t1 < alive and p.poll() is None and not any(l.startswith(gone) for l in lines): time.sleep(0.5)
        if not any(l.startswith(gone) for l in lines) and p.poll() is None:
            rec["alive_after_s"] = alive
            try: os.kill(app_pid, signal.SIGTERM)
            except ProcessLookupError: pass
            t2 = time.time()
            while time.time() - t2 < 30 and not any(l.startswith(gone) for l in lines) and p.poll() is None: time.sleep(0.5)
            m = re.search(r"lshost: pid %d exited status (\S+)" % app_pid, "".join(lines))
            rec["term_exit"] = m.group(1) if m else None
        else: rec["exited_by_itself_after_s"] = round(time.time() - t1, 1)
    try: p.wait(timeout=60)
    except subprocess.TimeoutExpired: p.terminate(); p.wait(timeout=30)
    th.join(timeout=10)
    out = "".join(lines)
    if os.environ.get("MAC688_LOG"): open(os.environ["MAC688_LOG"], "w").write(out)  # the whole run's output, for reading by hand
    rec.update(read_log(out, jobs, exe))
    # 10.INIX-711: raw return addresses only. Crash addresses are not mapped to Apple symbol names (black-box rule); symbolise() stays
    # for reading the records 688 committed, and runs only when MAC688_SYMBOLISE=1 is set by hand.
    rec["abort_frames"] = symbolise(root, list(dict.fromkeys(rec["abort_backtraces"]))) if os.environ.get("MAC688_SYMBOLISE") == "1" else []
    rec["lifecycle"] = classify(rec, alive)
    rec["blocked_on"] = jobs_blocked_on(rec) if rec["lifecycle"] != "pass" else ""
    rec["output_tail"] = [l for l in out.splitlines() if l and not l.startswith("objc[")][-8:]
    print(json.dumps(rec, indent=1))
    if expect: return 0 if rec["lifecycle"] == expect else 1
    return 0 if rec["lifecycle"] == "pass" else 1


# The "no such service" dictionary the dxrun stand-in builds (scripts/darwinuser/dxrun/mach.c bootstrap_noservice),
# the same bytes scripts/darwinuser/fixtures/lshost.c reply_unknown sends: "CPX@", version 5, type 0xf000, length,
# count 3, then {"rec_execcnt": u64 ver, "req_pid": u64 pid, "error": int64 3}.
def noservice(rpid, rver):
    def key(w, k): w.extend(k.encode() + b"\0");
    b = bytearray(b"CPX@") + struct.pack("<II", 5, 0xf000)
    lenat = len(b); b += struct.pack("<II", 0, 3)
    for k, t, v in (("rec_execcnt", 0x4000, rver), ("req_pid", 0x4000, rpid), ("error", 0x3000, 3)):
        kb = k.encode() + b"\0"
        kb += b"\0" * ((-len(kb)) % 4)
        b += kb + struct.pack("<I", t) + struct.pack("<Q", v)
    b[lenat:lenat + 4] = struct.pack("<I", len(b) - lenat - 4)
    return bytes(b)


def parse_dict(d):
    assert d[:4] == b"CPX@" and struct.unpack_from("<I", d, 8)[0] == 0xf000, "header"
    cnt = struct.unpack_from("<I", d, 16)[0]; o = 20; out = {}
    for _ in range(cnt):
        k = d[o:d.index(b"\0", o)].decode(); o += (len(k) + 4) & ~3
        t = struct.unpack_from("<I", d, o)[0]; o += 4
        if t in (0x3000, 0x4000): out[k] = struct.unpack_from("<q" if t == 0x3000 else "<Q", d, o)[0]; o += 8
        else: raise AssertionError("type 0x%x" % t)
    return out


def selftest():
    d = noservice(4242, 77)
    got = parse_dict(d)
    assert got == {"rec_execcnt": 77, "req_pid": 4242, "error": 3}, got
    assert d[:8] == b"CPX@" + struct.pack("<I", 5), "version 5"
    assert struct.unpack_from("<I", d, 12)[0] == len(d) - 16, "byte length from the count on"
    # launchd's reply must name the requester back, or libxpc reports "Connection invalid" (10.INIX-670)
    assert set(("rec_execcnt", "req_pid")) <= set(got), "the two audit keys libxpc requires"
    # the refusal classifier
    assert classify({"alive_after_s": 25, "term_exit": -15}, 25) == "pass"
    assert classify({"exited_by_itself_after_s": 4.1, "exit": 134}, 25) == "refused"
    assert classify({"alive_after_s": 25, "term_exit": None}, 25) == "refused", "a process that ignores SIGTERM is not a pass"
    assert blocked_on(["com.apple.secinitd"], "x " + SECINIT + ". Session shutting down?\ny").startswith("libsystem_secinit")
    assert "LaunchServices" in blocked_on(["com.apple.coreservices.launchservicesd"], "no reason here")
    # the committed records say refused, name the blocking daemon, and show dxrun answered look-ups
    for f in ("lifecycle-maclab.json", "lifecycle-catalyst.json"):
        r = json.load(open(os.path.join(RECORDS, f)))
        assert r["lifecycle"] == classify(r, r["window_s"]) == "refused", f
        assert r["bootstrap_lookups_answered"] > 0, f + ": dxrun must have answered the look-ups"
        assert r["blocked_on"], f
    mac = json.load(open(os.path.join(RECORDS, "lifecycle-maclab.json")))
    cat = json.load(open(os.path.join(RECORDS, "lifecycle-catalyst.json")))
    assert "com.apple.coreservices.launchservicesd" in mac["services_looked_up"] and "LaunchServices" in mac["blocked_on"], mac["blocked_on"]
    assert "secinit" in cat["blocked_on"], cat["blocked_on"]
    # 10.INIX-688 jobs: plists become lshost jobs; a shared name goes to the first job; daemons run as root
    a = job_of(plistlib.dumps({"Label": "a", "ProgramArguments": ["/usr/libexec/x", "--runmode=agent"], "MachServices": {"n.x": True}}), "/System/Library/LaunchAgents/a.plist")
    b = job_of(plistlib.dumps({"Label": "b", "Program": "/usr/libexec/y", "MachServices": {"n.x": True, "n.x.system": True}}), "/System/Library/LaunchDaemons/b.plist")
    assert a["argv"] == ["/usr/libexec/x", "--runmode=agent"] and not a["root"] and b["argv"] == ["/usr/libexec/y"] and b["root"], (a, b)
    le = lshost_env([a, b])
    assert le["LSHOST_CHECKIN"] == "0=n.x,1=n.x.system" and le["LSHOST_NAMES"] == "n.x$,n.x.system$" and le["DXRUN_ROOT_PROGS"] == "/usr/libexec/y", le
    log = ("lshost: spawned /usr/libexec/x pid 10\nlshost: spawned /usr/libexec/y pid 11\nlshost: check-in \"n.x\"\n"
           "lshost: spawned /w/A.app/Contents/MacOS/A pid 12\nlshost: service pid 10 exited status 0x8b\n"
           "dxrun: abort_with_payload ns=18 code=0x3 reason=Failed to look up com.apple.secinitd. Session shutting down?\n"
           "lshost: pid 12 exited status 0x86\n")
    r = read_log(log, [a, b], "/w/A.app/Contents/MacOS/A")
    assert r["app_pid"] == 12 and r["app_exit_status"] == "0x86" and r["service_exits"] == [{"program": "/usr/libexec/x", "status": "0x8b"}], r
    assert jobs_blocked_on(r) == "x died (wait status 0x8b); app: Failed to look up com.apple.secinitd. Session shutting down?", jobs_blocked_on(r)
    r["abort_frames"] = [["libsystem_pthread.dylib`_pthread_kill+0x124", "libsystem_c.dylib`_abort+0x90", "CarbonCore`_X+0x170", "CarbonCore`_Y+0x3"]]
    assert jobs_blocked_on(r).startswith("x died (wait status 0x8b); abort in CarbonCore`_X; app: "), jobs_blocked_on(r)
    with tempfile.TemporaryDirectory() as d:  # prepare writes what is missing and keeps what is there
        open(os.path.join(d, "x"), "w").close(); os.makedirs(os.path.join(d, "etc")); open(os.path.join(d, "etc/group"), "w").write("keep\n")
        prepare_root(d, "/h")
        assert all(os.path.exists(os.path.join(d, f)) for f in ROOT_FILES) and open(os.path.join(d, "etc/group")).read() == "keep\n"
        assert f":{os.getuid()}:" in open(os.path.join(d, "etc/master.passwd")).read().splitlines()[1] and ":/h:" in open(os.path.join(d, "etc/master.passwd")).read()
    # 10.INIX-729: catalyst-trustd is the catalyst set plus trustd's daemon (not root: UserName _trustd) and agent, in that order
    assert JOBS["catalyst-trustd"][:len(JOBS["catalyst"])] == JOBS["catalyst"] and [os.path.basename(x) for x in JOBS["catalyst-trustd"][len(JOBS["catalyst"]):]] == ["com.apple.trustd.plist", "com.apple.trustd.agent.plist"]
    t = job_of(plistlib.dumps({"Label": "com.apple.trustd", "ProgramArguments": ["/usr/libexec/trustd"], "UserName": "_trustd", "MachServices": {"com.apple.trustd": True}}), JOBS["catalyst-trustd"][-2])
    assert not t["root"] and t["names"] == ["com.apple.trustd"], t
    for f in JOBS_RECORDS:
        r = json.load(open(os.path.join(RECORDS, f)))
        assert r["lifecycle"] == classify(r, r["window_s"]) == "refused" and r["checked_in"] and "coreservicesd" in r["blocked_on"].lower(), f
    print("mac688 selftest: ok")
    return 0


TOKEN_RECORDS = {"lifecycle-maclab-tokens.json": "pass", "lifecycle-catalyst-tokens.json": "refused"}  # 10.INIX-708, DXRUN_TASKTOKENS=1
# 10.INIX-713: with dxrun's Sandbox extension stand-in and LaunchServices' daemons as jobs, Catalyst passes as well
TOKEN_RECORDS_BY_DIR = {"inix-713": {"lifecycle-maclab-tokens.json": "pass", "lifecycle-catalyst-tokens.json": "pass"}}


def compare(d):
    bad = 0
    if os.path.isfile(os.path.join(d, "lifecycle-maclab-tokens.json")):  # docs/research/artifacts/inix-708
        for f, want in TOKEN_RECORDS_BY_DIR.get(os.path.basename(os.path.normpath(d)), TOKEN_RECORDS).items():
            r = json.load(open(os.path.join(d, f)))
            ok = r["lifecycle"] == want and "com.apple.CoreServices.coreservicesd" in r.get("checked_in", []) and (
                r.get("term_exit") is not None if want == "pass" else bool(r.get("blocked_on")))
            print(("OK   " if ok else "DIFF ") + f + ": " + want + (" (alive %s s, then SIGTERM)" % r.get("alive_after_s") if want == "pass" else ": " + r.get("blocked_on", "?")))
            bad += not ok
        return 1 if bad else 0
    for f in ("lifecycle-maclab.json", "lifecycle-catalyst.json") + JOBS_RECORDS:
        r = json.load(open(os.path.join(d, f)))
        ok = r["lifecycle"] == "refused" and (r.get("bootstrap_lookups_answered", 0) > 0 or r.get("checked_in")) and r.get("blocked_on")
        print(("OK   " if ok else "DIFF ") + f + ": " + r.get("blocked_on", "?"))
        bad += not ok
    return 1 if bad else 0


def main(a):
    if not a: sys.exit(__doc__)
    c = a[0]
    if c == "selftest": return selftest()
    if c == "compare": return compare(a[1])
    if c == "prepare":
        prepare_root(a[1], a[2]); os.makedirs(a[2], exist_ok=True); print("mac688 prepare: " + a[1]); return 0
    if c == "jobs":
        alive = int(a[a.index("--alive") + 1]) if "--alive" in a else 25
        exp = a[a.index("--expect") + 1] if "--expect" in a else None
        rc = a[a.index("--rcodesign") + 1] if "--rcodesign" in a else None
        if a[1] not in JOBS: sys.exit("mac688 jobs: KIND is " + " or ".join(JOBS))
        return jobs_run(a[1], a[2], a[3], alive, exp, "--no-entitlements" in a, rc)
    if c == "launch":
        alive = int(a[a.index("--alive") + 1]) if "--alive" in a else 25
        exp = a[a.index("--expect") + 1] if "--expect" in a else None
        rc = a[a.index("--rcodesign") + 1] if "--rcodesign" in a else None
        return launch(a[1], a[2], alive, exp, "--no-entitlements" in a, rc)
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
