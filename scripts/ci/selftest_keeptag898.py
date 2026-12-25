#!/usr/bin/env python3
"""10.INIX-898: oras reads try the protected 0.0.0-BUNDLE_HASH tag first (python3 -I selftest_keeptag898.py; offline, a few seconds, exits 1 on a failure).

Registry retention keeps only the newest plain tags of a repo, but main protects every bundle as ci/NAME:0.0.0-BUNDLE_HASH. Here oras.real is a script that stands for
the registry: it succeeds when one of its arguments is in the FAKE_EXIST list, and it logs every argument list. Cases:
  only-protected  plain tag gone, 0.0.0 tag present: pull, manifest fetch and resolve work, the plain reference is never read
  both            both present: the plain reference is never read
  only-plain      a pull request key: the 0.0.0 reference is tried first, then the plain one
  neither         a clean miss, and the error is the one of the plain tag
  unchanged       digest, foreign, already-protected and odd tags, and writes, pass with their argument list unchanged
  pr-prefix       with INIX_CI_PR_PREFIX set, the protected tag is found under ci/, and the plain tag under the prefix
"""
import os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
P = "reg.test:5000"
BUNDLE_HASH = "a8cb0111e7bd1d6725cbee905f98d518"
PREFIX = "dynacomsolutions/inix-pr"
FAKE = r"""#!/bin/sh
printf '%s\t' "$@" >> "$FAKE_LOG"; echo >> "$FAKE_LOG"
case "$1" in
pull | manifest | resolve)
  for a in "$@"; do
    case "
$FAKE_EXIST
" in *"
$a
"*) exit 0 ;; esac
  done
  for a in "$@"; do case $a in reg.test:5000/*) echo "Error: $a: not found" >&2; break ;; esac; done
  exit 1 ;;
esac
exit 0
"""


