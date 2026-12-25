#!/usr/bin/env python3
"""14.INIX-809: the simulator runtime in the layout of a real .simruntime (python3 -I selftest_simroot_layout.py; a few seconds, no network).

dyld_sim finds an accessibility bundle outside its shared cache only when the path holds simruntime/Contents/Resources/RuntimeRoot. Cases:
  helper     simroot-layout.sh on a root with read-only files: the real folder is Runtime.simruntime/Contents/Resources/RuntimeRoot, RuntimeRoot is a
             relative symlink to it, contents intact, the real path printed; a second run changes nothing; a stranger state is refused
  unpack     root-unpack.sh simroot on a node cache that an older iNIX left (.ready, RuntimeRoot a folder): moved on the next pull, path printed
  pack       the lists and the tar members for a plain root and for the moved root are the same (RuntimeRoot/... names, RuntimeRoot a folder)
  simlaunch  real_root() gives the real path, and a warning when it has no simruntime layout
  simrun     sim-run's env for the child (DYLD_ROOT_PATH, SIMULATOR_ROOT, IPHONE_SIMULATOR_ROOT) is the real path when SIMROOT is the symlink
  setup      setup.sh exports SIMROOT from the helper's real path
"""
import importlib.util, os, shutil, stat, subprocess, sys, tarfile, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
LAYOUT = os.path.join(HERE, "simroot-layout.sh")
SETUP = os.path.join(REPO, ".github", "actions", "setup")
REL = "Runtime.simruntime/Contents/Resources/RuntimeRoot"
bad = []


def case(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (": " + detail if detail else ""), flush=True)
    if not cond:
        bad.append(name)


def run(*a, env=None):
    return subprocess.run(list(a), capture_output=True, text=True, env=env, timeout=120)


def make_root(base):
    """A simroot root/ as root-unpack.sh leaves it: files read-only, folders writable."""
    os.makedirs(base)
    files = {".inix-simroot": "key k\n", "Developer/Library/Frameworks/XCTest.framework/XCTest": "xctest",
             "RuntimeRoot/System/Library/Caches/com.apple.dyld/dyld_sim_shared_cache_arm64": "cache",
             "RuntimeRoot/System/Library/PrivateFrameworks/Alpha.framework/en.lproj/Localizable.strings": "en",
             "RuntimeRoot/System/Library/PrivateFrameworks/Alpha.framework/fr.lproj/Localizable.strings": "fr",
             "RuntimeRoot/System/Library/PrivateFrameworks/Zulu.framework/Info.plist": "zulu",
             "RuntimeRoot/System/Library/Frameworks/Foundation.framework/Info.plist": "foundation",
             "RuntimeRoot/usr/lib/libfoo.dylib": "foo", "RuntimeRoot/hi.txt": "hi\n"}
    for p, t in files.items():
        q = os.path.join(base, p); os.makedirs(os.path.dirname(q), exist_ok=True)
        open(q, "w").write(t); os.chmod(q, 0o444)
    os.symlink("Foundation.framework", os.path.join(base, "RuntimeRoot/System/Library/Frameworks/FoundationLink.framework"))
    return files


def tar_members(root, lists, transform):
    names = []
    for n in range(4):
        out = os.path.join(lists, "t%d.tar" % n)
        cmd = ["tar", "-C", root] + ([transform] if transform else []) + ["--null", "--no-recursion", "-T", os.path.join(lists, "layer-%d.list" % n), "-cf", out]
        r = run(*cmd)
        if r.returncode: sys.exit("tar: " + r.stderr)
        with tarfile.open(out) as t:
            names += [(n, m.name.rstrip("/"), m.type) for m in t.getmembers()]
    return sorted(names)


