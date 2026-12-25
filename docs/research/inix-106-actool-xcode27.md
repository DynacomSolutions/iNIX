# 4.INIX-106: repeat the actool oracle with Xcode 27

Date 2026-10-19, updated 2026-10-28. Verdict: done for the oracle repeat. The new `apple-xcode27` runner (Xcode 27.0 27A266a, actool 25098, macOS 26.5) compiled the 4.INIX-018 fixtures, the 4.INIX-141 watchOS fixtures and the 7.INIX-149 visionOS stacks. Section "Xcode 27 result" has the comparison with the Xcode 26.0 oracle; the rest of this file is the 2026-10-19 blocked state, kept as history.

## Evidence

- Probe run 39150288207 (`actool-oracle.yml`, scope `probe`, `mac-vm-apple`): macOS 26.0 (25A354), `/Applications/Xcode_26.app` only (Xcode 26.0, 17A324, actool 24127), `xcode-select -p` pointing at it. An earlier probe, run 39149313919, listed the same single Xcode.
- The VM has 111 GiB disk with 31 GiB free, 8 GB RAM and 4 CPUs.
- The registry offers macos-vz Xcode 26 images only, so no newer sanctioned runner image is available yet.

## Route dropped: the public Cirrus Xcode 27 image

The Xcode 27 SDKs on the Linux side come from the public tart image `ghcr.io/cirruslabs/macos-tahoe-xcode` (see 2.INIX-006). Getting `actool` from it was judged too costly:

- the image has 261 disk layers (144 distinct digests, 62 GB compressed) and a 140 GB uncompressed disk, so it cannot be rebuilt on a VM with 31 GiB free;
- extracting only the Xcode subtree needs that same reassembly on the shared Linux host, which starves other work, and the VM has no sanctioned transport for the result;
- it would still leave open whether Xcode 27 `actool` runs on macOS 26.0.

The layer download was started and stopped; nothing from it is committed.

## Offline finding

The Xcode 27 SDK extraction holds no `actool` and no `.car` file, but `CoreUI.framework/CoreUI.tbd` (MacOSX SDK) gives `current-version: 1010`. The Xcode 26.0 oracle in `examples/asset-oracle` was written by CoreUI 970 (969 on tvOS, watchOS and visionOS). The large step suggests the car header version and keyformat attributes may change. No 3.INIX-078 or `scripts/assets` target was changed on this evidence.

## Change

`.github/workflows/actool-oracle.yml`:

- input `developer_dir`: when set, each job exports it as `DEVELOPER_DIR` before any `xcrun` call;
- scope `probe`: lists installed Xcodes, disk, tools and registry reachability.

## Repeat once the image has Xcode 27

    gh workflow run actool-oracle.yml --ref main -f ref=<branch> -f developer_dir=/Applications/<Xcode 27>.app/Contents/Developer

Run scopes `all`, `watch141` and `vision149`, split the logs with `scripts/assets/extract_oracle.py`, diff keyformat, attribute ids and layouts against `examples/asset-oracle`, and update the 3.INIX-078 targets.

## Xcode 27 result (2026-10-28)

Runs (workflow `actool-oracle.yml`, input `runner=xcode27`, runs-on `[apple-builder, apple-xcode27]`): 40348400258 (scope `all`, branch inix-106b; the Xcode 26 watchOS job is skipped), 40652569646 (scope `watch141`) and 40652573470 (scope `vision149`), both on branch inix-106. All three succeeded; every `actool` run exited 0. Outputs: `examples/asset-oracle-xcode27` (logs, `assetutil.json`, partial plists and the whole-catalogue and watch/vision cars; per-asset cars are not kept, as for the Xcode 26 oracle). Compared by `scripts/assets/compare_106.py` (summary `docs/research/artifacts/inix-106-compare.json`). The `runner` input now also switches the `watch141` and `vision149` jobs; the other jobs stay on `mac-vm-apple`.

### Versions

