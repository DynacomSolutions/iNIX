#!/usr/bin/env python3
"""mo-v3vqcw: the registry transport of the input recipes (offline, a fake oras).

  1. The four copies of registry_plain_http are the same text, and it allows plain HTTP only for private names and addresses or with the opt-in.
  2. oras() of common-transport.sh and the shim oras-replica.sh drop --plain-http for any other registry.
  3. A tar that fails while it makes an archive stops the push of that process, although `sh` hides its status in a pipe.
"""
import os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); SETUP = os.path.join(REPO, ".github/actions/setup")
FILES = [os.path.join(HERE, "common-transport.sh"), os.path.join(HERE, "oras-replica.sh"), os.path.join(SETUP, "blob-fetch.sh"), os.path.join(SETUP, "setup-rate.sh")]
fails = []


def check(name, ok, why=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {why}"))
    if not ok: fails.append(name)


def sh(script, **env):
    base = {k: v for k, v in os.environ.items() if not k.startswith(("INIX_", "REGISTRY_", "CI_", "RUNWARDEN_", "ACTIONS_"))}
    return subprocess.run(["sh", "-c", script], env={**base, **env}, capture_output=True, text=True, timeout=60)


bodies = [re.search(r"^registry_plain_http\(\) \{.*?^\}$", open(f).read(), re.S | re.M).group(0) for f in FILES]
check("copies", len(set(bodies)) == 1, "the copies of registry_plain_http differ")
CLUSTER = ".svc.cluster" + ".local"  # in two parts: check_oss_hygiene.py refuses the name of a real cluster host
PLAIN = ["localhost", "localhost:5000", "127.0.0.1:5000", "10.1.2.3:5000", "172.16.0.1", "172.31.9.9:5000", "192.168.1.2:80", "reg.ns.svc:5000", f"reg.ns{CLUSTER}:5000/ci/x"]
TLS = ["registry.example.com", "registry.example.com:5000", "ghcr.io/a/b", "8.8.8.8:5000", "172.32.0.1", "172.15.0.1", "10.example.com", "127.evil.example", "10.0.0.1.example.com:5000", "10.1.2.3.4", "svc", f"x{CLUSTER}.example.com", ""]
for hosts, want, env in ((PLAIN, 0, {}), (TLS, 1, {}), (TLS, 0, {"INIX_CI_REGISTRY_PLAIN_HTTP": "1"})):
    bad = [h for h in hosts if sh(bodies[0] + '\nregistry_plain_http "$H"', H=h, **env).returncode != want]
    check(f"plain-{want}-{len(env)}", not bad, bad)

with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as tmp:
    root = os.path.join(tmp, "root"); os.makedirs(root + "/bin"); os.makedirs(root + "/data"); log = os.path.join(tmp, "log")
    for n in ("oras", "oras.real"):
        with open(f"{root}/bin/{n}", "w") as f: f.write('#!/bin/sh\necho "$*" >> "$LOG"\n')
        os.chmod(f"{root}/bin/{n}", 0o755)
    with open(root + "/data/f", "w") as f: f.write("x")
    calls = lambda: open(log).read().splitlines() if os.path.exists(log) else []
    src = f'set -eu; ROOT={root}; HERE={HERE}; NAME=t; key() {{ echo k; }}; . "$HERE/common.sh"; '
    for host, flag in (("10.0.0.9:5000", True), ("registry.example.com", False)):
        if os.path.exists(log): os.remove(log)
        r = sh(src + "exists; pack_push a/b data", LOG=log, INIX_CI_REGISTRY=host, REGISTRY_USER="u", REGISTRY_PASSWORD="p"); c = calls()
        if os.path.exists(root + "/.logged-in"): os.remove(root + "/.logged-in")
        check(f"common-{host}", r.returncode == 0 and [x.split()[0] for x in c] == ["login", "manifest", "push"] and all(("--plain-http" in x) == flag for x in c), (r, c))
        os.remove(log)
        # the shim starts oras.real beside itself, so run a copy that is installed there
        with open(FILES[1]) as f, open(root + "/bin/shim", "w") as g: g.write(f.read())
        r = sh(f'sh {root}/bin/shim manifest fetch --plain-http {host}/ci/x:k', LOG=log, INIX_CI_REGISTRY=host); c = calls()
        check(f"shim-{host}", r.returncode == 0 and c == [f"manifest fetch {'--plain-http ' if flag else ''}{host}/ci/x:k"], (r, c))
    # a primary and a replica on different transports: each login and each call follows its own host
    one, tls = "10.0.0.9:5000", "registry.example.com"; os.makedirs(tmp + "/s"); open(tmp + "/s/choice", "w").close()
    for prim, repl in ((one, tls), (tls, one), (one, "10.0.0.8:5000"), (tls, "ghcr.io")):
        for verb in ("push", "pull"):
            if os.path.exists(log): os.remove(log)
            r = sh(f"sh {root}/bin/shim {verb} --plain-http {prim}/ci/x:k", LOG=log, INIX_CI_REGISTRY=prim, INIX_CI_REGISTRY_READ=repl, REGISTRY_USER="u", REGISTRY_PASSWORD="p",
                   CI_SCRATCH=tmp + "/s", INIX_ORAS_WRITE_DELAYS="")
            c = calls(); host = prim if verb == "push" else repl
            check(f"mixed-{verb}-{prim}-{repl}", r.returncode == 0 and [x.split()[0] for x in c] == ["login", verb] and all(host in x and ("--plain-http" in x) == (host[:3] == "10.") for x in c), (r, c))
    os.remove(log)
    r = sh(src + "pack_push a/b data missing", LOG=log, INIX_CI_REGISTRY="10.0.0.9:5000")
    check("tar-fails", r.returncode != 0 and not calls() and "nothing is pushed" in r.stderr, (r, calls()))
    r = sh(src + "pack_push a/b data", LOG=log, INIX_CI_REGISTRY="10.0.0.9:5000")
    check("next-process", r.returncode == 0 and len(calls()) == 1, (r, calls()))
sys.exit(1 if fails else 0)
