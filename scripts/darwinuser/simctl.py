#!/usr/bin/env python3
"""10.INIX-663: a Linux stand-in for the `xcrun simctl` operations iNIX's flows use, run on dxrun instead of CoreSimulatorService.

  python3 -I scripts/darwinuser/simctl.py list [-j] [runtimes|devicetypes|devices] [booted]
  python3 -I scripts/darwinuser/simctl.py create NAME DEVICETYPE [RUNTIME]
  python3 -I scripts/darwinuser/simctl.py boot|shutdown|delete UDID
  python3 -I scripts/darwinuser/simctl.py bootstatus UDID [-b]
  python3 -I scripts/darwinuser/simctl.py spawn UDID|booted PROGRAM [ARGS...]      (SIMCTL_CHILD_X=v reaches the program as X=v)
  python3 -I scripts/darwinuser/simctl.py install UDID APP
  python3 -I scripts/darwinuser/simctl.py get_app_container UDID BUNDLE_ID [app|data|groups]
  python3 -I scripts/darwinuser/simctl.py listapps UDID
  python3 -I scripts/darwinuser/simctl.py launch [--console-pty] [--terminate-running-process] UDID BUNDLE_ID [ARGS...]
  python3 -I scripts/darwinuser/simctl.py terminate|uninstall UDID BUNDLE_ID
  python3 -I scripts/darwinuser/simctl.py io UDID|booted screenshot [--type=png] [--mask=ignored] [--display=internal] PATH|-
  python3 -I scripts/darwinuser/simctl.py pair WATCH PHONE | unpair PAIR | pair_activate PAIR       (10.INIX-675; list pairs)

What it keeps on disk follows what CoreSimulator writes on the Mac (oracle: docs/research/artifacts/inix-663/oracle-41581646533.txt):
under a stand-in for the user's home (INIX_CORESIM_HOME), a device set Library/Developer/CoreSimulator/Devices with one directory per
device holding device.plist and the device's data directory, apps under data/Containers/Bundle/Application/<UUID>/, their data
containers under data/Containers/Data/Application/<UUID>/, and logs under Library/Logs/CoreSimulator/<UDID>. Output, error text, exit
codes and the environment of spawned processes are copied from the oracle capture (scripts/darwinuser/oracle663.sh, error text in
coresim_errors.json, device types in coresim_catalogue.json); scripts/darwinuser/coresim663.sh and coresim_eq.py check them.

A booted device is a machbroker (scripts/darwinuser/machbroker) in a bounded systemd user unit, so the processes spawned into it can pass
Mach messages and port rights to each other. Processes run under dxrun in a bounded scope, with the environment CoreSimulator gives them
and nothing of the host (DXRUN_GUEST_ENV), except __CFPREFERENCES_AVOID_DAEMON: there is no cfprefsd (4.INIX-616).
Not provided (docs/research/inix-663-coresimulator.md, "Refused"): launchd_sim and the rest of the runtime's boot (10.INIX-660), so
bootstatus has no data-migration stages; the data CoreSimulator seeds a new device with; installd's container metadata; FrontBoard,
so launch starts the executable directly and stands in for FrontBoard's check-in with a settle time.

Environment: INIX_CORESIM_HOME (the stand-in home, default ~/.local/share/inix/simhome), INIX_SIMRUNTIME (the .simruntime), DXRUN,
DXROOT, INIX_SIM_SPAWN_SECONDS (time limit of a spawned or launched process, default 600), INIX_SIM_LAUNCH_SETTLE (seconds a launched
app must stay up to count as launched, default 20), INIX_SIM_BOOT_SECONDS (life of a booted device's broker, default 14400),
MACHBROKER (a prebuilt broker), INIX_CORESIM_CATALOGUE (the runtime and device-type records; coresim_catalogue_tvos.json with the tvOS
runtime, 10.INIX-673), INIX_SIMRUNTIMES (10.INIX-675: several runtimes in one device set, "RUNTIME=CATALOGUE:RUNTIME=CATALOGUE",
for an iPhone paired with an Apple Watch; it replaces INIX_SIMRUNTIME and INIX_CORESIM_CATALOGUE), LSHOST (a prebuilt fixtures/lshost.c
for the runtime's platform) and INIX_SIM_SDK (the simulator SDK it is built with), 10.INIX-699: a runtime whose catalogue names
launchDaemons (tvOS: backboardd) has launch start those jobs beside the app, under lshost as the bootstrap."""
import datetime, json, os, plistlib, random, re, shutil, signal, subprocess, sys, tempfile, time, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
HOME = os.path.abspath(os.environ.get("INIX_CORESIM_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share", "inix", "simhome"))
DEVICES = os.path.join(HOME, "Library", "Developer", "CoreSimulator", "Devices")
LOGS = os.path.join(HOME, "Library", "Logs", "CoreSimulator")
RUNTIME = os.environ.get("INIX_SIMRUNTIME") or "/var/tmp/inix-660/sim/Library/Developer/CoreSimulator/Profiles/Runtimes/iOS 27.0.simruntime"
DXRUN = os.environ.get("DXRUN", "/var/tmp/inix-596/bin/dxrun")
DXROOT = os.environ.get("DXROOT", "/var/tmp/inix-596/root")
# the Mac's /Library/Developer is DXROOT/Library/Developer here (CoreSimulator.framework, device type bundles)
DEVROOT = os.path.join(DXROOT, "Library", "Developer")
CATALOGUE = os.environ.get("INIX_CORESIM_CATALOGUE") or os.path.join(HERE, "coresim_catalogue.json")  # 10.INIX-673: coresim_catalogue_tvos.json for tvOS
SPAWN_SECONDS = int(os.environ.get("INIX_SIM_SPAWN_SECONDS", "600"))
LAUNCH_SETTLE = float(os.environ.get("INIX_SIM_LAUNCH_SETTLE", "20"))
BOOT_SECONDS = int(os.environ.get("INIX_SIM_BOOT_SECONDS", "14400"))
UDID_RE = re.compile(r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$")
SHUTDOWN, BOOTED = 1, 3  # device.plist "state" values seen on the Mac
STATE_NAME = {0: "Creating", 1: "Shutdown", 2: "Booting", 3: "Booted", 4: "Shutting Down"}
with open(os.path.join(HERE, "coresim_errors.json")) as errors:
    ERR = json.load(errors)


def fail(key, **kw):
    e = ERR[key]
    sys.stderr.write(e["stderr"].format(**kw))
    sys.exit(e["exit"])


def usage(text): fail("usage", usage=text)


# 10.INIX-675: more than one runtime in one device set (an iPhone and a paired Apple Watch), each with its catalogue:
# INIX_SIMRUNTIMES="RUNTIME=CATALOGUE:RUNTIME=CATALOGUE". Without it, the one runtime of INIX_SIMRUNTIME and INIX_CORESIM_CATALOGUE.
def _runtimes():
    v = os.environ.get("INIX_SIMRUNTIMES")
    if not v: return [(RUNTIME, CATALOGUE)]
    out = []
    for e in v.split(":"):
        if e:
            rt, _, cat = e.partition("=")
            out.append((rt, cat or CATALOGUE))
    return out


RUNTIMES = _runtimes()
_CACHE = {}


def _cat(path):
    if path not in _CACHE: _CACHE[path] = json.load(open(path))
    return _CACHE[path]


def catalogue(d=None):
    """The catalogue of device D's runtime, or of the first runtime."""
    return _cat(RUNTIMES[0][1] if d is None else runtime_entry(d["runtime"])[1])


def coresim_version():
    p = os.path.join(DEVROOT, "PrivateFrameworks", "CoreSimulator.framework", "Versions", "A", "Resources", "version.plist")
    try: return plistlib.load(open(p, "rb"))["CFBundleShortVersionString"]
    except OSError: return "0"


def _runtime(path, cat):
    """The runtime as `simctl list -j runtimes` shows it, read from the .simruntime bundle."""
    k = ("rt", path)
    if k in _CACHE: return _CACHE[k]
    info = plistlib.load(open(os.path.join(path, "Contents", "Info.plist"), "rb"))
    root = os.path.join(path, "Contents", "Resources", "RuntimeRoot")
    sv = plistlib.load(open(os.path.join(root, "System", "Library", "CoreServices", "SystemVersion.plist"), "rb"))
    rt = dict(_cat(cat)["runtime"])  # fields the bundle does not hold (platform naming, supported device types)
    rt.update({"identifier": info["CFBundleIdentifier"], "version": sv["ProductVersion"], "buildversion": sv["ProductBuildVersion"],
               "bundlePath": path, "runtimeRoot": root, "isAvailable": True})
    rt["name"] = "%s %s" % (rt["platform"], rt["version"])
    _CACHE[k] = rt
    return rt


def runtimes(): return [_runtime(p, c) for p, c in RUNTIMES]


def runtime_entry(ident):
    for p, c in RUNTIMES:
        if _runtime(p, c)["identifier"] == ident: return p, c
    return RUNTIMES[0]


def runtime(d=None):
    """Device D's runtime, or the first runtime."""
    return _runtime(*(RUNTIMES[0] if d is None else runtime_entry(d["runtime"])))


def devicetype(key, d=None):
    """A device type of device D's catalogue, or of any catalogue."""
    for c in [catalogue(d)] if d is not None else [_cat(c) for _, c in RUNTIMES]:
        for t in c["devicetypes"]:
            if key in (t["identifier"], t["name"]): return t
    return None


def now_utc(): return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


# ---- the device set ----

def dev_dir(u): return os.path.join(DEVICES, u)


def load(u):
    p = os.path.join(dev_dir(u), "device.plist")
    return plistlib.load(open(p, "rb")) if os.path.isfile(p) else None


def save(d):
    p = os.path.join(dev_dir(d["UDID"]), "device.plist")
    with open(p + ".tmp", "wb") as f: plistlib.dump(d, f, fmt=plistlib.FMT_BINARY)
    os.replace(p + ".tmp", p)


def devices():
    out = []
    if os.path.isdir(DEVICES):
        for u in sorted(os.listdir(DEVICES)):
            d = load(u)
            if d: out.append(d)
    return out


def resolve(arg, missing="bad-device"):
    """A device by UDID, or the booted one for "booted". Exits with the oracle's error when there is none."""
    if arg == "booted":
        b = [d for d in devices() if d["state"] == BOOTED]
        if not b: fail("no-booted")
        return b[0]
    d = load(arg) if UDID_RE.match(arg) else None
    if d is None: fail(missing, arg=arg)
    return d


def booted(d):
    """The oracle's error for an operation that looks something up in a device that is not booted (install, launch, containers, ...)."""
    if d["state"] != BOOTED: fail("lookup-shutdown", state=STATE_NAME[d["state"]])
    return d


def state(d, key, default=None):
    p = os.path.join(dev_dir(d["UDID"]), "inix-state.json")
    s = json.load(open(p)) if os.path.isfile(p) else {}
    return s.get(key, default)


def set_state(d, key, value):
    p = os.path.join(dev_dir(d["UDID"]), "inix-state.json")
    s = json.load(open(p)) if os.path.isfile(p) else {}
    if value is None: s.pop(key, None)
    else: s[key] = value
    with open(p + ".tmp", "w") as f: json.dump(s, f, indent=1, sort_keys=True)
    os.replace(p + ".tmp", p)


def disk_size(path):
    """Bytes allocated under PATH, as dataPathSize and logPathSize count them."""
    n = 0
    for dp, dn, fn in os.walk(path):
        for x in dn + fn:
            try: n += os.lstat(os.path.join(dp, x)).st_blocks * 512
            except OSError: pass
    return n


# ---- list ----

def json_device(d):
    u = d["UDID"]
    out = {"dataPath": os.path.join(dev_dir(u), "data"), "dataPathSize": disk_size(os.path.join(dev_dir(u), "data")),
           "deviceTypeIdentifier": d["deviceType"], "isAvailable": d["runtime"] in [r["identifier"] for r in runtimes()]}
    if "lastUsedAt" in d: out["lastUsedAt"] = d["lastUsedAt"].strftime("%Y-%m-%dT%H:%M:%SZ")
    out["logPath"] = os.path.join(LOGS, u)
    if os.path.isdir(out["logPath"]): out["logPathSize"] = disk_size(out["logPath"])
    out.update({"name": d["name"], "state": STATE_NAME[d["state"]], "udid": u})
    return out


def cmd_list(args):
    js = "-j" in args or "--json" in args
    args = [a for a in args if a not in ("-j", "--json", "-v")]
    what = args[0] if args else None
    only_booted = "booted" in args[1:]
    rts = runtimes(); types = [t for _, c in RUNTIMES for t in _cat(c)["devicetypes"]]
    if js:
        out = {}
        if what in (None, "devicetypes"): out["devicetypes"] = [{k: v for k, v in x.items() if k != "inix"} for x in types]
        if what in (None, "runtimes"): out["runtimes"] = rts
        if what in (None, "devices"):
            dv = {rt["identifier"]: [] for rt in rts}
            for d in devices():
                if only_booted and d["state"] != BOOTED: continue
                dv.setdefault(d["runtime"], []).append(json_device(d))
            out["devices"] = dv
        if what in (None, "pairs"): out["pairs"] = json_pairs()
        print(json.dumps(out, indent=2))
        return 0
    if what in (None, "devicetypes"):
        print("== Device Types ==")
        for d in types: print("%s (%s)" % (d["name"], d["identifier"]))
    if what in (None, "runtimes"):
        print("== Runtimes ==")
        for rt in rts: print("%s (%s - %s) - %s" % (rt["name"], rt["version"], rt["buildversion"], rt["identifier"]))
    if what in (None, "devices"):
        print("== Devices ==")
        for rt in rts:
            print("-- %s --" % rt["name"])
            for d in devices():
                if d["runtime"] != rt["identifier"] or (only_booted and d["state"] != BOOTED): continue
                print("    %s (%s) (%s) " % (d["name"], d["UDID"], STATE_NAME[d["state"]]))
    if what in (None, "pairs"): print_pairs()
    return 0


# ---- create / delete ----

def cmd_create(args):
    if len(args) < 2: usage("create NAME DEVICETYPE [RUNTIME]")
    name, dt_key = args[0], args[1]
    dt = devicetype(dt_key)
    if dt is None: fail("bad-devicetype", arg=dt_key)
    # without a runtime, the runtime whose catalogue holds the device type (CoreSimulator picks the newest runtime that supports it)
    own = [r for r in runtimes() if any(dt_key in (t["identifier"], t["name"]) for t in catalogue({"runtime": r["identifier"]})["devicetypes"])]
    rt_key = args[2] if len(args) > 2 else (own or runtimes())[0]["identifier"]
    rt = next((r for r in runtimes() if rt_key in (r["identifier"], r["name"], r["version"])), None)
    if rt is None: fail("bad-runtime", arg=rt_key)
    u = str(uuid.uuid4()).upper()
    data = os.path.join(dev_dir(u), "data")
    # the directories the environment of a spawned process names; the files CoreSimulator seeds a new device with are refused
    for p in ("Library/Caches", "Library/Preferences", "tmp", "var/run", "var/spool/mdt"): os.makedirs(os.path.join(data, p))
    # 10.INIX-690: SIMULATOR_MEMORY_WARNINGS names this file, and libdispatch crashes the process when it cannot open it (libdispatch's
    # open source, event_kevent.c, _dispatch_ios_simulator_memorypressure_init); the Mac's new device has it (oracle 41581646533, device tree)
    open(os.path.join(data, "var/run/memory_warning_simulation"), "wb").close()
    save({"deviceType": dt["identifier"], "isDeleted": False, "isEphemeral": False, "name": name, "runtime": rt["identifier"],
          "runtimePolicy": "System", "state": SHUTDOWN, "UDID": u})
    print(u)
    return 0


def cmd_delete(args):
    if not args: usage("delete UDID...")
    for a in args:
        d = resolve(a)
        if d["state"] == BOOTED: stop_device(d)
        shutil.rmtree(dev_dir(d["UDID"]))
        shutil.rmtree(os.path.join(LOGS, d["UDID"]), ignore_errors=True)
        drop_pairs(d["UDID"])
    return 0


# ---- pairs (10.INIX-675) ----
# CoreSimulator keeps a device set's pairs in device_set.plist: DevicePairs maps a pair UUID to {active, companion (the phone), gizmo
# (the watch)} (Mac oracle run 42090078409, keys DefaultDevices, DevicePairs, Version). A pair is one iPhone and one Apple Watch, in
# either argument order; a phone may have several watches, a watch one phone. The errors and the states below are what the Mac printed
# in its runs of scripts/darwinuser/pair675.sh (docs/research/artifacts/inix-675/):
#   - the first pair of a phone is active, a later one inactive;
#   - with the phone shut down, `list pairs` shows the stored flag, always "disconnected";
#   - with the phone booted, it shows the booted phone's own view: it starts from the stored flags at boot, and a pair turns
#     "connected" once phone and watch have both finished booting (bootstatus) while it is active, and stays so until the phone shuts
#     down (also after the watch shuts down, or the pair turns inactive);
#   - pair_activate of the active pair answers 37 "already active"; with the phone booted the Mac gave no answer within 60 s (twice), yet
#     it stored the pair as active (without clearing the other) and the booted phone showed every pair of it inactive. simctl.py makes
#     the same changes and then refuses, rather than imitating a hang (pair675_eq.py, REFUSED);
#   - boot of a pair boots its phone and watch; delete of a device drops its pairs.

def set_path(): return os.path.join(DEVICES, "device_set.plist")


def load_set():
    p = set_path()
    s = plistlib.load(open(p, "rb")) if os.path.isfile(p) else {}
    s.setdefault("DefaultDevices", {}); s.setdefault("DevicePairs", {}); s.setdefault("Version", 0)
    return s


def save_set(s):
    p = set_path()
    with open(p + ".tmp", "wb") as f: plistlib.dump(s, f, fmt=plistlib.FMT_BINARY, sort_keys=False)  # keeps the pairs in creation order
    os.replace(p + ".tmp", p)


def family(d):
    return (devicetype(d["deviceType"], d) or {}).get("productFamily", "")


def live(ph):
    """The booted phone's view of its pairs: {pair: {"active": bool, "connected": bool}}, from the stored flags at its boot."""
    v = state(ph, "pairs_live")
    if v is None:
        v = {p: {"active": bool(r.get("active")), "connected": False} for p, r in load_set()["DevicePairs"].items() if r["companion"] == ph["UDID"]}
        set_state(ph, "pairs_live", v)
    return v


def ready(d): return d is not None and d["state"] == BOOTED and bool(state(d, "bootstatus_seen"))


def json_pairs():
    out = {}
    side = lambda d: {"name": d["name"], "state": STATE_NAME[d["state"]], "udid": d["UDID"]}
    for p, rec in load_set()["DevicePairs"].items():
        w, ph = load(rec["gizmo"]), load(rec["companion"])
        if w is None or ph is None: continue
        if ph["state"] == BOOTED:
            v = live(ph); x = v.setdefault(p, {"active": bool(rec.get("active")), "connected": False})
            if x["active"] and ready(ph) and ready(w) and not x["connected"]:
                x["connected"] = True; set_state(ph, "pairs_live", v)
            st = "(%s, %s)" % ("active" if x["active"] else "inactive", "connected" if x["connected"] else "disconnected")
        else:
            st = "(%s, disconnected)" % ("active" if rec.get("active") else "inactive")
        out[p] = {"phone": side(ph), "state": st, "watch": side(w)}
    return out


def print_pairs():
    print("== Device Pairs ==")
    for p, x in json_pairs().items():
        print("%s %s" % (p, x["state"]))
        for k in ("watch", "phone"):
            print("    %s: %s (%s) (%s)" % (k.capitalize(), x[k]["name"], x[k]["udid"], x[k]["state"]))


def resolve_pair(arg):
    s = load_set()
    if arg not in s["DevicePairs"]: fail("bad-pair", arg=arg)
    return s, arg


def cmd_pair(args):
    if len(args) < 2: usage("pair WATCH PHONE")
    a, b = resolve(args[0]), resolve(args[1])
    fa, fb = family(a), family(b)
    if {fa, fb} != {"iPhone", "Apple Watch"}: fail("pair-unsupported")
    w, ph = (a, b) if fa == "Apple Watch" else (b, a)
    s = load_set(); pairs = s["DevicePairs"]
    if any(r["gizmo"] == w["UDID"] and r["companion"] == ph["UDID"] for r in pairs.values()): fail("pair-already")
    if any(r["gizmo"] == w["UDID"] for r in pairs.values()): fail("pair-max")
    p = str(uuid.uuid4()).upper()
    pairs[p] = {"active": not any(r["companion"] == ph["UDID"] for r in pairs.values()), "companion": ph["UDID"], "gizmo": w["UDID"]}
    save_set(s)
    print(p)
    return 0


def cmd_unpair(args):
    if not args: usage("unpair PAIR_UUID")
    s, p = resolve_pair(args[0])
    s["DevicePairs"].pop(p)
    save_set(s)
    return 0


def cmd_pair_activate(args):
    if not args: usage("pair_activate PAIR_UUID")
    s, p = resolve_pair(args[0])
    rec = s["DevicePairs"][p]; ph = load(rec["companion"])
    if ph is not None and ph["state"] == BOOTED:
        v = live(ph)
        for x in v.values(): x["active"] = False
        set_state(ph, "pairs_live", v)
        rec["active"] = True; save_set(s)
        sys.stderr.write("simctl.py: pair_activate with the phone booted: the Mac gives no answer (10.INIX-675); the pair is stored as active\n")
        return 1
    if rec.get("active"): fail("pair-active")
    # not seen on the Mac (an inactive pair activated with its phone shut down): the other pairs of the phone turn inactive
    for r in s["DevicePairs"].values():
        if r["companion"] == rec["companion"]: r["active"] = r is rec
    save_set(s)
    return 0


def drop_pairs(u):
    """A deleted device's pairs go with it (oracle: pairs-after-delete, pairs-after-phone-delete)."""
    s = load_set()
    gone = [p for p, r in s["DevicePairs"].items() if u in (r["gizmo"], r["companion"])]
    if gone:
        for p in gone: s["DevicePairs"].pop(p)
        save_set(s)


# ---- boot / shutdown ----

def machbroker():
    b = os.environ.get("MACHBROKER")
    if b: return b
    b = os.path.join(HOME, ".inix", "bin", "machbroker")
    if not os.path.isfile(b):
        os.makedirs(os.path.dirname(b), exist_ok=True)
        subprocess.run(["timeout", "600", "go", "build", "-o", b, "./scripts/darwinuser/machbroker"], cwd=REPO, check=True)
    return b


def unit(d): return "inix-sim-" + d["UDID"].lower()


def broker_sock(d):
    """The booted device's broker socket: in the runtime directory, as a device-set path can exceed a socket path's 108 bytes."""
    r = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "inix-sim")
    os.makedirs(r, mode=0o700, exist_ok=True)
    return os.path.join(r, d["UDID"] + ".sock")


