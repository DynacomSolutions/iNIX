#!/usr/bin/env python3
"""13.INIX-905: the registry cache of source_cache.py (python3 -I selftest_source_cache.py; offline, about 25 s, exits 1 on a failure).

oras is a fake script that stands for our registry: a folder holds the blobs by digest and the tags. The public source is a fake `get` of lazy_sdks.Registry
that counts its calls. The fake runs a `sleep` as a child, as the oras-replica.sh shim runs the real oras, so a kill of the shim alone would leave an orphan.
Short env overrides (idle, exit wait, progress) keep the time low. Cases:
  hit-good      the registry holds the blob with the right hash: no public read, no push, the bytes are right, the summary line counts it
  hit-bad       the registry holds other bytes under the digest: two fetches, the public source is read, the tag is NOT deleted, no push (the tag exists)
  miss          no blob: one public read, one push to the 0.0.0-tag, the push file is gone afterwards, a second read of the digest does not push again
  push-fail     the push fails: a WARNING line, the right bytes, no exception
  disabled      no INIX_SOURCE_CACHE_ORAS: no oras call at all
  layer-cache   a blob on the INIX_LAYER_CACHE disk: no pull
  exists        the tag exists already: no push
  fetch-stall   a fetch that sends nothing and never ends: killed by the watchdog, the public source is read, within the time bound, no orphan process
  fetch-slow    a fetch that sends bytes slowly (longer than the idle time in all, never idle): not killed
  partial-once  a fetch that writes half the bytes with exit 0, then a good one: the retry hits, no tag delete, no public read
  push-hang     a push that never ends: the process exits within the bounded exit wait, a progress line, no .blob file, no orphan process
  slots-full    all push slots busy: the reader is not blocked, the second blob is not pushed
  hit-to-cdir   a hit is written to the layer cache folder: the next read needs no fetch
  known         a blob on the layer cache disk is checked in the registry once, not again for a later reader of the process
"""

import contextlib, hashlib, io, os, shutil, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import lazy_sdks as L, source_cache as S  # noqa: E402

FAKE = r"""#!/bin/sh
printf '%s\t' "$@" >> "$FAKE_LOG"; echo >> "$FAKE_LOG"
last=; out=; prev=; for a in "$@"; do [ "$prev" != "--output" ] || out=$a; prev=$a; last=$a; done
hang() { echo $$ >> "$FAKE_PIDS"; sleep 300 & echo $! >> "$FAKE_PIDS"; wait; }
case "$1 $2" in
"blob fetch")
  h=${last##*@sha256:}; [ -f "$FAKE_STORE/$h" ] || { echo "Error: not found" >&2; exit 1; }
  n=$(cat "$FAKE_STORE/fetchn" 2>/dev/null || echo 0); echo $((n + 1)) > "$FAKE_STORE/fetchn"
  case "${FAKE_FETCH_MODE:-}" in
  hang) hang ;;
  slow) for i in 1 2 3 4 5 6; do head -c 1000 "$FAKE_STORE/$h" | tail -c 100 >> "$out"; sleep 0.4; done; cp "$FAKE_STORE/$h" "$out" ;;
  partial-once) if [ "$n" = 0 ]; then head -c 2000 "$FAKE_STORE/$h" > "$out"; else cp "$FAKE_STORE/$h" "$out"; fi ;;
  *) cp "$FAKE_STORE/$h" "$out" ;;
  esac ;;
"manifest fetch") [ -f "$FAKE_STORE/tag-${last##*:}" ] || { echo "Error: not found" >&2; exit 1; } ;;
"manifest delete") rm -f "$FAKE_STORE/tag-${last##*:}" ;;
push*)
  [ -z "${FAKE_PUSH_FAIL:-}" ] || { echo "Error: 403 denied" >&2; exit 1; }
  [ -z "${FAKE_PUSH_HANG:-}" ] || hang
  [ -z "${FAKE_PUSH_SLEEP:-}" ] || sleep "$FAKE_PUSH_SLEEP"
  f=${last%%:*}; [ -f "$f" ] || { echo "no file $f" >&2; exit 1; }
  h=$(sha256sum "$f" | cut -d' ' -f1); cp "$f" "$FAKE_STORE/$h"
  t=${3##*:}; : > "$FAKE_STORE/tag-$t" ;;
esac
exit 0
"""
CHILD_BLOB = b"child-blob-" * 500


