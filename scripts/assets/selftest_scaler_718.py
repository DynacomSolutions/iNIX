#!/usr/bin/env python3 -I
"""10.INIX-718: the icon scaler's bilinear fetch model against Core Image's measured fetches (scripts/assets/fetches_718.bin, make_fixture_718.py).

Each record is one fetch of two half values a and b at fraction FQ[q] that Core Image rounded to half, read from its float renders (Xcode 26 and 27, byte-identical):
fetches between a negative and a positive input whose truncated sum lies on a half tie with bits dropped (all round away from zero), and the other fetches of the
INIX-696 flip window (none flips). The paired f32 samples in pair_midpoints_718.tsv
also check which fetch candidates each pass can distinguish at subnormal midpoints.
"""
import hashlib, math, os, struct, sys, tempfile, zlib
from collections import Counter
from unittest.mock import patch
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ciscale_669 as C  # imports numpy (INIX_PYDEPS)
import numpy as np
import icnscat, icnsmac, maccar, unicar
from make_fixture_718 import pair_midpoints, render_fetch
from make_oracle_569 import MAC_SLOTS, chunk, flat, png
from make_oracle_683 import mac_set
from make_oracle_696 import GAMA, src_png

fails = []
def expect(ok, what):
    if not ok: fails.append(what)

raw = zlib.decompress(open(os.path.join(HERE, "fetches_718.bin"), "rb").read())
recs = [struct.unpack("<HHBH", raw[i:i + 7]) for i in range(0, len(raw), 7)]
half = lambda bits: struct.unpack("<e", struct.pack("<H", bits))[0]
pairs = sorted({(a, b) for a, b, _, _ in recs}); col = {p: i for i, p in enumerate(pairs)}
x = np.zeros((64, len(pairs), 1))
for (a, b), i in col.items(): x[25, i, 0], x[26, i, 0] = half(a), half(b)  # tap q of output m reads rows 2m + 1 + 2q: m = 12 - q
o, (lo, hi) = C._halve(x, 0, (x, x))
ties = wrong = outside = unsure = 0
subnormal_fetches = {}
for a, b, q, obs in recs:
    m, i = 12 - q, col[(a, b)]; fa, fb = half(a), half(b)
    exp = np.float32(C.W32[min(q, 5 - q)] * half(obs)).astype(np.float64)
    c, tie = (lambda t: (t[0][()], t[1][()]))(C.trunc_fetch(np.float64(fa), np.float64(fb), C.FQ[q]))
    subnormal_tie = 0 < abs(c) < 2.0 ** -14 and abs(c) / 2.0 ** -24 % 1 == 0.5
    ties += bool(tie)
    if subnormal_tie:
        subnormal_fetches[fa, fb, q] = half(obs)
    wrong += o[m, i, 0] != exp
    outside += not lo[m, i, 0] <= exp <= hi[m, i, 0]
    unsure += not subnormal_tie and (lo[m, i, 0] != exp or hi[m, i, 0] != exp)
expect(len(recs) == 4555 and ties == 3019,
       f"unexpected fixture counts: {len(recs)} fetches, {ties} on a tie with bits dropped")
expect(len(subnormal_fetches) == 50,
       f"expected 50 measured subnormal midpoints, found {len(subnormal_fetches)}")
expect(wrong == 0, f"{wrong} of {len(recs)} fetches differ from Core Image's")
expect(outside == 0, f"{outside} of {len(recs)} measured fetches lie outside the bound")
expect(unsure == 0, f"{unsure} measured fetches outside subnormal midpoints are still marked uncertain")


def check_recorded_midpoint_renders():
    def decode_f32(bits):
        return struct.unpack("<f", struct.pack("<I", int(bits, 16)))[0]

    with open(os.path.join(HERE, "pair_midpoints_718.tsv"), encoding="ascii") as fixture:
        expect(next(fixture).split() == ["sample", "rows_f32_bits", "cols_f32_bits"],
               "unexpected round-5 midpoint fixture columns")
        samples = {}
        for line in fixture:
            index, rows_bits, cols_bits = line.split()
            index = int(index)
            expect(index not in samples, f"duplicate round-5 render sample {index}")
            samples[index] = decode_f32(rows_bits), decode_f32(cols_bits)

    probes = {index: (a, b, q, midpoint) for index, a, b, q, midpoint in pair_midpoints()}
    expect(len(samples) == 50 and samples.keys() == probes.keys(),
           "round-5 render samples must cover all 50 regenerated probe indices")
    fetches = {}
    counts = Counter()
    for index in samples.keys() & probes.keys():
        rows, cols = samples[index]
        a, b, q, midpoint = probes[index]
        value, dropped_tie = C.trunc_fetch(a, b, C.FQ[q])
        expect(value == midpoint and not dropped_tie, f"sample {index}: midpoint lost product bits")
        step = math.copysign(2.0 ** -24, midpoint)
        towards = midpoint - step / 2
        away = midpoint + step / 2
        third = away + step
        fetches[a, b, q] = away
        vertical_matches = [v for v in (towards, away, third) if render_fetch(v, q, False) == cols]
        expect(vertical_matches == [away], f"sample {index}: vertical render did not resolve away")
        expect(render_fetch(away, q, True) == rows, f"sample {index}: horizontal render disagrees")
        counts[rows != render_fetch(towards, q, True), rows != render_fetch(third, q, True)] += 1

    expect(fetches == subnormal_fetches, "round-5 renders and recorded midpoint fetches disagree")
    expect({q for _, _, q in fetches} == set(range(6)), "round-5 midpoints must cover every tap")
    # Keys record whether the horizontal sample excludes the towards and third candidates.
    expected = {(True, True): 5, (True, False): 12, (False, True): 7, (False, False): 26}
    expect(counts == expected, f"unexpected horizontal midpoint render counts: {dict(counts)}")
    neighbours = counts[True, True] + counts[True, False]
    unique = counts[True, True]
    print(f"Horizontal midpoints: {neighbours} distinguish neighbours, {len(samples) - neighbours} merge them. "
          f"{unique} match only the away value, {len(samples) - unique} also match an alternative.")


