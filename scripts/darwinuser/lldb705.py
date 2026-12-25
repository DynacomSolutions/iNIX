#!/usr/bin/env python3
"""10.INIX-705: Xcode's lldb debugs a small arm64 program under dxrun (debugserver with cross-process task ports), against the Mac.

lldb posix_spawns the program suspended and debugserver attaches to it: task_for_pid, the task's exception ports, ptrace(PT_ATTACHEXC),
thread states, memory reads and breakpoint writes, single steps, exceptions and their replies. Under DXRUN_TASKPORTS=1 dxrun serves these
from scripts/darwinuser/dxrun/dbg.c through qemu's gdb stub in the inferior's qemu (docs/research/inix-705-dxrun-task-ports.md).

  python3 -I scripts/darwinuser/lldb705.py build [WORK]          # rebuild the test program (clang, ld64.lld, dsymutil; the root's
                                                                  # MacOSX27.0.sdk) in WORK (default /var/tmp/inix-705/src: the debug
                                                                  # map names WORK/dbg705.o) and compare it with the committed one
  python3 -I scripts/darwinuser/lldb705.py run OUT [N]           # the Mac's batch commands under dxrun N times (default 2): DXRUN,
                                                                  # DXTRAP, DXROOT, QEMU as for run.sh; OUT in the Mac job's format
  python3 -I scripts/darwinuser/lldb705.py extract RUNLOG OUT    # a `gh run view --log` of codesign-verify-inix-206 (xcode27; since 10.INIX-724 xctest-oracle.yml with script=scripts/signing/oracle206.sh): the
                                                                  # "##### INIX-705 lldb" section, debugserver's log left out
  python3 -I scripts/darwinuser/lldb705.py compare MAC DX        # offline: each command's output, per run, normalised
  python3 -I scripts/darwinuser/lldb705.py selftest              # offline: the committed evidence and broken copies

10.INIX-900: with DXTRAP set (DXRUN_NOPATCH=1) and DXROOT an extract-only root (scripts/darwinuser/lldb705_root.sh) all 24 outputs are equal to the
Mac's; in the default patch mode only 6 are (every stop lands in dyld's task_self_trap, dxrun's own brk #0x7dd). See docs/research/inix-900-nopatch-lldb705.md.
10.INIX-901: `run` signs its copy of the program ad hoc with get-task-allow first (scripts/darwinuser/adhocsign.py), as the Mac half does.
The Mac half is scripts/darwinuser/lldb705_mac.sh (called by scripts/signing/vm_arm64e_pac.sh). Black-box: lldb, debugserver and the
program's libraries run as shipped; dxrun answers their system calls from XNU's sources and the public headers.

Normalised before comparing: the pid ("Process N"), the program's directory (the Mac job's mktemp -d against dxrun's /tmp/w705) and the
argv address in frame lines (the Mac's stack is at 0x16fdf...; dxrun's stack is mmapped high), and carriage returns from the terminal.
10.INIX-709: stderr is compared too, as one more output per run, with only paths and pids normalised. The root holds the standard library
of Xcode's Python3.framework and /usr/share/terminfo (root/data.txt, root/system.txt), so lldb's embedded Python is silent as on the Mac."""
import os, re, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
EVIDENCE = os.path.join(REPO, "docs", "research", "artifacts", "inix-705")
LLDB = "/Applications/Xcode_27.app/Contents/Developer/usr/bin/lldb"
SDK = "Applications/Xcode_27.app/Contents/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX27.0.sdk"
CMDS = ["b main", "process launch", "register read pc", "next", "frame variable value", "next", "frame variable value argc", "si",
        "register read pc", "process continue"]
BLOCKS = ['target create "dbg705"'] + CMDS
STDERR = "<stderr>"  # 10.INIX-709: a run's stderr is one more output