def cmd_boot(args):
    if not args: usage("boot UDID")
    sp = load_set()["DevicePairs"].get(args[0])
    if sp:  # a pair: its phone, then its watch (oracle: boot-pair)
        for u in (sp["companion"], sp["gizmo"]):
            if load(u)["state"] != BOOTED: cmd_boot([u])
        return 0
    d = resolve(args[0], missing="bad-device-or-pair")
    if d["state"] == BOOTED: fail("boot-booted", state=STATE_NAME[d["state"]])
    sock = broker_sock(d)
    if os.path.exists(sock): os.unlink(sock)
    subprocess.run(["systemctl", "--user", "reset-failed", unit(d)], stderr=subprocess.DEVNULL)
    subprocess.run(["systemd-run", "--user", "-q", "--unit", unit(d), "-p", "RuntimeMaxSec=%d" % BOOT_SECONDS, "-p", "IOWeight=10",
                    machbroker(), "-socket", sock], check=True)
    # wait for the broker's socket, bounded (the broker binds within milliseconds)
    if subprocess.run(["timeout", "10", "sh", "-c", 'while [ ! -S "$1" ]; do sleep 0.05; done', "-", sock]).returncode:
        subprocess.run(["systemctl", "--user", "stop", unit(d)], stderr=subprocess.DEVNULL)
        sys.exit("simctl.py: the device's broker did not start (journalctl --user -u %s)" % unit(d))
    os.makedirs(os.path.join(LOGS, d["UDID"]), exist_ok=True)
    # 10.INIX-902: the device's processes (launchd's jobs, every spawn and launch) are separate dxrun trees that share Darwin's /tmp: one DXRUN_TMP for the
    # device's life, made here when the caller gives none and TMPDIR is an absolute path, removed at shutdown (stop_device). dx_command hands it on.
    if "DXRUN_TMP" not in os.environ and (os.environ.get("TMPDIR") or "").startswith("/"):
        set_state(d, "dxrun_tmp", tempfile.mkdtemp(prefix="dxrun-s.", dir=os.environ["TMPDIR"]))
    t = now_utc()
    set_state(d, "bootTime", int(t.timestamp()))  # sim_env gives it to the daemons started below
    if launchd_enabled(): start_launchd(d)
    d["state"] = BOOTED
    d["lastUsedAt"] = t.replace(tzinfo=None)
    save(d)
    set_state(d, "bootTime", int(t.timestamp()))
    set_state(d, "bootstatus_seen", None)
    set_state(d, "pairs_live", None)
    for k in ("sock_rwi", "sock_tmra", "sock_tm"): set_state(d, k, None)
    return 0