| | Xcode 26.0 oracle | Xcode 27.0 |
|---|---|---|
| actool bundle version | 24127 (26.0) | 25098 (27.0) |
| CoreUI in the car header | 970 (iOS), 969 (macOS, tvOS, watchOS, visionOS) | 1010 on every platform |
| `assetutil` DumpToolVersion | 969 | 975 |
| Authoring tool | CoreThemeDefinition-652 | CoreThemeDefinition-664 |
| AssetStorageVersion | `Xcode 26.0 (17A324) via AssetCatalogSimulatorAgent` | `Xcode 27.0 (27A266a) via AssetCatalogAgent-AssetRuntime` |
| car storage version | 17 | 17 |

The offline guess of 2026-10-19 (CoreUI 1010 from the SDK stub) was right.

### What did not change

- Exit codes, partial Info.plists and the `Appearances` table: equal in every compared run.
- Key format, BOM variables and appearance ids of the 20 cars present in both oracles, and their rendition counts (iOS 84 to 102, macOS 21, tvOS 26, watchOS 3, visionOS 15 per whole catalogue).
- Rendition keys (facet name, key attributes, layout, pixel format) are equal for 19 of the 20 comparable cars (8 whole catalogues of the scope `all` except Icon Composer, 9 watch runs, 3 visionOS runs). Only the Icon Composer car differs (below).
- `assetutil --info` entries (names, sizes, idioms, scales, colour components, `NameIdentifier`): equal for 43 of the 67 comparable runs; in 7 more only the payload `SHA1Digest` differs (1 or 2 renditions per run: PDF vectors, the iOS icons, the macOS template image). In the other 17 runs `SizeOnDisk` of icon and stack renditions differs (below). Names, kinds and counts match everywhere except the Icon Composer run.
- No `.car` file is byte-identical to its Xcode 26 twin (the header version alone differs). Eight cars have the same size in both versions (the iOS and macOS whole cars, v149-one, the complication-only watch cars) and still differ in the header and, for iOS and macOS, a few digests.

### What changed

1. **Icon Composer (`AppIcon.icon`, `ios-whole-iconcomposer`)**: car grows from 280264 to 4727992 bytes with the same 100 renditions. The flattened 1024 px icon images are stored much larger: light ARGB 66398 to 937894 bytes, dark GA8 33542 to ARGB 904785, tinted now ARGB 483800 (Xcode 26.0 stored the dark and tinted images far smaller). The named gradient is called `AppIcon_Assets/system-dark` where Xcode 26.0 wrote `AppIcon_Assets/Gradient-1` (the only rendition key difference), the icon group rendition grows 353 to 381 bytes and the `IconImageStack` 470 to 510. The icon image renditions carry new random UUIDs in their names (they differed between runs on Xcode 26 too).
2. **Stack descriptors**: the `SolidImageStack` (visionOS) and tvOS `ImageStack` descriptor renditions (CSI layouts 1018 and 1019) are 40 bytes larger (470 to 510; 551 to 603 for one tvOS stack). Cause for the visionOS one: a new TLV with tag 1022 (0x3fe, 32 bytes) between the stack's layer list and tag 1004; its values are zero in the fixtures.
3. **watchOS flat 1024 px icon** (deepmap2 payload): rendition 3122 to 3466 bytes (+344), so a watch car with the single-size icon grows by 336 bytes (watchos-whole 21864 to 22200) and the legacy sets by 464 (w141-icon-partial), 2416 (nomarketing) and 2752 bytes (full: 40808 to 43560, because the icon sizes each grow). Complication-only cars keep their size. visionOS cars grow by 32 bytes (v149-two, visionos-whole) or 48 (v149-lab).
4. **Warnings**: Xcode 26.0 printed `warning: Failed to generate flattened icon stack for icon named '...'` for the legacy watchOS sets (5 runs: w141-icon-full, w141-icon-nomarketing, w141-icon-partial, w141-whole-full, watchos--AppIcon-Legacy). Xcode 27 does not print it, and the car still has the same renditions. The `objc: Class _NoAnimationDelegate is implemented in both ...` noise of the Xcode 26 watch runs is gone too. The fixture warnings about unassigned children (`Variant-Platforms`, `Data-JSON`, `AppIcon-Legacy`) are unchanged.
5. No new asset kinds, new `assetutil` fields or removed renditions were seen in the fixtures.

### Linux stand-ins against the Xcode 27 outputs

