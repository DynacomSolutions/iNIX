#!/usr/bin/env python3
"""Compare tc27 with the Xcode 27 Mac outputs of the texture lab (4.INIX-545b). Standard library only.

  INIX_TC27=/path/to/tc27 lab_compare.py KIND LABDIR [NAME-FILTER]     KIND: gamma, mips, enc, hdr; LABDIR holds NAME.ktx2 of one apple-tools-oracle run (mode texture-lab-KIND)

Prints equal / differs (with the bytes that differ per mip level) / refused per case of examples/texture-lab/cases-KIND.txt. Exit 1 when a case is written but differs from the oracle."""
import os, shlex, struct, subprocess, sys, tempfile
XC = [f"--xcode={os.environ['TC27_XCODE']}"] if os.environ.get("TC27_XCODE") else []  # 4.INIX-600: compare the Xcode 26 mode with the Xcode 26 lab
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
KTX2_MAGIC = b"\xabKTX 20\xbb\r\n\x1a\n"


def has_oracle(lab):
    return os.path.isdir(lab) and any(f.endswith(".ktx2") for f in os.listdir(lab))


def levels(b):
    n, = struct.unpack_from("<I", b, 40)
    return [b[struct.unpack_from("<Q", b, 80 + 24 * i)[0]:][:struct.unpack_from("<Q", b, 88 + 24 * i)[0]] for i in range(n)]


def main(argv):
    kind, lab = argv[0], argv[1]; pat = argv[2] if len(argv) > 2 else ""; exe = os.environ["INIX_TC27"]; bad = 0; eq = ref = 0
    oracle = has_oracle(lab)
    for l in open(f"{ROOT}/examples/texture-lab/cases-{kind}.txt"):
        if l.startswith("#") or not l.strip(): continue
        n, inp, args = l.rstrip("\n").split("|", 2)
        if pat not in n: continue
        if oracle and not os.path.exists(f"{lab}/{n}.ktx2"): continue
        with tempfile.TemporaryDirectory() as t:
            r = subprocess.run([exe] + XC + shlex.split(args) + [f"--output={t}/o.ktx2", f"{ROOT}/examples/texture-lab/{inp}"], capture_output=True, text=True, timeout=600)
            if r.returncode == 3:
                if os.path.exists(f"{t}/o.ktx2"): bad += 1; print(n, "DIFFERS (wrote-and-refused)")
                else: ref += 1; print(n, "refused:", r.stderr.strip().split("refused:")[-1][:90])
                continue
            if r.returncode != 0 or not os.path.exists(f"{t}/o.ktx2"):
                bad += 1; print(n, "DIFFERS (tc27 exited", r.returncode, ")"); continue
            got = open(f"{t}/o.ktx2", "rb").read()
        if not oracle:
            if got.startswith(KTX2_MAGIC) and len(got) >= 80: eq += 1; print(n, "valid-ktx2"); continue
            bad += 1; print(n, "DIFFERS (invalid KTX2 output)"); continue
        want = open(f"{lab}/{n}.ktx2", "rb").read()
        if not want: bad += 1; print(n, "DIFFERS (Apple wrote nothing: the tool crashed; tc27 must refuse)"); continue
        if got == want: eq += 1; print(n, "equal"); continue
        bad += 1; print(n, "DIFFERS", [sum(x != y for x, y in zip(a, b)) for a, b in zip(levels(got), levels(want))])
    print(f"{eq} equal, {ref} refused, {bad} differ")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