def stop_device(d):
    for a in (state(d, "apps_running") or {}).values():
        try:
            if a.get("pgid"): os.killpg(a["pgid"], signal.SIGKILL)
            else: os.kill(a["pid"], signal.SIGKILL)
        except OSError: pass
    subprocess.run(["systemctl", "--user", "stop", unit(d) + "-launchd"], stderr=subprocess.DEVNULL)
    subprocess.run(["systemctl", "--user", "reset-failed", unit(d) + "-launchd"], stderr=subprocess.DEVNULL)  # stopped by SIGTERM: "failed"
    subprocess.run(["systemctl", "--user", "stop", unit(d)], stderr=subprocess.DEVNULL)
    if state(d, "dxrun_tmp"):  # 10.INIX-902: after the device's processes are gone
        shutil.rmtree(state(d, "dxrun_tmp"), ignore_errors=True)
        set_state(d, "dxrun_tmp", None)
    set_state(d, "apps_running", None)
    set_state(d, "launchd", None)
    set_state(d, "pairs_live", None)
    d["state"] = SHUTDOWN
    save(d)


def cmd_shutdown(args):
    if not args: usage("shutdown UDID|all")
    if args[0] == "all":
        for d in devices():
            if d["state"] == BOOTED: stop_device(d)
        return 0
    d = resolve(args[0])
    if d["state"] != BOOTED: fail("shutdown-shutdown", state=STATE_NAME[d["state"]])
    stop_device(d)
    return 0


