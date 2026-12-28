#!/usr/bin/env python3
"""INIX-313: extract the four Xcode 27 device SDKs from the public Cirrus tart image without reassembling its disk.

  python3 -I scripts/sdk/lazy_sdks.py extract --out DIR [--layers N] [--stats FILE] [--pin NAME] [--platforms A,B] [--app Xcode_27.1.app]
  python3 -I scripts/sdk/lazy_sdks.py tree-hash DIR
  python3 -I scripts/sdk/lazy_sdks.py --self-test

A file object over the disk.v2 layers feeds apfs_extract.py. A layer is downloaded into memory only when libfsapfs reads a byte inside it,
checked against its blob digest and its uncompressed digest, decoded, and kept in a small LRU (--layers, 512 MiB each). Nothing but the extracted
SDK files is written to disk. Bytes downloaded (and so any re-download after an eviction) are counted in --stats. Needs pyfsapfs and pyliblzfse.
"""
import bisect, collections, concurrent.futures, hashlib, http.client as httpclient, json, mmap, os, sys, threading, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path += [os.environ["INIX_PYDEPS"]] if os.environ.get("INIX_PYDEPS") else []  # pip --target dir; -I drops PYTHONPATH
import apfs_extract as A, tart_reassemble as T, xcode_images  # noqa: E402

PIN = xcode_images.PINS["xcode-27-cirrus"]  # --pin NAME swaps in another Cirrus image (5.INIX-335: xcode-27.1-cirrus)
REPO = "cirruslabs/macos-tahoe-xcode"  # 9.INIX-684: Registry reads the repository of the pin in use (macos-ventura-xcode, macos-sequoia-xcode)
VOLUME, PREFIX = "Data", "/Applications/Xcode_27.app/Contents/Developer/Platforms"
PLATFORMS = ("iPhoneOS", "AppleTVOS", "WatchOS", "XROS")
PATHS = [f"{p}.platform/{x}" for p in PLATFORMS for x in ("Developer/SDKs", "Info.plist")]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None


def http(url, headers=None):
    """GET url; follow a redirect without the registry's Authorization header (the blob store rejects it)."""
    op = urllib.request.build_opener(NoRedirect)
    try:
        return op.open(urllib.request.Request(url, headers=headers or {}), timeout=120)
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 307, 308): raise
        return urllib.request.urlopen(e.headers["Location"], timeout=120)