def norm(l):
    l = l.replace("\r", "")
    l = re.sub(r"\bProcess \d+\b", "Process <pid>", l)
    l = re.sub(r"'(?:/[^'/]+)+/dbg705'", "'<dir>/dbg705'", l)
    l = re.sub(r"argv=0x[0-9a-f]+", "argv=<stack>", l)
    return l

def norm_err(l):
    """stderr: only paths and pids (10.INIX-709)."""
    l = l.replace("\r", "")
    l = re.sub(r"(?i)\b(process|pid) \d+\b", r"\1 <pid>", l)
    l = re.sub(r"\[\d+\]", "[<pid>]", l)
    l = re.sub(r"(?:/[^\s'\":,()\[\]]+)+", "<path>", l)
    return l

def parse(path):
    """[(rc, {block: [lines]}, [stderr lines])] per run, from the Mac job's format."""
    runs = []; cur = None
    for l in open(path, errors="replace").read().splitlines():
        if l.startswith("=== lldb705 run "): cur = [None, [], []]; runs.append(cur); continue
        if cur is None: continue
        if l.startswith("=== ") or l.startswith("====="): cur = None; continue
        m = re.match(r"rc=(-?\d+)$", l)
        if m and cur[0] is None: cur[0] = int(m[1]); continue
        if l.startswith("  out "): cur[1].append(l[6:])
        elif l.startswith("  err "): cur[2].append(l[6:])
    out = []
    for rc, lines, err in runs:
        b = {}; k = None; keys = block_keys(); i = 0
        for l in lines:
            if i < len(BLOCKS) and l == "(lldb) " + BLOCKS[i]: k = keys[i]; b[k] = []; i += 1; continue
            if k is not None: b[k].append(norm(l))
        out.append((rc, b, [norm_err(l) for l in err]))
    return out

def block_keys():
    """BLOCKS with a repeated command told apart ("next #2"), then stderr."""
    seen = set(); keys = []
    for c in BLOCKS:
        keys.append(c if c not in seen else c + " #2"); seen.add(c)
    return keys + [STDERR]

def compare(mac, dx, quiet=False):
    """(eq, total, lines): every dxrun run's blocks against the Mac's first run (the Mac's runs agree with each other)."""
    M = parse(mac); D = parse(dx); rep = []; eq = tot = 0
    if not M or not D: return 0, 1, ["no runs (%d Mac, %d dxrun)" % (len(M), len(D))]
    ref = dict(M[0][1]); ref[STDERR] = M[0][2]
    for i, (_, b, err) in enumerate(M[1:], 2):
        b = dict(b); b[STDERR] = err
        for k in block_keys():
            if b.get(k) != ref.get(k): rep.append("note: Mac run %d differs from run 1 at %r" % (i, k))
    for i, (rc, b, err) in enumerate(D, 1):
        b = dict(b); b[STDERR] = err
        for k in block_keys():
            tot += 1
            if k in ref and b.get(k) == ref[k]: eq += 1; rep.append("EQ   run %d  %s" % (i, k)); continue
            rep.append("DIFF run %d  %s" % (i, k))
            a, c = ref.get(k, ["<absent>"]), b.get(k, ["<absent>"])
            for j in range(max(len(a), len(c))):
                x = a[j] if j < len(a) else "<none>"; y = c[j] if j < len(c) else "<none>"
                if x != y: rep.append("       mac: %s\n       dx:  %s" % (x, y))
        rep.append("rc   run %d  mac %s dx %s; stderr lines mac %d dx %d" % (i, M[0][0], rc, len(M[0][2]), len(err)))
    return eq, tot, rep

def cmd_compare(mac, dx):
    eq, tot, rep = compare(mac, dx)
    print("\n".join(rep)); print("lldb705: %d/%d outputs (commands and stderr) equal to the Mac's" % (eq, tot))
    return 0 if eq == tot else 1

