#!/usr/bin/env python3
"""13.INIX-905: a registry cache for the blobs of the pinned Cirrus image (the one source of dxroot-inputs.sh and simroot-inputs.sh).

A cold build downloaded about 7.1 GB (dxroot, 6.3 min) and 8 GB (simroot, 14.7 min at 9 MB/s) from the public GitHub-hosted registry. The source is pinned:
the manifest digest is in xcode_images.py, and every layer blob is named by its sha256 digest in that manifest. A cached blob is stored in our own registry
under the same digest. This adds no source, URL or host: the first build of a digest still reads the public source, and pushes what it read.

The cache must never fail or hang a build. Any cache problem prints one WARNING line and the build reads the public source, as before.

  Registry.blob(digest):  1. fetch ci/inix-source-cache@DIGEST (tag 0.0.0-<first 32 hex of the digest>) into a fresh file and check its sha256 against DIGEST.
                             A watchdog kills the fetch (the whole process group) after INIX_SOURCE_CACHE_FETCH_IDLE seconds (default 120) with no new bytes.
                          2. a miss, a stall or a bad hash (one retry after a bad hash): the public source, as before (digest checked there too).
                             A bad hash never deletes the tag: the registry checks a digest on upload, so a bad hash is a transport fault.
                          3. a hit is also written to the INIX_LAYER_CACHE folder, as a public read is, so an evicted layer is not pulled again.
                          4. then push the blob to our registry in the background, best-effort. The reader never waits for it: when all INIX_SOURCE_CACHE_JOBS
                             slots (default 2) are busy, the push is skipped. A blob that this run knows to be in the registry is not pushed (a small file
                             in INIX_SOURCE_CACHE_TMP keeps this for the next process).
  At exit: wait at most INIX_SOURCE_CACHE_EXIT_WAIT seconds (default 300) for the pushes, print a progress line every INIX_SOURCE_CACHE_PROGRESS seconds
  (default 60), then kill the process group of each push that still runs (oras writes the manifest last, so a cut push leaves no tag). One summary line follows.

Every oras call runs in its own session (start_new_session), because INIX_SOURCE_CACHE_ORAS is the oras-replica.sh shim, which runs the real oras as a child.
A timeout kills the whole group, not only the shim.

The bytes that reach the caller are always checked against the pinned digest, so the output of the recipes does not change. Nothing is cached unless
INIX_SOURCE_CACHE_ORAS (the oras binary of the recipe: ROOT/bin/oras, the replica shim) and INIX_SOURCE_CACHE_REF (REGISTRY/ci/inix-source-cache) are set; the
recipes set them. INIX_SOURCE_CACHE_TMP is the folder for the files of a fetch and a push (default $TMPDIR).
This file is deliberately in no recipe's key() hash list (as oras-replica.sh): a change here rebuilds no bundle. sysvol.py and dyldcache.py call install().
Test: scripts/sdk/selftest_source_cache.py."""
import atexit, hashlib, os, signal, subprocess, sys, tempfile, threading, time

MEDIA = "application/vnd.inix.source-blob.v1"
_pending, _lock = [], threading.Lock()
_procs, _files = set(), set()  # the live oras calls and the push files, so that the exit can clean up
_stats = {"hits": 0, "bytes": 0, "misses": 0}


def _log(msg): print(f"source-cache: {msg}", file=sys.stderr, flush=True)


def _num(name, default):
    try: return float(os.environ.get(name) or default)
    except ValueError: return float(default)


def _enabled(): return bool(os.environ.get("INIX_SOURCE_CACHE_ORAS") and os.environ.get("INIX_SOURCE_CACHE_REF"))


def _tag(digest): return "0.0.0-" + digest.split(":", 1)[1][:32]  # the 0.0.0 prefix is the tag form that registry retention keeps (10.INIX-898)


def _tmpdir():
    d = os.environ.get("INIX_SOURCE_CACHE_TMP") or tempfile.gettempdir(); os.makedirs(d, exist_ok=True); return d


def _spawn(args, **kw):
    # 13.INIX-905: the shim's own idle watchdog is off here, because this module has its own (INIX_SOURCE_CACHE_FETCH_IDLE) and kills the whole group.
    p = subprocess.Popen([os.environ["INIX_SOURCE_CACHE_ORAS"], *args], start_new_session=True, **{**kw, "env": {**kw.get("env", os.environ), "INIX_ORAS_PULL_IDLE": "0"}})
    with _lock: _procs.add(p)
    return p