class Registry:
    def __init__(self):
        self.repo = PIN["ref"].split("ghcr.io/", 1)[1]
        with http(f"https://ghcr.io/token?scope=repository:{self.repo}:pull") as r: self.tok = json.load(r)["token"]
        self.down = self.written = 0
        self._lock = threading.Lock()

    def get(self, kind, digest):
        return http(f"https://ghcr.io/v2/{self.repo}/{kind}/{digest}", {"Authorization": "Bearer " + self.tok, "Accept": "application/vnd.oci.image.manifest.v1+json, application/vnd.oci.image.index.v1+json"})

    def manifest(self):
        raw = self.get("manifests", PIN["manifest"]).read()
        assert "sha256:" + hashlib.sha256(raw).hexdigest() == PIN["manifest"], "manifest digest mismatch"
        return json.loads(raw)

    def _get_lock(self):
        lock = getattr(self, "_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._lock = lock
        return lock

    def blob(self, digest):
        """Blob bytes, checked against the digest. With INIX_LAYER_CACHE=DIR the compressed blob is also kept on disk, so a layer is downloaded once
        (the APFS metadata is scattered over every layer and the in-memory LRU alone re-downloads them). CI points it at $CI_SCRATCH and removes it after."""
        cdir = os.environ.get("INIX_LAYER_CACHE"); cp = os.path.join(cdir, digest.split(":")[1]) if cdir else None
        if cp and os.path.exists(cp):
            raw = open(cp, "rb").read(); assert "sha256:" + hashlib.sha256(raw).hexdigest() == digest, "cached blob digest mismatch " + digest
            return raw
        lock = self._get_lock()
        for attempt in range(4):  # a dropped or truncated transfer fails the digest check; fetch the blob again (5.INIX-335: CI saw one mismatch on a good blob)
            h, parts = hashlib.sha256(), []
            try:
                with self.get("blobs", digest) as r:
                    while (c := r.read(4 << 20)):
                        h.update(c); parts.append(c)
                        with lock: self.down += len(c)
            except (OSError, httpclient.HTTPException) as e:  # 4.INIX-606: the module, not the http() helper below (that name shadowed http.client)
                if attempt == 3: raise
                print(f"blob {digest} read failed ({e!r}); retry {attempt + 1}", file=sys.stderr); continue
            if "sha256:" + h.hexdigest() == digest: break
            if attempt == 3: raise AssertionError("blob digest mismatch " + digest)
            print(f"blob {digest} digest mismatch; retry {attempt + 1}", file=sys.stderr)
        raw = b"".join(parts)
        if cp:
            os.makedirs(cdir, exist_ok=True); tmp = f"{cp}.part.{os.getpid()}.{threading.get_ident()}"
            with open(tmp, "wb") as f: f.write(raw)
            os.replace(tmp, cp)
            with lock: self.written += len(raw)  # per-process/thread name: two readers may fetch one blob at once (4.INIX-597)
        return raw


def _verify_file_sha256(path, expected_size, expected_digest):
    try:
        if os.path.getsize(path) != expected_size: return False
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while (c := f.read(4 << 20)): h.update(c)
        return "sha256:" + h.hexdigest() == expected_digest
    except OSError:
        return False


class LazyDisk:
    """Read-only file object over the disk.v2 layers of a tart image.

    When INIX_LAYER_CACHE is set, decoded layers are cached atomically under
    <INIX_LAYER_CACHE>/decoded/<digest_hex> and served via read-only mmap so
    each layer is decoded and verified once with minimal Python heap usage.
    """
    def __init__(self, fetch, manifest, keep=6):
        self.fetch, self.layers, self.keep, self.cache, self.pos = fetch, [l for l in manifest["layers"] if l["mediaType"].endswith("disk.v2")], keep, collections.OrderedDict(), 0
        self.sizes = [int(l["annotations"]["org.cirruslabs.tart.uncompressed-size"]) for l in self.layers]
        self.starts = [sum(self.sizes[:i]) for i in range(len(self.sizes))]
        self.size = sum(self.sizes); self.loads = 0
        self.cache_dir = os.environ.get("INIX_LAYER_CACHE")
        self.decoded_dir = os.path.join(self.cache_dir, "decoded") if self.cache_dir else None
        self._mmaps = collections.OrderedDict()  # digest -> (fd, mmap_obj | None)
        self._lock = threading.Lock()
        self._layer_locks = {}

    def _layer_lock(self, digest):
        with self._lock:
            lk = self._layer_locks.get(digest)
            if lk is None:
                lk = threading.Lock()
                self._layer_locks[digest] = lk
            return lk

    def _decoded_path(self, digest):
        return os.path.join(self.decoded_dir, digest.split(":")[1])

    def _close_mmap_entry(self, entry):
        fd, mm = entry
        if mm is not None:
            try: mm.close()
            except Exception: pass
        if fd is not None:
            try: os.close(fd)
            except OSError: pass

    def close(self):
        with self._lock:
            for entry in self._mmaps.values(): self._close_mmap_entry(entry)
            self._mmaps.clear()

    def __enter__(self): return self
    def __exit__(self, *exc): self.close()

    def _decode_and_verify(self, i):
        l = self.layers[i]; d = l["digest"]; a = l["annotations"]
        raw = self.fetch(d)
        assert "sha256:" + hashlib.sha256(raw).hexdigest() == d, f"layer {i} blob digest mismatch"
        data = T.decode_bv41(raw, expected_size=self.sizes[i])
        assert len(data) == self.sizes[i] and "sha256:" + hashlib.sha256(data).hexdigest() == a["org.cirruslabs.tart.uncompressed-content-digest"], f"layer {i} uncompressed check failed"
        return data

    def _ensure_decoded_file(self, i):
        l = self.layers[i]; d = l["digest"]; a = l["annotations"]
        dp = self._decoded_path(d)
        exp_digest = a["org.cirruslabs.tart.uncompressed-content-digest"]
        if os.path.exists(dp):
            if _verify_file_sha256(dp, self.sizes[i], exp_digest):
                return dp
            try: os.unlink(dp)
            except OSError: pass
        data = self._decode_and_verify(i)
        os.makedirs(self.decoded_dir, exist_ok=True)
        tmp = f"{dp}.part.{os.getpid()}.{threading.get_ident()}"
        with open(tmp, "wb") as f: f.write(data)
        os.replace(tmp, dp)
        with self._lock: self.loads += 1
        return dp

    def ensure_decoded(self, i):
        """Ensure layer i is decoded and verified in the disk cache without holding an mmap open."""
        if not self.decoded_dir: return
        d = self.layers[i]["digest"]
        with self._layer_lock(d):
            self._ensure_decoded_file(i)

    def _open_mmap_locked(self, d, dp, size):
        if size == 0:
            self._mmaps[d] = (None, None)
            mm = b""
        else:
            fd = os.open(dp, os.O_RDONLY)
            try:
                mm = mmap.mmap(fd, 0, access=mmap.ACCESS_READ)
            except Exception:
                os.close(fd)
                raise
            self._mmaps[d] = (fd, mm)
        while len(self._mmaps) > max(1, self.keep):
            _, old = self._mmaps.popitem(last=False)
            self._close_mmap_entry(old)
        return mm

    def _read_layer_slice(self, i, o, c):
        l = self.layers[i]; d = l["digest"]
        if self.decoded_dir:
            with self._lock:
                if d in self._mmaps:
                    self._mmaps.move_to_end(d)
                    _, mm = self._mmaps[d]
                    return b"" if mm is None else bytes(mm[o:o + c])
            with self._layer_lock(d):
                with self._lock:
                    if d in self._mmaps:
                        self._mmaps.move_to_end(d)
                        _, mm = self._mmaps[d]
                        return b"" if mm is None else bytes(mm[o:o + c])
                dp = self._ensure_decoded_file(i)
                with self._lock:
                    mm = self._open_mmap_locked(d, dp, self.sizes[i])
                    return b"" if not mm else bytes(mm[o:o + c])
        return self.layer(i)[o:o + c]

    def layer(self, i):
        l = self.layers[i]; d = l["digest"]
        if self.decoded_dir:
            with self._lock:
                if d in self._mmaps:
                    self._mmaps.move_to_end(d)
                    _, mm = self._mmaps[d]
                    return b"" if mm is None else mm
            with self._layer_lock(d):
                with self._lock:
                    if d in self._mmaps:
                        self._mmaps.move_to_end(d)
                        _, mm = self._mmaps[d]
                        return b"" if mm is None else mm
                dp = self._ensure_decoded_file(i)
                with self._lock:
                    return self._open_mmap_locked(d, dp, self.sizes[i])
        with self._lock:
            if d in self.cache:
                self.cache.move_to_end(d)
                return self.cache[d]
        with self._layer_lock(d):
            with self._lock:
                if d in self.cache:
                    self.cache.move_to_end(d)
                    return self.cache[d]
            data = self._decode_and_verify(i)
            with self._lock:
                self.loads += 1
                self.cache[d] = data
                while len(self.cache) > self.keep: self.cache.popitem(last=False)
                return data

    def read(self, n=-1):
        n = self.size - self.pos if n < 0 else min(n, self.size - self.pos); out = []
        while n > 0:
            i = bisect.bisect_right(self.starts, self.pos) - 1
            o = self.pos - self.starts[i]; c = min(n, self.sizes[i] - o)
            out.append(self._read_layer_slice(i, o, c)); self.pos += c; n -= c
        return b"".join(out)

    def seek(self, o, w=0): self.pos = {0: o, 1: self.pos + o, 2: self.size + o}[w]
    def tell(self): return self.pos
    def get_size(self): return self.size


def extract(disk, out, platforms=PLATFORMS, app="Xcode_27.app"):
    import pyfsapfs
    paths = [f"{p}.platform/{x}" for p in platforms for x in ("Developer/SDKs", "Info.plist")]
    part_off, part_size = A.gpt_container(disk)
    c = pyfsapfs.container(); c.open_file_object(A.Slice(disk, part_off, part_size))
    vol = next(c.get_volume(i) for i in range(c.number_of_volumes) if c.get_volume(i).name == VOLUME)
    prefix = f"/Applications/{app}/Contents/Developer/Platforms"
    files = [f for p in paths for f in A.collect_tree(vol.get_file_entry_by_path(f"{prefix}/{p}"), p, out)]
    if disk.decoded_dir and files:
        seen, idxs = set(), []
        for _, e, _ in sorted(files, key=lambda t: A.disk_offset(t[1])):
            raw_off = part_off + A.disk_offset(e)
            if 0 <= raw_off < disk.size:
                li = bisect.bisect_right(disk.starts, raw_off) - 1
                if li not in seen:
                    seen.add(li); idxs.append(li)
        if idxs:
            workers = min(4, os.cpu_count() or 2)
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
                list(ex.map(disk.ensure_decoded, idxs))
    return A.write_files(files, ordered=True)


def tree_hash(root):
    """sha256 over sorted relative path and content hash (symlinks by target) of the four SDK subtrees, so a larger tree compares equal."""
    files = []
    for p in PATHS:
        fp = os.path.join(root, p)
        if os.path.isdir(fp) and not os.path.islink(fp):
            for d, ds, fs in os.walk(fp): files += [os.path.join(d, x) for x in fs + [x for x in ds if os.path.islink(os.path.join(d, x))]]
        elif os.path.exists(fp): files.append(fp)  # a platform left out with --platforms
    h = hashlib.sha256()
    for fp in sorted(files):
        h.update(os.path.relpath(fp, root).encode() + b"\0" + (b"L" + os.readlink(fp).encode() if os.path.islink(fp) else hashlib.sha256(open(fp, "rb").read()).digest()) + b"\n")
    return h.hexdigest()


def self_test():
    import struct, tempfile
    lits = [b"A" * 100, b"B" * 100, b"C" * 50]
    mk = lambda b: b"bv4-" + struct.pack("<I", len(b)) + b + b"bv4$"
    blobs = {"sha256:" + hashlib.sha256(mk(b)).hexdigest(): mk(b) for b in lits}
    m = {"layers": [{"mediaType": "x.disk.v2", "digest": "sha256:" + hashlib.sha256(mk(b)).hexdigest(),
                     "annotations": {"org.cirruslabs.tart.uncompressed-size": str(len(b)), "org.cirruslabs.tart.uncompressed-content-digest": "sha256:" + hashlib.sha256(b).hexdigest()}} for b in lits]}
    old_cache = os.environ.pop("INIX_LAYER_CACHE", None)
    try:
        # 1. In-memory LRU behavior when INIX_LAYER_CACHE is unset
        with LazyDisk(blobs.__getitem__, m, keep=1) as d:
            d.seek(95); assert d.read(110) == b"A" * 5 + b"B" * 100 + b"C" * 5
            d.seek(-10, 2); assert d.read() == b"C" * 10 and d.get_size() == 250
            d.seek(0); d.read(250); assert d.loads >= 3 and len(d.cache) == 1
        # 2. Disk-backed decoded cache with keep=1: decoded once even across repeated cross-layer reads
        with tempfile.TemporaryDirectory() as cdir:
            os.environ["INIX_LAYER_CACHE"] = cdir
            with LazyDisk(blobs.__getitem__, m, keep=1) as d:
                d.seek(95); assert d.read(110) == b"A" * 5 + b"B" * 100 + b"C" * 5
                d.seek(-10, 2); assert d.read() == b"C" * 10 and d.get_size() == 250
                d.seek(0); assert d.read(250) == b"A" * 100 + b"B" * 100 + b"C" * 50
                d.seek(50); assert d.read(160) == b"A" * 50 + b"B" * 100 + b"C" * 10
                assert d.loads == 3 and len(d.cache) == 0 and len(d._mmaps) == 1
            assert len(d._mmaps) == 0  # closed on context exit
            # 3. Warm reopen from decoded cache: zero new decodes
            with LazyDisk(blobs.__getitem__, m, keep=1) as d2:
                d2.seek(0); assert d2.read(250) == b"A" * 100 + b"B" * 100 + b"C" * 50
                assert d2.loads == 0
            # 4. Corrupted and truncated decoded cache files are rejected and re-decoded cleanly
            dp0 = os.path.join(cdir, "decoded", m["layers"][0]["digest"].split(":")[1])
            dp1 = os.path.join(cdir, "decoded", m["layers"][1]["digest"].split(":")[1])
            with open(dp0, "wb") as f: f.write(b"X" * len(lits[0]))  # corrupted
            with open(dp1, "wb") as f: f.write(lits[1][:10])  # truncated
            with LazyDisk(blobs.__getitem__, m, keep=1) as d3:
                d3.seek(0); assert d3.read(250) == b"A" * 100 + b"B" * 100 + b"C" * 50
                assert d3.loads == 2
            # 5. Concurrent ensure_decoded calls decode each layer at most once
            with tempfile.TemporaryDirectory() as cdir2:
                os.environ["INIX_LAYER_CACHE"] = cdir2
                with LazyDisk(blobs.__getitem__, m, keep=1) as d4:
                    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                        list(ex.map(d4.ensure_decoded, [0, 1, 2, 0, 1, 2]))
                    assert d4.loads == 3
                    d4.seek(95); assert d4.read(110) == b"A" * 5 + b"B" * 100 + b"C" * 5
                    assert d4.loads == 3
    finally:
        if old_cache is None: os.environ.pop("INIX_LAYER_CACHE", None)
        else: os.environ["INIX_LAYER_CACHE"] = old_cache
    import io  # a truncated first transfer is fetched again; a persistent mismatch still fails
    good = b"x" * 10; dg = "sha256:" + hashlib.sha256(good).hexdigest(); rg = Registry.__new__(Registry); rg.down = rg.written = 0; seq = [good[:4], good]
    rg.get = lambda kind, d: io.BytesIO(seq.pop(0)); os.environ.pop("INIX_LAYER_CACHE", None)
    assert rg.blob(dg) == good and not seq
    rg.get = lambda kind, d: io.BytesIO(b"bad")
    try: rg.blob(dg)
    except AssertionError: pass
    else: raise SystemExit("a persistent digest mismatch must fail")
    print("self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["tree-hash"]: print(tree_hash(a[1]))
    elif a[:1] == ["extract"]:
        kw = dict(zip(a[1::2], a[2::2])); PIN = xcode_images.PINS[kw.get("--pin", "xcode-27-cirrus")]; reg = Registry()
        with LazyDisk(reg.blob, reg.manifest(), int(kw.get("--layers", 6))) as disk:
            n = extract(disk, kw["--out"], kw["--platforms"].split(",") if "--platforms" in kw else PLATFORMS, kw.get("--app", "Xcode_27.app"))
            loads = disk.loads
        st = {"files": n, "bytes_downloaded": reg.down, "layer_cache_bytes_written": reg.written, "layer_loads": loads, "process_write_bytes": int(dict(l.split(": ") for l in open("/proc/self/io"))["wchar"]), "peak_rss_kb": __import__("resource").getrusage(0).ru_maxrss, "manifest": PIN["manifest"], "tree_sha256": tree_hash(kw["--out"])}
        print(json.dumps(st)); open(kw["--stats"], "w").write(json.dumps(st) + "\n") if "--stats" in kw else None
    else: sys.exit(__doc__)
