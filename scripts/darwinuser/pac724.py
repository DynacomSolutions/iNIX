#!/usr/bin/env python3
"""10.INIX-724: the whole 7.INIX-206/429 Mac job (scripts/signing/vm_arm64e_pac.sh, formerly codesign-verify-inix-206.yml) on Linux, against the Mac.

`run` runs vm_arm64e_pac.sh itself with bash on Linux. Every Apple tool it calls is Apple's own binary from the Xcode 27 tart image,
run under dxrun through a shim on PATH: xcrun (ld, clang, swiftc, otool, objdump, dyld_info, vtool, lipo, lldb, simctl), codesign,
arch and lldb. The script's run() hands each Mach-O it is given to INIX_EXEC, which runs it under dxrun. A process that dies of a
signal gets a crash report in $HOME/Library/Logs/DiagnosticReports, written by `reportcrash` from dxrun's crash record (ReportCrash's
part on the Mac); the script's own Python then reads it as on the Mac. `xcrun simctl` is scripts/darwinuser/simctl.py (10.INIX-663).

  python3 -I scripts/darwinuser/pac724.py extract RUNLOG OUT   # `gh run view --log` of the Mac job -> OUT (normalised)
  python3 -I scripts/darwinuser/pac724.py run OUT              # the job on Linux (DXTRAP, DXRUN, DXROOT, QEMU, INIX_SIMRUNTIMES) -> OUT/dx-206.txt
  python3 -I scripts/darwinuser/pac724.py compare DX MAC       # offline: every call's rc and output lines, per section; exit 1 on a DIFF
  python3 -I scripts/darwinuser/pac724.py selftest             # offline: the committed transcripts and broken copies
  python3 -I scripts/darwinuser/pac724.py listing-runtime ASSET_INFO PLATFORM OUT   # a list-only .simruntime from a MobileAsset Info.plist
  python3 -I scripts/darwinuser/pac724.py shim NAME ARGS...    # internal: what the PATH shims call

Normalised on both sides (`norm`): the job's mktemp directory ($TMP), the checkout prefix, the Xcode path ($XCODE.app), $HOME, the
timestamp and pid:tid of NSLog lines, the date, owner and block count of `ls -l` lines, simulator UDIDs, and in crash reports the
pid, the report file's timestamp, the absolute pc (the shared region and the executable slide differ per boot and per launch) and the
value of a pointer that failed authentication (the Mac's PAC bits come from per-process keys; two Mac runs differ there too). bash's
own line for a process that died of a signal ("line 8: PID Bus error: 10") is dropped from the Mac side only after its signal is
checked against the call's rc. Nothing else is masked.

Not compared (cells decided at 10.INIX-682, see docs/research/inix-724-retire-206.md): the host probes (nvram, sysctl, csrutil,
sudo, the unified log through sudo, sw_vers, uname, DevToolsSecurity). Compared by their own lanes: the "INIX-703" section
(pac703.py) and the "INIX-705 lldb" section (lldb705.py).

Black-box: Apple's tools and the images run unchanged; their outputs are compared as text. Crash reports are made from the crash record
dxrun writes (registers, syndrome, frame-pointer chain) and the images' symbol tables (nlist); nothing is disassembled."""
import datetime, json, os, plistlib, re, shutil, struct, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
EVIDENCE = os.path.join(REPO, "docs", "research", "artifacts", "inix-724")
SCRIPT = "scripts/signing/vm_arm64e_pac.sh"
ARGS = ["docs/research/artifacts/inix-206", "docs/research/artifacts/inix-429"]
XC = "/Applications/Xcode_27.app"
DEV = XC + "/Contents/Developer"
TC = DEV + "/Toolchains/XcodeDefault.xctoolchain/usr/bin"
SDKS = {"macosx": "MacOSX", "iphoneos": "iPhoneOS", "iphonesimulator": "iPhoneSimulator", "appletvos": "AppleTVOS", "xros": "XROS",
        "watchos": "WatchOS", "appletvsimulator": "AppleTVSimulator", "watchsimulator": "WatchSimulator", "xrsimulator": "XRSimulator"}
CPU = "neoverse-n2,pauth-impdef=on,pauth-fpac-combined=off"   # FEAT_FPAC without FEAT_FPACCOMBINE, as the Mac's CPU (qemu patch 0002)
HOSTPROBES = ("nvram", "sysctl", "csrutil", "sudo", "DevToolsSecurity")
SIGNAMES = {4: ("SIGILL", "Illegal instruction: 4"), 5: ("SIGTRAP", "Trace/BPT trap: 5"), 6: ("SIGABRT", "Abort trap: 6"),
            8: ("SIGFPE", "Floating point exception: 8"), 9: ("SIGKILL", "Killed: 9"), 10: ("SIGBUS", "Bus error: 10"),
            11: ("SIGSEGV", "Segmentation fault: 11")}