def cmd_extract(runlog, out):
    keep = []; on = False
    for l in open(runlog, errors="replace").read().splitlines():
        parts = l.split("\t", 2); l = parts[2] if len(parts) == 3 else l
        l = re.sub(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ", "", l)
        if l.startswith("##### INIX-705 lldb"): on = True
        elif on and (l.startswith("##### ") or l.startswith("=====INIX-705-DSLOG")): on = False
        if on: keep.append(l)
    if not keep: print("lldb705: no INIX-705 section in", runlog); return 1
    open(out, "w").write("\n".join(keep) + "\n"); print(out, len(keep), "lines"); return 0

def cmd_build(work):
    root = os.environ.get("DXROOT", "/var/tmp/inix-705/troot"); S = os.path.join(root, SDK)
    os.makedirs(work, exist_ok=True); shutil.copy(os.path.join(EVIDENCE, "dbg705.c"), work)
    flags = ["--target=arm64-apple-macos14.0", "-isysroot", S]
    for c in (["clang"] + flags + ["-g", "-O0", "-fdebug-prefix-map=%s=." % work, "-fdebug-prefix-map=%s=/SDK" % S, "-c", "-o", "dbg705.o", "dbg705.c"],
              ["clang"] + flags + ["-fuse-ld=lld", "-o", "dbg705", "dbg705.o"]):
        subprocess.run(c, cwd=work, check=True)
    shutil.rmtree(os.path.join(work, "dbg705.dSYM"), ignore_errors=True)
    subprocess.run(["dsymutil", "dbg705", "-o", "dbg705.dSYM"], cwd=work, check=True)
    same = subprocess.run(["cmp", os.path.join(work, "dbg705"), os.path.join(EVIDENCE, "dbg705")]).returncode == 0
    same = same and subprocess.run(["diff", "-r", os.path.join(work, "dbg705.dSYM"), os.path.join(EVIDENCE, "dbg705.dSYM")]).returncode == 0
    print("lldb705 build: %s the committed program" % ("identical to" if same else "DIFFERS from")); return 0 if same else 1

def cmd_run(out, n):
    for v in ("DXRUN", "DXROOT", "QEMU"):
        if not os.environ.get(v): print("lldb705: set %s (and DXTRAP) as for run.sh" % v); return 2
    root = os.environ["DXROOT"]; w = os.path.join(root, "tmp", "w705"); os.makedirs(w, exist_ok=True)
    for f in ("dbg705", "dbg705.c"):
        if os.path.exists(os.path.join(w, f)): os.unlink(os.path.join(w, f))
        shutil.copy(os.path.join(EVIDENCE, f), w)
    # 10.INIX-901: as lldb705_mac.sh (`codesign -s - -f --entitlements ... dbg705`): re-sign ad hoc with get-task-allow, or dxrun refuses debugserver's task_for_pid
    if subprocess.run([sys.executable, "-I", os.path.join(HERE, "adhocsign.py"), "sign", "--get-task-allow", os.path.join(w, "dbg705")]).returncode:
        print("lldb705: signing dbg705 failed"); return 2
    shutil.rmtree(os.path.join(w, "dbg705.dSYM"), ignore_errors=True); shutil.copytree(os.path.join(EVIDENCE, "dbg705.dSYM"), os.path.join(w, "dbg705.dSYM"))
    env = dict(os.environ, DXRUN_TASKPORTS="1")
    env.pop("LANG", None)  # the Mac runner has no LANG; with a UTF-8 one lldb indents frames for its hidden-frame marker (Terminal::SupportsUnicode)
    args = ["sh", os.path.join(HERE, "run.sh"), "240", LLDB, "-b"]
    for c in CMDS: args += ["-o", c]
    args.append("dbg705")
    rep = []; ok = True
    for i in range(1, n + 1):
        p = subprocess.run(args, cwd=w, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=330)
        o = p.stdout.decode(errors="replace").splitlines(); e = p.stderr.decode(errors="replace").splitlines()
        rep += ["=== lldb705 run %d" % i, "rc=%d" % p.returncode] + ["  out " + l for l in o] + ["  err " + l for l in e[:40]]
        ok = ok and p.returncode == 0
    rep.append("=== lldb705 pwd /tmp/w705")
    open(out, "w").write("\n".join(rep) + "\n"); print(out); return 0 if ok else 1

def cmd_selftest():
    mac, dx = os.path.join(EVIDENCE, "mac-lldb705.txt"), os.path.join(EVIDENCE, "dx-lldb705.txt")
    fails = []
    def check(c, what):
        if not c: fails.append(what)
    check(norm("Process 3518 launched: '/var/folders/r4/x/T/tmp.Em3j7T6MoU/l705/dbg705' (arm64)") ==
          norm("Process 1448978 launched: '/tmp/w705/dbg705' (arm64)\r"), "normaliser: pid, directory, CR")
    check(norm("main(argc=1, argv=0x000000016fdfe998) at") == norm("main(argc=1, argv=0x00007f68aad21e70) at"), "normaliser: argv")
    check(norm("pc = 0x0000000100000470") != norm("pc = 0x0000000100000474"), "normaliser keeps registers")
    check(norm_err("error: process 1448978 exited: '/tmp/w705/dbg705'") == norm_err("error: process 3518 exited: '/var/folders/r4/x/T/l705/dbg705'"),
          "stderr normaliser: path")
    check(norm_err("[1448978] Process 1448978 stopped") == norm_err("[3518] Process 3518 stopped"), "stderr normaliser: pid")
    check(norm_err("NameError: name 'lldb' is not defined") != norm_err("NameError: name 'run_one_line' is not defined"), "stderr normaliser keeps text")
    eq, tot, rep = compare(mac, dx)
    check(tot == 2 * (len(BLOCKS) + 1) and eq == tot, "committed evidence: %d/%d equal" % (eq, tot))
    # 10.INIX-900: the run in DXRUN_NOPATCH mode (DXTRAP) on an extract-only root, with main's dxrun: also 24/24
    e9, t9, _ = compare(mac, os.path.join(REPO, "docs", "research", "artifacts", "inix-900", "dx-lldb705-nopatch.txt"))
    check(t9 == tot and e9 == t9, "committed NOPATCH evidence (10.INIX-900): %d/%d equal" % (e9, t9))
    with tempfile.TemporaryDirectory() as td:
        txt = open(dx).read()
        for name, bad in (("queue name dropped", txt.replace("queue = 'com.apple.main-thread', ", "", 1)),
                          ("variable value changed", txt.replace("(int) value = 41", "(int) value = 40", 1)),
                          ("program output lost", txt.replace("  out value=42 sq=1764\n", "", 1)),
                          ("stop pc moved", txt.replace("pc = 0x000000010000048c", "pc = 0x0000000100000490", 1)),
                          ("stderr line added", txt.replace("rc=0\n", "rc=0\n  err Could not find platform independent libraries <prefix>\n", 1))):
            p = os.path.join(td, "bad.txt"); open(p, "w").write(bad)
            e2, t2, _ = compare(mac, p)
            check(e2 < t2, "broken copy not caught: " + name)
    for f in fails: print("FAIL", f)
    print("lldb705 selftest: %s (evidence %d/%d)" % ("ok" if not fails else "FAILED", eq, tot))
    return 1 if fails else 0

def main(a):
    if not a: print(__doc__); return 2
    if a[0] == "build": return cmd_build(a[1] if len(a) > 1 else "/var/tmp/inix-705/src")
    if a[0] == "run" and len(a) >= 2: return cmd_run(a[1], int(a[2]) if len(a) > 2 else 2)
    if a[0] == "extract" and len(a) == 3: return cmd_extract(a[1], a[2])
    if a[0] == "compare" and len(a) == 3: return cmd_compare(a[1], a[2])
    if a[0] == "selftest": return cmd_selftest()
    print(__doc__); return 2

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
