#!/usr/bin/env python3 -I
"""Is the ASTC rendition that Apple's actool writes for a texture set the output of TextureConverter? (4.INIX-428). Standard library, scripts/assets/car.py and lzfse.py; needs the Wine setup of toolchain.py.

  texture_astc_match.py OUT.json TRACE_DIR WORKDIR [--jobs N]     TRACE_DIR is texture_oracle_extract.py output of apple-tools-oracle.yml, mode texture-trace (out-iphoneos/Assets.car)
  texture_astc_match.py --self-test
Takes level 0 of the graphics class 2 (APPLE2) ASTC 4x4 rendition of odd.png from the iOS car and compresses odd.png to ASTC4x4 with the stand-in under every combination of compressor (ARM, ISPC), quality (four),
channel weighting (two), alpha mode (three) and sRGB handling (five): 240 runs. Result in OUT.json: whether any run is byte equal and how many bytes the closest one differs in. Exit 0 when the record was written."""
import concurrent.futures, json, os, pathlib, struct, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "assets")]
import car, lzfse, texture as T


def mlec_payload(csi):
    """Pixel/block bytes of a texture rendition (layout 1008): MLEC with one LZFSE stream (version word 0) or raw bytes (second word 0)."""
    i = csi.find(b"MLEC")
    if i < 0: raise ValueError("no MLEC payload")
    ver, kind, n = struct.unpack("<III", csi[i + 4:i + 16]); body = csi[i + 16:i + 16 + n]
    if kind == 0: return body
    if ver != 0: raise ValueError(f"MLEC version {ver} (chunked) not handled")
    return lzfse.decode(body)


def level(car_path, graphics, mip):
    b = car.Bom(open(car_path, "rb").read())
    for k, v in b.tree("RENDITIONS"):
        c, key = b.block(v), b.block(k)
        if struct.unpack("<H", c[36:38])[0] == 1008 and struct.unpack("<H", key[10:12])[0] == mip and struct.unpack("<H", key[12:14])[0] == graphics: return mlec_payload(c)
    raise ValueError(f"no rendition class {graphics} level {mip}")


def grid():
    out = []
    for q in ("Fastest", "Normal", "Production", "Highest"):
        for comp in ("ARM", "ISPC"):
            for srgb in ([], ["--srgb_format", "--gamma_in=sRGB", "--gamma_out=sRGB"], ["--srgb_format"], ["--gamma_in=sRGB"], ["--gamma_out=sRGB"]):
                for cw in ("Perceptual", "Linear"):
                    for am in ("Ignore", "Premultiply", "Preserve"): out.append([f"--compression_quality={q}", f"--compressor={comp}", f"--channel_weighting={cw}", f"--alpha_mode={am}", *srgb])
    return out


def main(out, trace, work, jobs=4):
    trace, work = pathlib.Path(trace), pathlib.Path(work); work.mkdir(parents=True, exist_ok=True)
    want = level(trace / "out-iphoneos/Assets.car", 2, 0)
    src = work / "odd.png"; src.write_bytes((HERE.parents[1] / "examples/texture-fixtures/odd.png").read_bytes())  # the trace run copied this file into its catalogue
    import toolchain
    opts = grid()
    def run(i):
        o = work / f"o{i}.ktx2"
        rc, _ = toolchain.run_tool("TextureConverter.exe", ["--compression_format=ASTC4x4", "--max_mipmaps=1", *opts[i], f"--output={o}", str(src)])
        if rc or not o.exists(): return i, None
        k = T.ktx2(o.read_bytes()); s, e, _ = k["ranges"][0]; d = k["data"][s:e]; o.unlink()
        return i, (len(d) == len(want) and d == want, sum(x != y for x, y in zip(d, want)) + abs(len(d) - len(want)))
    with concurrent.futures.ThreadPoolExecutor(jobs) as ex: res = list(ex.map(run, range(len(opts))))
    ok = [(i, r) for i, r in res if r]
    best = min(ok, key=lambda x: x[1][1])
    rec = {"actool_level0_bytes": len(want), "runs": len(opts), "failed_runs": len(res) - len(ok), "byte_equal_runs": [opts[i] for i, r in ok if r[0]], "closest_differing_bytes": best[1][1], "closest_options": opts[best[0]]}
    json.dump(rec, open(out, "w"), indent=1)
    print(f"ASTC4x4 level 0 of odd.png: {len(opts)} option sets, byte equal to actool: {len(rec['byte_equal_runs'])}, closest differs in {rec['closest_differing_bytes']} of {len(want)} bytes")
    return 0


def self_test():
    assert mlec_payload(b"x" * 224 + b"MLEC" + struct.pack("<III", 0, 0, 5) + b"hello" + b"tail") == b"hello"
    try: mlec_payload(b"no payload"); raise AssertionError("expected an error")
    except ValueError: pass
    try: mlec_payload(b"MLEC" + struct.pack("<III", 1, 4, 3)); raise AssertionError("expected an error")
    except ValueError: pass
    g = grid(); assert len(g) == 240 and len({tuple(x) for x in g}) == 240
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif len(sys.argv) >= 4: sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[5]) if len(sys.argv) > 5 and sys.argv[4] == "--jobs" else 4))
    else: sys.exit(__doc__)
