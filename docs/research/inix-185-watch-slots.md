# INIX-185: the 41mm, 45mm and 49mm watch icon slots

Task: 4.INIX-185. Date 2026-10-19. Oracle: `actool` 24127 (Xcode 26.0) on the `mac-vm-apple` runner, `actool-oracle.yml` scope `watch141` dispatched from main with `ref` set to a throwaway fixture branch (runs 39191168359, 39191413273, 39191613692 and 39191995289, the last one is committed under `examples/asset-oracle/w141-icon-full`, `w141-icon-nomarketing` and `w141-whole-full`).

## 1. Result

**Verdict: partial.** `scripts/assets/watchcar.py` now writes the 41mm, 45mm and 49mm slots that `actool` accepts. All six `scripts/assets/parity141.py` cases are equal to `actool` in keys, layouts, pixel format, facets, key format and atlas parts (`atlas_equal` true), including the full icon set with the six new slots. `longLook` and the slots listed in section 3 stay rejected because `actool` has no slot for them.

## 2. Measured (actool 24127, `--target-device watch`, deployment target 10.0)

| role | subtype | CoreUI subtype id | points | pixels at 2x |
|---|---|---|---|---|
| notificationCenter | 45mm | 484 | 33x33 | 66 |
| appLauncher | 41mm | 430 | 46x46 | 92 |
| appLauncher | 45mm | 484 | 51x51 | 102 |
| appLauncher | 49mm | 502 | 54x54 | 108 |
| quickLook | 45mm | 484 | 117x117 | 234 |
| quickLook | 49mm | 502 | 129x129 | 258 |

- Subtype ids come from `assetutil --info` (`Subtype`), the sizes from `RenditionName` and `PixelWidth`. Apple's documented 352, 396 and 410 are not what `actool` writes for these slots.
- `BITMAPKEYS` subtype mask for a set that holds all of them is `0x11806301`: the three new bits are 23, 24 and 28. They are assigned in ascending subtype order (430, 484, 502) as for the earlier four; a set that holds only some of them was not compared.
- Dimension2 numbering: `actool` numbers the (role, subtype) groups by ascending point size, whatever the order in `Contents.json` (nc 24, 27.5, cs 29, nc 33, then appLauncher, then quickLook, marketing last). The writer used the order of appearance before, which agreed only because the old fixtures were listed by size.
- How the sizes were found: a sweep catalogue of every size in 0.5 pt steps (30 to 70 pt appLauncher, 80 to 150 pt quickLook, 20 to 45 pt notificationCenter, 60 to 120 pt longLook) at 2x, with `actool` warning `has N unassigned children` for each child it did not place and `assetutil` listing the placed ones.

## 3. Not accepted by actool

No size in the sweeps was placed for: `longLook` (all six subtypes, 2x over 60 to 120 pt, 1x and 3x over 40 to 140 pt), `quickLook` 41mm (1x, 2x, 3x over 60 to 150 pt) and `notificationCenter` 41mm and 49mm (1x, 2x, 3x over 15 to 45 pt). `watchcar.py` keeps rejecting them with `unsupported watch icon entry`, as `actool` leaves them unassigned. Whether Xcode 27 or another deployment target changes this is open (4.INIX-379).

## 4. Checks

- `python3 -I scripts/assets/parity141.py ...`: six cases, `keys_equal`, `keys_layout_pixel_equal` and `atlas_equal` true in all.
- `python3 -I scripts/assets/selftest.py` (25 tests, one new for the rejected slots) and `selftest_atlas.py` (8 tests, counts updated for the larger set), `make_fixtures.py --self-test`.
- Not done: CoreUI loading; the individual bit of each new subtype (4.INIX-378); the stale hashes in `docs/research/evidence/inix-141-evidence.json` for the three replaced oracle directories (4.INIX-380).
