#!/usr/bin/env python3
"""10.INIX-877: layerstream.py with 4 streams that share one STATUSFILE (as root-unpack.sh runs the layers of simroot-trim).
Each stream writes its status line very often. Every stream must exit 0 without a traceback and hold the right sha256 and byte count,
and STATUSFILE must hold one whole line. The old code shared one ".part" name, so one stream lost the rename race and died.
    python3 -I scripts/ci/selftest_layerstream.py [path/to/layerstream.py]   (or LAYERSTREAM=path)"""
import hashlib
import os
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LS = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("LAYERSTREAM") or os.path.join(HERE, "layerstream.py")
STREAMS, ROUNDS, CHUNKS, CHUNK = 4, 6, 40, 64 * 1024


def feed(p, data):
    try:
        for i in range(0, len(data), CHUNK):
            p.stdin.write(data[i:i + CHUNK])
            p.stdin.flush()
            time.sleep(0.002)
        p.stdin.close()
    except (BrokenPipeError, OSError):
        pass


def one_round(tmp, rnd):
    status = os.path.join(tmp, "progress%d" % rnd)
    procs = []
    for s in range(STREAMS):
        data = bytes([(s * 7 + rnd) % 251]) * 1000 + os.urandom(CHUNKS * CHUNK)
        sumfile = os.path.join(tmp, "sum-%d-%d" % (rnd, s))
        p = subprocess.Popen([sys.executable, "-I", LS, "layer %d" % s, str(len(data)), sumfile, "30", "0.01", status],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        t = threading.Thread(target=feed, args=(p, data))
        t.start()
        procs.append((p, t, data, sumfile))
    bad = []
    for s, (p, t, data, sumfile) in enumerate(procs):
        err = p.stderr.read().decode("utf-8", "replace")
        p.wait()
        t.join()
        if p.returncode != 0 or "Traceback" in err:
            bad.append("round %d stream %d: exit %d\n%s" % (rnd, s, p.returncode, err.strip()[-600:]))
            continue
        want = "%s %d\n" % (hashlib.sha256(data).hexdigest(), len(data))
        got = open(sumfile).read() if os.path.exists(sumfile) else "(no sum file)"
        if got != want:
            bad.append("round %d stream %d: sum file %r, want %r" % (rnd, s, got, want))
    if not os.path.exists(status):
        bad.append("round %d: STATUSFILE missing" % rnd)
    else:
        text = open(status).read()
        if text.count("\n") != 1 or not text.endswith("\n") or "layer " not in text:
            bad.append("round %d: STATUSFILE is not one whole line: %r" % (rnd, text))
    return bad


def main():
    bad = []
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        for rnd in range(ROUNDS):
            bad += one_round(tmp, rnd)
    if bad:
        print("FAIL: layerstream.py (%s)" % LS)
        print("\n".join(bad))
        return 1
    print("ok: %d rounds of %d streams on one STATUSFILE" % (ROUNDS, STREAMS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
