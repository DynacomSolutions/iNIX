#!/usr/bin/env python3
"""INIX-313: extract the four Xcode 27 device SDKs from the public Cirrus tart image without reassembling its disk.

  python3 -I scripts/sdk/lazy_sdks.py extract --out DIR [--layers N] [--stats FILE] [--pin NAME] [--platforms A,B] [--app Xcode_27.1.app]
  python3 -I scripts/sdk/lazy_sdks.py tree-hash DIR
  python3 -I scripts/sdk/lazy_sdks.py --self-test

A file object over the disk.v2 layers feeds apfs_extract.py. A layer is downloaded into memory only when libfsapfs reads a byte inside it,
checked against its blob digest and its uncompressed digest, decoded, and kept in a small LRU (--layers, 512 MiB each). Nothing but the extracted
SDK files is written to disk. Bytes downloaded (and so any re-download after an eviction) are counted in --stats. Needs pyfsapfs and pyliblzfse.
"""
import bisect, collections, hashlib, http.client as httpclient, json, os, sys, urllib.error, urllib.request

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

    def get(self, kind, digest):
        return http(f"https://ghcr.io/v2/{self.repo}/{kind}/{digest}", {"Authorization": "Bearer " + self.tok, "Accept": "application/vnd.oci.image.manifest.v1+json, application/vnd.oci.image.index.v1+json"})

    def manifest(self):
        raw = self.get("manifests", PIN["manifest"]).read()
        assert "sha256:" + hashlib.sha256(raw).hexdigest() == PIN["manifest"], "manifest digest mismatch"
        return json.loads(raw)

    def blob(self, digest):
        """Blob bytes, checked against the digest. With INIX_LAYER_CACHE=DIR the compressed blob is also kept on disk, so a layer is downloaded once
        (the APFS metadata is scattered over every layer and the in-memory LRU alone re-downloads them). CI points it at $CI_SCRATCH and removes it after."""
        cdir = os.environ.get("INIX_LAYER_CACHE"); cp = os.path.join(cdir, digest.split(":")[1]) if cdir else None
        if cp and os.path.exists(cp):
            raw = open(cp, "rb").read(); assert "sha256:" + hashlib.sha256(raw).hexdigest() == digest, "cached blob digest mismatch " + digest
            return raw
        for attempt in range(4):  # a dropped or truncated transfer fails the digest check; fetch the blob again (5.INIX-335: CI saw one mismatch on a good blob)
            h, parts = hashlib.sha256(), []
            try:
                with self.get("blobs", digest) as r:
                    while (c := r.read(4 << 20)):
                        h.update(c); parts.append(c); self.down += len(c)
            except (OSError, httpclient.HTTPException) as e:  # 4.INIX-606: the module, not the http() helper below (that name shadowed http.client)
                if attempt == 3: raise
                print(f"blob {digest} read failed ({e!r}); retry {attempt + 1}", file=sys.stderr); continue
            if "sha256:" + h.hexdigest() == digest: break
            if attempt == 3: raise AssertionError("blob digest mismatch " + digest)
            print(f"blob {digest} digest mismatch; retry {attempt + 1}", file=sys.stderr)
        raw = b"".join(parts)
        if cp:
            os.makedirs(cdir, exist_ok=True); tmp = f"{cp}.part.{os.getpid()}"; open(tmp, "wb").write(raw); os.replace(tmp, cp); self.written += len(raw)  # per-process name: two readers may fetch one blob at once (4.INIX-597)
        return raw