def _kill(p):
    """Kill the whole process group of an oras call (the shim and the real oras below it) and reap it."""
    try: os.killpg(p.pid, signal.SIGKILL)
    except OSError: pass
    try: p.kill()
    except OSError: pass
    try: p.wait(timeout=10)
    except subprocess.SubprocessError: pass
    with _lock: _procs.discard(p)


def _run(args, timeout, **kw):
    """Run oras with a time limit. Returns (exit code, stderr text), or None after a timeout (the group is killed)."""
    p = _spawn(args, **kw)
    try:
        _out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(p)
        try: p.communicate(timeout=5)
        except (subprocess.SubprocessError, OSError): pass
        return None
    except BaseException:
        _kill(p); raise
    with _lock: _procs.discard(p)
    return p.returncode, err or ""


def _known_path():
    d = os.environ.get("INIX_SOURCE_CACHE_TMP"); return os.path.join(d, ".known-digests") if d else None


def _known(digest):
    """True when this run, or an earlier process of it, saw the blob in the registry or pushed it there."""
    p = _known_path()
    if not p: return False
    try:
        with open(p) as f: return digest.split(":", 1)[1] in f.read().split()
    except OSError: return False


def _mark(digest):
    p = _known_path()
    if not p: return
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a") as f: f.write(digest.split(":", 1)[1] + "\n")
    except OSError: pass


def _size(path):
    try: return os.stat(path).st_size
    except OSError: return 0