# ---------------------------------------------------------------- normalisation
XCODE = re.compile(r"/(?:Applications|Volumes/Xcode)/Xcode[^/]*\.app")
CHECKOUT = re.compile(r"/Users/[^/\s]+/(?:[^/\s]+/)*?_work/iNIX/iNIX/")
MACTMP = re.compile(r"(?:/private)?/var/folders/[^/\s]+/[^/\s]+/T/tmp\.\w+")
DXTMP = re.compile(r"/\S*?/pac724-[\w]+/tmp/tmp\.\w+")
DXHOME = re.compile(r"/\S*?/pac724-[\w]+/home")
PREFIX = re.compile(r"^[^\t]*\t[^\t]*\t\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?(.*)$")
NSLOG = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} (\S+)\[\d+:[0-9a-f]+\] ")
LSL = re.compile(r"^([-dlrwxs@+.]{10,11}) +\d+ +\S+ +\S+ +(\d+) +\w{3} +\d+ +[\d:]+ (.*)$")
UUIDRE = re.compile(r"\b[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}\b")
IPSNAME = re.compile(r"-\d{4}-\d\d-\d\d-\d{6}(?:\.\d+)?\.ips\b")
# lines of the Linux host's bounding tools around a program that died of a signal: qemu-user's report and coreutils timeout(1)'s (run.sh)
HOSTLINE = re.compile(r"^(?:qemu: uncaught target signal \d+ \(.*\)(?: - core dumped)?|timeout: the monitored command dumped core)$")
SHELLSIG = re.compile(r"^\S*vm_arm64e_pac\.sh: line \d+: +\d+ (.+?) +\"\$@\" 2>&1$")


def norm(l):
    l = CHECKOUT.sub("", l).replace(REPO + "/", "")
    l = MACTMP.sub("$TMP", l).replace("/private$TMP", "$TMP"); l = DXTMP.sub("$TMP", l)
    l = re.sub(r"/Users/[^/\s]+/", "$HOME/", DXHOME.sub("$HOME", l))
    l = XCODE.sub("$XCODE.app", l)
    l = NSLOG.sub(r"$TS \1[$PID] ", l)
    m = LSL.match(l)
    if m: l = "%s %s %s" % (m[1].rstrip("@"), m[2] if not m[3].endswith(".ips") else "$SIZE", m[3])
    if re.fullmatch(r"total \d+", l): l = "total $BLOCKS"
    l = UUIDRE.sub("$UDID", l); l = IPSNAME.sub("-$DATE.ips", l)
    l = re.sub(r"^(=====INIX-206-BIN \S+) +(\d+=====)$", r"\1 \2", l)   # BSD wc -c pads the byte count with spaces, GNU wc does not
    # crash report lines (the job's own Python prints them from the .ips)
    l = re.sub(r"'byPid': \d+", "'byPid': $PID", l)
    l = re.sub(r"pc \{'value': \d+, 'matchesCrashFrame': 1\}", "pc {'value': $PC, 'matchesCrashFrame': 1}", l)
    if "KERN_INVALID_ADDRESS at" in l and "possible pointer authentication failure" in l:
        l = re.sub(r"0x0000000000000001, 0x[0-9a-f]{16}", "0x0000000000000001, $PACPTR", l)
        l = re.sub(r"'rawCodes': \[1, \d+\]", "'rawCodes': [1, $PACPTR]", l)
        l = re.sub(r"KERN_INVALID_ADDRESS at 0x[0-9a-f]{16} -> 0x[0-9a-f]{16}", "KERN_INVALID_ADDRESS at $PACPTR -> $ADDR", l)
    if l.startswith("esr {") and "far {'value': " in l and "Translation fault" in l: l = re.sub(r"far \{'value': \d+\}", "far {'value': $PACPTR}", l)
    l = re.sub(r"^   None 0x[0-9a-f]+ None$", "   None $ADDR None", l)
    # frames in dyld: the root's /usr/lib/dyld is macOS 26.6.2 (25G83), the Mac runner's 26.5 (25F71), so offsets in it differ while the
    # function is the same; the symbol is kept and compared. Frames in the shared cache (libobjc, libdispatch, ...) keep their offsets.
    l = re.sub(r"^   dyld 0x[0-9a-f]+ ", "   dyld $DYLDOFF ", l)
    return l


