#!/usr/bin/env python3
"""10.INIX-902: dxrun, and the qemu it starts, write nothing to the host's /tmp or /var/tmp when TMPDIR is set.

Builds dxrun from this work tree (build.sh with the bundle clang), builds fixtures/tmp902.c for macOS, and runs dxrun with TMPDIR set to a fresh
folder. Every case lists the host's /tmp and /var/tmp (entries of this uid) before and after, and fails on a new entry that is a dxrun name
(dxrun*, .dxrun*), one of the files the job wrote, or one that carries the pid of a process the job started.
  files   a job writes Darwin /tmp, /var/tmp, /private/tmp and /private/var/tmp files; they must be in the run folder DXRUN_TMP while it runs
          ($TMPDIR/dxrun.<pid>, made by the first dxrun), and the folder must be gone, and TMPDIR empty, after the run
  shared  two separate dxrun trees with the same DXRUN_TMP (a session wrapper's) see the same Darwin /tmp, and neither removes the folder
  bridge  executable path APIs work through a session link to a host directory with the same /tmp path
  sun     a local socket whose host path is longer than sun_path binds and connects through a short link, not through /tmp
  env     10.INIX-922: the first Darwin process keeps the host's PATH entries and gets /bin and /sbin when it lacks them (a PATH with them is as it
          is) and, when the host has no TMPDIR, the per-user temp directory as TMPDIR (confstr's string); `cat` by name opens a file there; a
          child sees the same
  gdb     a POSIX_SPAWN_START_SUSPENDED child (DXRUN_TASKPORTS=1): qemu's gdb stub socket is in the run folder, or behind a short link when the
          folder's path is too long for sun_path; never in /tmp
Needs DXROOT, QEMU (or qemu-aarch64 on PATH), INIX_CLANG (or CC) and INIX_SDK_MACOSX (the setup action's env.sh sets them).
    python3 -I scripts/darwinuser/selftest_tmp902.py [--dxrun PATH]     --dxrun tests a prebuilt dxrun instead of building one"""
import glob
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
UID = os.getuid()
CPU = "neoverse-n2,pauth-impdef=on"
HOST_DIRS = ("/tmp", "/var/tmp")
fails = []
WORK = ""


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else ": " + str(detail)), flush=True)
    if not ok:
        fails.append(name)


def need():
    env = {
        "DXROOT": os.environ.get("DXROOT"),
        "QEMU": os.environ.get("QEMU") or shutil.which("qemu-aarch64"),
        "CLANG": os.environ.get("INIX_CLANG") or os.environ.get("CC") or shutil.which("clang"),
        "SDK": os.environ.get("INIX_SDK_MACOSX"),
    }
    gone = [k for k, v in env.items() if not v]
    if gone:
        sys.exit("selftest_tmp902: needs " + ", ".join(gone) + " (DXROOT, QEMU, INIX_CLANG, INIX_SDK_MACOSX: env.sh of the setup action)")
    return env


def host_entries():
    """{path: inode} of the entries of this uid in the host's /tmp and /var/tmp."""
    r = {}
    for d in HOST_DIRS:
        try:
            for e in os.scandir(d):
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if st.st_uid == UID:
                    r[e.path] = st.st_ino
        except OSError:
            pass
    return r


def links_into_work(p):
    """Whether directory P (a dxrun short-link folder) holds a link into this test's work folder."""
    try:
        return any(os.path.islink(e.path) and os.readlink(e.path).startswith(WORK) for e in os.scandir(p))
    except OSError:
        return False


def new_host(before, words, pids=()):
    """Entries that appeared since BEFORE and are this test's: a word of the job's files in the name, a pid of the job in it, or dxrun's short-link
    folder (.dxrun-sun-<uid>) holding a link into this test's folder. Other dxrun runs on a shared host make entries of their own: those do not count."""
    out = []
    for p, ino in sorted(host_entries().items()):
        if before.get(p) == ino:
            continue
        n = os.path.basename(p)
        if any(w in n for w in words) or any(re.search(r"(^|[.\-_])%d($|[.\-_])" % x, n) for x in pids) or (n.startswith(".dxrun-sun-") and links_into_work(p)):
            out.append(p)
    return out


def purge(before, words):
    """Remove what an old dxrun left in the host's /tmp or /var/tmp and carries one of this case's file words (the test made it)."""
    for p in new_host(before, words):
        if any(w in os.path.basename(p) for w in words):
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p, ignore_errors=True)
            else:
                os.unlink(p)


def sh(argv, env, timeout):
    p = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    return p.returncode, p.stdout.decode(errors="replace")