def check_subnormal_fetch_bounds():
    # Tap 0 uses (50 * a + 206 * b) / 256. The inputs below are in
    # units of the smallest positive half. The first two midpoints
    # round away to the smallest subnormal and the smallest normal.
    step = 2.0 ** -24
    pairs = np.array([(-51, 13), (972, 1036), (972, 1035), (974, 1038)])
    pairs = np.concatenate((pairs, -pairs))
    x = np.zeros((64, len(pairs), 1))
    x[25:27, :, 0] = pairs.T * step
    o, (lo, hi) = C._halve(x, 0, (x, x))
    output, lower, upper = o[12, :, 0], lo[12, :, 0], hi[12, :, 0]
    away = np.array([1, 1024, 1023, 1026, -1, -1024, -1023, -1026])
    toward = np.array([0, 1023, 1023, 1026, 0, -1023, -1023, -1026])
    weighted_away = (away * step * C.W32[0]).astype(np.float32)
    weighted_toward = (toward * step * C.W32[0]).astype(np.float32)
    expect(np.array_equal(output, weighted_away), "subnormal fetch model changed")
    expect(np.all((lower <= weighted_toward) & (weighted_toward <= upper)),
           "subnormal fetch bound excludes a midpoint neighbour")
    expect(np.array_equal(lower < upper, away != toward),
           "only subnormal midpoints should widen an exact fetch")


def check_scaled_subnormal_cancellation():
    # A horizontal red fetch at row 16 is exactly 690.5 half steps. Its
    # partner is 1.0, so f32 keeps 1 + 690 steps and rounds 1 + 691 up.
    # Cancellation gives 195 or 196 half steps at the horizontal store.
    # The vertical pass at (8, 8) places those on opposite red byte sides.
    step = 2.0 ** -24
    red = np.zeros((32, 32), dtype=np.uint16)
    red[11:13] = 762
    red[[15, 17, 18]] = 153
    red[16, 11:23] = [1, 1, 7, 49, 29679, 29679, 0, 0, 65535, 65535, 0, 0]
    round_away = C.h_ra

    def round_towards_zero_at_midpoint(value):
        return np.where(value == 690.5 * step, 690 * step, round_away(value))

    with tempfile.TemporaryDirectory(prefix="scaler718-", dir=os.environ.get("INIX_TEST_TMPDIR")) as folder:
        filename = "subnormal-cancellation.png"
        for first_rows, expected_red in ((762, (0, 1)), (740, (0, 0))):
            red[11:13] = first_rows
            source = png(32, 32, lambda x, y: (int(red[y, x]), 0, 0, 65535), depth=16)
            with open(os.path.join(folder, filename), "wb") as file:
                file.write(source)
            src, _ = icnsmac._source(folder, filename)
            pair = src[16, 13, 0] * (1 - C.FQ[1]) + src[16, 14, 0] * C.FQ[1]
            partner = src[16, 19, 0]
            away, towards = round_away(pair), round_towards_zero_at_midpoint(pair)
            expect(away - towards == step and np.float32(partner + away) - np.float32(partner + towards) == 2 * step,
                   "the f32 pair sum must double the fetch difference")
            nominal_image, bounds = C.scale_bounded(src, 16)
            nominal = C.write(nominal_image)
            with patch.object(C, "h_ra", round_towards_zero_at_midpoint):
                alternate_image = C.scale(src, 16)
            alternate = C.write(alternate_image)
            expect((nominal[8, 8, 0], alternate[8, 8, 0]) == expected_red,
                   f"unexpected midpoint red bytes for source row value {first_rows}")
            lo, hi = bounds
            expect(lo[8, 8, 0] <= alternate_image[8, 8, 0] <= hi[8, 8, 0],
                   "the final red bound excludes the alternate midpoint result")
            expect(C.certain(lo, hi)[8, 8] == (expected_red[0] == expected_red[1]),
                   f"unexpected certainty at (8, 8) for source row value {first_rows}")
            try:
                rows = icnsmac._scaled(folder, filename, 16)
            except icnscat.IcnsError as exc:
                expect(first_rows == 762 and "with certainty" in str(exc),
                       f"unexpected scale rejection for source row value {first_rows}: {exc}")
            else:
                expect(first_rows == 740 and rows == [row.tobytes() for row in nominal],
                       f"unexpected scale result for source row value {first_rows}")