def extract(log, out):
    body = []
    for l in open(log, errors="replace").read().splitlines():
        m = PREFIX.match(l); body.append(m[1] if m else l)
    txt = "\n".join(body)
    i = txt.find("\n=====INIX-206-RESULTS-BEGIN=====\n"); j = txt.find("\n=====INIX-206-RESULTS-END=====", i + 1)
    if i < 0 or j < i: sys.exit("no INIX-206 results in " + log)
    lines = [norm(l) for l in txt[i + 34:j].splitlines()]
    open(out, "w").write("\n".join(lines) + "\n"); print(out)


# ---------------------------------------------------------------- shims (run on Linux, inside `run`)
def env_root(): return os.environ["DXROOT"]


def sdk_path(name):
    p = SDKS.get(name)
    if not p: sys.stderr.write("xcrun: error: SDK \"%s\" cannot be located\n" % name); sys.exit(1)
    return "%s/Platforms/%s.platform/Developer/SDKs/%s%s.sdk" % (DEV, p, p, sdk_version(name))


def sdk_version(name):
    p = SDKS[name]
    j = json.load(open(env_root() + "%s/Platforms/%s.platform/Developer/SDKs/%s.sdk/SDKSettings.json" % (DEV, p, p)))
    return j["Version"]


def find_tool(t):
    for d in (TC, DEV + "/usr/bin", "/usr/bin"):
        if os.path.lexists(env_root() + d + "/" + t): return d + "/" + t
    return None


def dx(argv, secs=900, extra=None):
    """One Darwin program under dxrun (scripts/darwinuser/run.sh); stdio passes through. A death by signal gets a crash report."""
    env = dict(os.environ); env.update(extra or {})
    diag = os.environ["PAC724_DIAG"]; n = len(os.listdir(diag))
    env["DXRUN_LOG"] = os.path.join(diag, "c%05d.%%p.log" % n)
    sys.stdout.flush()
    p = subprocess.run(["sh", os.path.join(HERE, "run.sh"), str(secs), *argv], env=env)
    rc = p.returncode if p.returncode >= 0 else 128 - p.returncode
    if 128 < rc < 160 and rc != 137:
        logs = sorted(os.path.join(diag, f) for f in os.listdir(diag) if f.startswith("c%05d." % n))
        for lg in logs:
            if "dxrun: crash record:" in open(lg, errors="replace").read(): reportcrash(lg)
    return rc


def shim(name, a):
    if name in HOSTPROBES:
        sys.stderr.write("pac724: %s: a property of the Mac VM, not run on Linux (10.INIX-682)\n" % name)
        return 1 if name == "sudo" else 0
    if name == "xcodebuild" and a == ["-version"]:
        v = plistlib.load(open(env_root() + XC + "/Contents/version.plist", "rb"))
        print("Xcode %s\nBuild version %s" % (v["CFBundleShortVersionString"], v["ProductBuildVersion"])); return 0
    if name == "sw_vers":
        v = plistlib.load(open(env_root() + "/System/Library/CoreServices/SystemVersion.plist", "rb"))
        print("ProductName:\t\t%s\nProductVersion:\t\t%s\nBuildVersion:\t\t%s" % (v["ProductName"], v["ProductVersion"], v["ProductBuildVersion"])); return 0
    if name == "dxexec": return dx(a, 120)
    if name == "codesign": return dx(["/usr/bin/codesign", *a], 300)
    if name == "arch": return dx(["/usr/bin/arch", *a], 120)
    if name == "lldb": return dx([DEV + "/usr/bin/lldb", *a], 300, {"DXRUN_TASKPORTS": "1"})
    if name == "xcrun":
        sdk = None
        while a and a[0].startswith("-"):
            o = a.pop(0)
            if o in ("--sdk", "-sdk"): sdk = a.pop(0)
            elif o == "--show-sdk-path": print(sdk_path(sdk or "macosx")); return 0
            elif o == "--show-sdk-version": print(sdk_version(sdk or "macosx")); return 0
            elif o in ("--find", "-f"):
                t = find_tool(a[0])
                if not t: sys.stderr.write("xcrun: error: unable to find utility \"%s\", not a developer tool or in PATH\n" % a[0]); return 1
                print(t); return 0
            else: sys.stderr.write("pac724: xcrun option %s not handled\n" % o); return 64
        if a[0] == "simctl":
            sys.stdout.flush()
            return subprocess.run([sys.executable, "-I", os.path.join(HERE, "simctl.py"), *a[1:]]).returncode
        t = find_tool(a[0])
        if not t: sys.stderr.write("xcrun: error: unable to find utility \"%s\", not a developer tool or in PATH\n" % a[0]); return 72
        extra = {"SDKROOT": sdk_path(sdk or "macosx"), "DEVELOPER_DIR": DEV}
        if a[0] == "lldb": extra["DXRUN_TASKPORTS"] = "1"
        return dx([t, *a[1:]], 1800 if a[0] in ("swiftc", "clang") else 900, extra)
    sys.stderr.write("pac724: no shim %s\n" % name); return 127


