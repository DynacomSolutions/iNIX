# INIX-378: the BITMAPKEYS bit of each 41mm, 45mm and 49mm watch subtype

Task: 4.INIX-378. Date 2026-10-22. Oracle: `actool` from Xcode 26.0 on `mac-vm-apple`, `actool-oracle.yml` scope `slot378` (run 39705943819), catalogues from `scripts/assets/make_slots_378.py`. Each app icon holds the 1024 pt marketing icon plus the 2x appLauncher slot of the listed watch sizes. All six runs exit 0.

| slots | subtype ids (assetutil) | BITMAPKEYS subtype mask |
|---|---|---|
| 41mm | 430 | 0x00800001 |
| 45mm | 484 | 0x01000001 |
| 49mm | 502 | 0x10000001 |
| 41mm, 45mm | 430, 484 | 0x01800001 |
| 41mm, 49mm | 430, 502 | 0x10800001 |
| 45mm, 49mm | 484, 502 | 0x11000001 |

Result: bit 23 is 430 (41mm), bit 24 is 484 (45mm), bit 28 is 502 (49mm), alone and in every pair; the masks add up, so the assignment 4.INIX-185 inferred was right. Bit 0 is the marketing icon. The dimension2 mask is 7 (two groups plus marketing) in the one-slot sets and 15 in the pairs, which `watchcar.py` already writes (groups numbered by ascending point size).

Observation outside this row: the descriptor marker is 6 in these sets and 14 in the full legacy set (`w141-icon-full`); `watchcar.py` writes 14 for all legacy icons, so a whole-car comparison of a small set would differ in that one word. Not changed here.

Pinned by `test_subtype_bitmapkeys_bits_equal_actool_for_each_41_45_49mm_subset` in `scripts/assets/selftest.py` (cell `assets-selftest`). Oracle cars: `examples/asset-oracle/s378-*`.

## 4.INIX-403: the descriptor marker

Probe sets `s403-*` (run 39904750515): appLauncher 38mm, 40mm, 41mm with 38mm, 41mm with 40mm, 41mm with the 2x companionSettings icon. All carry marker 6. The marker is one bit per scale present in the icon set (bit 1 always, bit 2 for 2x, bit 3 for 3x): 6 for 2x-only sets, 14 once a 3x icon exists (`w141-icon-full`, `w141-icon-partial`, `w141-icon-nomarketing`). `watchcar.py` writes it that way; pinned by `test_small_icon_sets_equal_actool_whole_car_with_descriptor_marker_6` (whole car plus marker for five sets).