def main():
    tmp = tempfile.mkdtemp(prefix="selftest-keeptag898-", dir=os.environ.get("TMPDIR"))
    b = os.path.join(tmp, "bin"); os.makedirs(b)
    shutil.copy(os.path.join(HERE, "oras-replica.sh"), os.path.join(b, "oras")); os.chmod(os.path.join(b, "oras"), 0o755)
    real = os.path.join(b, "oras.real"); open(real, "w").write(FAKE); os.chmod(real, 0o755)
    scratch = os.path.join(tmp, "scratch"); os.makedirs(scratch)
    log = os.path.join(tmp, "argv.log")
    bad = []

    def run(args, exist=(), prefix=""):
        open(log, "w").close()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("INIX_", "RUNWARDEN_", "ACTIONS_", "REGISTRY_", "DOCKER_"))}
        env.update({"HOME": tmp, "INIX_CI_REGISTRY": P, "INIX_CI_REGISTRY_PLAIN_HTTP": "1", "INIX_CI_REGISTRY_READ": "", "CI_SCRATCH": scratch, "TMPDIR": scratch,
                    "FAKE_LOG": log, "FAKE_EXIST": "\n".join(exist)})
        if prefix:
            env["INIX_CI_PR_PREFIX"] = prefix
        r = subprocess.run([os.path.join(b, "oras"), *args], env=env, capture_output=True, text=True, timeout=60)
        calls = [l.rstrip("\t").split("\t") for l in open(log).read().splitlines() if l]
        return r, calls

    def case(name, ok, detail=""):
        print(("PASS " if ok else "FAIL ") + f"{name}: {detail}")
        if not ok:
            bad.append(name)

    plain, prot = f"{P}/ci/inix-tauri-inputs:{BUNDLE_HASH}", f"{P}/ci/inix-tauri-inputs:0.0.0-{BUNDLE_HASH}"
    reads = {"pull": ["pull", "--plain-http", plain, "-o", "/x"], "manifest fetch": ["manifest", "fetch", "--plain-http", plain],
             "resolve": ["resolve", "--plain-http", plain]}

    def seen(calls, ref):
        return [i for i, c in enumerate(calls) if ref in c]

    for verb, args in reads.items():
        r, calls = run(args, exist=[prot])
        case(f"only-protected {verb}", r.returncode == 0 and seen(calls, prot) and not seen(calls, plain), f"rc {r.returncode}, calls {len(calls)}")
        r, calls = run(args, exist=[prot, plain])
        case(f"both {verb}", r.returncode == 0 and seen(calls, prot) and not seen(calls, plain), f"rc {r.returncode}, calls {len(calls)}")
        r, calls = run(args, exist=[plain])
        case(f"only-plain {verb}", r.returncode == 0 and len(calls) == 2 and seen(calls, prot) == [0] and seen(calls, plain) == [1],
             f"rc {r.returncode}, calls {len(calls)}")
        r, calls = run(args, exist=[])
        case(f"neither {verb}", r.returncode != 0 and f"{plain}: not found" in r.stderr and prot not in r.stderr and len(calls) == 2,
             f"rc {r.returncode}, stderr {r.stderr.strip()[-100:]}")
        # the rest of the argument list is kept in the protected try
        if verb == "pull":
            r, calls = run(args, exist=[prot])
            case("args kept", calls and calls[0] == ["pull", "--plain-http", prot, "-o", "/x"], calls[:1])

    other = [
        ["pull", "--plain-http", f"{P}/ci/inix-x-inputs@sha256:" + "a" * 64, "-o", "/x"],
        ["pull", "--plain-http", f"{P}/ci/inix-x-inputs:{BUNDLE_HASH}@sha256:" + "a" * 64],
        ["pull", "--plain-http", f"other.test:5000/ci/inix-x-inputs:{BUNDLE_HASH}"],
        ["pull", "--plain-http", f"{P}/other/inix-x-inputs:{BUNDLE_HASH}"],
        ["pull", "--plain-http", f"{P}/ci/inix-x-inputs:0.0.0-{BUNDLE_HASH}"],
        ["pull", "--plain-http", f"{P}/ci/inix-x-inputs:{BUNDLE_HASH[:31]}"],
        ["pull", "--plain-http", f"{P}/ci/inix-x-inputs:{BUNDLE_HASH}0"],
        ["pull", "--plain-http", f"{P}/ci/inix-x-inputs:{BUNDLE_HASH[:-1]}g"],
        ["pull", "--plain-http", f"{P}/ci/inix-x-inputs:{BUNDLE_HASH.upper()}"],
        ["pull", "--plain-http", f"{P}/ci/inix-x-inputs"],
        ["push", "--plain-http", plain, "bundle.tgz:application/vnd.test"],
        ["tag", "--plain-http", plain, "0.0.0-" + BUNDLE_HASH],
        ["attach", "--plain-http", plain, "a"],
    ]
    for args in other:
        ref = next(a for a in args if "test" in a or a.startswith("other"))
        r, calls = run(args, exist=[ref])
        case("unchanged " + args[0] + " " + ref.split("/", 1)[-1][:50], r.returncode == 0 and calls == [args], f"rc {r.returncode}, calls {calls}")

    # PR run: a read of ci/ tries ci/ (protected, then plain) and then the prefix (plain)
    under = f"{P}/{PREFIX}/inix-tauri-inputs:{BUNDLE_HASH}"
    for verb, args in reads.items():
        r, calls = run(args, exist=[prot], prefix=PREFIX)
        case(f"pr protected {verb}", r.returncode == 0 and seen(calls, prot) and not seen(calls, plain) and not seen(calls, under), f"rc {r.returncode}, calls {len(calls)}")
        r, calls = run(args, exist=[under], prefix=PREFIX)
        case(f"pr prefix {verb}", r.returncode == 0 and seen(calls, under), f"rc {r.returncode}, calls {len(calls)}")
        r, calls = run(args, exist=[], prefix=PREFIX)
        case(f"pr neither {verb}", r.returncode != 0, f"rc {r.returncode}")
    r, calls = run(["push", "--plain-http", plain, "b:t"], prefix=PREFIX)
    case("pr push", r.returncode == 0 and calls == [["push", "--plain-http", under, "b:t"]], calls)

    shutil.rmtree(tmp)
    print("selftest_keeptag898: " + (f"FAIL ({', '.join(bad)})" if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