# ---------------------------------------------------------------- ReportCrash's part
class Image:
    """One Mach-O image at a load address: its __TEXT range and its defined symbols (nlist), read from the file."""
    def __init__(s, path, load, name=None):
        s.path, s.load, s.name = path, load, name or os.path.basename(path); s.syms = []
        b = open(path, "rb").read(); off = 0
        if struct.unpack_from(">I", b)[0] in (0xcafebabe, 0xcafebabf):
            nf = struct.unpack_from(">I", b, 4)[0]
            for i in range(nf):
                ct, st, o = struct.unpack_from(">III", b, 8 + 20 * i)
                if ct == 0x0100000c and (st & 0xff) == 2: off = o
        ncmds, = struct.unpack_from("<I", b, off + 16); o = off + 32; text = None; le = None; st = None
        for _ in range(ncmds):
            cmd, sz = struct.unpack_from("<II", b, o)
            if cmd == 0x19:
                seg = b[o + 8:o + 24].rstrip(b"\0"); va, vs, fo = struct.unpack_from("<QQQ", b, o + 24)
                if seg == b"__TEXT": text = (va, vs)
                if seg == b"__LINKEDIT": le = (va, fo)
            if cmd == 0x2: st = struct.unpack_from("<IIII", b, o + 8)
            o += sz
        s.slide = load - text[0]; s.lo, s.hi = load, load + text[1]
        if st:
            symoff, nsyms, stroff, strsize = st
            for i in range(nsyms):
                strx, typ, sect, desc, val = struct.unpack_from("<IBBHQ", b, off + symoff + 16 * i)
                if typ & 0xe0 or (typ & 0x0e) != 0x0e or not val: continue
                e = b.index(b"\0", off + stroff + strx); s.syms.append((val + s.slide, b[off + stroff + strx:e].decode(errors="replace")))
        s.syms.sort()


def demangle(names):
    names = list(names)
    if not names: return {}
    p = subprocess.run(["llvm-cxxfilt", "-_"], input="\n".join(names) + "\n", capture_output=True, text=True)
    out = p.stdout.splitlines() if p.returncode == 0 else names
    res = {}
    for raw, d in zip(names, out):
        if d == raw: d = raw[1:] if raw.startswith("_") else raw
        res[raw] = d
    return res


