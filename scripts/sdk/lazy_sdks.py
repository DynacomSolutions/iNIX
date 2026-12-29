#!/usr/bin/env python3
"""INIX-313: extract the four Xcode 27 device SDKs from the public Cirrus tart image without reassembling its disk.

  python3 -I scripts/sdk/lazy_sdks.py extract --out DIR [--layers N] [--stats FILE] [--pin NAME] [--platforms A,B] [--app Xcode_27.1.app]
  python3 -I scripts/sdk/lazy_sdks.py tree-hash DIR
  python3 -I scripts/sdk/lazy_sdks.py --self-test

A file object over the disk.v2 layers feeds apfs_extract.py. A layer is downloaded into memory only when libfsapfs reads a byte inside it,
checked against its blob digest and its uncompressed digest, decoded, and kept in a small LRU (--layers, 512 MiB each). Nothing but the extracted
SDK files is written to disk. Bytes downloaded (and so any re-download after an eviction) are counted in --stats. Needs pyfsapfs and pyliblzfse.
"""
import bisect, collections, concurrent.futures, contextlib, hashlib, http.client as httpclient, json, mmap, os, shutil, sys, threading, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path += [os.environ["INIX_PYDEPS"]] if os.environ.get("INIX_PYDEPS") else []  # pip --target dir; -I drops PYTHONPATH
import apfs_extract as A, tart_reassemble as T, xcode_images  # noqa: E402

PIN = xcode_images.PINS["xcode-27-cirrus"]  # --pin NAME swaps in another Cirrus image (5.INIX-335: xcode-27.1-cirrus)
REPO = "cirruslabs/macos-tahoe-xcode"  # 9.INIX-684: Registry reads the repository of the pin in use (macos-ventura-xcode, macos-sequoia-xcode)
VOLUME, PREFIX = "Data", "/Applications/Xcode_27.app/Contents/Developer/Platforms"
PLATFORMS = ("iPhoneOS", "AppleTVOS", "WatchOS", "XROS")
PATHS = [f"{p}.platform/{x}" for p in PLATFORMS for x in ("Developer/SDKs", "Info.plist")]
DECODED_CACHE_MIN_BYTES = 4 << 30  # 4 GiB floor for <INIX_LAYER_CACHE>/decoded
DECODED_CACHE_FREE_HEADROOM = 4 << 30  # Keep at least 4 GiB free on the cache filesystem
BLOCK_SIZE = 4096
BLOCK_CACHE_MAX_READ = 65536
BLOCK_CACHE_DEFAULT_BYTES = 128 << 20  # 128 MiB (32,768 4 KiB blocks)
MMAP_WINDOW_MIN = 32
PREFETCH_AHEAD_LAYERS = 3


def _allocated_bytes(st):
    """Actual allocated disk bytes for a file (sparse-aware), bounded by logical size."""
    blocks = getattr(st, "st_blocks", 0)
    return min(st.st_size, blocks * 512) if blocks > 0 else st.st_size


def _write_sparse_file(path, data):
    """Write data sparsely to path, skipping all-zero 4 MiB chunks while preserving logical size."""
    with open(path, "wb") as f:
        T.write_sparse(f, 0, data)
        f.truncate(len(data))


def _default_decoded_cache_max_bytes(cache_dir, existing_bytes=0):
    """Size the decoded cache cap from available disk space, keeping 4 GiB headroom."""
    probe = os.path.abspath(cache_dir)
    while not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return DECODED_CACHE_MIN_BYTES
        probe = parent
    try:
        free_bytes = shutil.disk_usage(probe).free
    except OSError:
        return DECODED_CACHE_MIN_BYTES
    avail_bytes = free_bytes + max(0, existing_bytes)
    return max(DECODED_CACHE_MIN_BYTES, avail_bytes - DECODED_CACHE_FREE_HEADROOM)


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


def _stat_sig(st):
    return (st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino)


