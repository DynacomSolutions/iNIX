#!/usr/bin/env python3 -I
"""The alpha-premultiplied bit of the KTX2 descriptor written by the raw Windows TextureConverter under Wine (4.INIX-428). Standard library only; needs the Wine setup of toolchain.py.

  texture_flag_probe.py OUT.json [WORKDIR]     compresses examples/texture-fixtures/swatch.png to ASTC4x4 (relative input path, cwd = repository root) with an environment variable of 0 to 1024 bytes added, and a few
                                               other cases, through toolchain.run_tool, so the stand-in's correction is NOT applied; records the bit of each run. Exit 0 when every run succeeded.
Result (docs/research/inix-428-texture-oracle.md): for the same command the bit is 0 for an environment of up to 16 bytes more and 1 or 0 beyond that without a pattern (two runs: 000000101111 and 000000100001 over the 12 sizes). A value that changes with
the environment, and between two runs of one command, and that macOS sets only for --alpha_mode=Premultiply, is an uninitialised read in the Windows build. macOS comparison: texture_probe_mac.sh (apple-tools-oracle.yml, mode texture-probe)."""
import json, os, pathlib, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import toolchain

REPO = HERE.parents[1]
PADS = (0, 1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024)


def flag(path):
    b = pathlib.Path(path).read_bytes(); off = int.from_bytes(b[48:52], "little"); return b[off + 15] & 1


def main(out, work=None):
    work = pathlib.Path(work or tempfile.mkdtemp(prefix="flag-probe-")).resolve(); work.mkdir(parents=True, exist_ok=True)
    rows, o = [], work / "x.ktx2"
    def go(label, args, inp="examples/texture-fixtures/swatch.png", pad=0):
        env = dict(os.environ); env.pop("XPAD", None)
        if pad: env["XPAD"] = "x" * pad
        rc, _ = toolchain.run_tool("TextureConverter.exe", [*args, f"--output={o}", inp], env=env, cwd=REPO)
        rows.append({"case": label, "env_pad_bytes": pad, "rc": rc, "premultiplied_bit": flag(o) if rc == 0 else None}); o.unlink(missing_ok=True)
    for pad in PADS: go(f"swatch ASTC4x4, environment +{pad} bytes", ["--compression_format=ASTC4x4"], pad=pad)
    go("swatch ASTC4x4, absolute input path", ["--compression_format=ASTC4x4"], inp=str(REPO / "examples/texture-fixtures/swatch.png"))
    go("swatch ASTC4x4, single thread", ["--compression_format=ASTC4x4", "--disable_multithreading"])
    go("swatch convert RGBA8", ["--mode=convert", "--compression_format=RGBA8", "--max_mipmaps=1"])
    go("swatch convert RGBA8, --alpha_mode=Premultiply", ["--mode=convert", "--compression_format=RGBA8", "--max_mipmaps=1", "--alpha_mode=Premultiply"])
    bits = "".join(str(r["premultiplied_bit"]) for r in rows[:len(PADS)])
    json.dump({"env_pads": list(PADS), "bits_by_env_pad": bits, "rows": rows}, open(out, "w"), indent=1)
    print("bits by environment padding", PADS, ":", bits, "-", "depends on the environment" if len(set(bits)) > 1 else "constant")
    return 0 if all(r["rc"] == 0 for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]) if len(sys.argv) in (2, 3) else sys.exit(__doc__))