def reportcrash(log):
    """Write the .ips report of the process whose dxrun log holds a crash record. Format: what the Mac's reports hold for the fields the
    job reads (exception, termination, faultingThread, threads[].frames, threadState, usedImages), from XNU's exception mapping
    (bsd/uxkern/ux_exception.c, osfmk/arm64/sleh.c) and the Mac reports of this job."""
    t = open(log, errors="replace").read()
    m = re.search(r"dxrun: crash record: signal (\d+) esr 0x([0-9a-f]+) far 0x([0-9a-f]+) pc 0x([0-9a-f]+) lr 0x([0-9a-f]+) fp 0x([0-9a-f]+) "
                  r"insn 0x([0-9a-f]+) exe 0x([0-9a-f]+) dyld 0x([0-9a-f]+) path (.*)", t)
    sig, esr, far, pc, lr, fp, insn, exe, dyl = (int(m[1]),) + tuple(int(m[i], 16) for i in range(2, 10)); path = m[10]
    bt = [int(x, 16) for x in re.findall(r"^  #(?!0 |1 )\d+ +0x([0-9a-f]+)$", t[m.end():], flags=re.M)]
    pidm = re.search(r"\.(\d+)\.log$", log); pid = int(pidm[1]) if pidm else 0
    root = env_root(); imgs = []
    hp = path if os.path.exists(path) else root + path
    try: imgs.append(Image(hp, exe, os.path.basename(path)))
    except Exception: pass
    if dyl: imgs.append(Image(root + "/usr/lib/dyld", dyl, "dyld"))
    sys.path.insert(0, HERE); import simsym
    cache = simsym.Cache(root + "/System/Library/dyld/dyld_shared_cache_arm64e")
    used = []; frames = []; raw = {}

    def where(a):
        for im in imgs:
            if im.lo <= a < im.hi: return im.name, im.lo, im.syms
        i = simsym.bisect.bisect_right(cache.starts, a) - 1
        if i >= 0 and a < cache.images[i][1]:
            base, _, n = cache.images[i]; return n.rsplit("/", 1)[-1], base, [(v, x) for v, x in cache.symbols(base)]
        return None

    for a in [pc] + bt[:40]:
        w = where(a)
        if not w:
            used.append({"source": "A", "size": 0, "base": 0}); frames.append({"imageOffset": a, "imageIndex": len(used) - 1}); continue
        name, base, syms = w
        idx = next((k for k, u in enumerate(used) if u.get("name") == name), None)
        if idx is None: used.append({"source": "P", "base": base, "name": name}); idx = len(used) - 1
        f = {"imageOffset": a - base, "imageIndex": idx}
        j = simsym.bisect.bisect_right([v for v, _ in syms], a) - 1
        if j >= 0: f["symbol"] = syms[j][1]; f["symbolLocation"] = a - syms[j][0]; raw[syms[j][1]] = 1
        frames.append(f)
    dm = demangle(raw)
    for f in frames:
        if "symbol" in f: f["symbol"] = dm[f["symbol"]]
    ec = esr >> 26
    if sig == 10 and ec == 0x1c:
        exc = {"codes": "0x0000000000000105, 0x%016x" % insn, "rawCodes": [261, insn], "type": "EXC_BAD_ACCESS", "signal": "SIGBUS",
               "subtype": "EXC_ARM_PAC_FAIL at 0x%016x" % insn}
    elif sig in (10, 11):
        sub = "KERN_INVALID_ADDRESS at 0x%016x" % far
        if far >> 47: sub += " -> 0x%016x (possible pointer authentication failure)" % (far & 0x7fffffffffff)
        exc = {"codes": "0x0000000000000001, 0x%016x" % far, "rawCodes": [1, far], "type": "EXC_BAD_ACCESS", "signal": SIGNAMES[sig][0], "subtype": sub}
    else:
        exc = {"type": {4: "EXC_BAD_INSTRUCTION", 5: "EXC_BREAKPOINT", 6: "EXC_CRASH", 8: "EXC_ARITHMETIC"}.get(sig, "EXC_CRASH"), "signal": SIGNAMES.get(sig, ("SIG%d" % sig,))[0]}
    ts = {"esr": {"value": esr}, "pc": {"value": pc, "matchesCrashFrame": 1}, "far": {"value": far}}
    if ec in (0x20, 0x21, 0x24, 0x25) and (esr & 0x3c) == 0x04 and (far >> 48) not in (0, 0xffff):
        # qemu-user reports every missing mapping as a level-3 translation fault (target/arm/tcg/tlb_helper.c, arm_cpu_record_sigsegv).
        # An address outside the 48-bit input range (here a pointer whose authentication failed under FEAT_FPAC without FPACCOMBINE,
        # its top bits still holding the PAC) faults at level 0 on the CPU, which is what the Mac's report shows (ESR 0x82000004).
        esr = (esr & ~0x3f) | 0x04; ts["esr"]["value"] = esr
    if ec in (0x20, 0x21) and (esr & 0x3c) == 0x04: ts["esr"]["description"] = "(Instruction Abort) Translation fault"
    body = {"exception": exc, "termination": {"flags": 0, "code": sig, "namespace": "SIGNAL", "indicator": SIGNAMES.get(sig, ("", "Signal %d" % sig))[1],
                                              "byProc": "exc handler", "byPid": pid},
            "faultingThread": 0, "threads": [{"triggered": True, "frames": frames, "threadState": ts}], "usedImages": used}
    pname = os.path.basename(path)[:32]
    d = os.path.join(os.environ["HOME"], "Library", "Logs", "DiagnosticReports"); os.makedirs(d, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H%M%S"); f = os.path.join(d, "%s-%s.ips" % (pname, stamp)); k = 0
    while os.path.exists(f): f = os.path.join(d, "%s-%s.%03d.ips" % (pname, stamp, k)); k += 1
    hdr = {"app_name": pname, "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.00 +0000"), "bug_type": "309", "name": pname}
    with open(f, "w") as o: o.write(json.dumps(hdr) + "\n" + json.dumps(body, indent=2) + "\n")
    os.chmod(f, 0o600)