def check_unscaled_entries():
    # c696 f_* 128@2x. The ic13 entries were identical in Mac runs
    # 42090776035 and 42090781998.
    slots = {(pts, scale): flat(px, px, (0, 0, 0, 255))
             for kind, pts, scale, px in icnscat.SLOTS if kind != "ic13"}
    with tempfile.TemporaryDirectory(prefix="scaler718-", dir=os.environ.get("INIX_TEST_TMPDIR")) as folder:
        for form, digest in (
            ("grey_g", "72ea81feda0d19318534c3cdcfc7b88e15fb90a5028506962bade165f0711276"),
            ("rgb_g", "b69ad62800c5c5ada5c447bf6671ff4acaf4449c0684da538670d2c6fb3ab7a8"),
            ("pal_g", "ae157de0518582e0940e4d6d1dfaf32fc2ad72b5a91631824a882680293c54f8"),
            ("rgb16_g", "9c75cdb70e19887d5ccb8b6597810b1b9cb2d059f71ffe6bdb03c5ed7e1e8607"),
            ("rgba16_g", "ef42ad3cbdd642ee8497badb30a6096f48599e65a2fa088a9479dda8a9ac1855"),
            ("grey16t", "34b5e5ea3aaf62ee91dd3c3c06a8bc38545344a685a17d6d1a4016206b98af97"),
            ("rgb16t", "4369267a87cede85226b648b84af3609565a3c66153e789cb579cbd1a595c31d"),
        ):
            slots[(128, 2)] = src_png(form, 5, 256)
            cat = os.path.join(folder, form, "Assets.xcassets")
            mac_set(cat, slots)
            result = icnsmac.compile_catalogues([cat], "AppIcon")
            entry = icnscat.entries(result)["ic13"]
            expect(hashlib.sha256(entry).hexdigest() == digest, f"{form}: unscaled ic13 differs from Mac")

    # High- and low-side samples at measured thresholds where the standard
    # sRGB formula disagrees, plus independent linear alpha quantisation.
    source = png(2, 1, lambda x, _y: (3206 + x, 17052 + x, 43836 + x, 32767 + x), depth=16, extra=GAMA)
    expect(icnsmac.decode_mac_png(source)[2] == [bytes((62, 139, 213, 127, 63, 140, 214, 128))],
           "gAMA 1.0 thresholds or 16-bit alpha conversion changed")

    # Boundary thresholds (0, first step 9/10, last step 65243/65244, 65535)
    # on both opaque 16-bit RGB and 16-bit RGBA with gAMA 1.0.
    edge_samples = ((0, 9, 10), (65243, 65244, 65535))
    edge_rgb = png(2, 1, lambda x, _y: edge_samples[x], ctype=2, depth=16, extra=GAMA)
    expect(icnsmac.decode_mac_png(edge_rgb)[2] == [bytes((0, 0, 1, 255, 254, 255, 255, 255))],
           "rgb16_g boundary thresholds changed")
    edge_rgba = png(2, 1, lambda x, _y: (*edge_samples[x], 0 if x == 0 else 65535), ctype=6, depth=16, extra=GAMA)
    expect(icnsmac.decode_mac_png(edge_rgba)[2] == [bytes((0, 0, 1, 0, 254, 255, 255, 255))],
           "rgba16_g boundary thresholds changed")

    # All 256 levels on unscaled 8-bit linear opaque grey, RGB and palette.
    pal = [(v, (v * 3) & 255, (255 - v)) for v in range(256)]
    for label, source, expected in (
        ("grey_g", png(256, 1, lambda x, _y: (x,), ctype=0, depth=8, extra=GAMA),
         b"".join(bytes((icnsmac.GAMA_LINEAR[x],) * 3 + (255,)) for x in range(256))),
        ("rgb_g", png(256, 1, lambda x, _y: pal[x], ctype=2, depth=8, extra=GAMA),
         b"".join(bytes((icnsmac.GAMA_LINEAR[r], icnsmac.GAMA_LINEAR[g], icnsmac.GAMA_LINEAR[b], 255)) for r, g, b in pal)),
        ("pal_g", png(256, 1, lambda x, _y: (x,), ctype=3, depth=8, palette=pal, extra=GAMA),
         b"".join(bytes((icnsmac.GAMA_LINEAR[r], icnsmac.GAMA_LINEAR[g], icnsmac.GAMA_LINEAR[b], 255)) for r, g, b in pal)),
    ):
        expect(icnsmac.decode_mac_png(source) == (256, 1, [expected]),
               f"{label}: unscaled 8-bit GAMA_LINEAR table mismatch")

    for ctype, samples in ((2, (3206, 17052, 43836)), (6, (3206, 17052, 43836, 32767))):
        extra = GAMA + ((b"cICP", bytes((9, 16, 0, 1))),)  # BT.2020 primaries and PQ transfer.
        source = png(1, 1, lambda _x, _y: samples, ctype=ctype, depth=16, extra=extra)
        try:
            icnsmac.decode_mac_png(source)
        except icnscat.W.CarError as exc:
            expect("the chunk cICP" in str(exc), f"colour type {ctype}: unexpected error {exc}")
        else:
            expect(False, f"colour type {ctype}: gAMA 1.0 was accepted with cICP")

    full_slots = {(pts, scale): flat(px, px, (0, 0, 0, 255))
                  for pts, scale in icnsmac.MAC_SLOTS for px in (pts * scale,)}
    with tempfile.TemporaryDirectory(prefix="scaler718-", dir=os.environ.get("INIX_TEST_TMPDIR")) as folder:
        for form in ("grey16_g", "greya16_g", "greyt_g", "rgbt_g", "grey16t_g", "rgb16t_g"):
            try:
                icnsmac.decode_mac_png(src_png(form, 5, 32))
            except ValueError as exc:
                expect("unscaled entry needs an actool capture" in str(exc), f"{form}: unexpected error {exc}")
            else:
                expect(False, f"{form}: unmeasured gAMA 1.0 form was accepted")

            cat = os.path.join(folder, f"unscaled-{form}", "Assets.xcassets")
            case_slots = dict(full_slots)
            case_slots[(128, 2)] = src_png(form, 5, 256)
            mac_set(cat, case_slots)
            try:
                icnsmac.compile_catalogues([cat], "AppIcon")
            except icnscat.IcnsError as exc:
                expect("unscaled entry needs an actool capture" in str(exc),
                       f"{form}: unexpected catalogue unscaled error {exc}")
            else:
                expect(False, f"{form}: catalogue accepted unmeasured unscaled gAMA 1.0 form")
            try:
                maccar.compile_catalogues([cat], app_icon="AppIcon")
            except maccar.CarError:
                pass
            else:
                expect(False, f"{form}: maccar accepted unmeasured unscaled gAMA 1.0 form")


