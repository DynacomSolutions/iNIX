#!/usr/bin/env python3
"""10.INIX-891: self-test of the layer keep cap (sysvol.layer_keep) and of the stall bound (stallbound.py). No network, no real cgroup.
    python3 -I scripts/darwinuser/selftest_stall891.py"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STALL = os.path.join(HERE, "stallbound.py")
MIB = 1 << 20
GIB = 1 << 30
LAYER = 512 * MIB


def load_sysvol():
    spec = importlib.util.spec_from_file_location("sysvol", os.path.join(HERE, "sysvol.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def keep_cases(tmp):
    sv = load_sysvol()
    n = [0]

    def tree(files, leaf="a/b", env=None):
        """Build a fake cgroup root with FILES {relative dir: {name: text}} and return the keep count."""
        n[0] += 1
        root = os.path.join(tmp, "cg%d" % n[0])
        os.makedirs(os.path.join(root, leaf))
        for d, fs in files.items():
            os.makedirs(os.path.join(root, d), exist_ok=True)
            for name, text in fs.items():
                with open(os.path.join(root, d, name), "w") as f:
                    f.write(text + "\n")
        pc = os.path.join(root, "proc_cgroup")
        with open(pc, "w") as f:
            f.write("12:cpu:/ignored\n0::/%s\n" % leaf)
        return sv.layer_keep(LAYER, env=env or {}, cgroup_root=root, proc_cgroup=pc)

    assert tree({"a/b": {"memory.high": str(8 * GIB)}}) == 8
    assert tree({"a/b": {"memory.high": "max", "memory.max": str(12 * GIB)}}) == 12
    assert tree({"a/b": {"memory.high": str(8 * GIB)}, "a": {"memory.max": str(6 * GIB)}}) == 6
    assert tree({}) == 48
    assert tree({"a/b": {"memory.high": str(1 * GIB)}}) == 4
    assert tree({"a/b": {"memory.high": str(100 * GIB)}}) == 48
    assert tree({"a/b": {"memory.high": str(8 * GIB)}}, env={"SYSVOL_KEEP": "5"}) == 5
    assert tree({"a/b": {"memory.high": "max", "memory.max": "max"}}) == 48
    print("keep cap: ok")


def run(stall, ceiling, code, stdin=b"", timeout=60):
    t = time.time()
    p = subprocess.run([sys.executable, "-I", STALL, "--stall", str(stall), "--ceiling", str(ceiling), "--", sys.executable, "-c", code],
                       input=stdin, capture_output=True, timeout=timeout)
    return p.returncode, p.stdout.decode(), p.stderr.decode(), time.time() - t


def gone(pid):
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


def stall_cases(tmp):
    steady = "import time\nfor i in range(10):\n print('tick', i, flush=True); time.sleep(0.3)\n"
    rc, out, err, _ = run(1.5, 30, steady)
    assert rc == 0 and out.count("tick") == 10, (rc, out, err)

    pidfile = os.path.join(tmp, "pids")
    silent = ("import os, subprocess, sys, time\n"
              "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'])\n"
              "open(%r, 'w').write('%%d %%d' %% (os.getpid(), g.pid))\n"
              "print('hello once', flush=True); time.sleep(300)\n" % pidfile)
    rc, out, err, el = run(1, 60, silent)
    assert rc == 124 and "stall" in err and "hello once" in err, (rc, err)
    assert el < 30, el
    for pid in map(int, open(pidfile).read().split()):
        assert gone(pid), "process %d still alive" % pid

    chatty = "import time\nwhile True:\n print('x', flush=True); time.sleep(0.2)\n"
    rc, out, err, el = run(30, 2, chatty)
    assert rc == 124 and "ceiling" in err, (rc, err)
    assert el < 20, el

    rc, out, err, _ = run(5, 30, "import sys; sys.exit(3)")
    assert rc == 3, rc

    rc, out, err, _ = run(5, 30, "import sys; sys.stdout.write(sys.stdin.read().upper()); sys.stderr.write('e\\n')", stdin=b"abc\n")
    assert rc == 0 and out == "ABC\n" and err == "e\n", (rc, out, err)
    print("stall bound: ok")


def main():
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        keep_cases(tmp)
        stall_cases(tmp)
    print("selftest_stall891: ok")


main()