def _verify_file_sha256(path, expected_size, expected_digest):
    """Verify file size and SHA-256 over a single fd; return stat sig tuple on success, else None."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return None
    try:
        st_before = os.fstat(fd)
        if st_before.st_size != expected_size:
            return None
        sig_before = _stat_sig(st_before)
        h = hashlib.sha256()
        with os.fdopen(fd, "rb", closefd=False) as f:
            while (c := f.read(4 << 20)):
                h.update(c)
        st_after = os.fstat(fd)
        if _stat_sig(st_after) != sig_before:
            return None
        if "sha256:" + h.hexdigest() != expected_digest:
            return None
        return sig_before
    except OSError:
        return None
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


class LazyDisk:
    """Read-only file object over the disk.v2 layers of a tart image.

    When INIX_LAYER_CACHE is set, decoded layers are cached atomically under
    <INIX_LAYER_CACHE>/decoded/<digest_hex> with an LRU disk-size cap
    (INIX_LAYER_CACHE_MAX_BYTES, or dynamic free-space cap keeping 4 GiB
    headroom) and served via read-only mmap.
    """
    def __init__(self, fetch, manifest, keep=6):
        self.fetch, self.layers, self.keep, self.cache, self.pos = fetch, [l for l in manifest["layers"] if l["mediaType"].endswith("disk.v2")], keep, collections.OrderedDict(), 0
        self.sizes = [int(l["annotations"]["org.cirruslabs.tart.uncompressed-size"]) for l in self.layers]
        self.starts = [sum(self.sizes[:i]) for i in range(len(self.sizes))]
        self.size = sum(self.sizes); self.loads = 0
        self.cache_dir = os.environ.get("INIX_LAYER_CACHE")
        self.decoded_dir = os.path.join(self.cache_dir, "decoded") if self.cache_dir else None
        self._mmaps = collections.OrderedDict()  # digest -> (fd, mmap_obj | None)
        self._disk_lru = collections.OrderedDict()  # digest_hex -> allocated_bytes (oldest first)
        self._verified_decoded = {}  # digest_hex -> (st_size, st_mtime_ns, st_ctime_ns, st_ino)
        self._pinned = {}  # digest_hex -> refcount (never evicted from decoded LRU while > 0)
        self._block_cache = collections.OrderedDict()  # (layer_idx, block_idx) -> bytes (<= 4096)
        self._block_cache_bytes = 0
        raw_blk_cap = os.environ.get("INIX_BLOCK_CACHE_MAX_BYTES", "")
        self.max_block_cache_bytes = max(0, int(raw_blk_cap)) if raw_blk_cap.strip() else BLOCK_CACHE_DEFAULT_BYTES
        self._lock = threading.Lock()
        self._layer_locks = {}
        if self.decoded_dir and os.path.isdir(self.decoded_dir):
            entries = []
            try:
                for name in os.listdir(self.decoded_dir):
                    if ".part." in name: continue
                    fp = os.path.join(self.decoded_dir, name)
                    try:
                        st = os.stat(fp)
                    except OSError:
                        continue
                    if os.path.isfile(fp):
                        entries.append((st.st_mtime, name, _allocated_bytes(st)))
            except OSError:
                pass
            for _, name, sz in sorted(entries):
                self._disk_lru[name] = sz
        raw_cap = os.environ.get("INIX_LAYER_CACHE_MAX_BYTES", "")
        if raw_cap.strip():
            self.max_decoded_bytes = max(0, int(raw_cap))
        elif self.cache_dir:
            self.max_decoded_bytes = _default_decoded_cache_max_bytes(self.cache_dir, sum(self._disk_lru.values()))
        else:
            self.max_decoded_bytes = DECODED_CACHE_MIN_BYTES

    def _layer_lock(self, digest):
        with self._lock:
            lk = self._layer_locks.get(digest)
            if lk is None:
                lk = threading.Lock()
                self._layer_locks[digest] = lk
            return lk

    def _decoded_path(self, digest):
        return os.path.join(self.decoded_dir, digest.split(":")[1])

    def _pin_digest(self, d_hex):
        with self._lock:
            self._pinned[d_hex] = self._pinned.get(d_hex, 0) + 1

    def _unpin_digest(self, d_hex):
        with self._lock:
            cnt = self._pinned.get(d_hex, 0)
            if cnt <= 1:
                self._pinned.pop(d_hex, None)
            else:
                self._pinned[d_hex] = cnt - 1

    @contextlib.contextmanager
    def pin_layer(self, i):
        d_hex = self.layers[i]["digest"].split(":")[1]
        self._pin_digest(d_hex)
        try:
            yield
        finally:
            self._unpin_digest(d_hex)

    def _evict_decoded_lru_locked(self, reserve=0, keep_hex=None):
        """Evict least-recently-used decoded cache files so total bytes + reserve <= max_decoded_bytes."""
        total = sum(self._disk_lru.values())
        for d_hex in list(self._disk_lru.keys()):
            if total + reserve <= self.max_decoded_bytes:
                break
            if d_hex == keep_hex or self._pinned.get(d_hex, 0) > 0:
                continue
            digest = f"sha256:{d_hex}"
            if digest in self._mmaps:
                self._close_mmap_entry(self._mmaps.pop(digest))
            dp = os.path.join(self.decoded_dir, d_hex)
            try:
                os.unlink(dp)
            except FileNotFoundError:
                pass
            except OSError:
                continue
            total -= self._disk_lru.pop(d_hex, 0)
            self._verified_decoded.pop(d_hex, None)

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
        d_hex = d.split(":")[1]
        dp = self._decoded_path(d)
        exp_digest = a["org.cirruslabs.tart.uncompressed-content-digest"]
        try:
            st = os.stat(dp)
        except OSError:
            st = None
        if st is not None:
            sig = _stat_sig(st)
            with self._lock:
                cached_sig = self._verified_decoded.get(d_hex)
            if cached_sig == sig and st.st_size == self.sizes[i]:
                with self._lock:
                    self._disk_lru[d_hex] = _allocated_bytes(st)
                    self._disk_lru.move_to_end(d_hex)
                return dp
            verified_sig = _verify_file_sha256(dp, self.sizes[i], exp_digest)
            if verified_sig is not None:
                with self._lock:
                    self._verified_decoded[d_hex] = verified_sig
                    self._disk_lru[d_hex] = _allocated_bytes(st) if sig == verified_sig else self.sizes[i]
                    self._disk_lru.move_to_end(d_hex)
                return dp
            try: os.unlink(dp)
            except OSError: pass
            with self._lock:
                self._disk_lru.pop(d_hex, None)
                self._verified_decoded.pop(d_hex, None)
        data = self._decode_and_verify(i)
        os.makedirs(self.decoded_dir, exist_ok=True)
        with self._lock:
            self._evict_decoded_lru_locked(reserve=len(data), keep_hex=d_hex)
        tmp = f"{dp}.part.{os.getpid()}.{threading.get_ident()}"
        _write_sparse_file(tmp, data)
        os.replace(tmp, dp)
        st = os.stat(dp)
        with self._lock:
            self._verified_decoded[d_hex] = _stat_sig(st)
            self._disk_lru[d_hex] = _allocated_bytes(st)
            self._disk_lru.move_to_end(d_hex)
            self._evict_decoded_lru_locked(reserve=0, keep_hex=d_hex)
            self.loads += 1
        return dp

    def ensure_decoded(self, i):
        """Ensure layer i is decoded and verified in the disk cache without holding an mmap open."""
        if not self.decoded_dir: return
        d = self.layers[i]["digest"]
        with self.pin_layer(i):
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
        while len(self._mmaps) > max(self.keep, MMAP_WINDOW_MIN):
            _, old = self._mmaps.popitem(last=False)
            self._close_mmap_entry(old)
        return mm

    def layer(self, i):
        l = self.layers[i]; d = l["digest"]
        d_hex = d.split(":")[1]
        if self.decoded_dir:
            with self._lock:
                if d in self._mmaps:
                    self._mmaps.move_to_end(d)
                    if d_hex in self._disk_lru:
                        self._disk_lru.move_to_end(d_hex)
                    _, mm = self._mmaps[d]
                    return b"" if mm is None else mm
            with self.pin_layer(i):
                with self._layer_lock(d):
                    with self._lock:
                        if d in self._mmaps:
                            self._mmaps.move_to_end(d)
                            if d_hex in self._disk_lru:
                                self._disk_lru.move_to_end(d_hex)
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

    def _cache_block_locked(self, key, data):
        sz = len(data)
        if sz > self.max_block_cache_bytes:
            return
        old = self._block_cache.pop(key, None)
        if old is not None:
            self._block_cache_bytes -= len(old)
        self._block_cache[key] = data
        self._block_cache_bytes += sz
        while self._block_cache_bytes > self.max_block_cache_bytes and self._block_cache:
            _, evicted = self._block_cache.popitem(last=False)
            self._block_cache_bytes -= len(evicted)

    def read(self, n=-1):
        n = self.size - self.pos if n < 0 else min(n, self.size - self.pos); out = []
        if n <= 0:
            return b""
        use_blk_cache = self.max_block_cache_bytes > 0 and n <= BLOCK_CACHE_MAX_READ
        while n > 0:
            i = bisect.bisect_right(self.starts, self.pos) - 1
            o = self.pos - self.starts[i]; layer_size = self.sizes[i]; c = min(n, layer_size - o)
            if not use_blk_cache:
                out.append(self.layer(i)[o:o + c]); self.pos += c; n -= c
                continue
            layer_buf = None
            while c > 0:
                blk_idx = o // BLOCK_SIZE
                blk_start = blk_idx * BLOCK_SIZE
                blk_end = min(layer_size, blk_start + BLOCK_SIZE)
                in_blk = o - blk_start
                take = min(c, blk_end - o)
                key = (i, blk_idx)
                with self._lock:
                    blk = self._block_cache.get(key)
                    if blk is not None:
                        self._block_cache.move_to_end(key)
                if blk is None:
                    if layer_buf is None:
                        layer_buf = self.layer(i)
                    blk = bytes(layer_buf[blk_start:blk_end])
                    with self._lock:
                        self._cache_block_locked(key, blk)
                out.append(blk[in_blk:in_blk + take])
                o += take; c -= take; self.pos += take; n -= take
        return b"".join(out)

    def seek(self, o, w=0): self.pos = {0: o, 1: self.pos + o, 2: self.size + o}[w]
    def tell(self): return self.pos
    def get_size(self): return self.size


def _group_by_layer(disk, part_off, files, offset_fn=None):
    """Compute disk offset once per file, sort by offset, and group by layer index."""
    if offset_fn is None:
        offset_fn = A.disk_offset
    items = [(offset_fn(e), dst, e, m) for dst, e, m in files]
    items.sort(key=lambda t: t[0])
    groups = []
    cur_li = None
    cur_items = []
    for off, dst, e, m in items:
        raw_off = part_off + off
        if disk.size > 0 and 0 <= raw_off < disk.size:
            li = bisect.bisect_right(disk.starts, raw_off) - 1
        else:
            li = -1
        if li != cur_li:
            if cur_items:
                groups.append((cur_li, cur_items))
            cur_li = li
            cur_items = []
        cur_items.append((dst, e, m))
    if cur_items:
        groups.append((cur_li, cur_items))
    return groups


def _extract_items(disk, part_off, files, offset_fn=None, write_fn=None):
    """Extract files in single-pass sorted layer groups with rolling background prefetch."""
    if not files:
        return 0
    groups = _group_by_layer(disk, part_off, files, offset_fn=offset_fn)
    if write_fn is None:
        def write_fn(dst, e, m):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as f:
                f.write(A.read_file(e))
            os.chmod(dst, m & 0o777 | 0o200)
    total_files = 0
    valid_idxs = [li for li, _ in groups if li >= 0]
    if disk.decoded_dir and valid_idxs:
        workers = min(4, os.cpu_count() or 2)
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            in_flight = {}  # pf_li -> (future, d_hex)
            next_pf = 0
            cur_valid = 0
            try:
                for li, items in groups:
                    if li >= 0:
                        d_hex = disk.layers[li]["digest"].split(":")[1]
                        disk._pin_digest(d_hex)
                        try:
                            budget_used = disk.sizes[li] + sum(
                                disk.sizes[pf_li] for pf_li in in_flight if pf_li != li
                            )
                            max_target = min(len(valid_idxs), cur_valid + 1 + PREFETCH_AHEAD_LAYERS)
                            if next_pf <= cur_valid:
                                next_pf = cur_valid + 1
                            while next_pf < max_target:
                                pf_li = valid_idxs[next_pf]
                                pf_sz = disk.sizes[pf_li]
                                if budget_used + pf_sz > disk.max_decoded_bytes:
                                    break
                                if pf_li not in in_flight:
                                    pf_hex = disk.layers[pf_li]["digest"].split(":")[1]
                                    disk._pin_digest(pf_hex)
                                    try:
                                        in_flight[pf_li] = (ex.submit(disk.ensure_decoded, pf_li), pf_hex)
                                    except Exception:
                                        disk._unpin_digest(pf_hex)
                                        raise
                                    budget_used += pf_sz
                                next_pf += 1
                            entry = in_flight.pop(li, None)
                            if entry is not None:
                                fut, pf_hex = entry
                                try:
                                    fut.result()
                                finally:
                                    disk._unpin_digest(pf_hex)
                            cur_valid += 1
                            for dst, e, m in items:
                                write_fn(dst, e, m)
                                total_files += 1
                        finally:
                            disk._unpin_digest(d_hex)
                    else:
                        for dst, e, m in items:
                            write_fn(dst, e, m)
                            total_files += 1
            finally:
                for fut, pf_hex in in_flight.values():
                    try:
                        fut.result()
                    except Exception:
                        pass
                    finally:
                        disk._unpin_digest(pf_hex)
                in_flight.clear()
    else:
        for _, items in groups:
            for dst, e, m in items:
                write_fn(dst, e, m)
                total_files += 1
    return total_files


def extract(disk, out, platforms=PLATFORMS, app="Xcode_27.app"):
    import pyfsapfs
    paths = [f"{p}.platform/{x}" for p in platforms for x in ("Developer/SDKs", "Info.plist")]
    part_off, part_size = A.gpt_container(disk)
    c = pyfsapfs.container(); c.open_file_object(A.Slice(disk, part_off, part_size))
    vol = next(c.get_volume(i) for i in range(c.number_of_volumes) if c.get_volume(i).name == VOLUME)
    prefix = f"/Applications/{app}/Contents/Developer/Platforms"
    files = [f for p in paths for f in A.collect_tree(vol.get_file_entry_by_path(f"{prefix}/{p}"), p, out)]
    return _extract_items(disk, part_off, files)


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
    old_cap = os.environ.pop("INIX_LAYER_CACHE_MAX_BYTES", None)
    old_blk_cap = os.environ.pop("INIX_BLOCK_CACHE_MAX_BYTES", None)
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
                assert d.loads == 3 and len(d.cache) == 0 and len(d._mmaps) == 3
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
            # 6. layer() subclass override (like sysvol.ProgressDisk) fires with INIX_LAYER_CACHE set
            with tempfile.TemporaryDirectory() as cdir3:
                os.environ["INIX_LAYER_CACHE"] = cdir3
                seen_progress = []
                class ProgressDisk(LazyDisk):
                    def layer(self, i):
                        n = self.loads
                        out = super().layer(i)
                        if self.loads != n: seen_progress.append((i, self.loads))
                        return out
                with ProgressDisk(blobs.__getitem__, m, keep=1) as d5:
                    d5.seek(0); assert d5.read(250) == b"A" * 100 + b"B" * 100 + b"C" * 50
                assert seen_progress == [(0, 1), (1, 2), (2, 3)], seen_progress
            # 7. Disk-size cap evicts least-recently-used decoded files
            with tempfile.TemporaryDirectory() as cdir4:
                os.environ["INIX_LAYER_CACHE"] = cdir4
                os.environ["INIX_LAYER_CACHE_MAX_BYTES"] = "150"
                decoded_dir = os.path.join(cdir4, "decoded")
                disk_bytes = lambda: sum(os.path.getsize(os.path.join(decoded_dir, f)) for f in os.listdir(decoded_dir))
                with LazyDisk(blobs.__getitem__, m, keep=4) as d6:
                    d6.seek(0); assert d6.read(100) == lits[0]
                    assert disk_bytes() == 100
                    d6.seek(100); assert d6.read(100) == lits[1]
                    assert disk_bytes() == 100  # layer 0 evicted to stay <= 150
                    d6.seek(200); assert d6.read(50) == lits[2]
                    assert disk_bytes() == 150  # layers 1 (100) + 2 (50) fit in 150
                    assert d6.loads == 3
                    d6.seek(0); assert d6.read(250) == b"A" * 100 + b"B" * 100 + b"C" * 50
                    assert disk_bytes() <= 150
                # Single layer larger than cap still succeeds and evicts all other layers
                os.environ["INIX_LAYER_CACHE_MAX_BYTES"] = "60"
                with LazyDisk(blobs.__getitem__, m, keep=4) as d7:
                    d7.seek(0); assert d7.read(100) == lits[0]
                    assert disk_bytes() == 100 and len(os.listdir(decoded_dir)) == 1
            # 8. Dynamic default cap scales with free disk space and honors explicit override
            with tempfile.TemporaryDirectory() as cdir5:
                os.environ["INIX_LAYER_CACHE"] = cdir5
                os.environ.pop("INIX_LAYER_CACHE_MAX_BYTES", None)
                orig_du = shutil.disk_usage
                FakeDU = collections.namedtuple("FakeDU", ["total", "used", "free"])
                try:
                    shutil.disk_usage = lambda _: FakeDU(100 << 30, 80 << 30, 20 << 30)
                    assert _default_decoded_cache_max_bytes(cdir5, existing_bytes=2 << 30) == 18 << 30
                    with LazyDisk(blobs.__getitem__, m, keep=4) as d8:
                        assert d8.max_decoded_bytes == 16 << 30  # 20 GiB free - 4 GiB headroom
                    shutil.disk_usage = lambda _: FakeDU(10 << 30, 5 << 30, 5 << 30)
                    with LazyDisk(blobs.__getitem__, m, keep=4) as d9:
                        assert d9.max_decoded_bytes == DECODED_CACHE_MIN_BYTES  # 4 GiB floor
                    os.environ["INIX_LAYER_CACHE_MAX_BYTES"] = str(12 << 30)
                    shutil.disk_usage = lambda _: FakeDU(100 << 30, 80 << 30, 20 << 30)
                    with LazyDisk(blobs.__getitem__, m, keep=4) as d10:
                        assert d10.max_decoded_bytes == 12 << 30  # explicit override wins
                finally:
                    shutil.disk_usage = orig_du
            # 9. 4 KiB block cache serves repeated small reads with zero new layer_loads after decoded eviction
            with tempfile.TemporaryDirectory() as cdir6:
                os.environ["INIX_LAYER_CACHE"] = cdir6
                os.environ["INIX_LAYER_CACHE_MAX_BYTES"] = "150"
                decoded_dir = os.path.join(cdir6, "decoded")
                with LazyDisk(blobs.__getitem__, m, keep=1) as d11:
                    d11.seek(0); assert d11.read(50) == lits[0][:50]
                    assert d11.loads == 1
                    # Read layer 1 and layer 2 to evict layer 0 from decoded/
                    d11.seek(100); assert d11.read(100) == lits[1]
                    d11.seek(200); assert d11.read(50) == lits[2]
                    dp0 = os.path.join(decoded_dir, m["layers"][0]["digest"].split(":")[1])
                    assert not os.path.exists(dp0) and d11.loads == 3
                    # Re-reading layer 0 small range is served from _block_cache with zero new layer_loads
                    d11.seek(0); assert d11.read(50) == lits[0][:50]
                    assert d11.loads == 3
            # 10. Verified-file stat fast-path skips redundant SHA-256 on reopen within same LazyDisk,
            #     but still verifies on a fresh LazyDisk or when size/mtime_ns/content changes.
            with tempfile.TemporaryDirectory() as cdir7:
                os.environ["INIX_LAYER_CACHE"] = cdir7
                os.environ.pop("INIX_LAYER_CACHE_MAX_BYTES", None)
                os.environ["INIX_BLOCK_CACHE_MAX_BYTES"] = "0"
                verify_calls = 0
                orig_verify = _verify_file_sha256
                def counting_verify(*a, **k):
                    nonlocal verify_calls
                    verify_calls += 1
                    return orig_verify(*a, **k)
                globals()["_verify_file_sha256"] = counting_verify
                try:
                    with LazyDisk(blobs.__getitem__, m, keep=1) as d12:
                        dp0 = d12._ensure_decoded_file(0)
                        assert d12.loads == 1 and verify_calls == 0
                        # Same instance, unchanged file: skips SHA-256 completely
                        assert d12._ensure_decoded_file(0) == dp0
                        assert d12.loads == 1 and verify_calls == 0
                        # Force mmap reopen without eviction
                        d12.close()
                        d12.seek(0); assert d12.read(100) == lits[0]
                        assert d12.loads == 1 and verify_calls == 0
                        # Modify file content & mtime: fast-path misses, SHA-256 catches corruption and re-decodes
                        with open(dp0, "wb") as f: f.write(b"Z" * len(lits[0]))
                        st_old = os.stat(dp0)
                        os.utime(dp0, ns=(st_old.st_atime_ns, st_old.st_mtime_ns + 1_000_000))
                        d12.close()
                        d12.seek(0); assert d12.read(100) == lits[0]
                        assert verify_calls == 1 and d12.loads == 2
                    # Fresh LazyDisk always runs full SHA-256 verification
                    with LazyDisk(blobs.__getitem__, m, keep=1) as d13:
                        verify_calls = 0
                        d13.seek(0); assert d13.read(100) == lits[0]
                        assert verify_calls == 1 and d13.loads == 0
                finally:
                    globals()["_verify_file_sha256"] = orig_verify
                    os.environ.pop("INIX_BLOCK_CACHE_MAX_BYTES", None)
            # 11. Sparse decoded cache file preserves logical size, mmap bytes, SHA-256, and saves disk blocks
            with tempfile.TemporaryDirectory() as cdir8:
                os.environ["INIX_LAYER_CACHE"] = cdir8
                os.environ.pop("INIX_LAYER_CACHE_MAX_BYTES", None)
                hole_sz = 4 << 20
                sparse_data = b"\x00" * hole_sz + b"SPARSE!" + b"\x00" * (hole_sz - 7) + b"\x00" * hole_sz
                sparse_blob = mk(sparse_data)
                sparse_d = "sha256:" + hashlib.sha256(sparse_blob).hexdigest()
                sparse_m = {"layers": [{"mediaType": "x.disk.v2", "digest": sparse_d,
                                        "annotations": {"org.cirruslabs.tart.uncompressed-size": str(len(sparse_data)),
                                                        "org.cirruslabs.tart.uncompressed-content-digest": "sha256:" + hashlib.sha256(sparse_data).hexdigest()}}]}
                with LazyDisk({sparse_d: sparse_blob}.__getitem__, sparse_m, keep=1) as d14:
                    d14.seek(hole_sz); assert d14.read(7) == b"SPARSE!"
                    dp_sp = d14._decoded_path(sparse_d)
                    st_sp = os.stat(dp_sp)
                    assert st_sp.st_size == len(sparse_data)
                    assert _verify_file_sha256(dp_sp, len(sparse_data), sparse_m["layers"][0]["annotations"]["org.cirruslabs.tart.uncompressed-content-digest"])
                    assert d14._disk_lru[sparse_d.split(":")[1]] == _allocated_bytes(st_sp)
                    if st_sp.st_blocks > 0:
                        assert st_sp.st_blocks * 512 < len(sparse_data)
            # 12. Single-pass _extract_items calls disk_offset once per file, sorts by offset, and prefetches ahead
            with tempfile.TemporaryDirectory() as cdir9:
                os.environ["INIX_LAYER_CACHE"] = cdir9
                os.environ.pop("INIX_LAYER_CACHE_MAX_BYTES", None)
                off_calls = collections.Counter()
                written_order = []
                fake_files = [
                    ("out/c", ("c", 210), 0o644),
                    ("out/a", ("a", 10), 0o644),
                    ("out/b", ("b", 120), 0o644),
                    ("out/d", ("d", 15), 0o644),
                ]
                def fake_offset(e):
                    off_calls[e[0]] += 1
                    return e[1]
                def fake_write(dst, e, m_):
                    d15.seek(e[1])
                    assert len(d15.read(1)) == 1
                    written_order.append(e[0])
                with LazyDisk(blobs.__getitem__, m, keep=1) as d15:
                    n = _extract_items(d15, 0, fake_files, offset_fn=fake_offset, write_fn=fake_write)
                    assert n == 4
                    assert written_order == ["a", "d", "b", "c"], written_order
                    assert all(v == 1 for v in off_calls.values()) and len(off_calls) == 4, off_calls
                    assert d15.loads == 3
            # 13. Concurrent prefetch + small cache cap stress test (no FileNotFoundError, bounded loads, no leaked pins)
            with tempfile.TemporaryDirectory() as cdir10:
                os.environ["INIX_LAYER_CACHE"] = cdir10
                os.environ["INIX_LAYER_CACHE_MAX_BYTES"] = "150"
                os.environ["INIX_BLOCK_CACHE_MAX_BYTES"] = "0"
                try:
                    # Pre-warm layers 0 and 1
                    with LazyDisk(blobs.__getitem__, m, keep=1) as dwarm:
                        dwarm.ensure_decoded(0)
                        dwarm.ensure_decoded(1)
                    stress_files = [
                        ("out/a", ("a", 10), 0o644),
                        ("out/b", ("b", 120), 0o644),
                        ("out/c", ("c", 210), 0o644),
                    ]
                    expected_bytes = {"a": lits[0][10:20], "b": lits[1][20:30], "c": lits[2][10:20]}
                    with LazyDisk(blobs.__getitem__, m, keep=1) as d16:
                        def stress_write(dst, e, m_):
                            d16.seek(e[1])
                            assert d16.read(10) == expected_bytes[e[0]]
                        for _ in range(20):
                            n = _extract_items(d16, 0, stress_files, offset_fn=lambda e: e[1], write_fn=stress_write)
                            assert n == 3
                            assert not d16._pinned, f"leaked pins: {d16._pinned}"
                        # 3 layers x 20 iterations = at most 60 loads even with cap fitting <=2 layers
                        assert d16.loads <= 60, d16.loads
                finally:
                    os.environ.pop("INIX_BLOCK_CACHE_MAX_BYTES", None)
            # 14. Missing file during _verify_file_sha256 returns None and triggers clean re-decode
            with tempfile.TemporaryDirectory() as cdir11:
                os.environ["INIX_LAYER_CACHE"] = cdir11
                os.environ.pop("INIX_LAYER_CACHE_MAX_BYTES", None)
                orig_verify = _verify_file_sha256
                dp0 = os.path.join(cdir11, "decoded", m["layers"][0]["digest"].split(":")[1])
                def vanish_verify(path, expected_size, expected_digest):
                    if path == dp0:
                        try: os.unlink(path)
                        except OSError: pass
                    return orig_verify(path, expected_size, expected_digest)
                globals()["_verify_file_sha256"] = vanish_verify
                try:
                    with LazyDisk(blobs.__getitem__, m, keep=1) as d17:
                        d17.ensure_decoded(0)
                    assert d17.loads == 1
                    with LazyDisk(blobs.__getitem__, m, keep=1) as d18:
                        d18.seek(0); assert d18.read(100) == lits[0]
                        assert d18.loads == 1  # vanished during verify -> cleanly re-decoded
                        assert m["layers"][0]["digest"].split(":")[1] in d18._disk_lru
                finally:
                    globals()["_verify_file_sha256"] = orig_verify
    finally:
        if old_cache is None: os.environ.pop("INIX_LAYER_CACHE", None)
        else: os.environ["INIX_LAYER_CACHE"] = old_cache
        if old_cap is None: os.environ.pop("INIX_LAYER_CACHE_MAX_BYTES", None)
        else: os.environ["INIX_LAYER_CACHE_MAX_BYTES"] = old_cap
        if old_blk_cap is None: os.environ.pop("INIX_BLOCK_CACHE_MAX_BYTES", None)
        else: os.environ["INIX_BLOCK_CACHE_MAX_BYTES"] = old_blk_cap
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
