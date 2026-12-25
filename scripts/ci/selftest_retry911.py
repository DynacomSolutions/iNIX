#!/usr/bin/env python3
"""10.INIX-911: the oras shim retries a write and its login while the registry is unreachable (python3 -I selftest_retry911.py; offline, a few seconds).

Main run 45380283088: the zot primary was down for 16 minutes after a 23 minute build, and the push failed at once. Here oras.real is a script that fails
with "connection refused" for the first FAKE_DOWN calls of a kind (login or push), or always with another error. Cases:
  push-retry    push fails 2 times (refused), works on the 3rd: exit 0, 3 push calls, two retry lines
  login-retry   login fails 2 times, then works: the push runs once with the fresh auth file
  exhausted     push always refused: exit 1 after all tries (1 + number of delays), the error text is shown
  final         a 401 is final at once: one push call, no retry line
  none          INIX_ORAS_WRITE_DELAYS empty: one try
  login-down    login always refused: the shim then runs the call once with the shared config (as before), login tries are all made
  quiet         the password is in no output
"""
import os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
P = "reg.test:5000"
PW = "retry-secret-pw"
FAKE = r"""#!/bin/sh
printf '%s\n' "$1" >> "$FAKE_LOG"
n=$(grep -c "^$1\$" "$FAKE_LOG")
case "$1" in
login) cat >/dev/null; kind=login ;;
push) kind=push ;;
*) exit 0 ;;
esac
want=$(eval echo \${FAKE_DOWN_$kind:-0})
if [ "${FAKE_FINAL:-}" = "$kind" ]; then echo "Error: HEAD x: 401 Unauthorized" >&2; exit 1; fi
if [ "$want" = always ] || [ "$n" -le "$want" ]; then echo "Error: dial tcp 10.0.0.1:5000: connect: connection refused" >&2; exit 1; fi
exit 0
"""


def main():
    tmp = tempfile.mkdtemp(prefix="selftest-retry911-", dir=os.environ.get("TMPDIR"))
    b = os.path.join(tmp, "bin"); os.makedirs(b)
    shutil.copy(os.path.join(HERE, "oras-replica.sh"), os.path.join(b, "oras")); os.chmod(os.path.join(b, "oras"), 0o755)
    real = os.path.join(b, "oras.real"); open(real, "w").write(FAKE); os.chmod(real, 0o755)
    scratch = os.path.join(tmp, "scratch"); os.makedirs(scratch)
    log = os.path.join(tmp, "calls.log")
    bad = []

    def run(down_push=0, down_login=0, final="", delays="0 0 0 0"):
        open(log, "w").close()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("INIX_", "RUNWARDEN_", "ACTIONS_", "REGISTRY_", "FAKE_"))}
        env.update({"HOME": tmp, "INIX_CI_REGISTRY": P, "INIX_CI_REGISTRY_READ": "", "CI_SCRATCH": scratch, "TMPDIR": scratch, "FAKE_LOG": log,
                    "FAKE_DOWN_push": str(down_push), "FAKE_DOWN_login": str(down_login), "FAKE_FINAL": final,
                    "REGISTRY_USER": "u911", "REGISTRY_PASSWORD": PW, "INIX_ORAS_WRITE_DELAYS": delays})
        r = subprocess.run([os.path.join(b, "oras"), "push", "--plain-http", f"{P}/ci/x:k", "f:t"], env=env, capture_output=True, text=True, timeout=60)
        calls = open(log).read().split()
        return r, calls, [l for l in r.stderr.splitlines() if "registry not reachable" in l]

    def case(name, ok, detail=""):
        print(("PASS " if ok else "FAIL ") + f"{name}: {detail}")
        if not ok: bad.append(name)

    r, c, l = run(down_push=2)
    case("push-retry", r.returncode == 0 and c.count("push") == 3 and len(l) == 2, f"rc {r.returncode}, calls {c}, lines {len(l)}")
    r, c, l = run(down_login=2)
    case("login-retry", r.returncode == 0 and c.count("login") == 3 and c.count("push") == 1, f"rc {r.returncode}, calls {c}")
    r, c, l = run(down_push="always")
    case("exhausted", r.returncode == 1 and c.count("push") == 5 and len(l) == 4 and "connection refused" in r.stderr, f"rc {r.returncode}, calls {c}, lines {len(l)}")
    r, c, l = run(final="push")
    case("final", r.returncode == 1 and c.count("push") == 1 and not l and "401" in r.stderr, f"rc {r.returncode}, calls {c}, lines {len(l)}")
    r, c, l = run(down_push="always", delays="")
    case("none", r.returncode == 1 and c.count("push") == 1 and not l, f"rc {r.returncode}, calls {c}")
    r, c, l = run(down_login="always")
    case("login-down", c.count("login") == 5 and c.count("push") == 1 and "fresh registry login" in r.stderr, f"rc {r.returncode}, calls {c}")
    case("quiet", PW not in r.stdout + r.stderr)
    case("files", not [x for x in os.listdir(scratch) if x.startswith("oras-")], os.listdir(scratch))
    shutil.rmtree(tmp)
    print("selftest_retry911: " + (f"FAIL ({', '.join(bad)})" if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