# ---------------------------------------------------------------- run
def run(out):
    for v in ("DXTRAP", "DXRUN", "DXROOT", "QEMU", "INIX_SIMRUNTIMES"):
        if not os.environ.get(v): sys.exit("run needs DXTRAP, DXRUN, DXROOT, QEMU (the pinned qemu with patches 0001 and 0002) and INIX_SIMRUNTIMES")
    root = os.environ["DXROOT"]
    for f in (TC + "/llvm-objdump", "/usr/bin/arch", TC + "/swiftc", DEV + "/usr/bin/lldb", "/bin/zsh"):
        if not os.path.lexists(root + f): sys.exit("the root has no %s: apply root/data.txt and root/system.txt" % f)
    os.makedirs(out, exist_ok=True)
    w = tempfile.mkdtemp(prefix="pac724-", dir=out)
    b = os.path.join(w, "bin"); os.makedirs(b)
    for d in ("tmp", "home", "diag", "simhome"): os.makedirs(os.path.join(w, d))
    for n in ("xcrun", "codesign", "arch", "lldb", "dxexec", "xcodebuild", "sw_vers") + HOSTPROBES:
        p = os.path.join(b, n)
        open(p, "w").write('#!/bin/sh\nexec "%s" -I "%s" shim %s "$@"\n' % (sys.executable, os.path.abspath(__file__), n)); os.chmod(p, 0o755)
    env = dict(os.environ)
    env.update({"PATH": b + ":" + env["PATH"], "INIX_EXEC": os.path.join(b, "dxexec"), "TMPDIR": os.path.join(w, "tmp"), "HOME": os.path.join(w, "home"),
                "PAC724_DIAG": os.path.join(w, "diag"), "INIX_CORESIM_HOME": os.path.join(w, "simhome"), "DXRUN_QEMU_CPU": CPU,
                # the Mac job's session: a CI runner's, with no graphic access (DXRUN_NOGUI), zsh as the user's shell, no LANG
                "DXRUN_NOGUI": "1", "SHELL": "/bin/zsh",
                "TZ": "PST8PDT"})   # the Mac runner's zone: otool -l prints LC_LOAD_DYLIB time stamps in local time (as pac703.py)
    for k in ("DXRUN_NOPATCH", "DXRUN_PAC", "DXRUN_TRACE", "DXRUN_TASKPORTS", "DXRUN_LOG", "LANG", "LC_ALL"): env.pop(k, None)
    env["DXTRAP"] = env["DXTRAP"].split(",")[0]
    # the Mac image comes with simulator devices; the stand-in device set gets the one the job picks (the first iOS iPhone)
    sc = [sys.executable, "-I", os.path.join(HERE, "simctl.py")]
    rt = [x for x in json.loads(subprocess.run(sc + ["list", "-j", "runtimes"], env=env, capture_output=True, text=True).stdout)["runtimes"] if "iOS" in x["identifier"]]
    subprocess.run(sc + ["create", "iPhone 17 Pro", "com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro", rt[0]["identifier"]], env=env, capture_output=True)
    f = os.path.join(out, "dx-206.raw")
    with open(f, "w") as o:
        o.write("=====INIX-206-RESULTS-BEGIN=====\n"); o.flush()
        subprocess.run(["timeout", "-k", "10", "14400", "bash", SCRIPT, *ARGS], cwd=REPO, env=env, stdout=o, stderr=subprocess.STDOUT)
        o.write("=====INIX-206-RESULTS-END=====\n")
    txt = open(f, errors="replace").read()
    i = txt.find("=====INIX-206-RESULTS-BEGIN=====\n"); j = txt.rfind("\n=====INIX-206-RESULTS-END=====")
    # qemu-user's own report of a guest that died of a signal ("qemu: uncaught target signal 11 (Segmentation fault) - core dumped") is
    # the emulator's line, not the program's: the Mac's counterpart is bash's "Segmentation fault: 11", checked against the rc in compare.
    lines = [norm(l) for l in txt[i + 33:j].splitlines() if not HOSTLINE.match(l)]
    g = os.path.join(out, "dx-206.txt"); open(g, "w").write("\n".join(lines) + "\n")
    shutil.copytree(os.path.join(w, "diag"), os.path.join(out, "diag"), dirs_exist_ok=True)
    shutil.copytree(os.path.join(w, "home"), os.path.join(out, "home"), dirs_exist_ok=True)
    shutil.rmtree(w, ignore_errors=True); print(g)


# ---------------------------------------------------------------- compare
COVERED = {"##### INIX-703 arm64 tools and the PAC probe": "pac703.py (10.INIX-703)", "##### INIX-705 lldb": "lldb705.py (10.INIX-705)"}


