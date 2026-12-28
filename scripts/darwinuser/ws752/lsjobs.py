#!/usr/bin/env python3
"""14.INIX-892: the LaunchServices and CoreServices daemons of the Darwin root as lshost jobs, for the WindowServer stand-in's events phase.
  python3 -I lsjobs.py ROOT
  python3 -I lsjobs.py --self-test      (offline: a made-up root, the job lines, the empty coreservicesd, a missing plist)
prints shell for `eval`: the array JARGV (the programs of lshost's command line, `--` between them) and the `export` lines of lshost's settings
(mac688.py's `maclab` job set: coreservicesd, launchservicesd, the lsd agent and dirhelper, each with the MachServices names of its plist in the root).
Apple's daemons run as shipped. The one fix: /System/Library/CoreServices/coreservicesd is a symlink on a Mac, and the root's copy of it is an empty
file (root/system.txt fetches it with `get`), so the job runs the real file in CarbonCore's Support folder when the first is empty."""
import os, shlex, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import mac688  # noqa: E402  (scripts/darwinuser/mac688.py: job_of, lshost_env, JOBS)

CS = "/System/Library/CoreServices/coreservicesd"
SUPPORT = "/System/Library/Frameworks/CoreServices.framework/Versions/A/Frameworks/CarbonCore.framework/Versions/A/Support/coreservicesd"


def jobs_of(root):
    jobs = []
    for pl in mac688.JOBS["maclab"]:
        f = os.path.join(root, pl.lstrip("/"))
        if not os.path.isfile(f):
            sys.exit(f"lsjobs: the root has no {pl}")
        jobs.append(mac688.job_of(open(f, "rb").read(), pl))
    for j in jobs:
        if j["argv"][0] == CS and os.path.getsize(root + CS) == 0:
            j["argv"][0] = SUPPORT
    for j in jobs:
        if not os.path.isfile(root + j["argv"][0]):
            sys.exit(f"lsjobs: the root has no {j['argv'][0]}")
    return jobs


def launch(root):
    jobs = jobs_of(root)
    argv = []
    for i, j in enumerate(jobs):
        argv += (["--"] if i else []) + j["argv"]
    return argv, mac688.lshost_env(jobs)


def shell(root):
    argv, env = launch(root)
    out = ["JARGV=(" + " ".join(shlex.quote(a) for a in argv) + ")"]
    out += [f"export {k}={shlex.quote(v)}" for k, v in env.items()]
    return "\n".join(out)


def self_test():
    import plistlib, subprocess, tempfile
    ok = True

    def check(name, cond):
        nonlocal ok
        print(("ok   " if cond else "FAIL ") + name)
        ok = ok and bool(cond)

    def put(root, path, data=b"x"):
        f = os.path.join(root, path.lstrip("/"))
        os.makedirs(os.path.dirname(f), exist_ok=True)
        open(f, "wb").write(data)

    plists = {"/System/Library/LaunchDaemons/com.apple.coreservicesd.plist": {"Label": "com.apple.coreservicesd", "ProgramArguments": [CS], "MachServices": {"com.apple.CoreServices.coreservicesd": True}},
              "/System/Library/LaunchDaemons/com.apple.coreservices.launchservicesd.plist": {"Label": "l", "ProgramArguments": ["/System/Library/CoreServices/launchservicesd"], "MachServices": {"com.apple.coreservices.launchservicesd": True}},
              "/System/Library/LaunchAgents/com.apple.lsd.plist": {"Label": "lsd", "ProgramArguments": ["/usr/libexec/lsd"], "MachServices": {"com.apple.lsd.modifydb": True, "com.apple.lsd.mapdb": True}},
              "/System/Library/LaunchDaemons/com.apple.bsd.dirhelper.plist": {"Label": "d", "ProgramArguments": ["/usr/libexec/dirhelper"], "MachServices": {"com.apple.bsd.dirhelper": True}}}
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None) as root:
        for pl, d in plists.items():
            put(root, pl, plistlib.dumps(d, fmt=plistlib.FMT_BINARY))
        for prog in ("/System/Library/CoreServices/launchservicesd", "/usr/libexec/lsd", "/usr/libexec/dirhelper", SUPPORT):
            put(root, prog)
        put(root, CS, b"")   # the empty file that `get` makes of the symlink
        out = shell(root)
        check("the empty coreservicesd runs from CarbonCore's Support folder", "JARGV=(" + SUPPORT + " -- /System/Library/CoreServices/launchservicesd -- /usr/libexec/lsd -- /usr/libexec/dirhelper)" in out)
        check("lshost serves each MachServices name, checked in by the job that owns it",
              "export LSHOST_SERVICES=4" in out and "com.apple.lsd.mapdb$" in out and "com.apple.lsd.modifydb$" in out and "LSHOST_CHECKIN=" in out and "0=com.apple.CoreServices.coreservicesd" in out)
        check("the services that run as root are the daemons, not the lsd agent", "DXRUN_ROOT_PROGS=" in out and SUPPORT in out.split("DXRUN_ROOT_PROGS=")[1] and "/usr/libexec/lsd" not in out.split("DXRUN_ROOT_PROGS=")[1])
        put(root, CS, b"real")
        check("a coreservicesd that is not empty runs where its plist says", "JARGV=(" + CS + " --" in shell(root))
        # shell output must be valid for eval: a quoted name with a space or a quote survives
        d = plists["/System/Library/LaunchAgents/com.apple.lsd.plist"]; d["MachServices"] = {"a b'c": True}
        put(root, "/System/Library/LaunchAgents/com.apple.lsd.plist", plistlib.dumps(d))
        r = subprocess.run(["bash", "-c", shell(root) + '\nprintf "%s" "$LSHOST_NAMES"'], stdout=subprocess.PIPE, text=True)
        check("a name with a space and a quote is quoted for the shell", "a b'c$" in r.stdout)
        os.remove(os.path.join(root, "System/Library/LaunchDaemons/com.apple.bsd.dirhelper.plist"))
        try:
            shell(root); missing = False
        except SystemExit as e:
            missing = "dirhelper.plist" in str(e)
        check("a root without a job plist stops with its name", missing)
        os.remove(os.path.join(root, "usr/libexec/lsd")); put(root, "/System/Library/LaunchDaemons/com.apple.bsd.dirhelper.plist", plistlib.dumps(plists["/System/Library/LaunchDaemons/com.apple.bsd.dirhelper.plist"]))
        try:
            shell(root); missing = False
        except SystemExit as e:
            missing = "/usr/libexec/lsd" in str(e)
        check("a root without a job program stops with its name", missing)
    print("self-test: " + ("ok" if ok else "FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        sys.exit(self_test())
    if len(sys.argv) != 2:
        sys.exit("usage: lsjobs.py ROOT | --self-test")
    print(shell(sys.argv[1]))
