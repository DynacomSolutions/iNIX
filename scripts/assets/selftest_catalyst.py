#!/usr/bin/env python3 -I
"""Self-test of the Mac Catalyst writers against the committed Xcode oracle (10.INIX-544). Offline; needs numpy only for the non-uniform icns checks (skipped with a note without it).

  python3 -I scripts/assets/selftest_catalyst.py [--full] [--part=icns26|enc1|enc2|small]   (13.INIX-905: CI runs the four parts as four cells: icns26 is the icns compare of the Xcode 26 oracle, enc1 and enc2 are the halves of the PNG and ARGB encoder check, small is check 1, the icns compare of Xcode 27 and checks 3 and 4; no --part runs all; default: the probes whose cars are small, about a minute; --full adds the noise cars of 4 MB each, many minutes in pure Python)
  1. Assets.car (catalystcar.py): every probe car of examples/asset-oracle-catalyst/xcode26 (mode 26, deployment 26.0) and xcode27 (mode 27, deployment 26.0 and 27.0) is rebuilt from the probe catalogue
     (scripts/catalyst-lab/probes.py) and must be byte-equal.
  2. AppIcon.icns (icnscat.py): every oracle icns of a probe whose icons are each one colour must be byte-equal; the probes with scaled content are compared pixel by pixel (the share of equal pixels and the
     largest difference are printed and must stay within the measured bounds); the PNG and ARGB encoders are checked against every oracle entry.
  3. Metal (appletools/msl.py, native route of 4.INIX-534): Lab.metal for platform maccatalyst, maccatalyst27 and maccatalyst27d27 is byte-equal to Xcode's `metal -c` plus `metallib` output.
  4. Refusals: a catalogue the writers were not compared on stops with a message, never a guess.
"""
import glob, os, struct, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path[:0] = [HERE, os.path.join(REPO, "scripts", "catalyst-lab"), os.path.join(REPO, "scripts", "appletools")]
import catalystcar, icnscat, probes, watchcar
O = os.path.join(REPO, "examples", "asset-oracle-catalyst")
fails, n = [], [0]
UNIFORM = ("c01", "c03", "c04", "c07", "c08", "c09", "i-white", "i-black", "i-blue", "i-red", "i-grey", "i-half", "i-ipad-differs", "s", "t", "g", "v")  # c02, c05, c06 hold noise or gradients


def expect(cond, msg):
    n[0] += 1; print(("ok   " if cond else "FAIL ") + msg)
    if not cond: fails.append(msg)