def check_scaled_linear_refusals():
    unverified = ("grey16_g", "greya16_g", "grey_g", "rgb_g", "pal_g", "rgb16_g",
                  "greyt_g", "rgbt_g", "grey16t_g", "rgb16t_g")
    with tempfile.TemporaryDirectory(prefix="scaler718-", dir=os.environ.get("INIX_TEST_TMPDIR")) as folder:
        for form in unverified:
            data = src_png(form, 5, 64)
            cat = os.path.join(folder, form, "Assets.xcassets")
            mac_set(cat, {(32, 1): flat(32, 32, (0, 0, 0, 255)),
                          (32, 2): data,
                          (128, 1): flat(128, 128, (0, 0, 0, 255)),
                          (128, 2): flat(256, 256, (0, 0, 0, 255))})
            try:
                icnsmac.compile_catalogues([cat], "AppIcon")
            except icnscat.IcnsError as exc:
                expect("ic11" in str(exc) and "gAMA 1.0" in str(exc)
                       and "no verified actool scaling rule for this form" in str(exc),
                       f"{form}: unexpected error {exc}")
            else:
                expect(False, f"{form}: unverified gAMA 1.0 scale source was accepted")

            try:
                maccar.compile_catalogues([cat], app_icon="AppIcon")
            except maccar.CarError as exc:
                expect("no verified actool scaling rule for this form" in str(exc),
                       f"{form}: unexpected maccar scaled error {exc}")
            else:
                expect(False, f"{form}: maccar accepted unverified gAMA 1.0 scale source")

            fn = f"{form}.png"
            with open(os.path.join(folder, fn), "wb") as file:
                file.write(data)
            try:
                icnsmac._source(folder, fn)
            except ValueError as exc:
                expect("no verified actool scaling rule for this form" in str(exc),
                       f"{form}: unexpected _source error {exc}")
            else:
                expect(False, f"{form}: _source accepted unverified gAMA 1.0 form")
            try:
                icnsmac._scaled(folder, fn, 32)
            except icnscat.IcnsError as exc:
                expect("no verified actool scaling rule for this form" in str(exc),
                       f"{form}: unexpected _scaled error {exc}")
            else:
                expect(False, f"{form}: _scaled accepted unverified gAMA 1.0 form")

        # Wrong-size slot triggering scaling from linear opaque sources.
        full_slots = {(pts, scale): flat(px, px, (0, 0, 0, 255))
                      for pts, scale in icnsmac.MAC_SLOTS for px in (pts * scale,)}
        for form in ("grey_g", "rgb_g", "pal_g", "rgb16_g"):
            cat = os.path.join(folder, f"wrong-{form}", "Assets.xcassets")
            case_slots = dict(full_slots)
            case_slots[(16, 1)] = flat(64, 64, (0, 0, 0, 255))  # wrong size -> scales ic04 from 32@1x
            case_slots[(32, 1)] = src_png(form, 5, 32)
            mac_set(cat, case_slots)
            try:
                icnsmac.compile_catalogues([cat], "AppIcon")
            except icnscat.IcnsError as exc:
                expect("ic04" in str(exc) and "gAMA 1.0" in str(exc)
                       and "no verified actool scaling rule for this form" in str(exc),
                       f"{form}: unexpected wrong-size scale error {exc}")
            else:
                expect(False, f"{form}: wrong-size slot scaled from unverified linear opaque form")

        # Verified SCALE_FORMS size caps must hold in both plan() and _source().
        def solid_png(px, ctype, depth, extra=(), palette=None, trns=None):
            pixel = {0: b"\x20" * (depth // 8), 3: b"\x00",
                     4: b"\x20\x80" * (depth // 8), 6: b"\x20\x40\x60\x80" * (depth // 8)}[ctype]
            raw = (b"\0" + pixel * px) * px
            body = chunk(b"IHDR", struct.pack(">IIBBBBB", px, px, depth, ctype, 0, 0, 0))
            for kind, payload in extra:
                body += chunk(kind, payload)
            if palette is not None:
                body += chunk(b"PLTE", bytes(c for rgb in palette for c in rgb))
            if trns is not None:
                body += chunk(b"tRNS", bytes(trns))
            body += chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b"")
            return b"\x89PNG\r\n\x1a\n" + body

        for form, limit, spec in (
            ("greya_g", 256, (4, 8, GAMA, None, None)),
            ("palt_g", 256, (3, 8, GAMA, [(32, 64, 96)], [128])),
            ("rgba16_g", 256, (6, 16, GAMA, None, None)),
            ("greyt", 512, (0, 8, (), None, struct.pack(">H", 0))),
        ):
            ok_fn = f"{form}-{limit}.png"
            over_px = limit * 2
            over_fn = f"{form}-{over_px}.png"
            with open(os.path.join(folder, ok_fn), "wb") as file:
                file.write(solid_png(limit, *spec))
            over_bytes = solid_png(over_px, *spec)
            with open(os.path.join(folder, over_fn), "wb") as file:
                file.write(over_bytes)
            src, _ = icnsmac._source(folder, ok_fn)
            expect(src.shape == (limit, limit, 4), f"{form}: unexpected _source shape at limit {limit}")
            try:
                icnsmac._source(folder, over_fn)
            except ValueError as exc:
                expect(f"exceeds verified limit {limit}" in str(exc),
                       f"{form}: unexpected _source limit error {exc}")
            else:
                expect(False, f"{form}: _source accepted {over_px}px above limit {limit}")
            cat = os.path.join(folder, f"limit-{form}", "Assets.xcassets")
            slot = (limit, 2)  # 256@2x (512 px) or 512@2x (1024 px)
            mac_set(cat, {slot: over_bytes})
            try:
                icnsmac.plan(os.path.join(cat, "AppIcon.appiconset"))
            except icnscat.IcnsError as exc:
                expect(f"at most {limit} pixels" in str(exc), f"{form}: unexpected plan limit error {exc}")
            else:
                expect(False, f"{form}: plan accepted {over_px}px above limit {limit}")


def check_png_validation():
    forms = ("grey16_g", "greya16_g", "grey_g", "rgb_g", "pal_g", "rgb16_g",
             "greyt_g", "rgbt_g", "grey16t_g", "rgb16t_g")
    gamma_header = 33  # PNG signature and complete IHDR.
    gamma_end = gamma_header + 16
    with tempfile.TemporaryDirectory(prefix="scaler718-", dir=os.environ.get("INIX_TEST_TMPDIR")) as folder:
        for form in forms:
            source = src_png(form, 5, 64)
            for damaged, message in (
                (source[:gamma_end - 1], "truncated PNG gAMA"),
                (source[:gamma_end - 1] + bytes([source[gamma_end - 1] ^ 1]) + source[gamma_end:],
                 "invalid CRC for PNG gAMA"),
                (source[:gamma_header] + chunk(b"gAMA", b"\0" * 3) + source[gamma_end:],
                 "invalid PNG gAMA"),
            ):
                expect_png_error(damaged, message, form)

            cat = os.path.join(folder, form, "Assets.xcassets")
            mac_set(cat, {(32, 1): flat(32, 32, (0, 0, 0, 255)),
                          (32, 2): source[:gamma_end - 1],
                          (128, 1): flat(128, 128, (0, 0, 0, 255)),
                          (128, 2): flat(256, 256, (0, 0, 0, 255))})
            try:
                icnsmac.compile_catalogues([cat], "AppIcon")
            except icnscat.IcnsError as exc:
                expect("truncated PNG gAMA" in str(exc), f"{form}: unexpected catalogue error {exc}")
            else:
                expect(False, f"{form}: catalogue accepted a truncated gAMA chunk")

    for ctype, depth, samples, trns, message in (
        (0, 16, (1,), b"", "invalid PNG tRNS length"),
        (0, 16, (1,), b"\x00\x01\x00\x01", "invalid PNG tRNS length"),
        (2, 16, (1, 2, 3), b"\x00\x01\x00\x02", "invalid PNG tRNS length"),
        (4, 16, (1, 2), b"\x00\x01", "tRNS in a PNG of colour type 4"),
        (6, 8, (1, 2, 3, 4), b"\x00\x01", "tRNS in a PNG of colour type 6"),
    ):
        source = png(1, 1, lambda _x, _y: samples, ctype=ctype, depth=depth,
                     extra=GAMA + ((b"tRNS", trns),))
        expect_png_error(source, message, f"tRNS with depth {depth}, type {ctype}")

    source = png(1, 1, lambda _x, _y: (0,), ctype=3, palette=[(30, 60, 90)],
                 trns=[0, 255], extra=GAMA)
    expect_png_error(source, "invalid PNG palette tRNS length", "palette")

    entry = (30, 60, 90)
    palette = (b"PLTE", bytes(entry))
    for ctype, samples in ((0, (1,)), (4, (1, 2))):
        source = png(1, 1, lambda _x, _y: samples, ctype=ctype, extra=(palette,))
        expect_png_error(source, f"PLTE in a PNG of colour type {ctype}", "forbidden palette")

    for ctype, samples in ((2, entry), (6, (*entry, 127))):
        source = png(1, 1, lambda _x, _y: samples, ctype=ctype, extra=(palette,))
        expected = (*entry, 255) if ctype == 2 else samples
        expect(icnsmac.decode_mac_png(source) == (1, 1, [bytes(expected)]),
               f"colour type {ctype}: optional palette changed decoded samples")
        for data in (b"", bytes(entry[:2]), bytes(entry) * 257):
            source = png(1, 1, lambda _x, _y: samples, ctype=ctype, extra=((b"PLTE", data),))
            expect_png_error(source, "invalid PNG PLTE chunk", f"palette length {len(data)}, type {ctype}")
        source = png(1, 1, lambda _x, _y: samples, ctype=ctype, extra=(palette, palette))
        expect_png_error(source, "duplicate PNG PLTE", f"duplicate palette, type {ctype}")

    for ctype, depths in ((0, (1, 4)), (2, (4,)), (3, (4, 16)), (4, (4,)), (5, (8,)), (6, (24,))):  # 1 to 4 bits of grey: read since mo-u65lcr, but not with gAMA 1.0
        for depth in depths:
            header = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, depth, ctype, 0, 0, 0))
            source = flat(1, 1, (0, 0, 0, 255))
            source = source[:8] + header + chunk(*GAMA[0]) + source[gamma_header:]
            expect_png_error(source, "missing PNG PLTE chunk" if (ctype, depth) == (3, 4) else f"bit depth {depth}, colour type {ctype}", "unsupported header")

    source = png(1, 1, lambda _x, _y: (1, 2, 3), ctype=2, depth=16, extra=GAMA)
    prefix = source[:gamma_end]
    iend = chunk(b"IEND", b"")
    late_key = chunk(b"tRNS", struct.pack(">3H", 1, 2, 3))
    expect_png_error(prefix + chunk(b"IDAT", zlib.compress(b"\0")) + iend,
                     "PNG data has the wrong length", "short 16-bit scanline")
    expect_png_error(source[:-12], "PNG has no IDAT or IEND", "missing IEND")
    expect_png_error(source[:-12] + late_key + iend, "PNG tRNS chunk after IDAT", "late transparency key")
    expect_png_error(prefix + chunk(*GAMA[0]) + source[gamma_end:], "duplicate PNG gAMA", "duplicate gamma")

    data = zlib.compress(b"\0" + struct.pack(">3H", 3207, 17053, 43837))
    split = prefix + chunk(b"IDAT", data[:4]) + chunk(b"IDAT", data[4:]) + iend
    expect(icnsmac.decode_mac_png(split) == (1, 1, [bytes((63, 140, 214, 255))]),
           "split IDAT chunks changed 16-bit linear samples")
    non_contig = prefix + chunk(b"IDAT", data[:4]) + chunk(b"tEXt", b"k\0v") + chunk(b"IDAT", data[4:]) + iend
    expect_png_error(non_contig, "non-contiguous PNG IDAT chunk", "non-contiguous IDAT")


