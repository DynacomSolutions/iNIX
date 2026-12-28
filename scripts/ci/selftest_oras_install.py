#!/usr/bin/env python3
"""10.INIX-858: oras-replica-install.sh run several times at once (python3 -I selftest_oras_install.py; a few seconds, exits 1 on a failure).

setup.sh installs the oras shim into up to six roots at the same moment (the xcodeproj tools and the Rust fill in the background, the dxrun roots in
the foreground), all from the one download folder CI_SCRATCH/oras-dl. Before 858 every install extracted oras.tgz into that folder again and copied the
binary from it, so an install could copy a binary another install was still writing: a short oras.real, which ran as "Segmentation fault" (#935 run
44058650405, #936 run 44072859671, main run 44034357158), and the shim then logged "replica ... could not serve" and fell back to the primary with the
same broken binary. Here a fake oras.tgz (a 48 MB "oras") is put in the download folder; 8 rounds of 6 parallel installs must each leave an oras.real
byte-equal to the archive's and an executable shim, and no partial file behind.
"""
import hashlib, os, random, shutil, subprocess, sys, tarfile, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SIZE, ROUNDS, PAR = 48 * 1024 * 1024, 8, 6


def main():
    tmp = tempfile.mkdtemp(prefix="selftest-oras-install-")
    scratch = os.path.join(tmp, "scratch"); dl = os.path.join(scratch, "oras-dl-arm64" if os.uname().machine in ("aarch64", "arm64") else "oras-dl"); os.makedirs(dl)
    payload = os.path.join(tmp, "oras")
    with open(payload, "wb") as f:
        f.write(b"#!/bin/sh\necho fake-oras\nexit 0\n" + random.Random(858).randbytes(SIZE))
    want = hashlib.sha256(open(payload, "rb").read()).hexdigest()
    with tarfile.open(os.path.join(dl, "oras.tgz"), "w:gz", compresslevel=1) as t:
        t.add(payload, arcname="oras")
    bad = []
    for n in range(ROUNDS):
        if n % 2 == 0:
            for x in os.listdir(dl):      # every other round: a download folder with only the archive, as on a new pod
                if x != "oras.tgz":
                    p = os.path.join(dl, x); shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
        roots = [os.path.join(tmp, f"r{n}-{i}") for i in range(PAR)]
        env = {**os.environ, "CI_SCRATCH": scratch}
        ps = [subprocess.Popen(["sh", os.path.join(HERE, "oras-replica-install.sh"), r], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
              for r in roots]
        for r, p in zip(roots, ps):
            err = p.communicate(timeout=120)[1].decode()
            real = os.path.join(r, "bin", "oras.real")
            got = hashlib.sha256(open(real, "rb").read()).hexdigest() if os.path.exists(real) else "missing"
            left = [x for x in os.listdir(os.path.join(r, "bin")) if x not in ("oras", "oras.real", "registry-rate.sh", "registry-credential.sh", "oras-replica-idle.py")] if os.path.isdir(os.path.join(r, "bin")) else []
            # 13.INIX-905: the idle watchdog helper is installed beside the shim, and it is whole (byte equal to its source)
            idle = os.path.join(r, "bin", "oras-replica-idle.py")
            idle_ok = os.path.isfile(idle) and open(idle, "rb").read() == open(os.path.join(HERE, "oras-replica-idle.py"), "rb").read()
            ok = p.returncode == 0 and got == want and os.access(real, os.X_OK) and os.access(os.path.join(r, "bin", "oras"), os.X_OK) and not left and idle_ok
            if not ok:
                size = os.path.getsize(real) if os.path.exists(real) else 0
                bad.append(f"round {n} {os.path.basename(r)}: rc {p.returncode}, oras.real {size} of {os.path.getsize(payload)} bytes, left {left}, idle helper whole {idle_ok} {err.strip()[-200:]}")
    run = subprocess.run([os.path.join(tmp, "r0-0", "bin", "oras.real")], capture_output=True, text=True) if not bad else None
    if run is not None and run.stdout.strip() != "fake-oras":
        bad.append(f"oras.real does not run: rc {run.returncode} {run.stdout!r} {run.stderr!r}")
    shutil.rmtree(tmp)
    for b in bad[:12]:
        print("FAIL " + b)
    print(f"selftest_oras_install: {ROUNDS} rounds of {PAR} parallel installs: " + (f"FAIL ({len(bad)} broken installs)" if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
