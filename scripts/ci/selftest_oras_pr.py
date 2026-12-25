#!/usr/bin/env python3
"""152.654: the oras shim (oras-replica.sh) with INIX_CI_PR_PREFIX (python3 -I selftest_oras_pr.py; offline, about 2 s, exits 1 on a failure).

A run with no release login (a pull request) must never write ci/inix-*, which main jobs and consumers read. The pod account of such a run writes
dynacomsolutions/inix-pr/NAME instead. oras.real here is a script that logs its arguments and "has" the references listed in FAKE_HAVE, so no registry is needed:
  off        no prefix (main, release runs): every call reaches oras.real unchanged
  push       a push of PRIMARY/ci/NAME:KEY goes to PRIMARY/PREFIX/NAME:KEY, and no call ever names PRIMARY/ci/ for a write
  tag        the same for oras tag (setup.sh protect), the new tag unchanged
  read-main  a read that ci/NAME can serve is one call, on ci/NAME (main's copy is preferred)
  read-pr    a read that only PREFIX/NAME can serve: two calls (ci/NAME, then PREFIX/NAME), exit 0
  read-none  neither has it: two calls, exit 1
  other      login and a reference outside ci/ are not rewritten
  replica    with a replica set, the rewritten read still goes through the replica logic (host rewritten, primary fallback)
  keep-tag   a 0.0.0-KEY tag that the primary does not have is not asked of the replica
"""
import http.server, os, shutil, subprocess, sys, tempfile, threading

HERE = os.path.dirname(os.path.abspath(__file__))
P = "reg.test:5000"
PFX = "dynacomsolutions/inix-pr"
FAKE = r"""#!/bin/sh
echo "$*" >> "$FAKE_LOG"
case "$1${2:+ $2}" in
pull* | "manifest fetch"* | "blob fetch"* | resolve* | discover* | "repo tags"*)
  for a in "$@"; do case $a in *"$FAKE_HAVE"*) [ -z "$FAKE_HAVE" ] || exit 0 ;; esac; done; echo "Error: not found" >&2; exit 1 ;;
esac
exit 0
"""