The Xcode 27 runs were laid over a copy of `examples/asset-oracle` and `scripts/assets/selftest.py`, `selftest_atlas.py`, `tvcar.py --self-test`, `visioncar.py --self-test` and `parity141.py` ran against it. Baseline on the committed Xcode 26 oracle: all pass (27 and 31 tests).

- `parity141.py` (watchcar against `watchos-whole` and the eight w141 runs): keys, layout and pixel format, key format, appearances, atlas members and partial Info.plist stay equal for all 6 cases (complication-circular, complication-eight-families, icon-and-complication, legacy-full, legacy-partial, single-size-with-image). Byte-identical: none, as with Xcode 26.0 (sizes: the writer is 16 bytes smaller than the Xcode 26 car for the five cases with an icon, 352 to 2768 bytes smaller than the Xcode 27 car; complication-circular is 18280 bytes in all three).
- `selftest.py`: 26 of 27 pass. The one failure is `test_actool_cars_match_assetutil`, which only whitelists CoreUI 969 and 970; the cars and `assetutil` agree on rendition count and names.
- `selftest_atlas.py`: 29 of 31 pass. The two failures (`test_colour_deepmap2_second_form_equals_every_actool_payload`, `test_grey_deepmap2_second_form_equals_every_actool_payload`) are only the counted number of payloads (5 against 4 expected, 18 against 14): every Xcode 27 payload of those forms is rebuilt byte for byte by the Linux encoder, so Xcode 27 uses the same two deepmap2 forms for the new Icon Composer images.
- `tvcar.py --self-test`: passes, except the assertion that the CoreUI header equals the oracle's (969 against 1010); with that single comparison relaxed the tvOS keys, partial plist, flattened and blurred renditions are equal.
- `visioncar.py --self-test`: fails at `v149-two`: the car header (CoreUI) differs and, with that relaxed, the stack descriptor rendition (tag 1022) is not byte-equal, so the solid image stack byte test breaks. Keys, layouts and pixel formats of the visionOS cars stay equal.

So the stand-ins keep equal rendition keys, layouts, pixel formats, partial plists and compressed bitmap payloads against Xcode 27, and none of the whole cars is byte-equal in either oracle version. No stand-in was changed: they still write CoreUI 970 (iOS) and 969 headers (`watchcar.IOS_COREUI`), a decision for 3.INIX-078 once the build floor moves to Xcode 27.

### Gaps and follow-ups

- Scopes `slot378`, `atlas233`, `atlas383`, `payload234`, `texture237`, `texture460`, `vision310`, `vision311`, `vision440`, `deepmap470`, `radiosity239`, `tvos240`, `vimage389` and `symbols122` were not run on Xcode 27 (two extra dispatches only). Their jobs still run on `mac-vm-apple`.
- The Icon Composer payload growth (1) and the tag 1022 TLV (2) are not reverse engineered; the Linux writers do not write either.
- `ios-whole-iconcomposer` is not covered by a Linux stand-in (viraptor writes the right names with different keys, see 4.INIX-018).
- Reproduce: `gh workflow run actool-oracle.yml --ref <branch> -f ref=<branch> -f scope=all -f runner=xcode27`, then `gh run view RUN --log > log`, `extract_oracle.py log OUT`, `compare_106.py examples/asset-oracle OUT --out summary.json`.

## All remaining scopes on Xcode 27 (4.INIX-497, 2026-10-29)

Every other scope of `actool-oracle.yml` now has an Xcode 27 twin job (`NAME_27`, fixed `runs-on: [apple-builder, apple-xcode27]`, steps shared by a YAML anchor; the guard rejects an `inputs` expression in `runs-on`). Runs on branch inix-497, all on Xcode 27.0 (27A266a), actool 25098, macOS 26.5: 40692415645 slot378, 40692421308 texture237, 40700069252 texture460 (a first run, 40692429784, compiled nothing because the `groups` input fell back to its default `area sweep ...`; texture460 needs the catalogue names), 40692435574 vision310, 40692441187 vision311, 40692447486 vision440, 40692453814 deepmap470, 40692458895 radiosity239, 40692464941 tvos240, 40692470124 vimage389, 40692477858 symbols122, 40692483836 symbols122b, 40692491429 payload234, 40692498446 atlas233, 40692504593 atlas383, 40692664076 scope `all` again, 40706004151 and 40706010082 icon497 on Xcode 26.0 and 27.0 (new scope, below). The outputs are filed by `scripts/assets/collect_497.py` in the layout of `examples/asset-oracle` under `examples/asset-oracle-xcode27` (`t460`, `t471`, `tvos-r239`, `tvos-p430`, `tvos-valid`, `s378-*`, `s403-*`, `v289-*`, `v311-*`, `artifacts/inix-440|445|470`, `symbols`, `vimage389`, `payload234`, `icon497`). The comparison with the Xcode 26.0 oracle is `scripts/assets/compare_106.py` (all runs: `docs/research/artifacts/inix-497-compare.json`).