def child():
    """The process of the push-hang case: reads one blob (a miss), starts a push that hangs, and returns. The atexit hook of source_cache must end it."""
    dg = "sha256:" + hashlib.sha256(CHILD_BLOB).hexdigest()

    class Resp:
        def __init__(s): s.p = 0
        def __enter__(s): return s
        def __exit__(s, *a): return False
        def read(s, n):
            c = CHILD_BLOB[s.p:s.p + n]; s.p += n; return c
    L.Registry.get = lambda self, kind, digest: Resp()
    S.install(L)
    r = L.Registry.__new__(L.Registry); r.down = r.written = 0
    assert r.blob(dg) == CHILD_BLOB


def alive(pids):
    out = []
    for p in pids:
        try: os.kill(p, 0); out.append(p)
        except ProcessLookupError: pass
        except PermissionError: out.append(p)
    return out


def main():
    tmp = tempfile.mkdtemp(prefix="selftest-source-cache-", dir=os.environ.get("TMPDIR"))
    store, work, log, pidf = (os.path.join(tmp, x) for x in ("store", "work", "argv.log", "pids")); os.makedirs(store); os.makedirs(work)
    oras = os.path.join(tmp, "oras"); open(oras, "w").write(FAKE); os.chmod(oras, 0o755)
    good = os.urandom(5000) + b"good"; bad = os.urandom(5000) + b"bad!"
    dg = "sha256:" + hashlib.sha256(good).hexdigest(); hx = dg[7:]; tag = "0.0.0-" + hx[:32]
    other = b"other blob"; dg2 = "sha256:" + hashlib.sha256(other).hexdigest(); tag2 = "0.0.0-" + dg2[7:39]
    up = {"n": 0}
    bads = []

    class Resp:
        def __init__(s, b): s.b, s.p = b, 0
        def __enter__(s): return s
        def __exit__(s, *a): return False
        def read(s, n):
            c = s.b[s.p:s.p + n]; s.p += n; return c

    def fake_get(self, kind, digest):
        up["n"] += 1; assert digest == dg; return Resp(good)

    L.Registry.get = fake_get
    base = {"INIX_SOURCE_CACHE_ORAS": oras, "INIX_SOURCE_CACHE_REF": "reg.test:5000/ci/inix-source-cache", "INIX_SOURCE_CACHE_TMP": work,
            "FAKE_STORE": store, "FAKE_LOG": log, "FAKE_PIDS": pidf}
    os.environ.update(base)
    for k in ("INIX_LAYER_CACHE", "FAKE_PUSH_FAIL", "FAKE_PUSH_HANG", "FAKE_PUSH_SLEEP", "FAKE_FETCH_MODE", "INIX_SOURCE_CACHE_FETCH_IDLE"): os.environ.pop(k, None)
    S.install(L)

    def reset(blob=None, tagged=False):
        for f in os.listdir(store): os.unlink(os.path.join(store, f))
        for f in os.listdir(work): os.unlink(os.path.join(work, f))
        open(log, "w").close(); open(pidf, "w").close(); up["n"] = 0; S._seen.clear(); S._stats.update(hits=0, bytes=0, misses=0)
        if blob is not None: open(os.path.join(store, hx), "wb").write(blob)
        if tagged: open(os.path.join(store, "tag-" + tag), "w").close()

    def calls(): return [l.rstrip("\t").split("\t") for l in open(log).read().splitlines() if l]
    def verbs(): return [" ".join(c[:2]) for c in calls()]
    def pids(): return [int(x) for x in open(pidf).read().split()]
    def leftovers(): return [f for f in os.listdir(work) if not f.startswith(".known")]
    def read():
        r = L.Registry.__new__(L.Registry); r.down = r.written = 0
        out = r.blob(dg); S.wait(); return out
    def case(name, ok, detail=""):
        print(("PASS " if ok else "FAIL ") + f"{name}: {detail}")
        if not ok: bads.append(name)
    def quiet(fn):
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf): r = fn()
        return r, buf.getvalue()

    reset(good, True); out, err = quiet(lambda: (read(), S.summary())); out = out[0]
    case("hit-good", out == good and up["n"] == 0 and verbs() == ["blob fetch"] and f"1 hits, {len(good)} bytes, 0 misses" in err, f"public reads {up['n']}, oras calls {verbs()}, stderr {err.strip()!r}")

    reset(bad, True); out, _ = quiet(read)
    case("hit-bad", out == good and up["n"] == 1 and verbs().count("blob fetch") == 2 and "manifest delete" not in verbs() and not any(v.startswith("push") for v in verbs())
         and os.path.exists(os.path.join(store, "tag-" + tag)),
         f"public reads {up['n']}, oras calls {verbs()}")

    reset(); out = read(); first = verbs()
    pushes = [c for c in calls() if c[0] == "push"]
    case("miss", out == good and up["n"] == 1 and len(pushes) == 1 and pushes[0][2].endswith(":" + tag) and os.path.exists(os.path.join(store, hx)) and not leftovers(),
         f"public reads {up['n']}, oras calls {first}, leftover files {leftovers()}")
    n = len(pushes); out = read()  # the registry holds it now
    case("miss-then-hit", out == good and up["n"] == 1 and len([c for c in calls() if c[0] == "push"]) == n, f"public reads {up['n']}")

    reset(); os.environ["FAKE_PUSH_FAIL"] = "1"
    out, err = quiet(read)
    del os.environ["FAKE_PUSH_FAIL"]
    case("push-fail", out == good and "WARNING" in err and not leftovers(), f"stderr {err.strip()[:120]!r}")

    reset(); saved = os.environ.pop("INIX_SOURCE_CACHE_ORAS"); S._seen.clear()
    r = L.Registry.__new__(L.Registry); r.down = r.written = 0; out = r.blob(dg); os.environ["INIX_SOURCE_CACHE_ORAS"] = saved
    case("disabled", out == good and up["n"] == 1 and calls() == [], f"oras calls {len(calls())}")

    reset(good, True); ld = os.path.join(tmp, "layers"); os.makedirs(ld); open(os.path.join(ld, hx), "wb").write(good); os.environ["INIX_LAYER_CACHE"] = ld
    out = read()
    case("layer-cache", out == good and up["n"] == 0 and "blob fetch" not in verbs(), f"oras calls {verbs()}")
    S._seen.clear(); out = read()  # a later reader in the same run: the registry answer is known
    case("known", out == good and verbs().count("manifest fetch") == 1 and not any(v.startswith("push") for v in verbs()), f"oras calls {verbs()}")
    del os.environ["INIX_LAYER_CACHE"]

    reset(None, True); out = read()
    case("exists", out == good and up["n"] == 1 and not any(v.startswith("push") for v in verbs()), f"oras calls {verbs()}")

    # fetch-stall: the watchdog kills the fetch group (the shell and its sleep child) and the public source is read
    reset(good, True); os.environ.update(FAKE_FETCH_MODE="hang", INIX_SOURCE_CACHE_FETCH_IDLE="1")
    t0 = time.monotonic(); out, err = quiet(read); dt = time.monotonic() - t0
    del os.environ["FAKE_FETCH_MODE"]; time.sleep(0.3)
    case("fetch-stall", out == good and up["n"] == 1 and "WARNING" in err and "sent no bytes" in err and dt < 8 and len(pids()) == 2 and not alive(pids()),
         f"{dt:.1f} s, public reads {up['n']}, pids {pids()}, alive {alive(pids())}, stderr {err.strip()[:100]!r}")

    # fetch-slow: bytes arrive for 2.4 s in all, the idle time is 1.2 s: never idle, so not killed
    reset(good, True); os.environ.update(FAKE_FETCH_MODE="slow", INIX_SOURCE_CACHE_FETCH_IDLE="1.2")
    out, err = quiet(read)
    del os.environ["FAKE_FETCH_MODE"]
    case("fetch-slow", out == good and up["n"] == 0 and "WARNING" not in err, f"public reads {up['n']}, stderr {err.strip()[:100]!r}")
    del os.environ["INIX_SOURCE_CACHE_FETCH_IDLE"]

    # partial-once: half the bytes with exit 0 (the shim retried on the primary into the same stream), then a good fetch
    reset(good, True); os.environ["FAKE_FETCH_MODE"] = "partial-once"
    out, err = quiet(read)
    del os.environ["FAKE_FETCH_MODE"]
    case("partial-once", out == good and up["n"] == 0 and verbs().count("blob fetch") == 2 and "manifest delete" not in verbs() and os.path.exists(os.path.join(store, "tag-" + tag)),
         f"public reads {up['n']}, oras calls {verbs()}, stderr {err.strip()[:100]!r}")

    # hit-to-cdir: a hit lands on the layer cache folder, with no .part file left; the next read needs no fetch
    reset(good, True); cd = os.path.join(tmp, "cdir"); os.environ["INIX_LAYER_CACHE"] = cd
    out = read(); on_disk = open(os.path.join(cd, hx), "rb").read() if os.path.exists(os.path.join(cd, hx)) else None
    n1 = verbs().count("blob fetch"); out2 = read()
    del os.environ["INIX_LAYER_CACHE"]
    case("hit-to-cdir", out == good and on_disk == good and os.listdir(cd) == [hx] and out2 == good and verbs().count("blob fetch") == n1 == 1 and up["n"] == 0,
         f"files {os.listdir(cd)}, oras calls {verbs()}")

    # slots-full: one slot, held by a slow push. The reader must not wait, and the second blob is not pushed.
    reset(); os.environ.update(FAKE_PUSH_SLEEP="2", INIX_SOURCE_CACHE_JOBS="1"); S._sem = None
    S.push_async(dg, good); t0 = time.monotonic(); _, err = quiet(lambda: S.push_async(dg2, other)); dt = time.monotonic() - t0
    S.wait()
    del os.environ["FAKE_PUSH_SLEEP"], os.environ["INIX_SOURCE_CACHE_JOBS"]; S._sem = None
    case("slots-full", dt < 0.5 and os.path.exists(os.path.join(store, "tag-" + tag)) and not os.path.exists(os.path.join(store, "tag-" + tag2)) and "slots busy" in err and not leftovers(),
         f"second call {dt:.3f} s, stderr {err.strip()[:80]!r}, leftover files {leftovers()}")

    # push-hang: a child process whose push never ends. Its exit must come within the exit wait, with a progress line, no .blob file and no orphan.
    reset(); env = dict(os.environ, FAKE_PUSH_HANG="1", INIX_SOURCE_CACHE_EXIT_WAIT="3", INIX_SOURCE_CACHE_PROGRESS="1")
    t0 = time.monotonic()
    pr = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "--child"], env=env, capture_output=True, text=True, timeout=60); dt = time.monotonic() - t0
    time.sleep(0.5); pl = pids()
    case("push-hang", pr.returncode == 0 and dt < 15 and "waiting for 1 cache push" in pr.stderr and "killed" in pr.stderr and not leftovers() and len(pl) == 2 and not alive(pl)
         and "0 hits" in pr.stderr,
         f"exit {pr.returncode}, {dt:.1f} s, leftover files {leftovers()}, pids {pl}, alive {alive(pl)}, stderr {pr.stderr.strip()[-200:]!r}")
    for p in alive(pl):  # a failed case must not leave a sleep behind
        try: os.kill(p, 9)
        except OSError: pass

    shutil.rmtree(tmp, ignore_errors=True)
    print("selftest_source_cache: " + (f"FAIL ({', '.join(bads)})" if bads else "PASS")); sys.exit(1 if bads else 0)


if __name__ == "__main__":
    child() if sys.argv[1:] == ["--child"] else main()
