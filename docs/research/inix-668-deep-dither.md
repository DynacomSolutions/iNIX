# INIX-668: actool's 16-bit to 8-bit icon reduction

Xcode actool 26.0 and 27.0 store a 16-bit RGBA macOS app icon PNG in `Assets.car` as 8-bit BGRA. Before INIX-668, the Linux stand-in (`scripts/assets/maccar.py`) refused these icons (`m_deep`, `m_deep14`, INIX-569 section 5).

The reduction was fitted from black-box oracle outputs only. Probe PNGs were run through actool on the Mac oracle runners and the stored pixels were read back. No Apple binary was disassembled, traced or patched.

## Model

For a 16-bit channel value `v` (R, G, B and A alike) at pixel `(x, y)`:

    out = (v + n[(y % 127) * 127 + x % 127]) // 257

- `n` is a 127 x 127 tile of values from 1 to 255. It is stored in `scripts/assets/dither668.bin` as 16129 bytes, row-major and zlib-compressed.
  - SHA-256 of the raw tile: `8e7c639c8cbb91c53fd1bd6b3131acff4e31580baaeb10adf9971591c68ee0ac`.
  - All 255 values occur, but not equally often (16 to 158 times each; mean 127.97).
- The same tile is used for every channel, every icon size and every base value.
  - It is anchored at the image's own (0, 0).
  - It does not depend on the slot, the colour or the alpha.
- The 8-bit result then goes through the existing premultiplication (`watchcar.premul_rows`, `(c * a + 127) // 255`). This is the same path as an 8-bit RGBA icon.
- Two alternatives were tested on random partial-alpha probes and do not fit:
  - premultiplying in 16 bits before the reduction;
  - an exact rational premultiplication.
- The output is deterministic. Repeated runs, and Xcode 26.0 against 27.0, give the same car for the same input.

The icns writer (`icnsmac.py`) takes another path: it rounds each channel with `(v + 128) // 257`, without dither, and was already equal.

## How it was measured

New probe cases are in `scripts/assets/make_oracle_569.py`, group `dither668` (`m_q668_*`). They run through the `actool-oracle.yml` workflow, scope `actool569`.

| Run | Xcode | Cases | Purpose |
| --- | --- | --- | --- |
| 41823313804, 41823319182 | 26.0, 27.0 | `m_deep`, `m_deep14` | the refused cases themselves |
| 41854769361 | 26.0 | `m_q668_c0`..`c7`, `ramp`, `rand`, `rando` | constant images, a coprime ramp, random 16-bit RGBA (partial alpha and opaque) |
| 41856099959 | 26.0 | `m_q668_b0`..`b3`, `m_q668_val` | per-position threshold bisection (`q668_r2.bin` holds the probe intervals), and a held-out random check |

- Each stored 8-bit value is either `v // 257` or one more.
  - Each observation therefore bounds a per-position threshold `T` from below or from above, with `n = 257 - T`.
- The ramp and random cases showed that the threshold repeats every 127 pixels in x and in y.
- The bisection runs closed every one of the 16129 positions to a single value.

## Validation

`maccar.py` with the tile writes `Assets.car` files that match the oracle's byte for byte:

- `m_deep` and `m_deep14` on Xcode 26.0 and 27.0, through `compare_569.py`.
- The probe cars `m_q668_ramp`, `rand`, `rando`, `val` and `b0`..`b3` (Xcode 26.0), compared whole.
  - `m_q668_val` was not used in the fit.

## Still refused

Each of these gives an error naming the reason. None is guessed:

- A 16-bit PNG in the 512 pt @2x (1024 px) slot.
  - A near-grey image there is stored as two renditions, `GA8 ` and `GA16`, in memory classes 0 and 1 (`m_q668_c0`..`c7`).
  - A coloured 16-bit 1024 px image was not measured.
- A near-grey 16-bit icon in any slot: no pixel has an 8-bit channel spread of 2 or more. actool may take the grey path, as above.
- 16-bit grey, grey-alpha or RGB, a `tRNS` chunk, and interlaced 16-bit PNGs.
- 16-bit PNGs in image sets. Only the mac app icon path was measured.