def cmd_bootstatus(args):
    a = [x for x in args if not x.startswith("-")]
    if not a: usage("bootstatus UDID [-b]")
    d = resolve(a[0])
    if d["state"] != BOOTED and "-b" in args: cmd_boot([d["UDID"]]); d = load(d["UDID"])
    print("Monitoring boot status for %s (%s)." % (d["name"], d["UDID"]))
    if d["state"] == BOOTED and state(d, "bootstatus_seen"):
        print("Device already booted, nothing to do.\n")
        return 0
    # no launchd_sim boot here (10.INIX-660), so no data-migration stages: the device is ready as soon as its broker is
    t = int(now_utc().timestamp()); el = max(0, t - (state(d, "bootTime") or t))
    print("[%s] Status=4294967295, isTerminal=YES, Elapsed=%02d:%02d.\n\tFinished\n" % (now_utc().strftime("%Y-%m-%d %H:%M:%S +0000"), el // 60, el % 60))
    set_state(d, "bootstatus_seen", True)
    return 0


# ---- spawn / launch ----

def launchd_names(d):
    """launchd_sim's per-boot socket directory names (com.apple.launchd.XXXXXXXXXX), chosen once per boot like on the Mac."""
    if state(d, "sock_rwi"): return
    abc = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    for k in ("sock_rwi", "sock_tmra", "sock_tm"): set_state(d, k, "".join(random.choice(abc) for _ in range(10)))


def sim_env(d, extra):
    """The environment CoreSimulator gives a process spawned into device D (oracle: the spawn step), plus SIMCTL_CHILD_* and EXTRA."""
    launchd_names(d)
    rt = runtime(d); dt = devicetype(d["deviceType"], d) or {}; ix = dt.get("inix", {})
    u = d["UDID"]; root = rt["runtimeRoot"]
    data = os.path.join(dev_dir(u), "data")
    disp = os.path.join(data, "Library", "Application Support", "Simulator", "extended_display.plist")
    plat = os.path.join(DEVROOT, "PrivateFrameworks", "CoreSimulator.framework", "Resources", "Platforms", catalogue(d).get("platformDir", "iphoneos"))
    lsock = "/private/var/tmp/com.apple.launchd.%s"
    env = {
        "CFFIXED_USER_HOME": data,
        "DYLD_FALLBACK_FRAMEWORK_PATH": root + "/System/Library/Frameworks",
        "DYLD_FALLBACK_LIBRARY_PATH": root + "/usr/lib",
        "DYLD_ROOT_PATH": root,
        "DYLD_SHARED_CACHE_DIR": root + "/System/Library/Caches/com.apple.dyld",
        "HOME": data,
        "IOS_SIMULATOR_SYSLOG_SOCKET": "/private/var/tmp/com.apple.CoreSimulator.SimDevice.%s/syslogsock" % u,
        "IPHONE_SHARED_RESOURCES_DIRECTORY": data,
        "IPHONE_SIMULATOR_ROOT": root,
        "IPHONE_TVOUT_EXTENDED_PROPERTIES": disp,
        "LS_ENABLE_BUNDLE_LOCALIZATION_CACHING": "1",
        "PATH": ":".join(root + p for p in ("/usr/bin", "/bin", "/usr/sbin", "/sbin", "/usr/local/bin")),
        "RWI_LISTEN_SOCKET": lsock % state(d, "sock_rwi") + "/com.apple.webinspectord_sim.socket",
        "SIMULATOR_ARCHS": "arm64",
        "SIMULATOR_AUDIO_DEVICES_PLIST_PATH": data + "/var/run/com.apple.coresimulator.audio.plist",
        "SIMULATOR_AUDIO_SETTINGS_PATH": data + "/var/run/simulatoraudio/audiosettings.plist",
        "SIMULATOR_BOOT_TIME": str(state(d, "bootTime") or 0),
        "SIMULATOR_CAPABILITIES": dt.get("bundlePath", "").replace("/Library/Developer/", DEVROOT + "/", 1) + "/Contents/Resources/capabilities.plist",
        "SIMULATOR_DEVICE_NAME": d["name"],
        "SIMULATOR_EXTENDED_DISPLAY_PROPERTIES": disp,
        "SIMULATOR_FRAMEBUFFER_FRAMEWORK": plat + "/Library/PrivateFrameworks/SimFramebuffer.framework/SimFramebuffer",
        "SIMULATOR_HID_SYSTEM_MANAGER": plat + "/Library/Frameworks/SimulatorHID.framework",
        "SIMULATOR_HOST_HOME": HOME,
        "SIMULATOR_LEGACY_ASSET_SUFFIX": ix.get("legacyAssetSuffix", ""),
        "SIMULATOR_LOG_ROOT": os.path.join(LOGS, u),
        "SIMULATOR_MAINSCREEN_HEIGHT": ix.get("mainScreenHeight", ""),
        "SIMULATOR_MAINSCREEN_PITCH": ix.get("mainScreenPitch", ""),
        "SIMULATOR_MAINSCREEN_SCALE": ix.get("mainScreenScale", ""),
        "SIMULATOR_MAINSCREEN_WIDTH": ix.get("mainScreenWidth", ""),
        "SIMULATOR_MEMORY_WARNINGS": data + "/var/run/memory_warning_simulation",
        "SIMULATOR_MODEL_IDENTIFIER": ix.get("modelIdentifier", dt.get("modelIdentifier", "")),
        "SIMULATOR_PRODUCT_CLASS": ix.get("productClass", ""),
        "SIMULATOR_ROOT": root,
        "SIMULATOR_RUNTIME_BUILD_VERSION": rt["buildversion"],
        "SIMULATOR_RUNTIME_VERSION": rt["version"],
        "SIMULATOR_SHARED_RESOURCES_DIRECTORY": data,
        "SIMULATOR_UDID": u,
        "SIMULATOR_VERSION_INFO": "CoreSimulator %s - Device: %s (%s) - Runtime: %s (%s) - DeviceType: %s" % (
            coresim_version(), d["name"], u, rt["name"], rt["buildversion"], dt.get("name", "")),
        "TESTMANAGERD_REMOTE_AUTOMATION_SIM_SOCK": lsock % state(d, "sock_tmra") + "/com.apple.testmanagerd.remote-automation.uds",
        "TESTMANAGERD_SIM_SOCK": lsock % state(d, "sock_tm") + "/com.apple.testmanagerd.unix-domain.socket",
        "TMPDIR": data + "/tmp/",
        "XPC_FLAGS": "0x0",
        "XPC_SIMULATOR_LAUNCHD_NAME": "com.apple.CoreSimulator.SimDevice." + u,
    }
    if not catalogue(d).get("extendedDisplay", True):  # 10.INIX-674: a watchOS or visionOS device has no extended display (Mac oracle 41917766976)
        for k in ("IPHONE_TVOUT_EXTENDED_PROPERTIES", "SIMULATOR_EXTENDED_DISPLAY_PROPERTIES"): env.pop(k)
    # simctl passes SIMCTL_CHILD_NAME=value from its own environment to the child as NAME=value
    for k, v in os.environ.items():
        if k.startswith("SIMCTL_CHILD_") and len(k) > 13: env[k[13:]] = v
    env.update(extra)
    return env


def find_program(prog, d=None):
    """A program name as simctl spawn resolves it: a path is used as it is; a bare name is looked up on the simulator's PATH in the
    runtime root."""
    if "/" in prog: return prog if os.path.isfile(prog) else None
    root = runtime(d)["runtimeRoot"]
    for p in ("/usr/bin", "/bin", "/usr/sbin", "/sbin", "/usr/local/bin"):
        q = root + p + "/" + prog
        if os.path.isfile(q): return q
    return None


def spawn_daemons(d=None):
    """The runtime's own daemons that a spawned process runs beside it (INIX_SPAWN_DAEMONS, else the catalogue's spawnDaemons)."""
    return [x for x in os.environ.get("INIX_SPAWN_DAEMONS", ",".join(catalogue(d).get("spawnDaemons", []))).split(",") if x]


def pidsuspend_default(daemons, host, env):
    """14.INIX-914: dxrun's pid_suspend works where SpringBoard runs (the app holds a FrontBoard assertion there). With runningboardd and no
    SpringBoard, runningboardd would pid_suspend an app that holds none and hold it (the rbs738 lane lost its probe lines): a device that
    spawns runningboardd and not SpringBoard gets DXRUN_PIDSUSPEND=0 (pid_suspend answers ENOSYS). A device that spawns both keeps the
    default. A value the caller set, in the host or in ENV, wins."""
    if "com.apple.runningboardd" in daemons and "com.apple.SpringBoard" not in daemons and "DXRUN_PIDSUSPEND" not in host and "DXRUN_PIDSUSPEND" not in env: host["DXRUN_PIDSUSPEND"] = "0"


def dx_command(d, prog, args, env):
    """argv and environment that run PROG under dxrun in a bounded scope (as run.sh does), with ENV as the program's whole environment."""
    host = {"DXRUN_BROKER": broker_sock(d), "__CFPREFERENCES_AVOID_DAEMON": "1",
            # keep the host out of the guest: systemd's scope variables and dxrun's own settings (dxrun/main.c, DXRUN_GUEST_ENV)
            "DXRUN_GUEST_ENV": "INVOCATION_ID:SYSTEMD_EXEC_PID:JOURNAL_STREAM:MEMORY_PRESSURE_WATCH:MEMORY_PRESSURE_WRITE"}
    for k, v in os.environ.items():
        if k.startswith("DXRUN_") and k not in ("DXRUN_BROKER", "DXRUN_GUEST_ENV", "DXRUN_BOOTSTRAP", "DXRUN_PORTS"): host[k] = v
    if state(d, "dxrun_tmp") and "DXRUN_TMP" not in host: host["DXRUN_TMP"] = state(d, "dxrun_tmp")  # 10.INIX-902
    # 10.INIX-861: a device's processes run with dxrun's task tokens (10.INIX-708, 10.INIX-860), so a task port crosses to another process
    # of the device as on the Mac (backboardd gets each client's task port with its CAContext); DXRUN_TASKTOKENS=0 turns them off
    if "DXRUN_TASKTOKENS" not in host and "DXRUN_TASKTOKENS" not in env: host["DXRUN_TASKTOKENS"] = "1"
    pidsuspend_default(spawn_daemons(d), host, env)  # 14.INIX-914
    which = lambda n: shutil.which(n) or n
    inner = [DXRUN, "-r", DXROOT, prog] + list(args)
    system = os.uname()
    native = system.sysname == "Linux" and system.machine in ("aarch64", "arm64")
    if not native:
        qemu = os.environ.get("QEMU") or "/usr/bin/qemu-aarch64"  # 10.INIX-943: as simlaunch.py, for a host without /usr/bin/qemu-aarch64
        host["DXRUN_QEMU"] = qemu
        host["QEMU_LD_PREFIX"] = "/"  # 10.INIX-931: see run.sh
        inner = [qemu, "-cpu", "neoverse-n2,pauth-impdef=on"] + inner
    argv = [which("systemd-run"), "--user", "--scope", "-q", "-p", "RuntimeMaxSec=%d" % (SPAWN_SECONDS + 30), "-p", "IOWeight=10",
            "-p", "CPUWeight=20", which("timeout"), "-k", "5", str(SPAWN_SECONDS)] + inner
    e = dict(env); e.update(host)
    if native:
        # dxrun uses these for the device's own exec and posix_spawn.
        e.pop("DXRUN_QEMU", None)
        e.pop("DXRUN_QEMU_PLUGIN", None)
    # systemd-run --user needs the user manager's bus; it is taken from here and hidden from the guest like the rest
    for k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):
        if os.environ.get(k) and k not in env:
            e[k] = os.environ[k]; e["DXRUN_GUEST_ENV"] += ":" + k
    return argv, e


def macho_arm64e(path):
    """10.INIX-724: whether PATH is an arm64e Mach-O (thin, cpusubtype CPU_SUBTYPE_ARM64E, or a universal file whose arm64 slices are all
    arm64e). On the Mac launchd_sim spawns none of them: `simctl spawn` of an arm64e simulator or iOS executable fails with
    SimXPCErrorDomain code 111 (scripts/signing/vm_arm64e_pac.sh, docs/research/artifacts/inix-724), while arm64 runs."""
    import struct
    try: h = open(path, "rb").read(4096)
    except OSError: return False
    if len(h) < 12: return False
    if struct.unpack_from("<I", h)[0] == 0xfeedfacf:
        ct, st = struct.unpack_from("<II", h, 4); return ct == 0x0100000c and (st & 0xffffff) == 2
    if struct.unpack_from(">I", h)[0] == 0xcafebabe:
        sl = [struct.unpack_from(">II", h, 8 + 20 * i) for i in range(min(struct.unpack_from(">I", h, 4)[0], 64)) if 8 + 20 * i + 8 <= len(h)]
        a = [st & 0xffffff for ct, st in sl if ct == 0x0100000c]; return bool(a) and all(x == 2 for x in a)
    return False


def cmd_spawn(args):
    while args and args[0].startswith("-"):  # -w / -s / -a ARCH: accepted, nothing to change here
        args = args[2:] if args[0] in ("-a", "--arch") else args[1:]
    if len(args) < 2: usage("spawn UDID|booted PROGRAM [ARGS...]")
    d = resolve(args[0])
    if d["state"] != BOOTED: fail("spawn-not-booted", udid=d["UDID"])
    prog = find_program(args[1], d)
    if prog is None: fail("spawn-missing", prog=args[1])
    if macho_arm64e(prog): fail("spawn-arm64e")
    n = state(d, "oneshot") or 0; set_state(d, "oneshot", n + 1)
    env = sim_env(d, {"XPC_SERVICE_NAME": "com.apple.xpc.launchd.oneshot.0x%08x.%s" % (0x10000000 + n, os.path.basename(prog))})
    if catalogue(d).get("spawnNotifyd"):
        return spawn_with_notifyd(d, prog, args[2:], env)
    argv, env = dx_command(d, prog, args[2:], env)
    return subprocess.run(argv, env=env, cwd=os.path.join(dev_dir(d["UDID"]), "data")).returncode


def xpc_index_text(root):
    """10.INIX-952: the XPC service bundles of the system frameworks of the runtime root ROOT, one line "NAME<TAB>DIR" each (DIR is the
    XPCServices directory as a Darwin path), in the order lshost searched them: Frameworks, then PrivateFrameworks, each by name. A name that
    two frameworks hold has two lines, and lshost tries them in order, as the search does when the first bundle has no executable.
    lshost (fixtures/lshost.c, LSHOST_XPC_INDEX) reads it, so a look-up of a name that has no bundle does not stat
    every framework of the runtime under dxrun (about 10000 calls, 170 ms, and the requester waits for the reply)."""
    lines = []
    for top in ("Frameworks", "PrivateFrameworks"):
        base = os.path.join(root, "System", "Library", top)
        try: fws = sorted(e for e in os.listdir(base) if e.endswith(".framework"))
        except OSError: continue
        for fw in fws:
            for sub in ("Versions/A/XPCServices", "XPCServices"):
                rel = "/System/Library/%s/%s/%s" % (top, fw, sub)
                try: names = sorted(e[:-4] for e in os.listdir(root + rel) if e.endswith(".xpc"))
                except OSError: continue
                lines += ["%s\t%s\n" % (n, rel) for n in names]
    return "".join(lines)


def xpc_index(d):
    """The index file of the runtime of device D, made on first use and kept in the device's log directory. The name holds the runtime's build,
    and the file is made again when the runtime's Info.plist is newer, so an installed runtime update never leaves a stale index. The write is
    to a file of this process and then a rename, so a second spawn never reads half a file."""
    rt = runtime(d)
    p = os.path.join(LOGS, d["UDID"], "xpc-index-%s.txt" % rt["buildversion"])
    try: fresh = os.path.getmtime(p) >= os.path.getmtime(os.path.join(rt["bundlePath"], "Contents", "Info.plist"))
    except OSError: fresh = False
    if not fresh:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = "%s.%d.tmp" % (p, os.getpid())
        with open(tmp, "w") as f: f.write(xpc_index_text(rt["runtimeRoot"]))
        os.replace(tmp, p)
    return p


def spawn_with_notifyd(d, prog, args, env):
    """10.INIX-926: a booted Mac device has launchd_sim and its notifyd, so a spawned process has a bootstrap port and libnotify answers
    (CoreData's `unable to check registration for posting store changed notification` is the failure without it, on stderr of pn-swiftdata).
    The catalogue key spawnNotifyd starts the program as the one client of lshost (the bootstrap stand-in) beside notifyhost (the notifyd
    stand-in), as sim-launch does (14.INIX-809 A2). lshost ends with the client and, with LSHOST_CLIENT_EXIT, with the client's exit code."""
    data = os.path.join(dev_dir(d["UDID"]), "data")
    nsdk = ["-D__TVOS_PROHIBITED=", "-D__TVOS_UNAVAILABLE=", "-D__WATCHOS_PROHIBITED=", "-D__WATCHOS_UNAVAILABLE="]
    host = fixture_bin("lshost", "lshost.c", nsdk)
    nh = fixture_bin("notifyhost", "notifyhost.c", nsdk)
    env.update({"LSHOST_XPC_FLAGS": "0x0", "LSHOST_QUIET": "1", "LSHOST_CLIENT_EXIT": "1",
                "LSHOST_LOG": os.path.join(LOGS, d["UDID"], "spawn-notifyd.log")})
    env.setdefault("LSHOST_SINK", "com.apple.diagnosticd")  # 10.INIX-952: stop repeated diagnosticd look-ups on each os_log call (as start_launchd)
    os.makedirs(os.path.join(LOGS, d["UDID"]), exist_ok=True)
    env["LSHOST_XPC_INDEX"] = xpc_index(d)  # 10.INIX-952: no framework scan for a look-up of a name that has no bundle
    words = ["XPC_SERVICE_NAME=com.apple.notifyd", "HOME=" + data, "CFFIXED_USER_HOME=" + data, "TMPDIR=" + data + "/tmp/", nh]
    names = ["com.apple.system.notification_center$"]
    # the runtime's own daemons the catalogue names (spawnDaemons): each is one more service group, from its launchd plist, as sim-launch does
    daemons = spawn_daemons(d)
    for label in daemons:
        pl = daemon_plist(label)
        a = list(pl.get("ProgramArguments") or [pl["Program"]]); a[0] = runtime()["runtimeRoot"] + (pl.get("Program") or a[0])
        # launchd gives a job the EnvironmentVariables of its plist (string values), as start_launchd does
        words += ["--", "XPC_SERVICE_NAME=" + label] + ["%s=%s" % kv for kv in sorted((pl.get("EnvironmentVariables") or {}).items()) if isinstance(kv[1], str)]
        words += ["HOME=" + data, "CFFIXED_USER_HOME=" + data, "TMPDIR=" + data + "/tmp/"] + a
        names += [n + "$" for n in sorted(pl.get("MachServices", {}))]
    env["LSHOST_SERVICES"] = str(1 + len(daemons)); env["LSHOST_NAMES"] = ",".join(names)
    # the clients wait for this service's check-in; a name that no started job serves would make them wait until the time limit
    after = os.environ.get("INIX_SPAWN_AFTER", catalogue(d).get("spawnAfter"))
    if after and after + "$" in names: env["LSHOST_AFTER_NAME"] = after
    words += ["--", prog] + list(args)
    argv, env = dx_command(d, host, words, env)
    env["DXRUN_LAUNCHD"] = host  # dxrun gives lshost's messages launchd's audit identity (fixtures/lshost.c, 10.INIX-670)
    return subprocess.run(argv, env=env, cwd=data).returncode


# ---- the launchd stand-in and the runtime's LaunchServices daemons (10.INIX-694) ----
# On the Mac, launchd_sim starts the runtime's daemons on demand; installd and containermanagerd make an app's containers at install and
# installd registers the app with lsd, the LaunchServices database server. An app asks lsd for its own record when it starts (WatchKit
# refuses to launch without it: "Unexpected app type 0"). Here a booted device also runs lshost (fixtures/lshost.c, built for the
# simulator) as its bootstrap server, in a bounded unit beside the broker. It starts these daemons from the runtime's own launchd plists
# (System/Library/LaunchDaemons: program, arguments, environment, Mach services), and later each launched app, so that all of them share
# its bootstrap port and look each other up by name as on the Mac. docs/research/inix-694-launchservices-registration.md.
LS_DAEMONS = ["com.apple.containermanagerd", "com.apple.mobile.installd", "com.apple.lsd"]


def launchd_enabled():
    """Opt-in (INIX_SIM_LAUNCHD=1, or launchServices in the catalogue): the runtime's lsd does not finish its first database under
    dxrun yet, and keeps a core busy while it tries (docs/research/inix-694-launchservices-registration.md)."""
    return os.environ.get("INIX_SIM_LAUNCHD") == "1" or bool(catalogue().get("launchServices"))


def sim_sdk():
    """The simulator SDK of this runtime's platform in the Darwin root (as wv674.sh builds its fixtures)."""
    pf = catalogue()["fixtureSdk"]
    return os.environ.get("INIX_SIM_SDK") or os.path.join(DXROOT, "Applications", "Xcode_27.app", "Contents", "Developer", "Platforms",
                                                           pf + ".platform", "Developer", "SDKs", pf + ".sdk")


def fixture_bin(name, src, extra=()):
    """A fixture built for this simulator platform with clang and lld (INIX_SIM_<NAME> names a prebuilt one)."""
    b = os.environ.get("INIX_SIM_" + name.upper())
    if b: return b
    out = os.path.join(HOME, ".inix", "bin", "%s-%s" % (name, catalogue()["platformDir"]))
    srcp = os.path.join(HERE, "fixtures", src)
    if not os.path.isfile(out) or os.path.getmtime(out) < os.path.getmtime(srcp):
        os.makedirs(os.path.dirname(out), exist_ok=True)
        subprocess.run(["timeout", "300", "clang", "--target=" + catalogue()["fixtureTriple"], "-isysroot", sim_sdk(), "-fuse-ld=lld", "-O1",
                        "-o", out + ".tmp", srcp] + list(extra), check=True)
        os.replace(out + ".tmp", out)
    return out


def daemon_plist(label):
    p = os.path.join(runtime()["runtimeRoot"], "System", "Library", "LaunchDaemons", label + ".plist")
    return plistlib.load(open(p, "rb"))


def spool_dir(d): return os.path.join(dev_dir(d["UDID"]), "launchd")


def spool_submit(d, argv, env, out):
    """Hands a program to the device's launchd stand-in; returns the request's name. The request format is lshost's (LSHOST_SPOOL)."""
    sp = spool_dir(d)
    env = dict(env, __CFPREFERENCES_AVOID_DAEMON="1")  # as dx_command gives a directly spawned program: no cfprefsd here
    n = state(d, "spool_n") or 0; set_state(d, "spool_n", n + 1)
    name = "%04d" % n
    body = b"".join(a.encode() + b"\0" for a in argv) + b"\0" + b"".join(("%s=%s" % kv).encode() + b"\0" for kv in sorted(env.items())) + b"\0"
    body += (out or "").encode() + b"\0"
    with open(os.path.join(sp, name + ".tmp"), "wb") as f: f.write(body)
    os.replace(os.path.join(sp, name + ".tmp"), os.path.join(sp, name + ".req"))
    return name


def spool_read(d, name, ext):
    try: return int(open(os.path.join(spool_dir(d), "%s.%s" % (name, ext))).read())
    except (OSError, ValueError): return None


def spool_wait(d, name, ext, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        v = spool_read(d, name, ext)
        if v is not None: return v
        time.sleep(0.1)
    return None


def start_launchd(d):
    """Starts lshost for device D in a unit bounded like the broker, then the LaunchServices daemons through it."""
    sp = spool_dir(d)
    shutil.rmtree(sp, ignore_errors=True); os.makedirs(sp)
    set_state(d, "spool_n", 0)
    host = fixture_bin("lshost", "lshost.c")
    names = []
    for label in LS_DAEMONS: names += [m + "$" for m in sorted(daemon_plist(label).get("MachServices", {}))]
    env = sim_env(d, {"LSHOST_SPOOL": sp, "LSHOST_NAMES": ",".join(names), "LSHOST_QUIET": "1",
                      # libtrace looks com.apple.diagnosticd up again for each log message while the name is unknown: a sink ends that
                      "LSHOST_SINK": "com.apple.diagnosticd",
                      # XPC_CONTROL_USER_SESSIONS_INFO: lsd asks it first and goes on after an empty answer (no user sessions)
                      "LSHOST_ROUTINE_ERR": "0x388=0", "XPC_SERVICE_NAME": "com.apple.xpc.launchd.domain.system"})
    argv, env = dx_command(d, host, [], env)
    env["DXRUN_LAUNCHD"] = host  # dxrun gives this process launchd's audit identity (pid 1, root): libxpc accepts only such replies
    # the unit form of dx_command's scope: the same inner command, bounded by the device's life
    inner = argv[argv.index(shutil.which("timeout") or "timeout") + 4:]
    log = os.path.join(LOGS, d["UDID"], "launchd.log")
    cmd = ["systemd-run", "--user", "-q", "--unit", unit(d) + "-launchd", "-p", "RuntimeMaxSec=%d" % BOOT_SECONDS, "-p", "IOWeight=10",
           "-p", "CPUWeight=20", "-p", "StandardOutput=append:" + log, "-p", "StandardError=append:" + log]
    cmd += ["--setenv=%s=%s" % kv for kv in sorted(env.items())]
    subprocess.run(["systemctl", "--user", "reset-failed", unit(d) + "-launchd"], stderr=subprocess.DEVNULL)
    subprocess.run(cmd + inner, check=True)
    set_state(d, "launchd", True)
    for label in LS_DAEMONS:
        pl = daemon_plist(label)
        prog = pl.get("ProgramArguments") or [pl["Program"]]
        exe = runtime()["runtimeRoot"] + (pl.get("Program") or prog[0])
        denv = sim_env(d, dict(pl.get("EnvironmentVariables") or {}, XPC_SERVICE_NAME=label))
        spool_submit(d, [exe] + prog[1:], denv, os.path.join(LOGS, d["UDID"], label + ".log"))


# ---- install / apps ----

def apps(d): return state(d, "apps") or {}


# installd asks only these extension points for a display name, in this order of priority (oracle 41586968148: of six extensions, it
# reported Share, then NotificationContent, then went on to the platform check; intents, App Intents, widget and notification-service
# extensions passed without one). Between the two, the Mac checks in its directory order, which put Share first.
NAMED_POINTS = ["com.apple.share-services", "com.apple.usernotifications.content-extension"]


def staging_dir(d):
    caches = os.path.join(dev_dir(d["UDID"]), "data", "Library", "Caches", "com.apple.mobile.installd.staging")
    os.makedirs(caches, exist_ok=True)
    staging = tempfile.mkdtemp(prefix="temp.", dir=caches); os.rmdir(staging)
    return staging


def app_name(src, info):
    return info.get("CFBundleDisplayName") or info.get("CFBundleName") or os.path.basename(src)[:-4]


def check_appexes(d, src, info):
    """installd's check that app extensions of the extension points in NAMED_POINTS have a display name (oracle: install-device-build)."""
    pl = os.path.join(src, "PlugIns")
    if not os.path.isdir(pl): return
    found = []
    for x in os.listdir(pl):
        p = os.path.join(pl, x, "Info.plist")
        if not x.endswith(".appex") or not os.path.isfile(p): continue
        xi = plistlib.load(open(p, "rb"))
        point = (xi.get("NSExtension") or {}).get("NSExtensionPointIdentifier")
        if point in NAMED_POINTS and not (isinstance(xi.get("CFBundleDisplayName"), str) and xi["CFBundleDisplayName"]):
            found.append((NAMED_POINTS.index(point), x, xi))
    if found:
        _, x, xi = min(found, key=lambda f: (f[0], f[1]))
        fail("install-appex-name", name=app_name(src, info), staging=staging_dir(d),
             appex=os.path.basename(src) + "/PlugIns/" + x, appexid=xi.get("CFBundleIdentifier", ""))


PLATFORMS = {1: "macOS", 2: "iOS", 3: "tvOS", 4: "watchOS", 6: "macCatalyst", 7: "iOS-simulator", 8: "tvOS-simulator",
             9: "watchOS-simulator", 11: "visionOS", 12: "visionOS-simulator"}
CPUS = {(0x0100000c, 0): "arm64", (0x0100000c, 2): "arm64e", (0x01000007, 3): "x86_64"}


def slices(path):
    """[(platform name, cpu name)] of a Mach-O or fat file, from its header and LC_BUILD_VERSION load commands."""
    import struct
    try: b = open(path, "rb").read()
    except OSError: return []
    out = []
    def thin(o):
        if b[o:o + 4] != b"\xcf\xfa\xed\xfe": return
        ct, cs, _, ncmds = struct.unpack_from("<iiII", b, o + 4)
        cpu = CPUS.get((ct & 0xffffffff, cs & 0xffffff), "cpu%d" % ct)
        q, plat = o + 32, None
        for _ in range(ncmds):
            cmd, size = struct.unpack_from("<II", b, q)
            if cmd == 0x32: plat = PLATFORMS.get(struct.unpack_from("<I", b, q + 8)[0], "?")
            q += size
        out.append((plat or "iOS", cpu))
    if b[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        n = struct.unpack_from(">I", b, 4)[0]; wide = b[3] == 0xbf
        for i in range(n):
            off = struct.unpack_from(">Q" if wide else ">I", b, 8 + i * (32 if wide else 20) + 8)[0]
            thin(off)
    else: thin(0)
    return out


def check_platform(d, src, info):
    """installd's check that the executable can run on the simulator (oracle 41586968148, try 3)."""
    exe = info.get("CFBundleExecutable")
    if not exe: return
    sl = slices(os.path.join(src, exe))
    want = catalogue(d).get("simPlatform", "iOS-simulator")
    if not sl or any(p == want for p, _ in sl): return
    plats = sorted({p for p, _ in sl}); cpus = sorted({c for _, c in sl})
    staging = staging_dir(d)
    fail("install-platform", name=app_name(src, info), exe="%s/extracted/%s/%s" % (staging, os.path.basename(src), exe),
         have=", ".join(plats + cpus))


def cmd_install(args):
    if len(args) < 2: usage("install UDID APP")
    d = booted(resolve(args[0]))
    for src in args[1:]:
        if not os.path.lexists(src): fail("install-missing", path=src)
        src = os.path.abspath(src.rstrip("/"))
        info = plistlib.load(open(os.path.join(src, "Info.plist"), "rb"))
        check_appexes(d, src, info)
        check_platform(d, src, info)
        bid = info.get("CFBundleIdentifier")
        a = apps(d)
        old = a.get(bid)
        bundle_uuid = str(uuid.uuid4()).upper()
        data_uuid = old["data"] if old else str(uuid.uuid4()).upper()
        cont = os.path.join(dev_dir(d["UDID"]), "data", "Containers")
        os.makedirs(os.path.join(cont, "Temp", "Bundle", "Application"), exist_ok=True)
        bdir = os.path.join(cont, "Bundle", "Application", bundle_uuid)
        os.makedirs(bdir)
        shutil.copytree(src, os.path.join(bdir, os.path.basename(src)), symlinks=True)
        ddir = os.path.join(cont, "Data", "Application", data_uuid)
        for p in ("Documents", "Library/Caches", "Library/Preferences", "SystemData", "tmp"): os.makedirs(os.path.join(ddir, p), exist_ok=True)
        if old: shutil.rmtree(os.path.join(cont, "Bundle", "Application", old["bundle"]), ignore_errors=True)
        a[bid] = {"bundle": bundle_uuid, "data": data_uuid, "name": os.path.basename(src)}
        set_state(d, "apps", a)
        if state(d, "launchd"): ls_register(d, os.path.join(bdir, os.path.basename(src)))
    return 0


def ls_register(d, app):
    """Tells the device's lsd about an installed app, as installd does on the Mac (10.INIX-694): fixtures/lsregister.m, started by the
    launchd stand-in. Its output goes to the device's log; the install itself has succeeded either way, as the copy above has."""
    exe = fixture_bin("lsregister", "lsregister.m", ["-fobjc-arc", "-framework", "Foundation"])
    n = spool_submit(d, [exe, "register", app], sim_env(d, {"XPC_SERVICE_NAME": "com.apple.xpc.launchd.oneshot.lsregister"}),
                     os.path.join(LOGS, d["UDID"], "lsregister.log"))
    spool_wait(d, n, "exit", SPAWN_SECONDS)


def app_paths(d, bid):
    a = apps(d).get(bid)
    if not a: return None
    cont = os.path.join(dev_dir(d["UDID"]), "data", "Containers")
    return {"app": os.path.join(cont, "Bundle", "Application", a["bundle"], a["name"]),
            "data": os.path.join(cont, "Data", "Application", a["data"]), "bundle": os.path.join(cont, "Bundle", "Application", a["bundle"])}


def cmd_get_app_container(args):
    if len(args) < 2: usage("get_app_container UDID BUNDLE_ID [app|data|groups]")
    d = booted(resolve(args[0]))
    kind = args[2] if len(args) > 2 else "app"
    p = app_paths(d, args[1])
    if p is None: fail("container-missing")
    if kind == "groups": return 0  # no app groups: the Mac prints nothing (oracle: container-groups)
    if kind not in ("app", "data"): usage("get_app_container UDID BUNDLE_ID [app|data|groups]")
    print(p[kind])
    return 0


def app_record(d, bid):
    p = app_paths(d, bid)
    info = plistlib.load(open(os.path.join(p["app"], "Info.plist"), "rb"))
    r = {"ApplicationType": "User", "Bundle": "file://" + p["app"] + "/", "BundleContainer": "file://" + p["bundle"] + "/",
         "CFBundleDisplayName": info.get("CFBundleDisplayName", info.get("CFBundleName", "")), "CFBundleExecutable": info.get("CFBundleExecutable"),
         "CFBundleIdentifier": bid, "CFBundleName": info.get("CFBundleName", "")}
    for k in ("CFBundleShortVersionString", "CFBundleVersion"):
        if k in info: r[k] = info[k]
    r.update({"DataContainer": "file://" + p["data"] + "/", "GroupContainers": {}, "IsAppClip": "0", "IsDeveloperApp": "1",
              "IsFirstParty": "0", "IsHidden": "0", "IsRemovable": "1", "Path": p["app"], "SBAppTags": []})
    return r


def cmd_listapps(args):
    if not args: usage("listapps UDID")
    d = booted(resolve(args[0]))
    out = {bid: app_record(d, bid) for bid in sorted(apps(d))}
    sys.stdout.write(plistlib.dumps(out).decode())
    return 0


def alive(pid):
    try:
        os.kill(pid, 0)
        return open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def lshost(d=None):
    """10.INIX-699: the bootstrap stand-in (fixtures/lshost.c) built for the runtime's platform: LSHOST names a prebuilt one; else it
    is built once with clang for the catalogue's simTarget against the simulator SDK (INIX_SIM_SDK, or the Xcode in DXROOT)."""
    b = os.environ.get("LSHOST")
    if b: return b
    cat = catalogue(d)
    b = os.path.join(HOME, ".inix", "bin", "lshost-" + cat.get("platformDir", "iphoneos"))
    src = os.path.join(HERE, "fixtures", "lshost.c")
    if os.path.isfile(b) and os.path.getmtime(b) >= os.path.getmtime(src): return b
    sdk = os.environ.get("INIX_SIM_SDK") or os.path.join(DXROOT, "Applications", "Xcode_27.app", "Contents", "Developer", "Platforms",
                                                         cat["sdk"] + ".platform", "Developer", "SDKs", cat["sdk"] + ".sdk")
    os.makedirs(os.path.dirname(b), exist_ok=True)
    # the simulator SDK marks mach_msg and task_set_special_port unavailable on tvOS and watchOS; the simulator's libSystem has them
    subprocess.run(["timeout", "300", "clang", "--target=" + cat["simTarget"], "-isysroot", sdk, "-fuse-ld=lld", "-O1",
                    "-D__TVOS_PROHIBITED=", "-D__TVOS_UNAVAILABLE=", "-D__WATCHOS_PROHIBITED=", "-D__WATCHOS_UNAVAILABLE=",
                    "-o", b + ".tmp", src], check=True)
    os.replace(b + ".tmp", b)
    return b


def launch_daemons(d):
    """10.INIX-699: the runtime launchd jobs the catalogue's launchDaemons names, each as lshost words (its environment, then its
    program and arguments), and the Mach service names they check in. Program and MachServices come from the job's plist in the
    runtime (System/Library/LaunchDaemons/<label>.plist), as launchd_sim would read them."""
    words, names = [], []
    root = runtime(d)["runtimeRoot"]; data = os.path.join(dev_dir(d["UDID"]), "data")
    for label in catalogue(d).get("launchDaemons", []):
        job = plistlib.load(open(os.path.join(root, "System", "Library", "LaunchDaemons", label + ".plist"), "rb"))
        argv = list(job.get("ProgramArguments") or [job["Program"]])
        argv[0] = root + argv[0]
        if words: words.append("--")
        words += ["XPC_SERVICE_NAME=" + label, "HOME=" + data, "CFFIXED_USER_HOME=" + data, "TMPDIR=" + data + "/tmp/"] + argv
        names += sorted(job.get("MachServices", {}))
    for label in catalogue(d).get("launchOnDemand", []):  # served, not started (coresim_catalogue_tvos.json, _launchDaemons)
        names += sorted(plistlib.load(open(os.path.join(root, "System", "Library", "LaunchDaemons", label + ".plist"), "rb")).get("MachServices", {}))
    return words, names


def cmd_launch(args):
    console = terminate_running = False
    while args and args[0].startswith("-"):
        if args[0] in ("--console-pty", "--console") or args[0].startswith("--std"): console = True
        elif args[0] == "--terminate-running-process": terminate_running = True
        args = args[1:]
    if len(args) < 2: usage("launch [--console-pty] UDID BUNDLE_ID [ARGS...]")
    d = booted(resolve(args[0]))
    bid = args[1]
    p = app_paths(d, bid)
    if p is None: fail("launch-missing", bid=bid)
    if bid in (state(d, "apps_running") or {}) and terminate_running: terminate(d, bid)
    info = plistlib.load(open(os.path.join(p["app"], "Info.plist"), "rb"))
    exe = os.path.join(p["app"], info["CFBundleExecutable"])
    env = sim_env(d, {"HOME": p["data"], "CFFIXED_USER_HOME": p["data"], "TMPDIR": os.path.join(p["data"], "tmp"),
                      "XPC_SERVICE_NAME": "UIKitApplication:%s[%04x][rb-legacy]" % (bid, random.getrandbits(16)),
                      "_DYLD_CLOSURE_HOME": p["data"]})
    if state(d, "launchd"): return launch_spool(d, bid, exe, args[2:], env, console)
    daemons, names = launch_daemons(d)
    if daemons:
        # 10.INIX-699: the app and the launchd jobs it needs (tvOS: backboardd) under one bootstrap stand-in that answers look-ups and
        # check-ins of the jobs' Mach services, as launchd_sim would; the app starts once launchAfter is checked in, and everything ends
        # with the app. CoreSimulator starts each job with XPC_FLAGS 0x0 (oracle 41581646533), which lshost keeps for its children.
        host = lshost(d)
        env.update({"LSHOST_NAMES": ",".join(n + "$" for n in names), "LSHOST_XPC_FLAGS": env.get("XPC_FLAGS", "0x0"), "LSHOST_QUIET": "1"})
        if catalogue(d).get("launchAfter"): env["LSHOST_AFTER_NAME"] = catalogue(d)["launchAfter"]
        # 10.INIX-770: with --console-pty only the app's output reaches the terminal (as on the Mac); lshost and its jobs log to the device
        if console: env["LSHOST_LOG"] = os.path.join(LOGS, d["UDID"], "launch-%s.log" % bid)
        argv, env = dx_command(d, host, daemons + ["--", exe] + list(args[2:]), env)
        env["DXRUN_LAUNCHD"] = host  # dxrun gives lshost's messages launchd's audit identity (fixtures/lshost.c, 10.INIX-670)
    else:
        argv, env = dx_command(d, exe, args[2:], env)
    if console:
        # the app's output, stdout and stderr together, then its pid (oracle: launch-console)
        t0 = time.monotonic()
        pr = subprocess.Popen(argv, env=env, cwd="/", start_new_session=True, stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        pr.wait()
        # 10.INIX-690: an app that exits before its launch has finished is a failed launch on watchOS even with --console-pty (Mac
        # oracle 41918693372: the lines, then code 3 and no pid); on iOS the Mac prints the pid and exits 0 (oracle 41581646533)
        if catalogue(d).get("consoleExitedFails") and time.monotonic() - t0 < LAUNCH_SETTLE: fail("launch-exited", bid=bid)
        print("%s: %d" % (bid, pr.pid), flush=True)
        return 0
    logpath = os.path.join(LOGS, d["UDID"], "launch-%s.log" % bid)
    log = open(logpath, "ab"); start = log.tell()
    pr = subprocess.Popen(argv, env=env, cwd="/", start_new_session=True, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    if daemons:
        # 10.INIX-699: the settle time counts from the app's own start, after its launchd jobs are up (lshost logs the spawn), bounded
        # by the process's time limit
        mark = ("lshost: spawned %s pid " % exe).encode()
        t_end = time.monotonic() + SPAWN_SECONDS
        while pr.poll() is None and time.monotonic() < t_end:
            with open(logpath, "rb") as f:
                f.seek(start)
                if mark in f.read(): break
            time.sleep(0.5)
        if pr.poll() is not None: fail("launch-exited", bid=bid)
    # FrontBoard reports an app that exits before it has finished launching; there is no FrontBoard here, so an app counts as launched
    # when it is still running after LAUNCH_SETTLE seconds
    try:
        pr.wait(LAUNCH_SETTLE)
        fail("launch-exited", bid=bid)
    except subprocess.TimeoutExpired:
        pass
    running = state(d, "apps_running") or {}
    running[bid] = {"pid": pr.pid, "pgid": pr.pid}
    set_state(d, "apps_running", running)
    print("%s: %d" % (bid, pr.pid))
    return 0


def launch_spool(d, bid, exe, args, env, console):
    """launch through the device's launchd stand-in (10.INIX-694), so that the app shares the daemons' bootstrap port: the same steps
    and output as the direct launch above."""
    out = os.path.join(LOGS, d["UDID"], "launch-%s.log" % bid)
    if console: open(out, "wb").close()
    t0 = time.monotonic()
    n = spool_submit(d, [exe] + list(args), env, out)
    end = time.monotonic() + 60
    pid = None
    while pid is None and time.monotonic() < end and spool_read(d, n, "exit") is None:
        pid = spool_read(d, n, "pid"); time.sleep(0.1)
    if pid is None: fail("launch-exited", bid=bid)  # not started (N.exit holds 0x7f00 | errno) or not within a minute
    if console:
        f = open(out, "rb")
        end = time.monotonic() + SPAWN_SECONDS
        while time.monotonic() < end:
            done = spool_read(d, n, "exit") is not None
            b = f.read()
            if b: sys.stdout.buffer.write(b); sys.stdout.flush()
            if done: break
            time.sleep(0.1)
        else:
            try: os.kill(pid, signal.SIGKILL)
            except OSError: pass
        if catalogue().get("consoleExitedFails") and time.monotonic() - t0 < LAUNCH_SETTLE: fail("launch-exited", bid=bid)
        print("%s: %d" % (bid, pid), flush=True)
        return 0
    if spool_wait(d, n, "exit", LAUNCH_SETTLE) is not None: fail("launch-exited", bid=bid)
    running = state(d, "apps_running") or {}
    running[bid] = {"pid": pid, "pgid": 0}
    set_state(d, "apps_running", running)
    print("%s: %d" % (bid, pid))
    return 0


def terminate(d, bid):
    running = state(d, "apps_running") or {}
    a = running.pop(bid, None)
    set_state(d, "apps_running", running)
    if not a or not alive(a["pid"]): return False
    try:
        if a.get("pgid"): os.killpg(a["pgid"], signal.SIGKILL)
        else: os.kill(a["pid"], signal.SIGKILL)  # a child of the launchd stand-in, which reaps it
    except OSError: return False
    return True


def cmd_terminate(args):
    if len(args) < 2: usage("terminate UDID BUNDLE_ID")
    d = booted(resolve(args[0]))
    if not terminate(d, args[1]): fail("terminate-nothing", bid=args[1])
    return 0


def cmd_uninstall(args):
    if len(args) < 2: usage("uninstall UDID BUNDLE_ID")
    d = booted(resolve(args[0]))
    bid = args[1]
    p = app_paths(d, bid)
    if p is None: return 0  # the Mac succeeds quietly for an app that is not installed (oracle: uninstall-again)
    terminate(d, bid)
    shutil.rmtree(p["bundle"], ignore_errors=True)
    shutil.rmtree(p["data"], ignore_errors=True)
    a = apps(d); a.pop(bid, None); set_state(d, "apps", a)
    return 0


def cmd_io(args):
    """Capture a live sim-launch device's screen. With --io-screenshots, use the bridge to hide the Dynamic Island during capture."""
    rest, opts = [], []
    args = iter(args)
    for arg in args:
        if arg == "--display" or arg.startswith("--display="):
            display = next(args, None) if arg == "--display" else arg.split("=", 1)[1]
            if display != "internal":
                message = "--display requires a value" if not display else f"unsupported display {display!r}, expected 'internal'"
                sys.stderr.write(f"simctl.py io: {message}\n")
                return 64
        elif arg.startswith("--"):
            opts.append(arg)
        else:
            rest.append(arg)
    if len(rest) != 3 or rest[1] != "screenshot": usage("io <device> screenshot [--type=png] [--mask=ignored] [--display=internal] <file|->")
    for o in opts:
        if o not in ("--type=png", "--mask=ignored"): sys.stderr.write("simctl.py io: only --type=png and --mask=ignored are supported (got %s)\n" % o); return 64
    if rest[2] != "-" and not rest[2].lower().endswith(".png") and "--type=png" not in opts: sys.stderr.write("simctl.py io: PNG only: give a .png path or --type=png\n"); return 64
    home = os.environ.get("SIM_LAUNCH_HOME") or (os.path.join(os.environ["INIX_HOME"], "sim-launch") if os.environ.get("INIX_HOME") else None)
    if not home: sys.stderr.write("simctl.py io: SIM_LAUNCH_HOME or INIX_HOME names where sim-launch keeps its devices\n"); return 64
    sys.path.insert(0, HERE)
    import iosnap
    udid = rest[0]
    if udid == "booted":
        live = []
        for n in sorted(os.listdir(home)) if os.path.isdir(home) else []:
            try: iosnap.device_state(home, n); live.append(n)
            except iosnap.SnapError: pass
        if len(live) != 1: sys.stderr.write("simctl.py io: `booted` needs exactly one live sim-launch device with framebuffer capture (found %d)\n" % len(live)); return 64
        udid = live[0]
    else:
        udid = udid.upper()
        if not UDID_RE.fullmatch(udid):
            fail("bad-device", arg=rest[0])
    output = rest[2]
    try:
        iosnap.screenshot(home, udid, None if output == "-" else os.path.abspath(output))
    except (iosnap.SnapError, OSError) as e:
        sys.stderr.write(f"simctl.py io: {e}\n")
        return 1
    if output != "-":
        if "--type=png" not in opts:
            sys.stderr.write("Detected file type 'png' from extension\n")
        sys.stderr.write(f"Wrote screenshot to: {output}\n")
    return 0


CMDS = {"list": cmd_list, "create": cmd_create, "delete": cmd_delete, "boot": cmd_boot, "shutdown": cmd_shutdown,
        "bootstatus": cmd_bootstatus, "spawn": cmd_spawn, "install": cmd_install, "get_app_container": cmd_get_app_container,
        "listapps": cmd_listapps, "launch": cmd_launch, "terminate": cmd_terminate, "uninstall": cmd_uninstall,
        "pair": cmd_pair, "unpair": cmd_unpair, "pair_activate": cmd_pair_activate, "io": cmd_io}


def self_test():
    """14.INIX-914: dx_command gives DXRUN_PIDSUSPEND=0 to a device that spawns runningboardd (INIX_SPAWN_DAEMONS or the catalogue's spawnDaemons);
    a value of the caller (the host's environment or the program's) wins. No device, no dxrun: the lookups are stubbed."""
    g = globals(); saved = {k: g[k] for k in ("broker_sock", "state", "catalogue")}
    old_env = dict(os.environ)
    rb, lsd, sb = "com.apple.runningboardd", "com.apple.lsd", "com.apple.SpringBoard"
    # (catalogue's spawnDaemons, INIX_SPAWN_DAEMONS or None, DXRUN_PIDSUSPEND of the host or None, of the program env or None, want in the dxrun environment)
    cases = [([rb], None, None, None, "0"), ([lsd, rb], None, None, None, "0"), ([lsd], None, None, None, None), ([], None, None, None, None),
             ([lsd], "%s,%s" % (lsd, rb), None, None, "0"), ([rb], lsd, None, None, None), ([rb], "", None, None, None),
             ([rb], None, "1", None, "1"), ([rb], None, "0", None, "0"), ([rb], None, None, "1", "1"), ([lsd], None, "1", None, "1"),
             ([sb, rb], None, None, None, None), ([rb, sb, lsd], None, None, None, None), ([lsd], "%s,%s" % (rb, sb), None, None, None),
             ([rb], "%s,%s" % (rb, sb), None, None, None), ([sb], None, None, None, None), ([sb, rb], None, "0", None, "0")]
    bad = []
    try:
        g["broker_sock"] = lambda d: "/nonexistent/broker"; g["state"] = lambda d, k: None
        for cat, spawn, host_v, env_v, want in cases:
            for k in [k for k in os.environ if k.startswith("DXRUN_") or k == "INIX_SPAWN_DAEMONS"]: del os.environ[k]
            if spawn is not None: os.environ["INIX_SPAWN_DAEMONS"] = spawn
            if host_v is not None: os.environ["DXRUN_PIDSUSPEND"] = host_v
            g["catalogue"] = lambda d=None, c=cat: {"spawnDaemons": c}
            env = {"DXRUN_PIDSUSPEND": env_v} if env_v is not None else {}
            _, e = dx_command({}, "/bin/true", [], env)
            if e.get("DXRUN_PIDSUSPEND") != want: bad.append("catalogue %s INIX_SPAWN_DAEMONS %r host %r env %r: %r, want %r" % (cat, spawn, host_v, env_v, e.get("DXRUN_PIDSUSPEND"), want))
    finally:
        g.update(saved); os.environ.clear(); os.environ.update(old_env)
    for b in bad: print("simctl self-test: FAIL pid_suspend " + b)
    print("simctl self-test: %s (%d pid_suspend defaults)" % ("FAIL" if bad else "ok", len(cases)))
    return 1 if bad else 0


def main(argv):
    if argv == ["--self-test"]: return self_test()
    if not argv or argv[0] not in CMDS:
        sys.stderr.write("simctl.py: supported subcommands: %s\n" % " ".join(sorted(CMDS)))
        return 64
    os.makedirs(DEVICES, exist_ok=True)
    return CMDS[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
