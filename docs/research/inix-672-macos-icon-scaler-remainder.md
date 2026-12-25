# 10.INIX-672: macOS icon scaler, the remainder after INIX-669

Follows [inix-669-macos-icon-scaling.md](inix-669-macos-icon-scaling.md). Black-box only: every fact below comes from feeding inputs to actool
and to Core Image (`ci_scale_669.swift`) on the macOS VM and comparing outputs. No Apple binary was disassembled, decompiled, string-dumped or patched.

Round-5 probes: `scripts/assets/make_oracle_672.py`, run by `scripts/assets/vm_672.sh`. Xcode 26.0 (run 41900084071) and Xcode 27.0
(run 41900093432) gave byte-identical outputs for every probe file and every icns.

## 1. Fetch fractions and the 1024 edge

- The six bilinear fetch fractions of a 2x Lanczos-3 pass are the exact Lanczos-3 pair fractions
  `F_q = L(d2) / (L(d1) + L(d2))`, `d1 = (2q - 5.5) / 2`, `d2 = (2q - 4.5) / 2`.
  In /256 units: 205.618, 169.514, 196.385, 59.615, 86.486, 50.382.
- Each is rounded to /256 from an f32 sample coordinate, in Core Image's order:
  `X = f32(2o + s + f32(2q - 4.5 + F_q)) - s`, then fraction = `floor((X - 0.5 - floor(X - 0.5)) * 256 + 0.5) / 256` (ties away).
- Below 1024 that is the /256 table of INIX-669. Once `X + s >= 1024` the f32 ulp is 2^-13 and F_1 and F_4 land exactly on /256 ties,
  which round away. This is the "1024 edge" error of INIX-669 section 4 item 2. Single stages of 512 to 2048 rows, both axes, are exact with it.
- Offset `s`: the 1-D CI probes fit x in (0, 2] and y in (4, 6]. actool's own 2D renders fit x up to 2 and y in (14, 16]
  (`ciscale_669.OFFSET = {"x": 1, "y": 15}`), fitted on 1024-pixel sources only.
- The V pass runs against memory order: CI index q' = 5 - q, o' = t - 1 - o, memory fraction = 1 - f.

## 2. Fetch rounding flips

- Pairs probe: 442k fetches, 1208 flips against round-half-away of the exact bilinear value.
- Every flip has a mixed-sign pair, rounds up (|v| grows) and sits at a half-step fraction >= 0.4921875 (0.5 - 2^-7).
- Flips occur in the H pass as well as the V pass (INIX-669 called the H pass exact; it is not).
- No exact rule found. Rejected: per-product p-bit rounding, lerp forms, fraction precision 2^-8 to 2^-16, constant fraction deltas.
  The guard (AMBIG 0.485, mixed signs) covers every flip seen, and now also runs in the H pass.

## 3. Decode and write

- RGB PNGs (colour type 2) decode exactly: f32 of the exact sRGB-to-linear value, then half to zero. RGBA (type 6) keeps the 12-bit table.
  With this, `v_only1024_rgb` ic13 goes from 5812 differing pixels to 0.
- actool's 8-bit writes went against the model up to 1.29e-5 from a tie (round-5 `v_no128`), and agreed with it at 3.29e-5 (compare_569 `m_no16`),
  so `TIE` goes from 1e-5 to 2.5e-5.

## 4. Soundness of the guard

- 2D raw Core Image noise (INIX-669 and round 5): every mismatch inside the bound.
- actool round-5 cases (9 catalogues, 23 slots): 0 differing channels among certain pixels, except `v_only1024_2` ic07 (1024 to 128,
  3 stages): 2 channels (0.031 and 0.021 from the write tie) outside the bound. The bound underestimates 3-stage chains from 1024,
  so `icnsmac.plan` refuses a 1024 source more than 2 steps above the slot.
- Noise sources leave many uncertain pixels (1024 to 256: about 9.5k of 65k; 1024 to 128: 15.6k of 16.4k; any chain to 32: all),
  so noisy icons stay refused. Smooth sources are certain: the RGB pattern 1024 to 256 has 0 uncertain pixels.

## 5. Decision

- `icnsmac.SCALE_MAX` goes from 64 to 1024. Sources are square, 8-bit, RGBA or RGB without tRNS, not gAMA 1.0, a power-of-two multiple
  of the slot, and at most 2 steps from a 1024 source. Every pixel must still be certain, else refused.
- `ciscale_669.scale_bounded` chains k stages with the fraction rule of section 1, bounds both passes and both rounding steps.

Results:

- compare_569 macicon on Xcode 26.0 and 27.0: 20 equal, 2 refused, 0 WRONG on both, as in INIX-669 (full run 94 equal, 0 WRONG; the artefacts
  `docs/research/artifacts/inix-569-compare-xcode2{6,7}.json` change only the two refusal reasons). `m_no128` is now refused for 11 uncertain
  pixels in 256 to 128 instead of the 64-pixel gate; `m_only1024` for the 1024 to 32 chain.
- Round-5 actool cases (9): 0 equal, 9 refused, 0 WRONG on both. Every noise slot has uncertain pixels; `v_only1024_rgb` has uncertain pixels in
  ic11 and ic07 (its ic13, 1024 to 256, is certain and byte-equal).

## 6. Remainder (follow-up row)

- The exact fetch flip rule (section 2) is unknown, so noisy icons scaled from large sources stay refused (round-5 `v_no128_*`,
  `v_only1024_*`, `v_only512`; compare_569 `m_no128`, `m_only1024`).
- 3-stage and longer chains from 1024 are refused: the bound is unsound there.
- The actool y offset (14 to 16) differs from Core Image's own (4 to 6) and was fitted on 1024 sources only.
- Not probed, still refused in `maccar.py` / `icnsmac.py`: 16-bit PNG in the 512@2x slot, near-grey 16-bit (GA8, GA16), tRNS in 16-bit,
  non-RGBA 16-bit, gAMA forms other than 1.0 on 8-bit RGBA cars; grey, palette and tRNS sources for scaling.