def main():
    tmp = os.environ.get("TMPDIR") or tempfile.gettempdir()
    t = tempfile.mkdtemp(prefix="selftest-simroot-layout-", dir=tmp)
    try:
        # helper
        r1 = os.path.join(t, "r1", "root"); files = make_root(r1)
        os.chmod(os.path.join(r1, "RuntimeRoot"), 0o555)   # a folder that cannot take a new parent unless made writable
        r = run("sh", LAYOUT, r1)
        real = os.path.join(r1, REL)
        ok = (r.returncode == 0 and r.stdout.strip() == real and os.path.isdir(real) and not os.path.islink(real)
              and os.path.islink(os.path.join(r1, "RuntimeRoot")) and os.readlink(os.path.join(r1, "RuntimeRoot")) == REL
              and all(open(os.path.join(r1, p)).read() == t_ for p, t_ in files.items() if p.startswith("RuntimeRoot/") or p == ".inix-simroot")
              and os.path.realpath(os.path.join(r1, "RuntimeRoot")) == real
              and os.path.isfile(os.path.join(real, "hi.txt")) and not os.access(os.path.join(real, "hi.txt"), os.W_OK))
        before = sorted(os.listdir(r1))
        r2 = run("sh", LAYOUT, r1)
        ok2 = r2.returncode == 0 and r2.stdout.strip() == real and sorted(os.listdir(r1)) == before and os.readlink(os.path.join(r1, "RuntimeRoot")) == REL
        r3 = run("sh", LAYOUT, os.path.join(t, "nope"))
        empty = os.path.join(t, "empty"); os.makedirs(empty)
        r4 = run("sh", LAYOUT, empty)
        case("helper", ok and ok2 and r3.returncode != 0 and r4.returncode != 0, "%s %s %s | %s | %s" % (r.returncode, r.stdout.strip(), r.stderr.strip()[-200:], r2.stderr.strip()[-200:], r4.stderr.strip()[-100:]))

        # unpack: an older iNIX's node cache, ready, RuntimeRoot a folder
        key = run("sh", os.path.join(HERE, "simroot-inputs.sh"), "key").stdout.strip()
        cache = os.path.join(t, "nodecache"); d = os.path.join(cache, key)
        make_root(os.path.join(d, "root")); open(os.path.join(d, ".ready"), "w").close()
        env = {**{k: v for k, v in os.environ.items() if k != "INIX_CI_PR_PREFIX"}, "INIX_SIMROOT_CACHE": cache, "INIX_SIMROOT_ROOT": os.path.join(t, "ru-root"), "INIX_CI_REGISTRY": "127.0.0.1:1", "INIX_CI_REGISTRY_READ": ""}
        r = run("sh", os.path.join(HERE, "root-unpack.sh"), "simroot", env=env)
        rr = os.path.join(d, "root")
        case("unpack", r.returncode == 0 and r.stdout.strip() == rr and os.path.isdir(os.path.join(rr, REL)) and os.path.islink(os.path.join(rr, "RuntimeRoot"))
             and open(os.path.join(rr, "RuntimeRoot/hi.txt")).read() == "hi\n", "rc %s out %r %s" % (r.returncode, r.stdout.strip(), r.stderr.strip()[-300:]))

        # pack: the same lists and members from a plain root and from the moved one
        plain = os.path.join(t, "p", "root"); make_root(plain)
        moved = os.path.join(t, "m", "root"); make_root(moved); run("sh", LAYOUT, moved)
        lp, lm = os.path.join(t, "lp"), os.path.join(t, "lm"); os.makedirs(lp); os.makedirs(lm)
        a = run("python3", "-I", os.path.join(SETUP, "simroot_trim.py"), plain, lp)
        b = run("python3", "-I", os.path.join(SETUP, "simroot_pack_lists.py"), moved, lm, REL)
        if a.returncode or b.returncode:
            case("pack", False, "trim %s %s | pack-lists %s %s" % (a.returncode, a.stderr[-200:], b.returncode, b.stderr[-300:]))
        else:
            mp = tar_members(plain, lp, None)
            mm = tar_members(moved, lm, "--transform=s,^%s,RuntimeRoot," % REL)
            top = [m for m in mm if m[1] == "RuntimeRoot"]
            case("pack", mp == mm and len(mp) > 10 and top and all(m[2] == tarfile.DIRTYPE for m in top) and not any("simruntime" in m[1] for m in mm)
                 and not any(m[1].startswith("RuntimeRoot/System/Library/PrivateFrameworks/Alpha.framework/fr.lproj") for m in mm),
                 "plain %d members, moved %d; only plain %s; only moved %s" % (len(mp), len(mm), [m for m in mp if m not in mm][:3], [m for m in mm if m not in mp][:3]))
        # simroot-cache.sh pack must use them
        sc = open(os.path.join(SETUP, "simroot-cache.sh")).read()
        case("pack-wired", "simroot_pack_lists.py" in sc and "--transform" in sc)

        # simlaunch
        spec = importlib.util.spec_from_file_location("simlaunch", os.path.join(REPO, "scripts", "darwinuser", "simlaunch.py"))
        sl = importlib.util.module_from_spec(spec); spec.loader.exec_module(sl)
        sym = os.path.join(moved, "RuntimeRoot")
        rrr = getattr(sl, "real_root", None)
        src = open(os.path.join(REPO, "scripts", "darwinuser", "simlaunch.py")).read()
        case("simlaunch", rrr is not None and rrr(sym) == os.path.join(moved, REL) and rrr(os.path.join(moved, REL)) == os.path.join(moved, REL)
             and 'real_root(need("SIMROOT"))' in src and "DYLD_ROOT_PATH\": simroot" in src)
        if rrr:
            import io, contextlib
            e = io.StringIO()
            with contextlib.redirect_stderr(e):
                rrr(os.path.join(plain, "RuntimeRoot"))
            case("simlaunch-warn", "accessibility bundles will not load" in e.getvalue() and e.getvalue().count("\n") == 1)

        # simrun: a stub run.sh next to a copy of simrun.sh prints the env the child gets
        sd = os.path.join(t, "sr"); os.makedirs(sd)
        shutil.copy(os.path.join(REPO, "scripts", "darwinuser", "simrun.sh"), os.path.join(sd, "simrun.sh"))
        open(os.path.join(sd, "run.sh"), "w").write("env\n")
        r = run("sh", os.path.join(sd, "simrun.sh"), "5", "x", env={**os.environ, "SIMROOT": sym, "SIMHOME": os.path.join(t, "home"), "DXRUN": "/x", "DXROOT": "/y"})
        want = os.path.join(moved, REL)
        envs = dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)
        r5 = run("sh", os.path.join(sd, "simrun.sh"), "5", "x", env={**os.environ, "SIMROOT": os.path.join(plain, "RuntimeRoot"), "SIMHOME": os.path.join(t, "home"), "DXRUN": "/x", "DXROOT": "/y"})
        case("simrun", r.returncode == 0 and all(envs.get(k) == want for k in ("DYLD_ROOT_PATH", "SIMULATOR_ROOT", "IPHONE_SIMULATOR_ROOT")) and not r.stderr.strip()
             and "accessibility bundles will not load" in r5.stderr, "rc %s %s %s" % (r.returncode, {k: envs.get(k) for k in ("DYLD_ROOT_PATH", "SIMULATOR_ROOT")}, r.stderr.strip()[-200:]))

        # setup
        s = open(os.path.join(SETUP, "setup.sh")).read()
        case("setup", 'SR=$(sh "$REPO/scripts/ci/simroot-layout.sh" "$simroot")' in s and 'echo "SIMROOT=$SR"' in s and '[ -z "$simroot" ] || echo "SIMROOT_HOME=$simroot"' in s and 'echo "SIMROOT=$simroot/RuntimeRoot"' not in s)
    finally:
        subprocess.run(["chmod", "-R", "u+w", t]); shutil.rmtree(t, ignore_errors=True)
    print("simroot-layout self-test: %s" % ("%d failed: %s" % (len(bad), ", ".join(bad)) if bad else "all passed"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