### Determinism and structure

- Scope `all` run twice (40348400258 and 40692664076): macOS, tvOS, visionOS and watchOS whole cars are byte-identical; the iOS whole cars differ in 104 to 139 bytes (the order of entries in the appearance and name tables) and the Icon Composer car in 366 bytes (those and the random UUIDs in the icon image names). Nothing else varies between runs.
- Rendition keys, layouts and pixel formats equal Xcode 26.0 on 19 of 20 cars of the first run and on all cars of these scopes, with these exceptions: `ios-whole-iconcomposer` (gradient name), and the watchOS texture sets (below). Counts: s378/s403 11 of 11 cars, tvos-valid 28 of 28, tvos-r239 3 of 3, tvos-p430 11 of 11, v289 3 of 3, v311 10 of 10, v149 3 of 3, w141 9 of 9, t460 44 of 47, t471 18 of 19.
- CSI header and size (byte for byte equal headers and sizes) hold for every non-stack rendition. Every car that has a stack descriptor (tvOS brand assets and stacks: tvos-valid, r239, p430; visionOS solid stacks; the Icon Composer stack and group) is larger by the TLV 1022 (next section). Outside the cases below the renditions of the compared cars (the probe cars of inix-440, 445 and 470, tvos-r239, tvos-p430, tvos-valid, v311, w141 icons excepted) are byte-equal, so the payload bytes of actool 25098 equal those of 24127 there.
- CoreUI 1010 (the payload234 job on the Xcode 27 runner) decodes the Linux-written cars of `docs/research/artifacts/inix-234`, `inix-237`, `inix-238` and `inix-311` and several Xcode 26.0 oracle cars: 20 cars, 182 of 182 expected pixel hashes matched, no CoreUI error (`docs/research/artifacts/inix-497-coreui27.json`).
- Probe cars the Linux tests read from `docs/research/artifacts`: inix-440 (4), inix-445 (17) and inix-470 (14) recaptured on Xcode 27: every payload byte-equal; the CSI of 10 of 17 (445) and 8 of 14 (470) is wholly equal, the rest differ only in the stack descriptor (TLV 1022).
- The distance fields and normals of the 66 texture layers (texture237, `docs/research/artifacts/inix-497-textures27.json`): actool 25098 writes the same bytes as 24127 for all 66 (sdf and normals) and `make_evidence_237.py` finds the Linux fields equal to them (66 of 66 distance fields and 66 of 66 normals equal).
- vImage taps and summation probes (vimage389): the Mac outputs are filed in `examples/asset-oracle-xcode27/vimage389`; they were not compared bit for bit here.
- Atlas packing (atlas233, atlas383): the sheets and member counts of actool 25098 equal those of 24127 in every probe both captured: 481 of 481 probe cars of the 4.INIX-233 groups, and for the 4.INIX-383 groups 397 of 397 cut probes, 160 of 160 single-bitmap area probes and 60 of 60 oversize probes (`docs/research/artifacts/inix-497-atlas233-27.json`, `inix-497-atlas383-27.json`). The packer needs no change.
- Symbol files (symbols122 and symbols122b, `scripts/assets/compare_symbols_497.py`): `GeneratedAssetSymbols.swift`: 31 of 33 byte-equal, the other two (`names`, `probe2-namespaces`) hold the same lines in another order (the position of an `Icons` namespace; the Xcode 26.0 oracle has the same kind of artefact from the case-folding macOS file system, see inix-122-symbols.md). `GeneratedStringSymbols_*.swift`: 6 of 27 byte-equal; the other 21 differ only by the new `nonisolated` keyword (`private nonisolated let resourceBundle`, `private nonisolated let resourceBundleDescription` and `nonisolated extension LocalizedStringResource`). The stand-in `scripts/swiftbuild/standins/symbols.py` writes the Xcode 26.0 form.
- watchOS slot sets (slot378): keys, layouts and pixel formats equal; the cars are 512 to 832 bytes larger (the watchOS icon payload, as in the first section).

