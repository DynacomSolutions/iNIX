#!/usr/bin/env python3
"""10.INIX-894: the oras shim logs in again right before a write (python3 -I selftest_relogin894.py; offline, a few seconds, exits 1 on a failure).

Run 45022883114 (job 137209442368) of #992: .cluster #3142 removed the pool account at 14:49 GMT. The dxroot push at 14:20 worked, the simroot push at about
17:38 got "401 Unauthorized" on HEAD manifests, because common.sh logs in once per ROOT and every later oras call reads the shared ~/.docker/config.json.
Here oras.real is a script that stands for the registry: it checks the credential in the --registry-config file it is given (or in the shared config when it is
given none) against FAKE_GOOD, and it logs every argument list. Fake OIDC and Runwarden endpoints run on 127.0.0.1. Cases:
  stale      the shared config holds an old password: a push still works, with a config of its own that holds the new one
  secrets    no password and no token in any output or in any argument list
  refresh    a default-branch push logs in with the refreshed credential; with INIX_CI_PR_PREFIX set, no refresh is tried
  refusal    Runwarden answers 403: one log line, the environment credential is used, the push works
  nologin    the fresh login fails: one log line, the push runs with the shared config
  reads      a pull makes no login of its own
  nouser     with REGISTRY_USER unset nothing changes
  files      no auth or credential file is left behind
  install    oras-replica-install.sh copies registry-credential.sh into ROOT/bin
"""
import filecmp, http.server, json, os, shutil, subprocess, sys, tempfile, threading

HERE = os.path.dirname(os.path.abspath(__file__))
P = "reg.test:5000"
OLD, NEW, ENVPW, FRESH = "old-secret-pw", "new-secret-pw", "env-secret-pw", "fresh-secret-pw"
OIDC_TOKEN, REQ_TOKEN = "oidc-secret-token", "request-secret-token"
SECRETS = (OLD, NEW, ENVPW, FRESH, OIDC_TOKEN, REQ_TOKEN)
FAKE = r"""#!/bin/sh
printf '%s\t' "$@" >> "$FAKE_LOG"; echo >> "$FAKE_LOG"
cfg=; prev=
for a in "$@"; do [ "$prev" = --registry-config ] && cfg=$a; prev=$a; done
shared=$HOME/.docker/config.json
case "$1" in
login)
  pw=$(cat); [ "$pw" = "$FAKE_GOOD" ] || { echo "Error: failed to authenticate: 401 Unauthorized" >&2; exit 1; }
  mkdir -p "$(dirname "${cfg:-$shared}")"; printf %s "$pw" > "${cfg:-$shared}"; exit 0 ;;
push | attach | tag | copy)
  used=${cfg:-$shared}; seen=$(cat "$used" 2>/dev/null)
  echo "$1 $used $seen" >> "$FAKE_USE"
  [ "$seen" = "$FAKE_GOOD" ] || { echo "Error: HEAD $2: 401 Unauthorized" >&2; exit 1; }
  exit 0 ;;
esac
exit 0
"""