def expect_png_error(source, message, label):
    try:
        icnsmac.decode_mac_png(source)
    except ValueError as exc:
        expect(message in str(exc), f"{label}: unexpected PNG error {exc}")
    else:
        expect(False, f"{label}: accepted invalid PNG")


def check_transparent_key_precision():
    for ctype, key, adjacent, stored_key, expected_colours in (
        (0, (1,), (2,), (0xAB01,), ((1, 1, 1), (2, 2, 2))),
        (2, (1, 2, 3), (1, 2, 4), (0xAB01, 0xCD02, 0xEF03), ((1, 2, 3), (1, 2, 4))),
    ):
        source = png(2, 1, lambda x, _y: (key, adjacent)[x], ctype=ctype, depth=8,
                     trns=struct.pack(f">{len(key)}H", *stored_key))
        expected = bytes((*expected_colours[0], 0, *expected_colours[1], 255))
        expect(icnsmac.decode_mac_png(source) == (2, 1, [expected]),
               f"colour type {ctype}: tRNS must ignore unused high bits")

    for ctype, key, adjacent, expected_colour in (
        (0, (65534,), (65535,), (255, 255, 255)),
        (2, (65534, 128, 32767), (65535, 128, 32767), (255, 0, 127)),
        (0, (0,), (1,), (0, 0, 0)),
        (2, (0, 0, 0), (0, 0, 1), (0, 0, 0)),
    ):
        source = png(2, 1, lambda x, _y: (key, adjacent)[x], ctype=ctype, depth=16,
                     trns=struct.pack(f">{len(key)}H", *key))
        w, h, rows = icnsmac.decode_mac_png(source)
        expected = bytes((*expected_colour, 0, *expected_colour, 255))
        expect((w, h, rows) == (2, 1, [expected]), f"colour type {ctype}: tRNS matched a quantised sample")

    for ctype, key, adjacent, expected_colours in (
        (0, (0,), (1,), ((0, 0, 0), (1, 1, 1))),
        (2, (0, 0, 0), (0, 0, 1), ((0, 0, 0), (0, 0, 1))),
    ):
        source = png(2, 1, lambda x, _y: (key, adjacent)[x], ctype=ctype, depth=8,
                     trns=struct.pack(f">{len(key)}H", *key))
        expected = bytes((*expected_colours[0], 0, *expected_colours[1], 255))
        expect(icnsmac.decode_mac_png(source) == (2, 1, [expected]),
               f"colour type {ctype}: zero tRNS key failed on 8-bit source")


