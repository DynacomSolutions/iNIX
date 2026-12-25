#!/usr/bin/env python3 -I
"""Writes examples/texture-lab (4.INIX-545b): fixtures and case lists for the Mac TextureConverter lab (apple-tools-oracle.yml, mode texture-lab-*, Xcode 27).
Four case lists, one per run: gamma (decode/encode tables and the premultiply grid), mips (RGBA8 mip chains, all filters and wraps), enc (every compressor on noisy and smooth images),
hdr (EXR and Radiance input, float formats, BC6U, ASTC HDR). Same bytes on every run (fixed seeds)."""
import math, os, pathlib, random, struct, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "metal-wine"))
import texture as T

C = "--mode=convert --compression_format=RGBA8"


def noise(seed, w, h, alpha):
    r = random.Random(seed)
    return lambda x, y: (r.randrange(256), r.randrange(256), r.randrange(256), r.randrange(256) if alpha else 255)


def smooth(w, h):
    r = random.Random(77)
    return lambda x, y: (min(255, int(255 * x / w + r.randrange(8))), min(255, int(255 * y / h + r.randrange(8))), min(255, int(128 + 100 * math.sin(x / 7.0) * math.cos(y / 5.0) + r.randrange(6))), 255)


def write(d):
    d = pathlib.Path(d); d.mkdir(parents=True, exist_ok=True)
    def png(name, w, h, f, alpha=True):
        px = [f(x, y) for y in range(h) for x in range(w)]
        it = iter(px)
        (d / name).write_bytes(T.png(w, h, lambda x, y: px[y * w + x] if alpha else px[y * w + x][:3], alpha=alpha))  # RGB PNGs carry 3 bytes per pixel
    png("ramp256.png", 256, 1, lambda x, y: (x, x, x, 255))
    png("grid256.png", 256, 256, lambda x, y: (x, 255 - x, (x * 7) & 255, y))
    png("noise37.png", 37, 29, noise(1, 37, 29, False), alpha=False)
    png("noiseA64.png", 64, 64, noise(2, 64, 64, True))
    png("noise64.png", 64, 64, noise(3, 64, 64, False), alpha=False)
    png("smooth64.png", 64, 64, smooth(64, 64))
    png("smooth100.png", 100, 75, smooth(100, 75), alpha=False)
    png("pot128.png", 128, 128, smooth(128, 128))
    f_hdr = lambda x, y, w, h: (x / w * 8.0 - 1.0, math.sin(x / 5.0) * 2.0, y / h * 40.0 - 4.0) if (x + y) % 5 else (0.0, 100.0, 1e-3)
    (d / "ramp.exr").write_bytes(T.exr(64, 64, f_hdr)); (d / "ramp16.exr").write_bytes(T.exr(64, 64, f_hdr, half=True)); (d / "ramp.hdr").write_bytes(T.radiance_hdr(64, 64, lambda x, y, w, h: (x / w * 8.0, math.sin(x / 5.0) ** 2 * 2.0, y / h * 40.0)))
    L = {"gamma": [], "mips": [], "enc": [], "hdr": []}
    g = L["gamma"]
    g.append(f"lab-ramp-base|ramp256.png|{C} --max_mipmaps=1")
    for nm, a in (("gin-srgb", "--gamma_in=sRGB"), ("gin-22", "--gamma_in=2.2"), ("gout-srgb", "--gamma_out=sRGB"), ("gout-22", "--gamma_out=2.2"), ("gin-srgb-gout-srgb", "--gamma_in=sRGB --gamma_out=sRGB"), ("gin-22-gout-22", "--gamma_in=2.2 --gamma_out=2.2")):
        g.append(f"lab-ramp-{nm}|ramp256.png|{C} --max_mipmaps=1 {a}")
    g.append(f"lab-grid-preserve|grid256.png|{C} --max_mipmaps=1 --alpha_mode=Preserve")
    for nm, a in (("plain", ""), ("gin-srgb", "--gamma_in=sRGB"), ("gout-srgb", "--gamma_out=sRGB"), ("both-srgb", "--gamma_in=sRGB --gamma_out=sRGB"), ("both-22", "--gamma_in=2.2 --gamma_out=2.2"), ("gin22-gout-srgb", "--gamma_in=2.2 --gamma_out=sRGB")):
        g.append(f"lab-grid-premul-{nm}|grid256.png|{C} --max_mipmaps=1 --alpha_mode=Premultiply {a}")
    m = L["mips"]
    for img in ("swatch.png", "noise37.png", "noiseA64.png", "smooth100.png", "pot128.png"):
        stem = img.split(".")[0]
        am = "--alpha_mode=Preserve" if "A64" in img or img == "swatch.png" else ""
        for flt in ("Box", "Triangle", "Kaiser"):
            m.append(f"lab-mip-{stem}-{flt}|{img}|{C} {am} --mipmap_filter={flt}")
        if img in ("noise37.png", "smooth100.png", "swatch.png"):
            for wm in ("Clamp", "Repeat", "Mirror"):
                m.append(f"lab-mip-{stem}-wrap-{wm}|{img}|{C} {am} --wrap_mode={wm}")
            m.append(f"lab-mip-{stem}-srgb|{img}|{C} {am} --gamma_in=sRGB --gamma_out=sRGB --srgb_format")
            m.append(f"lab-mip-{stem}-gin|{img}|{C} {am} --gamma_in=sRGB")
    e = L["enc"]
    fm = ["BC1", "BC3", "BC4", "BC5", "BC7", "ASTC4x4", "ASTC5x4", "ASTC5x5", "ASTC6x5", "ASTC6x6", "ASTC8x5", "ASTC8x6", "ASTC8x8", "ASTC10x5", "ASTC10x10", "ASTC12x12", "ETC2_RGB8", "ETC2_RGB8A1", "EAC_RGBA8", "EAC_R11", "EAC_RG11"]
    for img in ("noiseA64.png", "smooth64.png", "noise64.png", "smooth100.png"):
        stem = img.split(".")[0]
        am = " --alpha_mode=Preserve" if img == "noiseA64.png" else ""
        for f in fm:
            if img != "noiseA64.png" and f in ("ASTC5x4", "ASTC6x5", "ASTC8x5", "ASTC8x6", "ASTC10x5", "ASTC12x12", "ETC2_RGB8A1", "EAC_RG11"): continue
            e.append(f"lab-{stem}-{f}|{img}|--compression_format={f}{am}")
    for f in ("BC1", "BC3", "BC7", "ASTC4x4", "ASTC6x6", "ETC2_RGB8"):
        for q in ("Fastest", "Normal", "Production", "Highest"):
            e.append(f"lab-q-{f}-{q}|smooth64.png|--compression_format={f} --compression_quality={q}")
    for f, c in (("BC7", "ISPC"), ("BC7", "NVTT"), ("BC1", "NVTT"), ("BC3", "NVTT"), ("BC4", "NVTT"), ("BC5", "NVTT"), ("ASTC4x4", "ARM"), ("ETC2_RGB8", "ETC2COMP")):
        e.append(f"lab-c-{f}-{c}|smooth64.png|--compression_format={f} --compressor={c}")
    for q in ("Fastest", "Normal", "Production", "Highest"):
        e.append(f"lab-q-BC7-ISPC-{q}|smooth64.png|--compression_format=BC7 --compressor=ISPC --compression_quality={q}")
    for cw in ("Linear", "Perceptual"):
        e.append(f"lab-cw-BC1-{cw}|smooth64.png|--compression_format=BC1 --channel_weighting={cw}")
        e.append(f"lab-cw-BC7-{cw}|smooth64.png|--compression_format=BC7 --channel_weighting={cw}")
    e.append("lab-normal-BC5|noise64.png|--compression_format=BC5 --normal_map")
    e.append("lab-srgb-BC1|smooth64.png|--compression_format=BC1 --gamma_in=sRGB --gamma_out=sRGB --srgb_format")
    e.append("lab-srgb-ASTC4x4|smooth64.png|--compression_format=ASTC4x4 --gamma_in=sRGB --gamma_out=sRGB --srgb_format")
    e.append("lab-srgb-ETC2|smooth64.png|--compression_format=ETC2_RGB8 --gamma_in=sRGB --gamma_out=sRGB --srgb_format")
    # curves: 65536 float32 values per channel (256x256), to read Apple's gamma curves off the RGBA32 output (4.INIX-562)
    cu = L.setdefault("curves", [])
    rr = random.Random(5)
    rnd = [rr.random() for _ in range(65536 * 1)]
    def fcurve(x, y, w, h):
        i = y * w + x
        return (i / 65535.0 * 4.0, 2.0 ** (-24.0 + 28.0 * i / 65535.0), rnd[i])
    (d / "curves.exr").write_bytes(T.exr(256, 256, fcurve))
    for nm, a in (("gin-srgb", "--gamma_in=sRGB"), ("gin-22", "--gamma_in=2.2"), ("gout-srgb", "--gamma_out=sRGB"), ("gout-22", "--gamma_out=2.2"), ("gin-gout-srgb", "--gamma_in=sRGB --gamma_out=sRGB"), ("none", "")):
        cu.append(f"lab-curves-{nm}|curves.exr|--mode=convert --compression_format=RGBA32 --max_mipmaps=1 {a}".rstrip())
    # 4.INIX-562: more cases for the remaining refusals (gamma with chains, max_extent, BC7 sRGB, alpha encoders, normal_map, rgbm)
    C8 = "--mode=convert --compression_format=RGBA8"
    for img in ("grid256.png", "noiseA64.png", "pot128.png"):
        st = img.split(".")[0]
        for nm, a in (("gin", "--gamma_in=sRGB"), ("gout", "--gamma_out=sRGB"), ("gin22", "--gamma_in=2.2"), ("gout22", "--gamma_out=2.2"), ("both", "--gamma_in=sRGB --gamma_out=sRGB"), ("premul", "--alpha_mode=Premultiply"), ("premul-gin", "--alpha_mode=Premultiply --gamma_in=sRGB"), ("ext32", "--max_extent=32"), ("ext32-box", "--max_extent=32 --resize_filter=Box"), ("ext32-tri", "--max_extent=32 --resize_filter=Triangle"), ("ext50", "--max_extent=50")):
            cu.append(f"lab-gm-{st}-{nm}|{img}|{C8} --alpha_mode=Preserve {a}" if nm != "premul" and not nm.startswith("premul") else f"lab-gm-{st}-{nm}|{img}|{C8} {a}")
            cu.append(f"lab-gm1-{st}-{nm}|{img}|{C8} --max_mipmaps=1 --alpha_mode=Preserve {a}" if not nm.startswith("premul") else f"lab-gm1-{st}-{nm}|{img}|{C8} --max_mipmaps=1 {a}")
    for q in ("Fastest", "Normal", "Production", "Highest"):
        cu.append(f"lab-a-BC7ISPC-{q}|noiseA64.png|--compression_format=BC7 --compressor=ISPC --alpha_mode=Preserve --compression_quality={q}")
        cu.append(f"lab-a-BC1-{q}|noiseA64.png|--compression_format=BC1 --alpha_mode=Preserve --compression_quality={q}")
    cu.append("lab-a-BC1-ref|noiseA64.png|--compression_format=BC1 --alpha_mode=Preserve --alpha_reference=0.25")
    cu.append("lab-a-BC1-mip1|noiseA64.png|--compression_format=BC1 --alpha_mode=Preserve --max_mipmaps=1")
    cu.append("lab-a-BC1-premul|noiseA64.png|--compression_format=BC1 --alpha_mode=Premultiply")
    cu.append("lab-a-BC7-premul|noiseA64.png|--compression_format=BC7 --alpha_mode=Premultiply")
    for f in ("BC7", "BC1", "BC3", "BC4", "BC5", "ASTC4x4"):
        cu.append(f"lab-srgb7-{f}-both|smooth64.png|--compression_format={f} --gamma_in=sRGB --gamma_out=sRGB --srgb_format")
        cu.append(f"lab-srgb7-{f}-fmt|smooth64.png|--compression_format={f} --srgb_format")
        cu.append(f"lab-srgb7-{f}-gin|smooth64.png|--compression_format={f} --gamma_in=sRGB")
        cu.append(f"lab-srgb7-{f}-gout|smooth64.png|--compression_format={f} --gamma_out=sRGB")
        cu.append(f"lab-srgb7-{f}-both1|smooth64.png|--compression_format={f} --gamma_in=sRGB --gamma_out=sRGB --srgb_format --max_mipmaps=1")
        cu.append(f"lab-srgb7-{f}-ramp|ramp256.png|--compression_format={f} --gamma_in=sRGB --gamma_out=sRGB --srgb_format --max_mipmaps=1")
    for f in ("BC5", "BC1", "BC7", "BC3"):
        cu.append(f"lab-nm-{f}|smooth64.png|--compression_format={f} --normal_map")
        cu.append(f"lab-nm1-{f}|smooth64.png|--compression_format={f} --normal_map --max_mipmaps=1")
        cu.append(f"lab-nmn-{f}|noise64.png|--compression_format={f} --normal_map --max_mipmaps=1")
    cu.append("lab-nm-ramp|ramp256.png|--compression_format=BC5 --normal_map --max_mipmaps=1")
    cu.append("lab-nm-conv|smooth64.png|--mode=convert --compression_format=RGBA8 --normal_map --max_mipmaps=1")
    cu.append("lab-nm-conv-mips|smooth64.png|--mode=convert --compression_format=RGBA8 --normal_map")
    for img in ("smooth64.png", "noiseA64.png"):
        st = img.split(".")[0]
        cu.append(f"lab-rgbm-{st}-BC7|{img}|--compression_format=BC7 --rgbm_encoding")
        cu.append(f"lab-rgbm-{st}-BC3|{img}|--compression_format=BC3 --rgbm_encoding")
        cu.append(f"lab-rgbm-{st}-conv|{img}|--mode=convert --compression_format=RGBA8 --rgbm_encoding --max_mipmaps=1")
    cu.append("lab-rgbm-sky-BC7|sky.exr|--compression_format=BC7 --rgbm_encoding")
    cu.append("lab-rgbm-sky-conv|sky.exr|--mode=convert --compression_format=RGBA8 --rgbm_encoding --max_mipmaps=1")
    cu.append("lab-rgbm-ramp-conv|ramp.exr|--mode=convert --compression_format=RGBA8 --rgbm_encoding --max_mipmaps=1")
    # EXR gamma_in/out with chains and BC6U
    for nm, a in (("gin", "--gamma_in=sRGB"), ("gout", "--gamma_out=sRGB"), ("gout22", "--gamma_out=2.2")):
        cu.append(f"lab-hg-sky-{nm}-bc6|sky.exr|--compression_format=BC6U {a}")
        cu.append(f"lab-hg-sky-{nm}-mips|sky.exr|--mode=convert --compression_format=RGBA32 {a}")
    h = L["hdr"]
    for img in ("ramp.exr", "ramp16.exr", "ramp.hdr", "sky.exr"):
        stem = img.replace(".", "-")
        for f in ("RGBA32", "RGBA16", "BC6U", "BC6S", "ASTC4x4_HDR", "ASTC6x6_HDR", "ASTC8x8_HDR"):
            a = f"--mode=convert --compression_format={f} --max_mipmaps=1" if f.startswith("RGBA") else f"--compression_format={f}"
            h.append(f"lab-{stem}-{f}|{img}|{a}")
        h.append(f"lab-{stem}-RGBA32-gout|{img}|--mode=convert --compression_format=RGBA32 --max_mipmaps=1 --gamma_out=sRGB")
        h.append(f"lab-{stem}-RGBA32-mips|{img}|--mode=convert --compression_format=RGBA32")
    h.append("lab-rgbm-BC7|ramp.exr|--compression_format=BC7 --rgbm_encoding")
    for k, lines in L.items():
        (d / f"cases-{k}.txt").write_text("# name|input|TextureConverter options (4.INIX-545b lab, mode texture-lab-" + k + ")\n" + "\n".join(lines) + "\n")
    return {k: len(v) for k, v in L.items()}


if __name__ == "__main__":
    print(write(sys.argv[1] if len(sys.argv) > 1 else "examples/texture-lab"))