def _fetch(digest, path):
    """oras blob fetch into path. Returns the exit code, or "stall" after FETCH_IDLE seconds without new bytes (the group is killed)."""
    idle = _num("INIX_SOURCE_CACHE_FETCH_IDLE", 120); tick = max(0.05, min(1.0, idle / 4))
    p = _spawn(["blob", "fetch", "--plain-http", "--output", path, f"{os.environ['INIX_SOURCE_CACHE_REF']}@{digest}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    size, last = -1, time.monotonic()
    try:
        while True:
            try:
                rc = p.wait(timeout=tick); break
            except subprocess.TimeoutExpired: pass
            n = _size(path)
            if n != size: size, last = n, time.monotonic()
            elif time.monotonic() - last > idle:
                _kill(p); return "stall"
    except BaseException:
        _kill(p); raise
    with _lock: _procs.discard(p)
    return rc


def pull(digest):
    """The blob bytes of our registry, or None (a miss, a stall, an error or a bad hash). The sha256 is checked here, against the pinned digest."""
    hx = digest.split(":", 1)[1]
    for attempt in (1, 2):
        path = None
        try:
            path = os.path.join(_tmpdir(), f"{hx}.fetch.{os.getpid()}.{attempt}")
            rc = _fetch(digest, path)
            if rc == "stall":
                _log(f"WARNING: cache pull of {digest} sent no bytes for {_num('INIX_SOURCE_CACHE_FETCH_IDLE', 120):g} s; killed, reading the public source"); return None
            if rc != 0 or not _size(path): return None  # a miss
            with open(path, "rb") as f: raw = f.read()
        except OSError as e:
            _log(f"WARNING: cache pull of {digest} could not run ({e!r}); reading the public source"); return None
        finally:
            if path:
                try: os.unlink(path)
                except OSError: pass
        if "sha256:" + hashlib.sha256(raw).hexdigest() == digest: return raw
        # The registry checks a digest on upload, so the tag is good and the read was cut or mixed (the shim may retry on the primary after a partial replica read). Keep the tag.
        _log(f"WARNING: cached blob {digest} has the wrong hash on try {attempt} of 2" + ("; retrying" if attempt == 1 else "; reading the public source"))
    return None


def _exists(digest):
    r = _run(["manifest", "fetch", "--plain-http", "--descriptor", f"{os.environ['INIX_SOURCE_CACHE_REF']}:{_tag(digest)}"], 120,
             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return bool(r) and r[0] == 0


def _push_job(digest, holder, sem):
    path = None
    try:
        if _exists(digest): _mark(digest); return
        path = os.path.join(_tmpdir(), digest.split(":", 1)[1] + ".blob")
        with _lock: _files.add(path)
        with open(path, "wb") as f: f.write(holder.pop())
        r = _run(["push", "--plain-http", f"{os.environ['INIX_SOURCE_CACHE_REF']}:{_tag(digest)}", f"{os.path.basename(path)}:{MEDIA}"], _num("INIX_SOURCE_CACHE_PUSH_TIMEOUT", 1800),
                 cwd=os.path.dirname(path), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                 # 10.INIX-911: the oras shim retries a push while the registry is unreachable; here two short waits (5 s, 15 s), then the warning below
                 env={**os.environ, "INIX_ORAS_WRITE_DELAYS": os.environ.get("INIX_SOURCE_CACHE_PUSH_DELAYS", "5 15")})
        if r is None: _log(f"WARNING: cache push of {digest} timed out; killed")
        elif r[0] != 0: _log(f"WARNING: cache push of {digest} failed (exit {r[0]}): {r[1].strip()[-300:]}")
        else: _mark(digest)
    except (OSError, subprocess.SubprocessError) as e:
        _log(f"WARNING: cache push of {digest} failed ({e!r})")
    finally:
        holder.clear()
        if path:
            try: os.unlink(path)
            except OSError: pass
            with _lock: _files.discard(path)
        sem.release()


_sem, _seen = None, set()


def push_async(digest, raw):
    """Push raw in a daemon thread. Never blocks the caller: when INIX_SOURCE_CACHE_JOBS pushes run, the push is skipped, so the disk holds at most that many blobs.
    A digest is pushed once per process, and not at all when this run knows that the registry has it. The thread checks the registry first (a slow call, so not here)."""
    global _sem
    with _lock:
        if digest in _seen: return
        _seen.add(digest)
        if _sem is None: _sem = threading.BoundedSemaphore(max(1, int(_num("INIX_SOURCE_CACHE_JOBS", 2))))
    if _known(digest): return
    if not _sem.acquire(blocking=False):
        _log(f"all push slots busy; {digest} is not pushed by this process")
        with _lock: _seen.discard(digest)  # a later read may push it
        return
    holder = [raw]
    try:
        t = threading.Thread(target=_push_job, args=(digest, holder, _sem), daemon=True); t.start()
    except (RuntimeError, OSError) as e:
        _log(f"WARNING: cache push of {digest} not started ({e!r})")
        _sem.release(); return
    with _lock: _pending.append(t)


def wait():
    """At exit: wait a bounded time for the pushes, with a progress line, then kill what still runs."""
    with _lock: ts = list(_pending); _pending.clear()
    limit, every = _num("INIX_SOURCE_CACHE_EXIT_WAIT", 300), _num("INIX_SOURCE_CACHE_PROGRESS", 60)
    t0 = time.monotonic(); nxt = t0 + every
    while True:
        alive = [t for t in ts if t.is_alive()]
        if not alive: return
        now = time.monotonic()
        if now - t0 >= limit: break
        if now >= nxt:
            _log(f"waiting for {len(alive)} cache push(es); {int(limit - (now - t0))} s left"); nxt += every
        alive[0].join(0.1)
    _log(f"WARNING: {len(alive)} cache push(es) still run after {limit:g} s; killed")
    with _lock: live = list(_procs)
    for p in live:
        if p.poll() is None: _kill(p)
    for t in alive: t.join(5)
    with _lock: left = list(_files); _files.clear()
    for f in left:
        try: os.unlink(f)
        except OSError: pass


def summary(): _log(f"{_stats['hits']} hits, {_stats['bytes']} bytes, {_stats['misses']} misses")


def _keep(cp, raw, reg):
    """Write a blob to the layer cache folder as lazy_sdks does: a per-process name, then rename."""
    try:
        os.makedirs(os.path.dirname(cp), exist_ok=True); tmp = f"{cp}.part.{os.getpid()}"
        with open(tmp, "wb") as f: f.write(raw)
        os.replace(tmp, cp); reg.written = getattr(reg, "written", 0) + len(raw)
    except OSError as e:
        _log(f"WARNING: layer cache write of {os.path.basename(cp)} failed ({e!r})")


def install(L):
    """Wrap lazy_sdks.Registry.blob (L is the module) with the cache. A no-op when the cache is not configured or already installed."""
    if not _enabled() or getattr(L.Registry, "_source_cache", False): return
    orig = L.Registry.blob

    def blob(self, digest):
        if not _enabled(): return orig(self, digest)
        cdir = os.environ.get("INIX_LAYER_CACHE")  # a blob already on the layer cache disk needs no registry call
        cp = os.path.join(cdir, digest.split(":")[1]) if cdir else None
        if not (cp and os.path.exists(cp)):
            raw = pull(digest)
            if raw is not None:
                _stats["hits"] += 1; _stats["bytes"] += len(raw); self.cached = getattr(self, "cached", 0) + len(raw)
                _mark(digest)
                if cp: _keep(cp, raw, self)
                return raw
            _stats["misses"] += 1
        raw = orig(self, digest)  # the public source, its digest checked there
        push_async(digest, raw)
        return raw

    L.Registry.blob = blob; L.Registry._source_cache = True
    atexit.register(summary)  # atexit runs last in, first out: wait() first, then the summary line
    atexit.register(wait)