### Tag 1022

Probe catalogues `examples/asset-fixtures` and the 18 `.icon` probes of `scripts/assets/make_oracle_497.py` (scope `icon497`, Xcode 26.0 and 27.0, `scripts/assets/icon497_dump.py`) give the content of the new TLV in every stack descriptor (CSI layouts 1002, 1018, 1019) and Icon Composer group (1020): `u32 N`, then zero bytes up to a length of `8 + 12 * N` (for a group `12 * N + 8` with N = layers). N is the number of layers of the stack or group: tvOS and visionOS stacks N = layer count (2 or 3 in the fixtures); an Icon Composer group N = its layers (g1l1 1, g1l2 2, g1l3 3); the Icon Composer stack (`AppIcon.iconstack`) N = groups + 1 (the fill): 2 for one group, 3 for two, 4 for three. It sits after tag 1021 (before 1004). The bytes after N are zero in every probe, including the ones with opacity, position, blend mode, shadow, translucency, specular and blur settings, so the rest is reserved or unused by these inputs. `watchcar.stack_tail` already writes this form.

### Icon Composer growth

The 18 probes (one to three groups, one to three layers, no glass, opacity, position, blend mode, hidden layer, group opacity, specular and lighting, blur, fills automatic, gradient, system dark, per-appearance fill and image specialisations):

- Every car grows from 224 to 314 KB (Xcode 26.0) to 4.5 to 4.8 MB (Xcode 27): the three flattened 1024 x 1024 ARGB images (light, dark, tinted) are stored with layout 12 and sizes of 843 to 956 KB (light), 918 to 924 KB (dark) and 483 to 486 KB (tinted), where Xcode 26.0 stored 66 KB (light) and 33 KB (dark, GA8) for the fixture. The size depends only a little on the content (g1l1 949 361 / 918 340 / 486 377 bytes; g1l2 951 990 / 920 882 / 485 238; fillauto 842 830 for the light one).
- Car sizes on Xcode 27 (`car.size` of the Mac): g1l1 4 735 016, g1l2 4 744 440, g3l1 4 760 056, fillauto 4 522 840; on Xcode 26.0 g1l1 299 864, g1l2 301 176, g3l1 314 312, fillauto 223 592.
- The cause is in the pixels, not in the container: in the light image of the fixture a row of 1024 pixels has 84 colour changes in Xcode 26.0 and 922 in Xcode 27; neighbouring pixels are 1 to 2 levels apart (a gradient and glass rendering with dither or noise where Xcode 26.0 left flat steps), so the deepmap2 / LZFSE streams no longer compress. The renderer is not available on Linux, so these images cannot be reproduced bit for bit; a Linux writer can match the keys, TLVs, headers, rendition counts and sizes of the structure and has to pick its own pixels (the CoreUI decode check above shows that a valid car of any pixels is accepted).
- Structure: rendition counts equal Xcode 26.0 (18 of 18 probes) except `hidden` (22 renditions on Xcode 26.0, 20 on Xcode 27: the hidden layer is not written) and `fillsysdark` (20, 19). Named gradients: Xcode 27 calls the system-generated gradients `AppIcon_Assets/system-dark` and `AppIcon_Assets/system-light` where Xcode 26.0 wrote `Gradient-1` and `Gradient-2` (fixture with a solid fill: `Gradient-1` becomes `system-dark`; `fillauto`: `Gradient-1`, `Gradient-2` become `system-dark`, `system-light`; `fillsysdark`: both become one `system-dark`); a gradient written in `icon.json` (`fillgrad`) keeps `Gradient-1`. Colours stay `Color-N`.

### Texture sets