def items(txt):
    """[(section, kind, head, rc, lines)]: kind 'call' (--- CMD ... rc=N), 'bin' (an INIX-206-BIN base64 block) or 'text' (one other line)."""
    out = []; sec = "(start)"; cur = None; binb = None
    for l in txt.splitlines():
        if binb is not None:
            # the image's bytes, not their line breaks: GNU base64 wraps at 76 columns before fold -w 120, macOS base64 does not wrap
            if l.startswith("====="): out.append((sec, "bin", binb[0], None, ["".join(binb[1])])); binb = None
            else: binb[1].append(l); continue
        if l.startswith("=====INIX-206-BIN "): binb = (l, []); continue
        if l.startswith("=====INIX-206-BINARIES-END"): sec = l; continue
        if cur is None and l.startswith("##### "): sec = l; continue
        if cur is None and l.startswith("--- ") and sec.startswith("##### objects"): out.append((sec, "text", l, None, [])); continue   # echo of an object's name
        if cur is None and l.startswith("--- ") and not l.startswith(("--- run apple ", "--- run lld ", "--- run Apple swiftc ", "--- unified log",
                                                                   "--- diagnostic reports", "--- Apple swiftc control")):
            cur = [sec, "call", l[4:], None, []]; continue
        if cur is not None:
            m = re.fullmatch(r"rc=(-?\d+)", l)
            if m: cur[3] = int(m[1]); out.append(tuple(cur)); cur = None
            else: cur[4].append(l)
            continue
        out.append((sec, "text", l, None, []))
    if cur is not None: out.append(tuple(cur))
    return out


def skip(it):
    sec, kind, head = it[0], it[1], it[2]
    if sec in COVERED: return COVERED[sec]
    if sec == "##### host" and (kind == "text" or head.split()[0] in HOSTPROBES): return "host probe"
    if head == "--- unified log around the kill" or (kind == "text" and sec.startswith("##### ptrauth ABI") and re.match(r"\d{4}-\d\d-\d\d ", head)): return "host probe"
    return None


def macshell(it):
    """The Mac side of a call less bash's own line for a death by signal, once that signal is the call's rc."""
    sec, kind, head, rc, ls = it
    keep = []
    for l in ls:
        m = SHELLSIG.match(l)
        sig = next((s for s, (_, ind) in SIGNAMES.items() if m and m[1] == ind), None)
        if m and sig is not None and rc == 128 + sig: continue
        # bash 3.2 on the Mac reports the end of the job's own tmo watchdog (`( sleep 90; kill -9 $p ) & ... kill $w`) at the next command;
        # Linux bash 5 does not. It is the script's helper, not output of an Apple tool or of the program.
        if re.match(r"^\S*vm_arm64e_pac\.sh: line \d+: +\d+ Terminated: 15 +\( sleep 90; kill -9 \$p 2> /dev/null \)$", l): continue
        keep.append(l)
    return (sec, kind, head, rc, keep)


def compare_text(dx, mac):
    renorm = lambda t: "\n".join(norm(l) for l in t.splitlines() if not HOSTLINE.match(l))   # idempotent: a transcript of an older run compares as a new one
    dx, mac = renorm(dx), renorm(mac)
    a = [x for x in items(dx) if not skip(x)]; b = [macshell(x) for x in items(mac) if not skip(x)]
    bad = []; eq = {}; n = 0
    if len(a) != len(b): bad.append("item count: Linux %d, Mac %d" % (len(a), len(b)))
    for x, y in zip(a, b):
        if (x[0], x[1], x[2]) != (y[0], y[1], y[2]): bad.append("order: Linux %r, Mac %r" % (x[:3], y[:3])); break
        if x[3] != y[3] or x[4] != y[4]:
            d = next((i for i, (p, q) in enumerate(zip(x[4], y[4])) if p != q), min(len(x[4]), len(y[4])))
            bad.append("%s / %s: rc %s vs %s; line %d: Linux %r, Mac %r" % (x[0][6:50], x[2][:90], x[3], y[3], d,
                       x[4][d] if d < len(x[4]) else None, y[4][d] if d < len(y[4]) else None))
        elif x[1] != "text": eq[x[0]] = eq.get(x[0], 0) + 1; n += 1
    return n, eq, bad


def rd(path):
    import gzip
    return gzip.open(path, "rt").read() if path.endswith(".gz") else open(path, errors="replace").read()


def compare(dx, mac):
    n, eq, bad = compare_text(rd(dx), rd(mac))
    for s, k in eq.items(): print("EQ %4d  %s" % (k, s))
    for l in bad: print("DIFF " + l)
    sk = {}
    for x in items(rd(mac)):
        r = skip(x)
        if r and x[1] != "text": sk[r] = sk.get(r, 0) + 1
    for r, k in sorted(sk.items()): print("not compared here: %d calls (%s)" % (k, r))
    print("pac724 compare: %d calls and images EQ, %d DIFF (%s against %s)" % (n, len(bad), os.path.relpath(dx, REPO), os.path.relpath(mac, REPO)))
    return 0 if not bad and n else 1


