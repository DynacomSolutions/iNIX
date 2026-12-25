#!/usr/bin/env python3
"""INIX-081: can AVPBooter be read from a public Cirrus tart image on Linux, without a Mac and without reassembling the disk?

  python3 -I scripts/guest-bootstrap/avpbooter_probe.py REPO TAG OUT.json [--keep-bin PATH] [--layers N]

Reads the image with the lazy layer reader of scripts/sdk/lazy_sdks.py and the sealed-APFS reader of scripts/sim-x86-linux/apfs_sealed.py. Lists the
volumes of the APFS container, finds every file named AVPBooter* or vmapple* on the sealed System volume, and records size and sha256. The binary is
written only with --keep-bin (kept out of the repository; Apple's firmware is not redistributed). Nothing from the image is executed.
INIX_LAYER_CACHE=DIR keeps fetched blobs on disk; delete it afterwards. Needs pyliblzfse (decmpfs); libfsapfs is not used.
"""
import hashlib, json, os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "sdk"), os.path.join(HERE, "..", "sim-x86-linux")]
sys.path += [os.environ["INIX_PYDEPS"]] if os.environ.get("INIX_PYDEPS") else []
import lazy_sdks as L, apfs_extract as A, apfs_sealed as S  # noqa: E402
sys.path.insert(0, os.path.join(HERE, '..', 'sim-x86-linux'))


class VolN(S.Vol):
    """apfs_sealed.Vol for the n-th volume of the container (the base class always takes the first)."""
    def __init__(self, dev, base, n):
        self.dev, self.base = dev, base
        sb = self.blk(0); assert sb[32:36] == b"NXSB"
        self.cmap = struct.unpack_from("<Q", self.blk(struct.unpack_from("<Q", sb, 160)[0]), 48)[0]
        oid = struct.unpack_from("<100Q", sb, 184)[n]
        (_, self.xid), pa = self.omap(self.cmap, oid, 1 << 62)
        v = self.blk(pa); assert v[32:36] == b"APSB"
        self.name = v[704:960].split(b"\0")[0].decode(); self.incompat = struct.unpack_from("<Q", v, 56)[0]
        self.role = struct.unpack_from("<H", v, 964)[0]
        o = struct.unpack_from("<QQ", v, 128)
        self.vmap = struct.unpack_from("<Q", self.blk(o[0]), 48)[0]; self.root = o[1]
        self.fext = struct.unpack_from("<Q", v, 1032)[0] if self.incompat & 0x20 else 0


def full(vol, fid):
    """Whole file. Small Apple resources are decmpfs type 8 (LZVN blocks in the resource fork); apfs_sealed.head only decodes the first block."""
    import runtime_slices as R
    mode, bsd, pid, size = vol.inode[fid]
    x = vol.xa.get((fid, "com.apple.decmpfs"))
    if not bsd & S.UF_COMPRESSED or x is None: return vol.read(vol.ext.get(pid, []), size, size)
    magic, typ, usize = struct.unpack_from("<4sIQ", x[4:4 + struct.unpack_from("<H", x, 2)[0]])
    assert magic == b"fpmc" and typ in (8, 12), f"decmpfs type {typ}"
    r = vol.xa[(fid, "com.apple.ResourceFork")]; ex = vol.ext[struct.unpack_from("<Q", r, 4)[0]]; raw = vol.read(ex, struct.unpack_from("<Q", r, 12)[0], 1 << 30)
    cnt = struct.unpack_from("<I", raw)[0] // 4 - 1; offs = struct.unpack_from("<%dI" % (cnt + 1), raw); out = b""
    for i in range(cnt):
        blk = raw[offs[i]:offs[i + 1]]; n = min(65536, usize - len(out))
        out += R.lzvn_decode(blk, n) if typ == 8 and blk[:3] != b"bvx" and blk[:1] != b"\x06" else A._blk(typ, blk, n)
    assert len(out) == usize
    return out


def main(repo, tag, out, keep=None, layers=3):
    L.REPO = repo
    reg = L.Registry(); raw = reg.get("manifests", tag).read(); m = json.loads(raw)
    disk = L.LazyDisk(reg.blob, m, layers)
    base, _ = A.gpt_container(disk)[0], None
    res = {"schema": "inix-081-v1", "image": f"ghcr.io/{repo}:{tag}", "manifest": "sha256:" + hashlib.sha256(raw).hexdigest(), "volumes": [], "hits": []}
    sb = (disk.seek(base), disk.read(4096))[1]
    nvol = sum(1 for x in struct.unpack_from("<100Q", sb, 184) if x)
    for n in range(nvol):
        try: v = VolN(disk, base, n)
        except Exception as e: res["volumes"].append({"n": n, "error": repr(e)}); continue
        info = {"n": n, "name": v.name, "role": hex(v.role), "sealed": bool(v.incompat & 0x20)}
        res["volumes"].append(info)
        if not v.incompat & 0x20: continue  # the System volume is the sealed one
        v.index(); info["files_indexed"] = len(v.inode)
        names = [(did, nm, fid) for did, kids in v.kids.items() for nm, fid in kids.items() if nm.lower().startswith(("avpbooter", "vmapple")) or nm == "Virtualization.framework"]
        info["names"] = [nm for _, nm, _ in names]
        for did, nm, fid in names:
            if nm == "Virtualization.framework": continue
            b = full(v, fid)
            h = {"name": nm, "size": len(b or b""), "read": None if b is None else len(b), "sha256": b and hashlib.sha256(b).hexdigest(), "head16": b and b[:16].hex()}
            res["hits"].append(h)
            if keep and b and nm.startswith("AVPBooter"): open(keep + "." + nm, "wb").write(b)
        for p in ("/System/Library/Frameworks/Virtualization.framework/Resources", "/System/Library/Frameworks/Virtualization.framework/Versions/A/Resources"):
            cur = 2
            for part in [x for x in p.split("/") if x]:
                cur = v.kids.get(cur, {}).get(part)
                if cur is None: break
            info.setdefault("resource_dirs", {})[p] = None if cur is None else sorted(v.kids.get(cur, {}))
    res["layer_bytes_downloaded"] = reg.down
    json.dump(res, open(out, "w"), indent=1, sort_keys=True)
    print(json.dumps(res, indent=1)[:4000])


if __name__ == "__main__":
    a = sys.argv[1:]; kw = dict(zip(a[3::2], a[4::2]))
    main(a[0], a[1], a[2], kw.get("--keep-bin"), int(kw.get("--layers", 3)))