def check_write_bounds():
    # Transparent and saturated output each yield one final colour.
    # The last two cases can change a colour or alpha byte.
    overshoot = 255.5 / 255
    dark_tie = 0.5 / (12.92 * 255)
    pixels = np.array([
        [0.125, 0.125, 0.125, 0.0],
        [overshoot, overshoot, overshoot, overshoot],
        [dark_tie, dark_tie, dark_tie, 1.0],
        [0.1, 0.1, 0.1, 42.5 / 255],
    ])
    bounds = np.zeros_like(pixels)
    bounds[0, 3] = 0.5 / 256
    expect(C.certain(pixels - bounds, pixels + bounds).tolist() == [True, True, False, False],
           "write certainty must follow the final RGBA bytes")
    expect(C.write(pixels[:2]).tolist() == [[0, 0, 0, 0], [255, 255, 255, 255]],
           "a covered write interval produced unexpected bytes")

    # Both endpoints agree. The breakpoint can cross the write tie tolerance
    # at its exact value (first pixel) or its right limit (second pixel).
    knee = 0.0031308
    left = 12.92 * knee
    right = 1.055 * knee ** (1 / 2.4) - 0.055
    alpha = np.array([(9.5 - C.TIE) / (255 * (left + right) / 2),
                      (9.5 + C.TIE) / (255 * (left + right) / 2)])
    lo = np.array([knee - 1e-7, knee - 1e-10]) * alpha
    hi = np.array([knee + 1e-10, knee + 1e-7]) * alpha
    pixels = np.column_stack(((lo + hi) / 2, np.zeros((2, 2)), alpha))
    bounds = np.zeros_like(pixels)
    bounds[:, 0] = (hi - lo) / 2
    bounds[1, 3] = 1e-8
    for endpoint in (pixels - bounds, pixels + bounds):
        expect(C.write(endpoint).tolist() == [[10, 0, 0, 235], [11, 0, 0, 235]],
               "sRGB breakpoint fixture endpoints must agree")
        expect(C.certain(endpoint, endpoint).all(),
               "sRGB breakpoint fixture endpoints must be certain")
    expect(C.certain(pixels - bounds, pixels + bounds).tolist() == [False, False],
           "write certainty must include both sides of the sRGB breakpoint")


def check_recorded_byte_changing_writes():
    # Xcode 26 run 41858027062, ci.tgz. Each row contains the RGBAf bits
    # and the straight RGBA bytes from integer unpremultiplication of RGBA8.
    samples = (
        # png-1024-256, pixels 49269 and 63048
        ((0x3EB5F545, 0x3E34676F, 0x3E0FC3BD, 0x3F1E88BE), (199, 145, 131, 158)),
        ((0x3E50A96A, 0x3E4171FD, 0x3E838277, 0x3F233B79), (153, 147, 169, 163)),
        # raw-512-256-f-sw, pixel 27900
        ((0x3EA4570C, 0x3EC35CAF, 0x3E717866, 0x3EFD4868), (210, 227, 184, 126)),
        # raw-1024-256-f-sw, pixel 21590
        ((0x3EA13814, 0x3EA7A516, 0x3E878115, 0x3F080A66), (201, 204, 186, 136)),
        # png-256-128, pixel 4532
        ((0x3E082ACD, 0x3D6720B7, 0x3DEFAA8F, 0x3F0DEEAF), (136, 90, 127, 141)),
    )
    bits, recorded = zip(*samples)
    pixels = np.array(bits, dtype=np.uint32).view(np.float32).astype(np.float64)
    wrong = np.any(C.write(pixels) != recorded, axis=-1)
    accepted_wrong = C.certain(pixels, pixels) & wrong
    expect(not accepted_wrong.any(), "the write guard accepted bytes that differ from the Core Image capture")


