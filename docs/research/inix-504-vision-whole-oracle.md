# 4.INIX-504: visionOS whole cars against fresh actool runs; the matrix cells closed

Date 2026-11-04. Verdict: the visionOS resources cell is `demonstrated`; nothing tvOS-specific of the row is open. Black box only: actool was run on the CI oracle lanes and its cars compared with the Linux stand-in's; no Apple binary was read.

## 1. Gaps first

- Only the four catalogues of scope `vision149` are covered (1024 px solid image stack app icons). Other visionOS shapes keep the limits of 4.INIX-599 (layer sizes other than 32 and 1024 px refused).
- `v149-one` (one layer) is refused by the stand-in with the error actool itself prints (`The visionOS App Icon "AppIcon" must have at least 2 layers.`). actool still exits 0 and writes a 50760 byte car; that car is not reproduced. Refusing an invalid catalogue is deliberate, not a measured rule.
- The committed oracle has no car for `v149-lab-mdt2` (5.5 MB, not committed). `compare_504.py` checks it against the SHA-256 of the fresh actool car instead.

## 2. tvOS: already covered

The row note named three tvOS gaps. All were closed by PR #518 and stay closed on main (2026-11-04, `python3 -I scripts/assets/bytes498.py --xcode 26` and `--xcode 27`: 9 of 9 whole cars, 136 of 136 renditions):

- 24 of 26 renditions: `tvos-whole: car EQUAL (38536 vs 38536), renditions 26/26` in both modes (the two missing ones were the phantom-sheet members, inix-504-tvos-vision-byte-equal.md section 2).
- BITMAPKEYS order: fitted table growth plus the final copy, section 4 there; 4.INIX-599 refined the copy rule.
- The tvOS resources cell was set to `demonstrated` by 7.INIX-664 (#692).

## 3. visionOS: fresh oracle runs

`actool-oracle.yml` scope `vision149` on main: run 41819742616 (Xcode 26.0, actool 24127) and run 41819747966 (Xcode 27.0, actool 25098). The cars of `v149-lab`, `v149-two` and `v149-one` equal the committed ones byte for byte in both modes, so actool is deterministic here and the committed oracle is current.

`scripts/assets/compare_504.py` compiles each catalogue with the job's arguments through `scripts/swiftbuild/standins/actool.py` (INIX_ACTOOL_STRICT=1) and compares the car and the partial Info.plist:

| run | Xcode 26.0 | Xcode 27.0 |
|---|---|---|
| v149-lab | equal (5560744) | equal (5560792) |
| v149-lab-mdt2 | equal (5560744) | equal (5560792) |
| v149-two | equal (2911320) | equal (2911352) |
| v149-one | refused (one layer) | refused (one layer) |

The 147 bytes of the 1008 distance field texture were the LZFSE pending-match rule of PR #518 (inix-504-tvos-vision-byte-equal.md section 3); no further change was needed. Same result with `--ref` on the cars extracted from the two fresh runs.

## 4. Reproduce

    python3 -I scripts/assets/compare_504.py --xcode 26 --out docs/research/artifacts/inix-504-compare-xcode26.json   # and 27
    gh workflow run actool-oracle.yml --ref main -f ref=main -f scope=vision149 -f runner=xcode26   # and xcode27
    gh run view RUN --log > run.log; python3 -I scripts/assets/extract_oracle.py run.log DIR; python3 -I scripts/assets/compare_504.py --xcode 26 --ref DIR

Runner cells `assets-compare504-xcode26` and `-xcode27` (scripts/runner/manifest.json) run the gate offline.