- macOS texture sets are byte-equal to Xcode 26.0 in every probe (noisedata, origin, sizes, explicit, multi, pngs, idiommac).
- iOS and visionOS (`noise`, `noisedata`, `lut`, `lutdata`, `probe`, `probedata`): keys and framing equal; the RGBA mip levels differ: noise 28 of 96 renditions (8.5 percent of the colour bytes, at most 2 levels apart); probe and probedata a few bytes, at most 1; noisedata 34 percent of the bytes with differences up to 255; for the data interpretation the unpremultiplied level 0 of `lutdata` differs in 97 920 of 262 144 bytes by one (Xcode 27 rounds, e.g. 128 where Xcode 26.0 wrote 127). ASTC payloads are not compared bit for bit (PSNR 14 to 32 dB as before).
- watchOS texture sets (`explicit`, `multi`, `noise`, `mixed` on `--platform watchos`): Xcode 27 writes the iOS key format with `graphic_class` (0 to 2); 96 renditions for `noise` where Xcode 26.0 wrote 32, 133 912 bytes for `explicit` against 63 080.
- `texturecar.py --self-test` therefore skips the watchOS cases and the iOS and visionOS noise pixel checks in mode 27 (comments there) until a row models them.

### Linux stand-ins in mode 27 with the complete oracle

The fallbacks to the Xcode 26.0 oracle (`oracle_path`, `oracle_glob`) are removed: mode 27 reads only `examples/asset-oracle-xcode27`. With `INIX_ACTOOL_XCODE=27`: `selftest.py` 27 of 27 (the two s378 and s403 tests run); `selftest_atlas.py` 31 of 31 (the colour second-form payload count is 5 in mode 27); `tvcar.py --self-test` ok with sections 5 to 7 enabled (tvos-r239, tvos-p430, tvos-valid byte-equal after the TLV); `visioncar.py --self-test` ok; `parity141.py` as before; `texturecar.py --self-test` ok with the skips above.

### Not done

- `v311-i-opaque2`: its Assets.car came out truncated in the job log (1.6 MB of about 2.9 MB); `assetutil.json` and the log are kept, the car is not (`car.missing`). Rerun the vision311 scope with fewer large probes if the car is needed.
- The Icon Composer pixels, the iOS and visionOS texture mip levels and the watchOS texture key format are not written on Linux (the three items above); the CoreUI decode check does not need them.

## Mode 27 in the Linux writers (4.INIX-513, 2026-10-30)

Row 4.INIX-513 ports the Xcode 27 differences found by 4.INIX-497 into the Linux tools. Everything below is checked against `examples/asset-oracle-xcode27`; `INIX_ACTOOL_XCODE=27` selects the mode.

| Difference (4.INIX-497) | Result in mode 27 |
|---|---|
| string symbol files: `nonisolated` | `symbols.py`: `private nonisolated let resourceBundle`, `... resourceBundleDescription` (both forms) and `nonisolated extension LocalizedStringResource`. 24 of 27 oracle files byte-equal (`selftest122.py` `test_string_files_equal_xcode27`); 3 refused with `unsupported string symbol generation`: `Names2` and `Order` (keys the writer does not model, as in mode 26) and `ÉTable` (see below). |
| watchOS texture key format | `texturecar.py`: watchOS gets the iOS key format with `graphic_class` 0 to 2 and the three classes of renditions (`noise--watchos` 96 renditions, were 32), and its 100 x 75 level in three chunks (25, 25, 25) like the other platforms (`CHUNK_WAYS`). Keys, BOM blocks, headers, TLVs and framing equal for `noise`, `explicit`, `multi` and `mixed` on watchOS. |
| iOS and visionOS texture mip levels, `lutdata` level 0 | The cause is not a changed filter: **actool 25098 no longer premultiplies and unpremultiplies the source on any platform** (`lutdata--iphoneos` level 0 is the identity for every (value, alpha) pair; Xcode 26.0 wrote the lossy round trip, 64 034 of 65 024 pairs equal to the rounded exact division). `Tex.roundtrip` is off in mode 27. With that, **0 of 4.2 million RGBA colour bytes differ** over every car of `t460` and `t471` that the writer compiles (`noise` on iphoneos, ipad, iphone, xros, appletvos, watchos, `noisedata`, `lutdata`, `probe`, `probedata`, `alx`, `opx`, `phx`, `photo`, `chunks`, ...; the two variants `iphoneos13` and `iphoneos26` differ only in the deployment target block). The dyld cache did not have to be read. |
| `hidden` and `fillsysdark` Icon Composer counts | Already covered by `iconcar.py` (4.INIX-503): the 18 probes of scope `icon497` compiled in mode 27 equal actool's renditions (type, name, key, TLVs, payload hash) except the three flattened 1024 px images (4.INIX-509): `hidden` 20 of 20, `fillsysdark` 19 of 19, all single-group probes. Not covered, and the same on Xcode 26.0: icons with two or more layers or groups (`g1l2`, `g1l3`, `g2l1`, `g3l1`): actool packs the layer images into an atlas (`ZZZZPackedAsset-1.0.0-gamut0`, layout 1003 members) that `iconcar` does not write. `fillspec` and `imgspec` stay refused (`*-specializations`). |
| watchOS slot-set cars 512 to 832 bytes larger | Already byte-equal after 4.INIX-498 (icon payload cap) except one bit: actool 25098 gives the 40mm appLauncher (subtype 340) bit 13 in the BITMAPKEYS descriptor mask where 24127 used bit 9 (`SUBTYPE_BIT[340] = 13` in mode 27). **All 11 `s378-*` and `s403-*` cars are now byte-identical** (`selftest.py`), as are the six `parity141` cases. |