def check_byte_boundary_rounding():
    # Opaque colour boundaries: every half-byte boundary p + 0.5 (p = 0..254)
    # must be refused within TIE and accepted with the expected byte outside TIE.
    levels = np.arange(255, dtype=np.float64)
    for delta, want_certain, shift in (
        (0.0, False, None),
        (-0.5 * C.TIE, False, None),
        (0.5 * C.TIE, False, None),
        (-2.0 * C.TIE, True, 0),
        (2.0 * C.TIE, True, 1),
    ):
        encoded = (levels + 0.5 + delta) / 255.0
        linear = C.srgb_linear(encoded)
        pixels = np.column_stack((linear, linear, linear, np.ones_like(linear)))
        expect(np.all(C.certain(pixels, pixels) == want_certain),
               f"opaque colour boundary certainty failed at delta {delta}")
        if shift is not None:
            out = C.write(pixels)
            expect(np.array_equal(out[:, 0], (levels + shift).astype(np.uint8)),
                   f"opaque colour boundary byte mismatch at delta {delta}")

    # Alpha boundaries: every half-byte boundary (a + 0.5) / 255 (a = 0..254).
    for delta, want_certain, shift in (
        (0.0, False, None),
        (-0.5 * C.TIE, False, None),
        (0.5 * C.TIE, False, None),
        (-2.0 * C.TIE, True, 0),
        (2.0 * C.TIE, True, 1),
    ):
        alpha = (levels + 0.5 + delta) / 255.0
        pixels = np.column_stack((np.zeros((255, 3)), alpha))
        expect(np.all(C.certain(pixels, pixels) == want_certain),
               f"alpha boundary certainty failed at delta {delta}")
        if shift is not None:
            out = C.write(pixels)
            expect(np.array_equal(out[:, 3], (levels + shift).astype(np.uint8)),
                   f"alpha boundary byte mismatch at delta {delta}")

    # Partial-alpha and overshoot/undershoot edge cases:
    # 0: a8 = 1, premultiplied p = 0.5 (straight colour jumps 0 -> 255) -> uncertain
    # 1: a8 = 128, premultiplied p = 64.5 (straight colour jumps 128 -> 129) -> uncertain
    # 2: a8 = 175, recorded actool v_no128_0 ic13 (247, 98) green p = 106.5000129085 (154 vs 156) -> uncertain
    # 3: a8 = 50/51, recorded actool v_no128_2 ic13 (28, 235) alpha tie 50.5 / 255 -> uncertain
    # 4: Lanczos overshoot above 1.0 -> certain white
    # 5: Lanczos undershoot below 0.0 -> certain black
    def premul_linear(p, a):
        return C.srgb_linear(p / (255.0 * a)) * a

    a1, a128, a175 = 1.0 / 255.0, 128.0 / 255.0, 175.0 / 255.0
    edge_pixels = np.array([
        [premul_linear(0.5, a1), 0.0, 0.0, a1],
        [premul_linear(64.5, a128), 0.0, 0.0, a128],
        [0.0, premul_linear(106.5000129085, a175), 0.0, a175],
        [0.0, 0.0, 0.0, 50.5 / 255.0],
        [1.002, 1.002, 1.002, 1.002],
        [-0.002, -0.002, -0.002, 1.0],
    ])
    expect(C.certain(edge_pixels, edge_pixels).tolist() == [False, False, False, False, True, True],
           "partial-alpha and overshoot/undershoot boundary certainty mismatch")
    expect(C.write(edge_pixels[4:]).tolist() == [[255, 255, 255, 255], [0, 0, 0, 255]],
           "overshoot/undershoot write bytes mismatch")


# Mac icon sets with sizes missing: the icons of the set, then the icon that Apple's actool 25098 took for ic13 (128@2), ic11 (16@2), ic04 (16@1) and ic07 (128@1) (mo-u65lcr). Each icon had pixels of its own.
SOURCES = """
    32@2 128@1: 128@1 32@2 128@1 128@1
    32@2 256@1: 256@1 32@2 256@1 256@1
    16@2 512@2: 512@2 16@2 16@2 512@2
    16@2 512@1: 512@1 16@2 512@1 512@1
    32@1 512@2: 512@2 512@2 32@1 32@1
    128@1 256@2: 256@2 256@2 128@1 128@1
    128@2: 128@2 128@2 128@2 128@2
    16@1 512@2: 512@2 512@2 16@1 16@1
    32@1: 32@1 32@1 32@1 32@1
    32@2: 32@2 32@2 32@2 32@2
    256@2 512@1: 256@2 256@2 512@1 512@1
    256@1 512@2: 512@2 512@2 256@1 256@1
    16@2 32@1: 32@1 16@2 32@1 32@1
    32@1 32@2 256@1: 256@1 32@2 32@1 256@1
    16@1 32@1 512@2: 512@2 512@2 16@1 32@1
    16@2 32@2: 32@2 16@2 16@2 32@2
    16@1 32@1: 32@1 16@1 16@1 32@1
"""


def check_source_slots():
    slot = lambda t: tuple(map(int, t.split("@")))
    for line in SOURCES.strip().splitlines():
        have, took = ([slot(t) for t in part.split()] for part in line.split(":"))
        for (_, pt, sc, _), want in zip(icnscat.SLOTS, took):
            got = (pt, sc) if (pt, sc) in have else C.source_slot(set(have), pt, sc)
            expect(got == want, f"icons {have}: {pt} pt at {sc}x is made from {got}, not from {want}")
    with tempfile.TemporaryDirectory() as folder:
        cat = os.path.join(folder, "Assets.xcassets"); mac_set(cat, {(256, 1): flat(256, 256, (10, 120, 200, 255))})
        entry = icnsmac.compile_catalogues([cat], "AppIcon"); size = struct.unpack(">I", entry[12:16])[0]
        expect(entry[8:12] == b"ic13" and entry[16:8 + size] == icnscat.png_libpng(256, 256, [bytes((10, 120, 200, 255)) * 256] * 256), "an icon of the size of the entry is not scaled")
        cat = os.path.join(folder, "Small.xcassets"); mac_set(cat, {(128, 1): flat(128, 128, (10, 120, 200, 255))})
        try: icnsmac.compile_catalogues([cat], "AppIcon"); expect(False, "an enlarged entry is refused")
        except icnscat.IcnsError as exc: expect("actool enlarges" in str(exc) and "add an icon of 256x256 pixels" in str(exc), f"unexpected error {exc}")


