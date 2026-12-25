# 10.INIX-885: self-test of the compare step of expand556.sh (--compare). It runs on fake trees, so it needs no toolchain.
import os, subprocess, sys, tempfile
from pathlib import Path

R = Path(__file__).resolve().parents[2]
SCRIPT = R / "scripts/apple-macros/expand556.sh"
NAMES = ["uikit-iossim.txt", "uikit-iossim-26.txt", "uikit-tvossim.txt", "uikit-misplaced.txt", "appkit-macos.txt"]
BASE = "".join(f"line {i}\n" for i in range(1, 61)) + "rc=0\n"
fails = []


def tree(root, mutate=None):
    for side in ("exp", "out"):
        for x in ("xcode26", "xcode27"):
            d = root / side / x
            d.mkdir(parents=True)
            for n in NAMES:
                text = BASE
                if side == "out" and mutate:
                    text = mutate(x, n, text)
                (d / n).write_text(text)
    return root / "exp", root / "out"


def run(mutate):
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as t:
        e, o = tree(Path(t), mutate)
        p = subprocess.run(["bash", str(SCRIPT), "--compare", str(e), str(o)], capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout.splitlines()


def check(name, ok, why=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else ": " + why))
    if not ok:
        fails.append(name)


def case_equal():
    rc, out = run(None)
    check("a all equal", rc == 0 and sum(" equal (" in l for l in out) == 10 and len(out) == 10, f"rc={rc} out={out[:3]}")


def case_differ():
    def m(x, n, t):
        if (x, n) != ("xcode26", "appkit-macos.txt"):
            return t
        return "".join(f"changed {i}\n" for i in range(1, 61)) + "rc=1\n"
    rc, out = run(m)
    diffs = [l for l in out if l[:1] in "<>" or l[:1].isdigit()]
    ok = (rc == 1 and "xcode26 appkit-macos.txt differ" in out and 0 < len(diffs) <= 40
          and any(l == "< line 1" for l in out) and "rc=1" in out)
    check("b xcode26 appkit differs", ok, f"rc={rc} diff lines={len(diffs)}")


def case_tvos():
    def m(x, n, t):
        return t.replace("line 5\n", "other\n") if n == "uikit-tvossim.txt" and x == "xcode26" else t
    rc, out = run(m)
    check("c tvossim only", rc == 0 and "xcode26 uikit-tvossim.txt differ" in out and "> other" in out, f"rc={rc}")


def case_missing_rc():
    def m(x, n, t):
        return t.replace("rc=0\n", "") if n == "appkit-macos.txt" and x == "xcode27" else t
    rc, out = run(m)
    check("d rc line missing", rc == 1 and "rc= line missing" in out, f"rc={rc}")


for c in (case_equal, case_differ, case_tvos, case_missing_rc):
    c()
sys.exit(1 if fails else 0)
