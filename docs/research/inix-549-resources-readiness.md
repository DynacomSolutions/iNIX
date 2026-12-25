# 4.INIX-549: the `resources` stage in the capability matrix, per platform

Date 2026-10-30. Input: `scripts/capability-matrix/stages.json`, cell `resources` marked partial on six platforms by the INIX-060 readiness check (#557). Result: all six stay partial, with the limits rewritten to what was measured and every gap tied to an open row or a named proposal. No cell could honestly move to demonstrated: the matrix rule is "ran on Linux, checks committed, Apple tool accepted where one judges", and each platform still has a named byte or shape gap.

New measurement: `scripts/assets/bytes549.py [--xcode 26|27]` (needs `$INIX_VIRAPTOR_ACTOOL`) builds the assets that the viraptor-based path of the actool stand-in writes and compares them with the matching renditions of the whole-catalogue oracle car (`ios-whole-legacy`, `macos-whole`). Output: `docs/research/artifacts/inix-549-bytes-xcode27.json`, `...-xcode26.json`. Whole-car numbers come from `bytes498.py --xcode 27` (reproduced here: 6 of 9 cars, 127 of 136 renditions; the JSON is `docs/research/artifacts/inix-502-bytes-xcode27.json`).

| | iOS | macOS |
|---|---|---|
| assets built | 11 (images, colours, legacy icon) | 3 (image, colour, accent colour) |
| renditions with the oracle's facet and key | 24 of 33 | 5 of 5 |
| CSI blob byte-equal | 9 of 24 | 3 of 5 |
| Xcode 26 and Xcode 27 mode | identical result | identical result |

Finding: the "33 of 33" of 4.INIX-018 (rendition keys, layout, pixel format) never meant payload bytes. The iOS and macOS image, colour and legacy-icon renditions differ from actool in the CSI header and TLV bytes (e.g. Colour-Gray 260 against 244 bytes). Only the watchOS, visionOS and tvOS writers (`watchcar.py`, `visioncar.py`, `tvcar.py`) are byte-equal to actool.

## Per platform

| Platform | Before | After | What is left | Owner |
|---|---|---|---|---|
| iOS | partial; Icon Composer glass, Xcode 27 whole cars 6 of 9, storyboards | partial; the false "whole cars 6 of 9" (watchOS only) is gone; added: iOS image, colour and icon blobs 9 of 24 byte-equal, no iOS whole car byte-equal, no Xcode 27 iOS car compared | Icon Composer glass (shaders, colour table); a Linux CSI writer for iOS images, colours and legacy icon; ibtool 333 of 335 (SizeClasses NSSet order, Window frames) | 11.INIX-560 (the CSI writer; glass follow-up 11.INIX-542) |
| iPadOS | same_as iOS | unchanged | same SDK, binary and car | as iOS |
| tvOS | partial, 473 of 475 renditions, "writer 19 of 26" | partial; same numbers, now cites #521 and the whole-car state: tvos-whole differs (BITMAPKEYS order unknown) | 2 renditions (v149-two noisy band); the whole car | 7.INIX-493 and 4.INIX-504, both in progress |
| macOS | partial, no owner | partial; owner 11.INIX-522 (non-ASCII names, 1366+ SQL keys); address-ordered `.omo` subentities (#527) added; actool findings: no app icon, Image-Mac 3 of 5 blobs, MacLab has no Assets.car | non-ASCII and large Core Data models; macOS Assets.car writer | 11.INIX-560 (macOS Assets.car writer); Core Data leftovers 11.INIX-536 and 11.INIX-541 (#550, #552) |
| watchOS | partial, no owner | partial; all six oracle whole cars byte-equal in both Xcode modes (#503) now cited; the slot refusal is Apple's own behaviour (negative result 4.INIX-379), so it is no longer counted as a gap | texture sets 50 of 60 probe cars byte-equal; the lab uses none | 11.INIX-545 (native TextureConverter, in progress) |
| visionOS | partial, owner 4.INIX-504 | partial; unchanged owner; `.reality` stays a negative result (7.INIX-249) and the USDZ packer is the route | v149-two and v149-lab: one 1008 texture rendition 147 bytes off | 4.INIX-504 in progress |

## New row 11.INIX-560 (added to TASKS.md by the coordinator's exception)

**Linux CSI writer for iOS and macOS image, colour and icon renditions.** Replace the viraptor path of `scripts/swiftbuild/standins/actool.py` for iOS and macOS image sets, colour sets, the legacy iOS icon and the macOS app icon with a writer built on `watchcar.py`/`car.py`, byte-equal to `examples/asset-oracle*/ios-whole-legacy`, `macos-whole`, `ios--*`, `macos--*` (CSI header and TLV differences first; `bytes549.py` is the measure). Linux only; oracle runs exist for both Xcode modes. Closes the iOS and macOS gaps together and removes the viraptor binary from the resource path.


Update 2026-10-30: 11.INIX-522, 527 and 528 are done on main, so the owners moved: iOS, iPadOS and macOS to 11.INIX-560, watchOS to 11.INIX-545; tvOS (7.INIX-493) and visionOS (4.INIX-504) keep theirs.