### Table names with accents

The Xcode 26.0 oracle file for the table `ÉTable` carries the decomposed name (`E` plus a combining acute): the macOS file system handed Xcode the decomposed form. `symbols.py` refuses a table name that is not stable under NFD (`ÉTable`) instead of guessing what Xcode does with a composed name; `日本` is stable and equals.

### One-letter string keys

4.INIX-122 refused every one-letter key as dropped "for a reason not found". The reason is a collision: in `Names2` Xcode drops `a`, `A` and `x` because the keys `%a` and `%x` give the same symbol (and `e`, `é`, `f` in `Order` survive). One-letter keys are written now, and refused when another key has the same letters once the specifiers are removed. 16 more oracle files (`tables--*`, key `k`) are reproduced in both modes.

### vImage (scope vimage389)

`scripts/assets/compare_vimage_513.py DIR` compares the Mac files with the model of `vtexture._dot`:

- `taps`: the 169 float32 kernel weights equal `vtexture.KERNEL` bit for bit (169 of 169).
- `probe 0` and `probe 4`: the survivor matrix (14 196 pairs of taps) equals the model bit for bit (14 196 of 14 196): four float32 accumulators by kernel column modulo 4, rows in order, one fused multiply-add per tap, `(a0 + a1) + (a2 + a3)`.
- `probe 1, 2, 3, 5, 6, 7` (output columns not 2 modulo 4): the model does not hold (3 573 to 4 305 of 14 196 pairs equal). A lane shift or any lane permutation does not fit either (best 30 percent of a sample), so vImage's vector tail/alignment handling at other phases is not understood. The 66 probe layers of 4.INIX-237 still come out 66 of 66 equal with the model at every phase, because only 7 pixels in all of them are decided by the summation order (2 at phase 0, 2 at 1, 2 at 2, 1 at 3). `selftest_atlas.py` `Vimage513` checks the modelled phases (300 sampled pairs) in CI; the unmodelled phases are a known limit of `_dot`, which a layer with another knife-edge pixel can expose.

### Recapture of `v311-i-opaque2`

The step that printed the cars was cut at about 1.6 MB in the job log (4.INIX-497). `vision311` now prints `i-opaque2` and `i-mixed` in their own steps; see the section below for the result.

Result (run 40772419854, scope `vision311` on Xcode 27, one step per large car): `v311-i-opaque2` came out whole, 2 912 760 bytes (the BOM header says 2 912 760), CoreUI 1010, 15 renditions; it is committed as `examples/asset-oracle-xcode27/v311-i-opaque2/car/Assets.car` and `car.missing` is gone. `i-mixed` is byte-identical to the earlier capture (deterministic). `visioncar.py --self-test` in mode 27 passes with it (the Linux writer's keys, facets, BITMAPKEYS and image renditions equal this car).