class LazyDisk:
    """Read-only file object over the disk.v2 layers of a tart image."""
    def __init__(self, fetch, manifest, keep=6):
        self.fetch, self.layers, self.keep, self.cache, self.pos = fetch, [l for l in manifest["layers"] if l["mediaType"].endswith("disk.v2")], keep, collections.OrderedDict(), 0
        self.sizes = [int(l["annotations"]["org.cirruslabs.tart.uncompressed-size"]) for l in self.layers]
        self.starts = [sum(self.sizes[:i]) for i in range(len(self.sizes))]
        self.size = sum(self.sizes); self.loads = 0

    def layer(self, i):
        l = self.layers[i]; d = l["digest"]
        if d in self.cache: self.cache.move_to_end(d); return self.cache[d]
        data = T.decode_bv41(self.fetch(d)); a = l["annotations"]; self.loads += 1
        assert len(data) == self.sizes[i] and "sha256:" + hashlib.sha256(data).hexdigest() == a["org.cirruslabs.tart.uncompressed-content-digest"], f"layer {i} uncompressed check failed"
        self.cache[d] = data
        while len(self.cache) > self.keep: self.cache.popitem(last=False)
        return data

    def read(self, n=-1):
        n = self.size - self.pos if n < 0 else min(n, self.size - self.pos); out = []
        while n > 0:
            i = bisect.bisect_right(self.starts, self.pos) - 1
            o = self.pos - self.starts[i]; c = min(n, self.sizes[i] - o)
            out.append(self.layer(i)[o:o + c]); self.pos += c; n -= c
        return b"".join(out)

    def seek(self, o, w=0): self.pos = {0: o, 1: self.pos + o, 2: self.size + o}[w]
    def tell(self): return self.pos
    def get_size(self): return self.size


def extract(disk, out, platforms=PLATFORMS, app="Xcode_27.app"):
    import pyfsapfs
    paths = [f"{p}.platform/{x}" for p in platforms for x in ("Developer/SDKs", "Info.plist")]
    c = pyfsapfs.container(); c.open_file_object(A.Slice(disk, *A.gpt_container(disk)))
    vol = next(c.get_volume(i) for i in range(c.number_of_volumes) if c.get_volume(i).name == VOLUME)
    prefix = f"/Applications/{app}/Contents/Developer/Platforms"
    files = [f for p in paths for f in A.collect_tree(vol.get_file_entry_by_path(f"{prefix}/{p}"), p, out)]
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
    import struct
    lits = [b"A" * 100, b"B" * 100, b"C" * 50]
    mk = lambda b: b"bv4-" + struct.pack("<I", len(b)) + b + b"bv4$"
    blobs = {"sha256:" + hashlib.sha256(mk(b)).hexdigest(): mk(b) for b in lits}
    m = {"layers": [{"mediaType": "x.disk.v2", "digest": "sha256:" + hashlib.sha256(mk(b)).hexdigest(),
                     "annotations": {"org.cirruslabs.tart.uncompressed-size": str(len(b)), "org.cirruslabs.tart.uncompressed-content-digest": "sha256:" + hashlib.sha256(b).hexdigest()}} for b in lits]}
    d = LazyDisk(blobs.__getitem__, m, keep=1)
    d.seek(95); assert d.read(110) == b"A" * 5 + b"B" * 100 + b"C" * 5
    d.seek(-10, 2); assert d.read() == b"C" * 10 and d.get_size() == 250
    d.seek(0); d.read(250); assert d.loads >= 3 and len(d.cache) == 1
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
        kw = dict(zip(a[1::2], a[2::2])); PIN = xcode_images.PINS[kw.get("--pin", "xcode-27-cirrus")]; reg = Registry(); disk = LazyDisk(reg.blob, reg.manifest(), int(kw.get("--layers", 6)))
        n = extract(disk, kw["--out"], kw["--platforms"].split(",") if "--platforms" in kw else PLATFORMS, kw.get("--app", "Xcode_27.app"))
        st = {"files": n, "bytes_downloaded": reg.down, "layer_cache_bytes_written": reg.written, "layer_loads": disk.loads, "process_write_bytes": int(dict(l.split(": ") for l in open("/proc/self/io"))["wchar"]), "peak_rss_kb": __import__("resource").getrusage(0).ru_maxrss, "manifest": PIN["manifest"], "tree_sha256": tree_hash(kw["--out"])}
        print(json.dumps(st)); open(kw["--stats"], "w").write(json.dumps(st) + "\n") if "--stats" in kw else None
    else: sys.exit(__doc__)