def main():
    tmp = tempfile.mkdtemp(prefix="selftest-oras-pr-")
    b = os.path.join(tmp, "bin"); os.makedirs(b)
    shutil.copy(os.path.join(HERE, "oras-replica.sh"), os.path.join(b, "oras")); os.chmod(os.path.join(b, "oras"), 0o755)
    real = os.path.join(b, "oras.real"); open(real, "w").write(FAKE); os.chmod(real, 0o755)
    log = os.path.join(tmp, "log")
    bad = []

    def run(args, have="", prefix=PFX, replica=""):
        open(log, "w").close()
        env = {k: v for k, v in os.environ.items() if not k.startswith("INIX_") and k not in ("REGISTRY_USER", "REGISTRY_PASSWORD")}
        env.update({"INIX_CI_REGISTRY": P, "INIX_CI_REGISTRY_PLAIN_HTTP": "1", "INIX_CI_REGISTRY_READ": replica, "FAKE_LOG": log, "FAKE_HAVE": have, "CI_SCRATCH": tmp, "TMPDIR": tmp})
        if prefix:
            env["INIX_CI_PR_PREFIX"] = prefix
        r = subprocess.run([os.path.join(b, "oras"), *args], env=env, capture_output=True, text=True, timeout=30)
        return r.returncode, [l for l in open(log).read().splitlines() if l]

    def case(name, ok, detail):
        print(("PASS " if ok else "FAIL ") + f"{name}: {detail}")
        if not ok:
            bad.append(name)

    main_ref, pr_ref = f"{P}/ci/inix-x-inputs:k1", f"{P}/{PFX}/inix-x-inputs:k1"
    push = ["push", "--plain-http", main_ref, "bundle.tgz:application/vnd.test"]
    fetch = ["manifest", "fetch", "--plain-http", main_ref]

    rc, calls = run(push, prefix="")
    case("off", rc == 0 and calls == [" ".join(push)], calls)
    rc, calls = run(fetch, prefix="")
    case("off-read", rc == 1 and calls == [" ".join(fetch)], calls)

    rc, calls = run(push)
    case("push", rc == 0 and calls == [f"push --plain-http {pr_ref} bundle.tgz:application/vnd.test"] and not any(f"{P}/ci/" in c for c in calls), calls)
    rc, calls = run(["tag", "--plain-http", main_ref, "0.0.0-k1"])
    case("tag", rc == 0 and calls == [f"tag --plain-http {pr_ref} 0.0.0-k1"], calls)

    rc, calls = run(fetch, have=f"{P}/ci/")
    case("read-main", rc == 0 and calls == [" ".join(fetch)], calls)
    rc, calls = run(fetch, have=PFX)
    case("read-pr", rc == 0 and calls == [" ".join(fetch), f"manifest fetch --plain-http {pr_ref}"], calls)
    rc, calls = run(["pull", "--plain-http", main_ref, "-o", "/x/pull"], have=PFX)
    case("read-pr-pull", rc == 0 and calls == [f"pull --plain-http {main_ref} -o /x/pull", f"pull --plain-http {pr_ref} -o /x/pull"], calls)
    rc, calls = run(fetch, have="nothing-matches")
    case("read-none", rc == 1 and calls == [" ".join(fetch), f"manifest fetch --plain-http {pr_ref}"], calls)

    other = ["manifest", "fetch", "--plain-http", f"{P}/dynacomsolutions/other:v1"]
    rc, calls = run(other, have="dynacomsolutions/other")
    case("other", rc == 0 and calls == [" ".join(other)], calls)
    login = ["login", "--plain-http", "-u", "u", "--password-stdin", P]
    rc, calls = run(login)
    case("other-login", rc == 0 and calls == [" ".join(login)], calls)

    # a replica is set: the rewritten read goes to the replica logic, which rewrites the host and falls back to the primary on a miss
    rc, calls = run(fetch, have=f"{PFX}/", replica="rep.test:5000")
    want = [f"manifest fetch --plain-http rep.test:5000/ci/inix-x-inputs:k1", f"manifest fetch --plain-http {main_ref}",
            f"manifest fetch --plain-http rep.test:5000/{PFX}/inix-x-inputs:k1"]
    case("replica", rc == 0 and calls == want, calls)

    # fast primary 404 pre-check: when PRIMARY HTTP returns 404 for ci/, skip replica ci/ stalls and jump straight to PREFIX/
    present = set()
    absent = [b'{"errors":[{"code":"MANIFEST_UNKNOWN","message":"manifest unknown"}]}']  # the body of a 404
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"{}" if self.path in present else absent[0]
            self.send_response(200 if self.path in present else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *args):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        hp = f"127.0.0.1:{port}"
        k32 = "a" * 32
        hmain = f"{hp}/ci/inix-x-inputs:{k32}"
        def run_http(args, have="", prefix=PFX):
            open(log, "w").close()
            env = {k: v for k, v in os.environ.items() if not k.startswith("INIX_") and k not in ("REGISTRY_USER", "REGISTRY_PASSWORD")}
            env.update({"INIX_CI_REGISTRY": hp, "INIX_CI_REGISTRY_PLAIN_HTTP": "1", "INIX_CI_REGISTRY_READ": "rep.test:5000", "INIX_CI_PR_PREFIX": prefix,
                        "FAKE_LOG": log, "FAKE_HAVE": have, "CI_SCRATCH": tmp, "TMPDIR": tmp})
            r = subprocess.run([os.path.join(b, "oras"), *args], env=env, capture_output=True, text=True, timeout=30)
            return r.returncode, [l for l in open(log).read().splitlines() if l]
        rc, calls = run_http(["pull", "--plain-http", hmain, "-o", "/x/pull"], have=f"{PFX}/")
        case("replica-skip-404", rc == 0 and calls == [f"pull --plain-http rep.test:5000/{PFX}/inix-x-inputs:{k32} -o /x/pull"], calls)
        present.add(f"/v2/ci/inix-x-inputs/manifests/0.0.0-{k32}")
        rc, calls = run_http(["pull", "--plain-http", hmain, "-o", "/x/pull"], have=f"ci/inix-x-inputs:0.0.0-{k32}")
        case("replica-keep-200", rc == 0 and calls == [f"pull --plain-http rep.test:5000/ci/inix-x-inputs:0.0.0-{k32} -o /x/pull"], calls)
        # mo-v3vqcw: a protected tag that the primary answers with 404 is never asked of the replica, which needs minutes for a missing tag; the plain tag still is
        rep, plain = "rep.test:5000", f"ci/inix-x-inputs:{k32}"
        for prefix in ("", PFX):
            present.clear(); present.add(f"/v2/ci/inix-x-inputs/manifests/{k32}")
            rc, calls = run_http(["pull", "--plain-http", hmain, "-o", "/x/pull"], have=f"{rep}/{plain}", prefix=prefix)
            case(f"keep-tag-404 {prefix or 'main'}", rc == 0 and calls == [f"pull --plain-http {hp}/ci/inix-x-inputs:0.0.0-{k32} -o /x/pull", f"pull --plain-http {rep}/{plain} -o /x/pull"], calls)
        present.clear()
        rc, calls = run_http(["manifest", "fetch", "--plain-http", f"{hp}/ci/inix-x-inputs:0.0.0-{k32}"])
        case("keep-tag-404 of the prefix", rc == 1 and calls == [f"manifest fetch --plain-http {hp}/{PFX}/inix-x-inputs:0.0.0-{k32}"], calls)
        absent[0] = b"404 page not found\n"  # not of a registry, as from a proxy that has no route for a moment: the replica may hold the tag
        for prefix in ("", PFX):
            rc, calls = run_http(["manifest", "fetch", "--plain-http", hmain], have=f"{rep}/ci/inix-x-inputs:0.0.0-{k32}", prefix=prefix)
            case(f"404 of a proxy {prefix or 'main'}", rc == 0 and calls == [f"manifest fetch --plain-http {rep}/ci/inix-x-inputs:0.0.0-{k32}"], calls)
        absent[0] = b'{"errors":[{"code":"NAME_UNKNOWN"}]}'
        for tag in (f"0.0.0-{k32}-ef55c223", k32):  # no plain tag to go on with: the replica is asked as before
            rc, calls = run_http(["manifest", "fetch", "--plain-http", f"{hp}/{PFX}/inix-x-inputs:{tag}"], have=rep)
            case(f"replica still asked for {tag[:8]}..{tag[-8:]}", rc == 0 and calls == [f"manifest fetch --plain-http {rep}/{PFX}/inix-x-inputs:{tag}"], calls)
    finally:
        srv.shutdown()

    shutil.rmtree(tmp)
    print("selftest_oras_pr: " + (f"FAIL ({', '.join(bad)})" if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