class Remote(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        self.server.hits.append("oidc")
        if self.headers.get("Authorization") != "bearer " + REQ_TOKEN or "audience=runwarden-registry" not in self.path:
            return self.reply(401, {})
        self.reply(200, {"value": OIDC_TOKEN})

    def do_POST(self):
        self.server.hits.append("login")
        if self.headers.get("Authorization") != "Bearer " + OIDC_TOKEN:
            return self.reply(401, {})
        if self.server.refuse:
            return self.reply(403, {"error": "forbidden"})
        self.reply(200, {"username": "runwarden-user", "password": FRESH})


def main():
    tmp = tempfile.mkdtemp(prefix="selftest-relogin894-", dir=os.environ.get("TMPDIR"))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Remote); srv.daemon_threads = True; srv.hits = []; srv.refuse = False
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    b = os.path.join(tmp, "bin"); os.makedirs(b)
    shutil.copy(os.path.join(HERE, "oras-replica.sh"), os.path.join(b, "oras")); os.chmod(os.path.join(b, "oras"), 0o755)
    if os.path.exists(os.path.join(HERE, "registry-credential.sh")):
        shutil.copy(os.path.join(HERE, "registry-credential.sh"), os.path.join(b, "registry-credential.sh"))
    real = os.path.join(b, "oras.real"); open(real, "w").write(FAKE); os.chmod(real, 0o755)
    home = os.path.join(tmp, "home"); scratch = os.path.join(tmp, "scratch"); os.makedirs(scratch)
    shared = os.path.join(home, ".docker", "config.json")
    log, use = os.path.join(tmp, "argv.log"), os.path.join(tmp, "use.log")
    outputs, argvs, bad = [], [], []

    def run(args, good, shared_pw=OLD, user="u894", password=NEW, prefix="", refresh=False, refuse=False):
        for f in (log, use):
            open(f, "w").close()
        os.makedirs(os.path.dirname(shared), exist_ok=True)
        open(shared, "w").write(shared_pw)
        srv.hits.clear(); srv.refuse = refuse
        env = {k: v for k, v in os.environ.items() if not k.startswith(("INIX_", "RUNWARDEN_", "ACTIONS_", "REGISTRY_", "DOCKER_"))}
        env.update({"HOME": home, "INIX_CI_REGISTRY": P, "INIX_CI_REGISTRY_READ": "", "CI_SCRATCH": scratch, "TMPDIR": scratch,
                    "FAKE_LOG": log, "FAKE_USE": use, "FAKE_GOOD": good})
        if user:
            env.update({"REGISTRY_USER": user, "REGISTRY_PASSWORD": password})
        if prefix:
            env["INIX_CI_PR_PREFIX"] = prefix
        if refresh:
            env.update({"RUNWARDEN_RELEASE_LOGIN_URL": base + "/login", "ACTIONS_ID_TOKEN_REQUEST_URL": base + "/oidc?api=1",
                        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": REQ_TOKEN})
        r = subprocess.run([os.path.join(b, "oras"), *args], env=env, capture_output=True, text=True, timeout=60)
        outputs.append(r.stdout + r.stderr)
        argvs.append(open(log).read())
        calls = [l.rstrip("\t").split("\t") for l in open(log).read().splitlines() if l]
        return r, calls, [l.split(" ", 2) for l in open(use).read().splitlines() if l], r.stderr

    def case(name, ok, detail=""):
        print(("PASS " if ok else "FAIL ") + f"{name}: {detail}")
        if not ok:
            bad.append(name)

    def left():
        return sorted(x for x in os.listdir(scratch) if x.startswith("oras-"))

    push = ["push", "--plain-http", f"{P}/ci/inix-x-inputs:k1", "bundle.tgz:application/vnd.test"]

    r, calls, uses, err = run(push, good=NEW)
    own = len(uses) == 1 and uses[0][1] != shared and uses[0][1].startswith(scratch) and uses[0][2] == NEW
    case("stale", r.returncode == 0 and own, f"rc {r.returncode}, used {[u[:2] for u in uses]}, stderr {err.strip()[-120:]}")
    case("files", left() == [], left())

    r, calls, uses, err = run(push, good=FRESH, refresh=True)
    case("refresh", r.returncode == 0 and srv.hits == ["oidc", "login"] and len(uses) == 1 and uses[0][2] == FRESH and uses[0][1] != shared,
         f"rc {r.returncode}, hits {srv.hits}, used {[u[2] for u in uses]}")
    case("files-refresh", left() == [], left())
    r, calls, uses, err = run(push, good=ENVPW, password=ENVPW, prefix="dynacomsolutions/inix-pr", refresh=True)
    case("refresh-pr-prefix", r.returncode == 0 and srv.hits == [] and len(uses) == 1 and uses[0][2] == ENVPW
         and any(f"{P}/dynacomsolutions/inix-pr/inix-x-inputs:k1" in c for c in calls[-1:]), f"rc {r.returncode}, hits {srv.hits}, used {[u[2] for u in uses]}")

    r, calls, uses, err = run(push, good=ENVPW, password=ENVPW, refresh=True, refuse=True)
    lines = [l for l in err.splitlines() if "refresh failed" in l]
    case("refusal", r.returncode == 0 and len(lines) == 1 and "403" in lines[0] and len(uses) == 1 and uses[0][2] == ENVPW,
         f"rc {r.returncode}, lines {lines}, used {[u[2] for u in uses]}")

    r, calls, uses, err = run(push, good=OLD, password=ENVPW)   # the fresh login is refused, the shared config still works
    lines = [l for l in err.splitlines() if l.startswith(f"ci: fresh registry login to {P} for 'oras push' failed")]
    case("nologin", r.returncode == 0 and len(lines) == 1 and len(uses) == 1 and uses[0][1] == shared, f"rc {r.returncode}, lines {lines}, used {[u[:2] for u in uses]}")
    case("files-nologin", left() == [], left())

    for verb in ("attach", "tag"):
        r, calls, uses, err = run([verb, "--plain-http", f"{P}/ci/x:k", "a"], good=NEW)
        case(f"write-{verb}", r.returncode == 0 and len(uses) == 1 and uses[0][1] != shared, f"rc {r.returncode}, used {[u[:2] for u in uses]}")
    # copy is left alone: its source may be another registry, which an auth file holding only the primary login would refuse
    r, calls, uses, err = run(["copy", "--plain-http", f"{P}/ci/x:k", f"{P}/ci/y:k"], good=OLD)
    case("copy-unchanged", [c[0] for c in calls] == ["copy"] and "--registry-config" not in calls[0], f"rc {r.returncode}, calls {[c[:2] for c in calls]}")

    r, calls, uses, err = run(["pull", "--plain-http", f"{P}/ci/inix-x-inputs:k1", "-o", "/x"], good=NEW, refresh=True)
    case("reads", r.returncode == 0 and [c[0] for c in calls] == ["pull"] and srv.hits == [], f"rc {r.returncode}, calls {[c[:2] for c in calls]}, hits {srv.hits}")
    r, calls, uses, err = run(push, good=OLD, user="")
    case("nouser", r.returncode == 0 and [c[0] for c in calls] == ["push"] and "--registry-config" not in calls[0] and srv.hits == [],
         f"rc {r.returncode}, calls {[c[:2] for c in calls]}")
    r, calls, uses, err = run(["login", "--plain-http", "-u", "u", "--password-stdin", P], good="")
    case("other-login", r.returncode == 0 and [c[0] for c in calls] == ["login"] and "--registry-config" not in calls[0], calls)

    # install: a prepared download folder, so that no network is needed (as selftest_oras_install.py does)
    sc2 = os.path.join(tmp, "instscratch"); dl = os.path.join(sc2, "oras-dl"); os.makedirs(dl)
    open(os.path.join(dl, "oras.tgz"), "w").close(); open(os.path.join(dl, "oras.ok"), "w").close()
    open(os.path.join(dl, "oras"), "w").write("#!/bin/sh\nexit 0\n"); os.chmod(os.path.join(dl, "oras"), 0o755)
    root = os.path.join(tmp, "root")
    ir = subprocess.run(["sh", os.path.join(HERE, "oras-replica-install.sh"), root], env={**os.environ, "CI_SCRATCH": sc2}, capture_output=True, text=True, timeout=60)
    cred = os.path.join(root, "bin", "registry-credential.sh")
    src = os.path.join(HERE, "registry-credential.sh")
    names = sorted(os.listdir(os.path.join(root, "bin"))) if os.path.isdir(os.path.join(root, "bin")) else []
    case("install", ir.returncode == 0 and os.path.exists(cred) and os.path.exists(src) and filecmp.cmp(cred, src, shallow=False)
         and not [n for n in names if n.startswith(".")], f"rc {ir.returncode}, bin {names} {ir.stderr.strip()[-120:]}")

    argv = "\n".join(argvs)   # the argument lists of every call of every case
    hay = "\n".join(outputs) + "\n" + argv
    leaked = [s for s in SECRETS if s in hay]
    case("secrets", not leaked and "--password-stdin" in argv, f"leaked {len(leaked)} of {len(SECRETS)}")

    srv.shutdown(); srv.server_close(); shutil.rmtree(tmp)
    print("selftest_relogin894: " + (f"FAIL ({', '.join(bad)})" if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