class Job:
    def __init__(self, cfg, args, tmpdir, extra=None, xdg=None, bound=90):
        e = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", "/"), "DXRUN_QEMU": cfg["QEMU"], "DXRUN_CACHE": "0"}
        if tmpdir:
            e["TMPDIR"] = tmpdir
        if xdg:
            e["XDG_RUNTIME_DIR"] = xdg
        e.update(extra or {})
        self.argv = ["timeout", "-k", "2", str(bound), cfg["QEMU"], "-cpu", CPU, cfg["dxrun"], "-r", cfg["DXROOT"], cfg["probe"]] + args
        self.p = subprocess.Popen(self.argv, env=e, cwd=cfg["work"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  start_new_session=True, text=True)

    def finish(self, timeout=120):
        try:
            out, _ = self.p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.killgroup()
            out, _ = self.p.communicate()
        return self.p.returncode, out

    def killgroup(self):
        """SIGKILL to the process group this job started (a suspended child waits for a debugger that never comes)."""
        try:
            os.killpg(self.p.pid, signal.SIGKILL)
        except OSError:
            pass


def rmtree(p):
    shutil.rmtree(p, ignore_errors=True)


def case_files(cfg):
    base = tempfile.mkdtemp(prefix="files.", dir=cfg["work"])
    tag = "t902f" + os.path.basename(base)[-6:]
    before = host_entries()
    rc, out = Job(cfg, ["files", tag], base).finish()
    m = re.search(r"^tmp=(.*)$", out, re.M)
    run = m.group(1) if m else ""
    check("files: the job ran", rc == 0 and "wrote 4 files" in out, (rc, out[-400:]))
    check("files: DXRUN_TMP is $TMPDIR/dxrun.<pid>", re.fullmatch(re.escape(base) + r"/dxrun\.\d+", run) is not None, run or "no DXRUN_TMP in the child")
    tmp_part = out.split("--tmp")[-1].split("--var-tmp")[0] if "--tmp" in out else ""
    var_part = out.split("--var-tmp")[-1] if "--var-tmp" in out else ""
    check("files: /tmp and /private/tmp files were in the run folder while it ran", tag + "-0" in tmp_part and tag + "-2" in tmp_part, out[-400:])
    check("files: /var/tmp and /private/var/tmp files were in the run folder while it ran", tag + "-1" in var_part and tag + "-3" in var_part, out[-400:])
    check("files: the run folder is removed at exit", bool(run) and not os.path.exists(run), run)
    check("files: TMPDIR is empty after the run", os.listdir(base) == [], os.listdir(base))
    check("files: no new dxrun entry or job file in the host's /tmp or /var/tmp", not new_host(before, [tag]), new_host(before, [tag]))
    purge(before, [tag])
    rmtree(base)


LAUNCHD_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


def env_lines(out):
    return dict(re.findall(r"^(PATH|TMPDIR|confstr|child PATH|child TMPDIR)=(.*)$", out, re.M))


def case_env(cfg):
    """10.INIX-922: the Darwin process environment of the Mac (Mac run 45620912480: the runner's PATH entries, then launchd's default tail;
    TMPDIR is confstr's string; `cat` by name exits 0). The host's entries stay, so a Darwin program finds the host tools it runs by name."""
    host_path = "/nonexistent922/bin:/usr/bin"
    base = tempfile.mkdtemp(prefix="env.", dir=cfg["work"])
    # no TMPDIR on the host: TMPDIR is the Mac's; PATH is the host's, with /bin and /sbin added
    rc, out = Job(cfg, ["env"], None, extra={"PATH": host_path}).finish()
    v = env_lines(out)
    check("env: the job ran and cat by name opened a file in the temp directory", rc == 0 and "file_made 1 cat_by_name spawn 0 exit 0" in out, (rc, out[-500:]))
    check("env: PATH is the host's entries and /bin:/sbin", v.get("PATH") == host_path + ":/bin:/sbin", v.get("PATH"))
    cs = v.get("confstr", "")
    if cs:
        check("env: TMPDIR is confstr's per-user temp directory", v.get("TMPDIR") == cs and cs.startswith("/var/folders/") and cs.endswith("/T/"), (v.get("TMPDIR"), cs))
    else:
        print("skip env: no writable per-user temp directory in this root, TMPDIR stays unset")
    check("env: a child shell has the same PATH and TMPDIR", v.get("child PATH") == v.get("PATH") and v.get("child TMPDIR") == v.get("TMPDIR"), out[-300:])
    # a host TMPDIR is the caller's choice and stays (dxrun's run folder of 10.INIX-902 depends on it)
    rc, out = Job(cfg, ["env"], base, extra={"PATH": host_path}).finish()
    v = env_lines(out)
    check("env: a host TMPDIR is kept", rc == 0 and v.get("TMPDIR") == base and v.get("PATH") == host_path + ":/bin:/sbin", (rc, v))
    # a PATH that has /bin and /sbin (a launchctl.py job with the plist's PATH) is not changed
    plist_path = "/opt/922/bin:/usr/bin:/bin:/sbin"
    rc, out = Job(cfg, ["env"], None, extra={"PATH": plist_path}).finish()
    v = env_lines(out)
    check("env: a PATH with /bin and /sbin is kept as it is", rc == 0 and v.get("PATH") == plist_path and "cat_by_name spawn 0 exit 0" in out, (rc, v.get("PATH"), out[-300:]))
    rmtree(base)


def case_shared(cfg):
    base = tempfile.mkdtemp(prefix="shared.", dir=cfg["work"])
    shared = os.path.join(base, "dxrun-s.shared")
    os.mkdir(shared, 0o700)
    tag = "t902s" + os.path.basename(base)[-6:]
    before = host_entries()
    rc1, out1 = Job(cfg, ["files", tag + "a"], base, {"DXRUN_TMP": shared}).finish()
    rc2, out2 = Job(cfg, ["files", tag + "b"], base, {"DXRUN_TMP": shared}).finish()
    check("shared: both trees ran", rc1 == 0 and rc2 == 0, (rc1, rc2, out1[-200:], out2[-200:]))
    check("shared: the second tree sees the first tree's Darwin /tmp file", tag + "a-0" in out2 and tag + "b-0" in out2, out2[-400:])
    check("shared: the folder a tree did not make is not removed", os.path.isdir(shared) and os.path.exists(os.path.join(shared, "tmp", tag + "a-0")), os.listdir(base))
    check("shared: no second run folder was made", os.listdir(base) == ["dxrun-s.shared"], os.listdir(base))
    check("shared: no new dxrun entry or job file in the host's /tmp or /var/tmp", not new_host(before, [tag]), new_host(before, [tag]))
    purge(before, [tag])
    rmtree(base)


def xdg_dir():
    d = "/run/user/%d" % UID
    return d if os.path.isdir(d) and os.access(d, os.W_OK) else None


def case_bridge(cfg):
    with tempfile.TemporaryDirectory(prefix="tmp902-host.", dir="/tmp") as host:
        engine = os.path.join(host, "engine")
        os.mkdir(engine)
        runtime = os.path.join(engine, "dotnet")
        shutil.copy2(cfg["probe"], runtime)
        alias = os.path.join(engine, "dotnet-link")
        os.symlink("dotnet", alias)
        shared = os.path.join(cfg["work"], "bridge-session")
        mapped_parent = os.path.join(shared, "tmp", os.path.basename(host))
        os.makedirs(mapped_parent)
        bridge = os.path.join(mapped_parent, "engine")
        extra = {"DXRUN_TMP": shared, "DOTNET_ROOT": engine}
        for suffix in ("", "/", "//"):
            os.symlink(engine + suffix, bridge)
            rc, out = Job(dict(cfg, probe=runtime), ["executable-path", runtime, alias], cfg["work"], extra).finish()
            check("bridge: executable path APIs resolve the runtime with target suffix %r" % suffix, rc == 0, (rc, out))
            os.unlink(bridge)


def case_sun(cfg):
    xdg = xdg_dir()
    if not xdg:
        print("skip sun: no writable /run/user/%d (the short links need $XDG_RUNTIME_DIR or a short TMPDIR)" % UID)
        return
    base = tempfile.mkdtemp(prefix="sun.", dir=cfg["work"])
    tag = "t902u" + os.path.basename(base)[-6:]
    before = host_entries()
    links_before = set(glob.glob(xdg + "/dxrun-sun/*"))
    rc, out = Job(cfg, ["sun", tag], base, xdg=xdg).finish()
    check("sun: a socket with a host path over 108 bytes binds, listens and connects", rc == 0 and "bind 0" in out and "connect 0" in out, (rc, out[-300:]))
    check("sun: no new dxrun entry or job file in the host's /tmp or /var/tmp", not new_host(before, [tag]), new_host(before, [tag]))
    left = [p for p in set(glob.glob(xdg + "/dxrun-sun/*")) - links_before if os.path.islink(p) and base in os.readlink(p)]
    check("sun: the short links into the run folder are removed with it", not left, left)
    for p in left:
        os.unlink(p)
    purge(before, [tag])
    rmtree(base)


def socket_of(pid, run):
    return glob.glob(os.path.join(run, "dxrun.*", "gdb.%d" % pid))


def case_gdb(cfg, long_path):
    xdg = xdg_dir()
    if long_path and not xdg:
        print("skip gdb with a long TMPDIR: no writable /run/user/%d for the short link" % UID)
        return
    if not long_path and not xdg:
        print("skip gdb with a short TMPDIR: no writable /run/user/%d to make a short TMPDIR in" % UID)
        return
    # the short case needs a TMPDIR short enough for DXRUN_TMP/gdb.<pid> to fit sun_path: a folder in /run/user/<uid>, not in /tmp; the long case a long one
    base = tempfile.mkdtemp(prefix="gdb.", dir=cfg["work"] if long_path else xdg)
    if long_path:  # a run folder whose gdb.<pid> path cannot fit sun_path (107 bytes)
        pad = max(1, 100 - len(base) - len("/dxrun.1234567"))
        base = os.path.join(base, "d" * pad)
        os.makedirs(base)
    name = "gdb" + ("-long" if long_path else "")
    before = host_entries()
    job = Job(cfg, ["gdb", "10"], base, {"DXRUN_TASKPORTS": "1"}, xdg=xdg)
    pid = None
    try:
        line = job.p.stdout.readline()
        m = re.search(r"spawn 0 pid (\d+)", line)
        check(name + ": the suspended child started", m is not None, line)
        if m:
            pid = int(m.group(1))
            end = time.time() + 20
            found = []
            where = (xdg + "/dxrun-sun/*/gdb.%d" % pid) if long_path else None
            while time.time() < end and not found:
                found = glob.glob(where) if long_path else socket_of(pid, base)
                legacy = "/tmp/dxrun-gdb.%d" % pid
                if os.path.exists(legacy):
                    break
                time.sleep(0.2)
            check(name + (": the stub socket is behind a short link" if long_path else ": the stub socket gdb.<pid> is in the run folder"), bool(found), found or "not seen in 20 s")
            check(name + ": no gdb socket in the host's /tmp", not os.path.exists("/tmp/dxrun-gdb.%d" % pid), "/tmp/dxrun-gdb.%d exists" % pid)
        rc, out = job.finish(60)
        check(name + ": the parent job ended", rc == 0, (rc, out[-300:]))
        if long_path:
            left = [p for p in glob.glob(xdg + "/dxrun-sun/*") if os.path.islink(p) and base in os.readlink(p)]
            check(name + ": the short link to the run folder is removed with it", not left, left)
            for p in left:
                os.unlink(p)
    finally:
        job.killgroup()
        job.p.wait()
        if pid is not None:
            legacy = "/tmp/dxrun-gdb.%d" % pid
            bad = new_host(before, [], [pid])
            check(name + ": no new dxrun entry or pid-named entry in the host's /tmp or /var/tmp", not bad, bad)
            if os.path.exists(legacy):
                os.unlink(legacy)   # what an old dxrun left; the test made it, so it removes it
    top = base if not long_path else os.path.dirname(base)
    rmtree(top)


def main():
    cfg = need()
    args = sys.argv[1:]
    prebuilt = None
    if args[:1] == ["--dxrun"] and len(args) == 2:
        prebuilt = os.path.abspath(args[1])
    elif args:
        sys.exit(__doc__)
    tmpbase = os.environ.get("TMPDIR") or os.environ.get("INIX_TEST_TMPDIR")
    if not tmpbase:
        sys.exit("selftest_tmp902: set TMPDIR (a folder that is not /tmp: the test shows that dxrun leaves /tmp alone)")
    global WORK
    work = tempfile.mkdtemp(prefix="tmp902.", dir=tmpbase)
    WORK = work
    cfg["work"] = work
    try:
        if prebuilt:
            cfg["dxrun"] = prebuilt
        else:
            cfg["dxrun"] = os.path.join(work, "dxrun")
            rc, out = sh(["timeout", "600", "sh", os.path.join(HERE, "build.sh"), cfg["dxrun"]], dict(os.environ, CC=cfg["CLANG"]), 700)
            if rc:
                sys.exit("selftest_tmp902: build.sh failed:\n" + out[-1500:])
        cfg["probe"] = os.path.join(work, "tmp902")
        rc, out = sh(["timeout", "300", cfg["CLANG"], "--target=arm64-apple-macos15.0", "-isysroot", cfg["SDK"], "-fuse-ld=lld", "-O1", "-o", cfg["probe"],
                      os.path.join(HERE, "fixtures", "tmp902.c")], os.environ, 400)
        if rc:
            sys.exit("selftest_tmp902: cannot build the probe:\n" + out[-1500:])
        case_files(cfg)
        case_env(cfg)
        case_shared(cfg)
        case_bridge(cfg)
        case_sun(cfg)
        case_gdb(cfg, False)
        case_gdb(cfg, True)
    finally:
        rmtree(work)
    if fails:
        print("selftest_tmp902: %d check(s) failed: %s" % (len(fails), "; ".join(fails)))
        sys.exit(1)
    print("selftest_tmp902: ok")


main()
