#!/usr/bin/env python3
"""10.INIX-952: the XPC bundle index that lshost reads (LSHOST_XPC_INDEX), so a look-up of a name with no bundle does not stat every framework.

Under dxrun the search of fixtures/lshost.c stats the XPCServices folder of every system framework: about 10000 calls, 170 ms for each name that
has no bundle (measured in a Linux run of pn-network: diagnosticd, distributed_notifications and tccd). The requester waits for the reply, so the
first update of an NWPathMonitor came after the probe had gone. simctl.xpc_index_text makes the same answer on the host in one pass.
  python3 -I scripts/darwinuser/xpcindex952_test.py"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="xpcindex952.")   # one folder, removed at the end
os.environ["INIX_CORESIM_HOME"] = TMP
sys.path.insert(0, HERE)
import simctl  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else ": " + str(detail)), flush=True)
    if not ok: fails.append(name)


def mk(root, rel, file=False):
    p = os.path.join(root, rel.lstrip("/"))
    if file:
        os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").close()
    else:
        os.makedirs(p, exist_ok=True)


root = tempfile.mkdtemp(prefix="root.", dir=TMP)
fw = "/System/Library/Frameworks/A.framework/Versions/A/XPCServices"
pf = "/System/Library/PrivateFrameworks"
mk(root, fw + "/com.x.two.xpc/Contents/MacOS/com.x.two", file=True)
mk(root, fw + "/com.x.one.xpc/Contents/MacOS/com.x.one", file=True)
mk(root, pf + "/B.framework/Versions/A/XPCServices/com.x.one.xpc/Contents/MacOS/com.x.one", file=True)   # same name later: the first one wins
mk(root, pf + "/B.framework/Versions/A/XPCServices/com.x.three.xpc/Contents/MacOS/com.x.three", file=True)
mk(root, pf + "/C.framework/Versions/A/Resources")                                              # no XPCServices folder
mk(root, pf + "/D.framework/Versions/A/XPCServices/notes.txt", file=True)                       # not a bundle
mk(root, pf + "/E.bundle/Versions/A/XPCServices/com.x.four.xpc/Contents/MacOS/com.x.four", file=True)      # not a framework
mk(root, pf + "/F.framework/XPCServices/com.x.five.xpc/Contents/MacOS/com.x.five", file=True)              # iOS shallow framework layout (14.INIX-815)
mk(root, pf + "/F.framework/Versions/B/XPCServices/com.x.six.xpc/Contents/MacOS/com.x.six", file=True)      # not in Versions/A or shallow XPCServices
mk(root, fw + "/com.x.dup.xpc/Contents/MacOS")                                                  # first bundle of a name has no executable...
mk(root, pf + "/B.framework/Versions/A/XPCServices/com.x.dup.xpc/Contents/MacOS/com.x.dup", file=True)      # ...the second one has
got = simctl.xpc_index_text(root)
want = ("com.x.dup\t%s\ncom.x.one\t%s\ncom.x.two\t%s\ncom.x.one\t%s/B.framework/Versions/A/XPCServices\n"
        "com.x.three\t%s/B.framework/Versions/A/XPCServices\ncom.x.dup\t%s/B.framework/Versions/A/XPCServices\n"
        "com.x.five\t%s/F.framework/XPCServices\n" % (fw, fw, fw, pf, pf, pf, pf))
check("one line per bundle, Frameworks then PrivateFrameworks, by name", sorted(got.splitlines()) == sorted(want.splitlines()) and got.index("com.x.two") < got.index("com.x.three"), repr(got))
check("a name with no bundle is not in the index", "com.apple.tccd" not in got and "com.x.four" not in got and "com.x.six" not in got)
check("no frameworks: an empty index", simctl.xpc_index_text(tempfile.mkdtemp(prefix="empty.", dir=TMP)) == "")

# lshost's own look-up code (the text of fixtures/lshost.c from xsvc_bundle_exe to xsvc_find), built for the host: the index answers equal the framework search
lsrc = open(os.path.join(HERE, "fixtures", "lshost.c")).read()
code = lsrc[lsrc.index("/* the executable of the bundle DIR/NAME.xpc"):lsrc.index("static int xsvc_find(")]
harness = """#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dirent.h>
#include <sys/stat.h>
""" + code + """
int main(int argc, char **argv)   /* ROOT NAME...: one line per name, "NAME scan=<0|1> <path> index=<-1|0|1> <path>" */
{
    char a[4096], b[4096], d1[4200], d2[4200];
    snprintf(d1, sizeof d1, "%s/System/Library/Frameworks", argv[1]); snprintf(d2, sizeof d2, "%s/System/Library/PrivateFrameworks", argv[1]);
    for (int i = 2; i < argc; i++) {
        a[0] = b[0] = 0;
        int s = xsvc_in_frameworks(d1, argv[i], a, sizeof a) || xsvc_in_frameworks(d2, argv[i], a, sizeof a);
        int x = xsvc_in_index(argv[i], b, sizeof b);
        printf("%s %d %s %d %s\\n", argv[i], s, s ? a : "-", x, x > 0 ? b : "-");
    }
    return 0;
}
"""
cc = next((c for c in (os.environ.get("CC"), "clang", "gcc", "cc") if c and shutil.which(c)), None)
check("a host C compiler", cc is not None)


def lookup(idxtext, names, idxfile="index.txt", make=True):
    """Run the harness over a fixture root; the index lines get the root in front of DIR, because the fixture is not at /."""
    ip = os.path.join(TMP, idxfile)
    if make: open(ip, "w").write("".join(l.split("\t")[0] + "\t" + root + l.split("\t")[1] for l in idxtext.splitlines(True)))
    env = dict(os.environ, LSHOST_XPC_INDEX=ip)
    r = subprocess.run([os.path.join(TMP, "h"), root] + names, env=env, capture_output=True, text=True)
    return r.stdout.splitlines(), r.stderr


if cc:
    open(os.path.join(TMP, "h.c"), "w").write(harness)
    c = subprocess.run([cc, "-std=gnu11", "-Wall", "-Wno-unused-function", "-o", os.path.join(TMP, "h"), os.path.join(TMP, "h.c")], capture_output=True, text=True)
    check("lshost's look-up code builds on the host", c.returncode == 0, c.stderr)
    if c.returncode == 0:
        names = ["com.x.one", "com.x.two", "com.x.three", "com.x.dup", "com.x.five", "com.x.four", "com.x.six", "com.apple.tccd", "diagnosticd", "nope"]
        out, _ = lookup(got, names)
        rows = [l.split() for l in out]
        same = len(rows) == len(names) and all(r[1] == r[3] and (r[1] == "0" or r[2].endswith(r[4])) or (r[1] == "1" and r[3] == "1" and r[2] == r[4]) for r in rows)
        check("known and unknown names: the index gives the answer of the framework search", same, out)
        check("the known names are found, the unknown names are not", [r[3] for r in rows] == ["1", "1", "1", "1", "1", "0", "0", "0", "0", "0"], out)
        out, err = lookup("", names, "missing.txt", make=False)
        check("no index file: -1 for every name, so lshost searches the frameworks", [l.split()[3] for l in out] == ["-1"] * len(names) and "searching the frameworks" in err, (out, err))
        out, _ = lookup("", ["com.x.one"], "empty.txt")
        check("an empty index file: a name is not found (0), not -1", out and out[0].split()[3] == "0", out)
        open(os.path.join(TMP, "cut.txt"), "w").write("com.x.two\t" + root + fw[:20] + "\ncom.x.two")
        out, _ = lookup(got + "com.x.two", ["com.x.two"], "cut.txt", make=False)   # a partial write: the last line has no tab and no newline; its name is not matched
        check("a partial last line gives 0, never a crash", out and out[0].split()[3] == "0", out)
        with open(os.path.join(TMP, "long.txt"), "w") as f: f.write("com.x.one\t/" + "a" * 5000 + "\n")
        out, _ = lookup("", ["com.x.one"], "long.txt", make=False)
        check("a directory longer than 4199 bytes is skipped (0)", out and out[0].split()[3] == "0", out)
        with open(os.path.join(TMP, "big.txt"), "wb") as f: f.write(b"x" * ((16 << 20) + 100))
        out, _ = lookup("", ["com.x.one"], "big.txt", make=False)
        check("an index over 16 MiB is not read: -1, lshost searches the frameworks", out and out[0].split()[3] == "-1", out)

# the index of a big runtime costs one shallow pass on the host (at most two XPCServices reads per framework, never a recursive walk)
big = tempfile.mkdtemp(prefix="big.", dir=TMP)
for i in range(2000): mk(big, "/System/Library/PrivateFrameworks/F%d.framework/Versions/A/Resources" % i)
scans = [0]
_orig_listdir, _orig_scandir = os.listdir, os.scandir


def _count_listdir(*a, **kw):
    scans[0] += 1
    return _orig_listdir(*a, **kw)


def _count_scandir(*a, **kw):
    scans[0] += 1
    return _orig_scandir(*a, **kw)


os.listdir, os.scandir = _count_listdir, _count_scandir
try:
    t = time.monotonic(); big_out = simctl.xpc_index_text(big); ms = (time.monotonic() - t) * 1000
finally:
    os.listdir, os.scandir = _orig_listdir, _orig_scandir
check("2000 frameworks in one shallow pass (%d dir reads, %.0f ms)" % (scans[0], ms), big_out == "" and 0 < scans[0] <= 2 + 2 * 2000, (scans[0], big_out[:80]))

# xpc_index: made once, kept while the runtime is unchanged, made again when its Info.plist is newer or its build differs, no half file left behind
bundle = os.path.join(TMP, "rt.simruntime"); os.makedirs(os.path.join(bundle, "Contents"))
info = os.path.join(bundle, "Contents", "Info.plist"); open(info, "w").close()
rtd = {"buildversion": "B1", "bundlePath": bundle, "runtimeRoot": root}
simctl.LOGS = os.path.join(TMP, "logs"); simctl.runtime = lambda d=None: rtd
p1 = simctl.xpc_index({"UDID": "U"})
check("xpc_index writes the index of the runtime root", open(p1).read() == got and p1.endswith("xpc-index-B1.txt") and os.listdir(os.path.dirname(p1)) == ["xpc-index-B1.txt"], os.listdir(os.path.dirname(p1)))
open(p1, "w").write("kept\n"); os.utime(p1, (time.time() + 5, time.time() + 5))
check("xpc_index keeps a file that is newer than the runtime", simctl.xpc_index({"UDID": "U"}) == p1 and open(p1).read() == "kept\n")
os.utime(info, (time.time() + 60, time.time() + 60))
simctl.xpc_index({"UDID": "U"})
check("xpc_index makes the file again when the runtime changed", open(p1).read() == got)
rtd["buildversion"] = "B2"
check("xpc_index uses another file for another build", simctl.xpc_index({"UDID": "U"}).endswith("xpc-index-B2.txt"))

src = lsrc
check("lshost reads LSHOST_XPC_INDEX", 'getenv("LSHOST_XPC_INDEX")' in src and "r >= 0" in src)
simctl_src = open(os.path.join(HERE, "simctl.py")).read()
check("spawn passes the index to lshost", 'env["LSHOST_XPC_INDEX"] = xpc_index(d)' in simctl_src)
check("spawn sets diagnosticd sink for lshost", 'env.setdefault("LSHOST_SINK", "com.apple.diagnosticd")' in simctl_src)
shutil.rmtree(TMP, ignore_errors=True)
print("xpcindex952: %s" % ("FAIL: " + ", ".join(fails) if fails else "ok"))
sys.exit(1 if fails else 0)