def main():
    part = next((a[7:] for a in sys.argv[1:] if a.startswith("--part=")), None)
    if part not in (None, "icns26", "enc1", "enc2", "small"): sys.exit("--part=icns26, --part=enc1, --part=enc2 or --part=small")
    run = lambda p: part in (None, p)
    full = "--full" in sys.argv; big = ("c02-images", "c05-icon-ipad-full", "c06-icon-noise", "i-noise", "i-checker", "i-gradient", "i-disc")  # large or scaled content: --full only
    work = tempfile.mkdtemp(prefix="inix544-")
    P = probes.probes(); built = {}
    def cat(name):
        if name not in built:
            built[name] = os.path.join(work, name + ".xcassets"); P[name](built[name])
        return built[name]
    # 1. cars
    for xv, d in ((26, "xcode26"), (27, "xcode27")):
        if not run("small"): continue
        watchcar.set_xcode(xv); eq = tot = 0
        for f in sorted(glob.glob(os.path.join(O, d, "*-Assets.car"))):
            base = os.path.basename(f)[:-len("-Assets.car")]; name, mdt = base.rsplit("-", 1)
            if not full and name in big: continue
            car, _ = catalystcar.compile_catalogues([cat(name)], mdt, "AppIcon"); tot += 1; ok = car == open(f, "rb").read(); eq += ok
            if not ok: print("   differs:", d, base)
        expect(eq == tot and tot > 0, f"Assets.car, Xcode {xv} mode: {eq} of {tot} probe cars byte-equal to actool")
    watchcar.set_xcode(26)
    if run("icns26") or run("small"):
        # 2. icns
        eq = tot = 0; scaled = []
        for d in ("xcode26", "xcode27"):
            if not run("icns26" if d == "xcode26" else "small"): continue
            for f in sorted(glob.glob(os.path.join(O, d, "*-AppIcon.icns"))):
                name = os.path.basename(f)[:-len("-26.0-AppIcon.icns")] if f.endswith("-26.0-AppIcon.icns") else os.path.basename(f)[:-len("-AppIcon.icns")]
                if name not in P: continue
                if not full and (name in big or name[0] in "gtv" and name not in ("t00-level", "t29-level", "g128", "g255", "v00", "v43")): continue
                want = open(f, "rb").read()
                if name.startswith(UNIFORM): mine = icnscat.compile_catalogues([cat(name)], "AppIcon"); tot += 1; eq += mine == want; continue
                try: icnscat.compile_catalogues([cat(name)], "AppIcon"); refused_ok = False
                except icnscat.IcnsError: refused_ok = True
                os.environ["INIX_ICNS_APPROXIMATE"] = "1"
                try: scaled.append((name, icnscat.compile_catalogues([cat(name)], "AppIcon"), want, refused_ok))
                finally: del os.environ["INIX_ICNS_APPROXIMATE"]
        expect(eq == tot and tot > 0, f"AppIcon.icns of {tot} probes with one-colour icons byte-equal to actool ({eq} of {tot})")
        try:
            import numpy
            ok_scaled = True
            expect(all(x[3] for x in scaled), f"AppIcon.icns with scaled content is refused unless INIX_ICNS_APPROXIMATE=1 ({len(scaled)} probes)")
            for name, mine, want, _ in scaled:
                m, w = icnscat.entries(mine), icnscat.entries(want); worst = 0; same = tot_px = 0
                for k in ("ic13", "ic07"):
                    a, b = icnscat.decode_png(m[k]), icnscat.decode_png(w[k])
                    for ra, rb in zip(a[2], b[2]):
                        for x in range(a[0]):
                            tot_px += 1; d_ = max(abs(ra[4 * x + c] - rb[4 * x + c]) for c in range(4)); same += d_ == 0
                            if ra[4 * x + 3] == 255 and rb[4 * x + 3] == 255: worst = max(worst, d_)
                share = same / tot_px; print(f"   {name}: {share:.3f} of the ic13 and ic07 pixels equal, largest difference on opaque pixels {worst}")
                ok_scaled = ok_scaled and share > 0.85 and worst <= 8
            expect(ok_scaled and (scaled or not full), "AppIcon.icns with scaled content: at least 85 percent of the pixels equal (measured 90 to 98), differences within the measured bounds")
        except ImportError:
            print("   numpy not found: scaled icns checks skipped")
    if run("enc1") or run("enc2"):
        ent = n_ent = 0
        fs = sorted(glob.glob(os.path.join(O, "*", "*-AppIcon.icns")))
        for f in fs[0::2] if part == "enc1" else fs[1::2] if part == "enc2" else fs:
            e = icnscat.entries(open(f, "rb").read())
            for k in ("ic13", "ic11", "ic07"): w, h, rows = icnscat.decode_png(e[k]); n_ent += 1; ent += icnscat.png_libpng(w, h, rows) == e[k]
            w, h, rows = icnscat.decode_argb16(e["ic04"]); n_ent += 1; ent += icnscat.argb16(rows) == e["ic04"]
        expect(ent == n_ent and n_ent > 0, f"PNG and ARGB encoders: {ent} of {n_ent} oracle icns entries re-encode byte-equal")
    if run("small"):
        # 3. metal
        import msl
        src = open(os.path.join(REPO, "examples", "ios-ipados-lab", "Resources", "Lab.metal")).read()
        for plat, d, f in (("maccatalyst", "metal-xcode26", "lab-26.0-tool.metallib"), ("maccatalyst27", "metal-xcode27", "lab-26.0-tool.metallib"), ("maccatalyst27d27", "metal-xcode27", "lab-27.0-tool.metallib")):
            want = open(os.path.join(O, d, f), "rb").read(); _, lib = msl.compile_library_native(src, plat, "Lab.metal")
            expect(lib == want, f"Metal, native writer for {plat}: {len(lib)} bytes {'equal to' if lib == want else 'differ from'} Xcode's metal -c and metallib ({d}/{f})")
        # 4. refusals
        def refuses(name, mutate, text):
            c = cat(name); d = tempfile.mkdtemp(dir=work); import shutil; shutil.copytree(c, d + "/x.xcassets"); mutate(d + "/x.xcassets")
            try: catalystcar.compile_catalogues([d + "/x.xcassets"], "26.0", "AppIcon"); expect(False, f"refusal not raised: {text}")
            except watchcar.CarError as e: expect(text in str(e), f"refused: {text}")
        import json
        refuses("c01-lab", lambda c: open(c + "/Brand.colorset/Contents.json", "w").write(json.dumps({"colors": [{"idiom": "universal", "color": {"color-space": "display-p4", "components": {"red": "1", "green": "1", "blue": "1", "alpha": "1"}}}]})), "unsupported colour space")
        refuses("c01-lab", lambda c: (os.makedirs(c + "/Sticker.stickerpack"), open(c + "/Sticker.stickerpack/Contents.json", "w").write(json.dumps({"info": {"author": "xcode", "version": 1}, "properties": {"grid-size": "huge"}}))), "grid-size")
        refuses("c01-lab", lambda c: None if False else open(c + "/AppIcon.appiconset/Contents.json", "w").write(json.dumps({"images": [{"idiom": "mac", "size": "16x16", "scale": "1x", "filename": "x.png"}]})), "unsupported icon idiom")
        try: catalystcar.compile_catalogues([cat("c01-lab")], "25.0", "AppIcon"); expect(False, "deployment 25.0 not refused")
        except watchcar.CarError as e: expect("only 26.0 and 27.0" in str(e), "refused: a deployment target that was not measured")
    print(f"{n[0]} assertions, {len(fails)} failed"); sys.exit(1 if fails else 0)


main()