def selftest():
    import gzip
    rd = lambda n: gzip.open(os.path.join(EVIDENCE, n), "rt").read()
    dx, mac = rd("dx-206.txt.gz"), rd("mac-206-x27.txt.gz")
    n, eq, bad = compare_text(dx, mac); assert not bad and n, bad[:5]
    kinds = [x for x in items(mac) if x[1] == "call" and not skip(x)]
    assert sum(x[2].startswith("xcrun ld ") for x in kinds) == 27, "Apple ld links: 10 of the 206 objects, pac-native.o, 10 ABI variants, 6 Swift bisect"
    assert any(x[2].startswith("xcrun objdump --macho --chained-fixups") for x in kinds)
    assert any(x[2].startswith("arch -arm64e") and x[3] == 1 for x in kinds), "arch -arm64e of an arm64 image: Bad CPU type"
    assert any("simctl spawn" in x[2] and x[3] == 111 for x in kinds) and any("simctl spawn" in x[2] and x[3] == 0 for x in kinds)
    assert any(x[2].startswith("tmo lldb") and x[3] == 1 for x in kinds)
    assert "EXC_ARM_PAC_FAIL at 0x00000000dac11a30" in mac and "(Instruction Abort) Translation fault" in mac
    broken = [("pac two 29\nrc=0", "pac two 28\nrc=0"), ("Bad CPU type in executable\nrc=1", "Bad CPU type in executable\nrc=0"),
              ("   libobjc.A.dylib 0x18c08 readClass(objc_class*, bool, bool)", "   libobjc.A.dylib 0x18c0c readClass(objc_class*, bool, bool)"),
              ("'signal': 'SIGSEGV'", "'signal': 'SIGBUS'"), ("Invalid or missing Program/ProgramArguments\nrc=111", "Invalid or missing Program/ProgramArguments\nrc=0"),
              ("cannot get permission to debug processes.)\nrc=1", "cannot get permission to debug processes.)\nrc=0")]
    for old, new in broken:
        assert old in dx, old
        assert compare_text(dx.replace(old, new, 1), mac)[2], new
    line = dx[dx.index("=====INIX-206-BIN "):].splitlines()[3]   # a base64 line inside the first image block
    assert compare_text(dx.replace(line, line[:-1] + ("A" if line[-1] != "A" else "B"), 1), mac)[2], "a changed byte of an Apple-linked image"
    assert compare_text(dx.rsplit("##### simulator", 1)[0], mac)[2], "cut transcript"
    print("pac724 selftest: %d calls and images EQ in the committed transcripts; %d broken copies, a changed image and a cut transcript caught" % (n, len(broken)))


def listing_runtime(asset_info, platform, out):
    """A .simruntime that `simctl.py list` can show but nothing can boot: Contents/Info.plist and the RuntimeRoot's SystemVersion.plist,
    with the identifier, version and build of the MobileAsset's own Info.plist (MobileAssetProperties: SimulatorVersion, Build) as the
    image ships it. For the tvOS 27.0 runtime of the Mac image's `simctl list runtimes`: the job runs nothing on tvOS, and the Linux host keeps no
    unpacked tvOS runtime (docs/research/inix-724-retire-206.md)."""
    m = plistlib.load(open(asset_info, "rb"))["MobileAssetProperties"]
    v, b = m["SimulatorVersion"], m["Build"]
    rid = "com.apple.CoreSimulator.SimRuntime.%s-%s" % (platform, v.replace(".", "-"))
    os.makedirs(os.path.join(out, "Contents", "Resources", "RuntimeRoot", "System", "Library", "CoreServices"), exist_ok=True)
    plistlib.dump({"CFBundleIdentifier": rid, "CFBundleName": "%s %s" % (platform, v)}, open(os.path.join(out, "Contents", "Info.plist"), "wb"))
    plistlib.dump({"ProductName": platform, "ProductVersion": v, "ProductBuildVersion": b},
                  open(os.path.join(out, "Contents", "Resources", "RuntimeRoot", "System", "Library", "CoreServices", "SystemVersion.plist"), "wb"))
    print(out, rid, v, b)


def main(a):
    if a[:1] == ["listing-runtime"] and len(a) == 4: return listing_runtime(a[1], a[2], a[3])
    if a[:1] == ["extract"] and len(a) == 3: return extract(a[1], a[2])
    if a[:1] == ["run"] and len(a) == 2: return run(a[1])
    if a[:1] == ["compare"] and len(a) == 3: return compare(a[1], a[2])
    if a == ["selftest"]: return selftest()
    if a[:1] == ["shim"] and len(a) >= 2: return shim(a[1], a[2:])
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