def check_macos26_16bit_ci_decode():
    # macOS 26.7.3 (25G342) / Xcode 26.6 (17F113, arm64) Core Image float identity renders
    # (make_oracle_718.py). Verify curve16() invariants and exact uncompressed rgbaf digests.
    curve = C.curve16().astype(np.float32)
    expect(curve.shape == (65536,) and curve[0] == 0.0 and curve[65535] == 1.0,
           "curve16 endpoints changed")
    expect(bool(np.all(np.diff(curve) >= 0)), "curve16 is not monotonic")
    lin_ref = (np.arange(2651, dtype=np.float64) / 65535.0 / 12.92).astype(np.float32)
    lin_ulps = np.abs(curve[:2651].view(np.int32).astype(np.int64) - lin_ref.view(np.int32).astype(np.int64))
    expect(int(lin_ulps.max()) <= 1, "curve16 linear region (0..2650) exceeds 1 f32 ULP from k / 12.92")

    for name, form, seed, px, digest in (
        ("dec-s_rgba16-256-2", "rgba16", 7, 512, "e133ef822a0db9b3070bf2e1e8b129d8cb92fba63a1388c12c214efa5cfd2259"),
        ("dec-s_grey16-256-2", "grey16", 7, 512, "14c28ee9bc8ceb9364d2e1a7b7fc960408eacf9be73921e6806065ce05a0baff"),
        ("dec-s_greya16-256-2", "greya16", 7, 512, "f43482dd9ea9e9cebbdf50f95be3850d8ce388655483d623a6b8a618164e8d80"),
        ("dec-s_rgb16-256-2", "rgb16", 7, 512, "23b9673fc7111b49a2c9698bc308e8f55cf78344d72566b0365b25757faaa272"),
        ("dec-c_grey16-512-2", "grey16", 9, 1024, "fcf9f3a15a0b9903c3823c74e924d45430d08d760d71248c79d542b9229d1566"),
    ):
        source = src_png(form, seed, px)
        w, h, _mx, rows = icnsmac._rgba_samples(*icnsmac._png_chunks(source))
        samples = np.array(rows, dtype=np.int64).reshape(h, w, 4)
        alpha = (samples[..., 3:4] / 65535.0).astype(np.float32)
        colour = (curve[samples[..., :3]] * alpha).astype(np.float32)
        rgbaf = np.concatenate((colour, alpha), axis=-1).astype("<f4").tobytes()
        expect(hashlib.sha256(rgbaf).hexdigest() == digest,
               f"{name}: Core Image 16-bit decode differs from macOS 26.7.3 oracle")


def check_macos26_u_cases():
    # macOS 26.7.3 / Xcode 26.6 AppIcon.icns digests for all four make_oracle_718.py u_* sets.
    with tempfile.TemporaryDirectory(prefix="scaler718-", dir=os.environ.get("INIX_TEST_TMPDIR")) as folder:
        for form, size, digest in (
            ("rgba16", 132925, "83b87aae3a275a93f68f7d755d1a0208aaf98d7f0da6d06f16ee0abee980f11b"),
            ("grey16", 12819, "6e91bd52222a326f1657116ed7e3e252903ade96e05c45269e6ace006322cb21"),
            ("greya16", 87479, "124797ee71915be1797ad0ce2f95cc4a67d7676490d9fec26a4f06d99eaf4cb2"),
            ("rgb16", 18250, "5e20179472e57b2de98b38aa4e9783ff41df18b6a584d34c2e7e1700ab160b47"),
        ):
            slots = {sl: src_png(form, j, sl[0] * sl[1]) for j, sl in enumerate(MAC_SLOTS)}
            cat = os.path.join(folder, f"u_{form}", "Assets.xcassets")
            mac_set(cat, slots)
            icns = icnsmac.compile_catalogues([cat], "AppIcon")
            expect(len(icns) == size and hashlib.sha256(icns).hexdigest() == digest,
                   f"u_{form}: AppIcon.icns differs from macOS 26.7.3 oracle")

    # GA16 premultiply near-tie guard (distance 5.34e-4, between 2^-11 and 2^-10) is scoped to GA16 (ch=2);
    # RGBA16 (ch=4) keeps the 2^-11 bound so Display P3 pixel (1274, 0, 0, 52957) still passes.
    px = icnscat.W.Rgba(bytes((1274 >> 8, 1274 >> 8, 1274 >> 8, 52957 >> 8)))
    px.deep = ([1274, 52957], 2)
    expect(unicar.unsure(px), "unicar.unsure missed GA16 half-float premultiply near-tie")
    px_rgba = icnscat.W.Rgba(bytes((1274 >> 8, 0, 0, 52957 >> 8)))
    px_rgba.deep = ([1274, 0, 0, 52957], 4)
    expect(not unicar.unsure(px_rgba), "unicar.unsure over-refused RGBA16 pixel outside 2^-11 tie guard")

    # Cross-macOS-version 16-bit curve drift: 32x32 grey split (48860 / 8224) scaled to 16x16
    # differs at col 7 (186 vs 185) between Xcode 26.0/27.0 and macOS 26.7.3; strict mode must refuse it.
    g = np.full((32, 32), 48860, dtype=np.int64)
    g[:, 16:] = 8224
    src, d0 = C.decode_exact(C.curve16()[np.stack([g, g, g], -1)], np.ones((32, 32), dtype=np.float64), bound=True, eps=C.CURVE_EPS)
    _o, bounds = C.scale_bounded(src, 16, d0)
    expect(not C.certain(*bounds)[:, 7].any(), "CURVE_EPS must flag cross-version 16-bit curve drift at col 7")


check_recorded_midpoint_renders()
check_source_slots()
check_subnormal_fetch_bounds()
check_scaled_subnormal_cancellation()
check_unscaled_entries()
check_scaled_linear_refusals()
check_png_validation()
check_transparent_key_precision()
check_write_bounds()
check_byte_boundary_rounding()
check_recorded_byte_changing_writes()
check_macos26_16bit_ci_decode()
check_macos26_u_cases()

print(f"{len(recs)} fetches, {ties} ties with bits dropped, {len(subnormal_fetches)} subnormal midpoints, "
      f"{wrong} wrong, {outside} outside the bound, {unsure} uncertain outside subnormal midpoints")
print("FAILED: " + "; ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
