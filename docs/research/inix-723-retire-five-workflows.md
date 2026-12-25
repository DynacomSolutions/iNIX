# INIX-723: five retained Mac workflows, cell by cell against Linux

Row 10.INIX-723 asked to delete five workflows of `RETAINED` in `scripts/ci/no_mac_runners.py` once every cell they check on the Mac has a
Linux (dxrun) lane that gives the same answer: `codesign-verify-inix-206.yml`, `codesign-verify-inix-448.yml`, `codesign-verify-inix-267.yml`,
`gatekeeper.yml` and `xctest-oracle.yml`. The rule: a workflow goes only when all of its cells are EQ. A known emulator artefact counts as
EQ only if a Linux lane already asserts that mapping. A cell that is DIFF, GAP or REFUSED keeps the workflow, and a new board row names the cell.

Result: **one deleted, four kept.**

| Workflow | Verdict | Why |
| --- | --- | --- |
| `codesign-verify-inix-448.yml` | **deleted** | every call of the job EQ under dxrun (`pac723.py`, section 1) |
| `codesign-verify-inix-206.yml` | kept, 10.INIX-724 | Apple ld link, `objdump`, `arch`, the ptrauth ABI-version kill, simulator runs, Apple clang builds, lldb on the crashing images |
| `codesign-verify-inix-267.yml` | kept, 10.INIX-725 | watchOS WatchLab launch, visionOS launch, the companion pair |
| `gatekeeper.yml` | deleted, 10.INIX-736 | none: every cell EQ (726 to 734) or dropped with the Mac (section 4) |
| `xctest-oracle.yml` | kept, 10.INIX-727 | tvOS/watchOS/iOS XCUITest and the VoiceOver UI test; it is also the Mac oracle carrier of other rows |

## 1. `codesign-verify-inix-448.yml`: every call EQ

The job (`scripts/signing/vm_arm64e_swift.sh`) does the following, per Linux-built arm64e Swift object `docs/research/artifacts/inix-448/objs/fixed-*.o` (nine):

1. `xcrun ld -arch arm64e ...` (Apple ld).
2. `xcrun dyld_info -fixups` of the output.
3. `codesign -s - -f`, then the image runs.
4. `codesign -s - -f` on the lld-linked image of the same object, then that image runs.

Then it prints the crash reports of those images. Last, Apple `swiftc` builds the four `scripts/lld-arm64e/swfix/*.swift` sources as a control and runs them.

**Mac oracle.** Run 42797223520 (`runner=xcode27`, Xcode 27.0 27A266a, macOS 26.5), taken for this row. The normalised transcript is
`artifacts/inix-723/mac-448-x27.txt`. Every call exits 0, and the crash-report section is empty (no image crashed).

**Linux.** `pac723.py run` makes every one of those calls under dxrun. It uses the extract-only, PAC-kept shared cache (`DXRUN_NOPATCH` through the dxtrap plugin, 10.INIX-686). It runs the arm64 tools with their PAC keys off through the pinned qemu (10.INIX-703). Each tool is Apple's own binary from the Xcode 27 tart image: `ld`, `dyld_info`, `/usr/bin/codesign` (arm64e), and `swiftc` with `swift-driver` and `swift-frontend`. The transcript is in the Mac job's format: `artifacts/inix-723/dx-448.txt`.

**Compare.** `pac723.py compare` checks each call in order: the command (after normalisation), its exit code, and every output line.
The only masks are the job's mktemp directory (`$TMP`), the runner's checkout prefix and the Xcode path (`$XCODE.app`).

| Part | Calls | Verdict |
| --- | --- | --- |
| Apple ld link (exit code, no output) | 9 | EQ |
| `dyld_info -fixups` of the Apple-linked images (every fixup line, `[arm64e.v1]` header) | 9 | EQ |
| `codesign -s - -f`, Apple-linked and lld-linked | 18 | EQ |
| run, Apple-linked and lld-linked (stdout and rc) | 18 | EQ |
| crash reports (none on either side) | section | EQ |
| Apple swiftc control build | 4 | EQ |
| run of the swiftc controls | 4 | EQ |

`compare` result: **62 calls EQ, 0 DIFF**. The crash-report section is compared too. The Mac lists `.ips` files there. dxrun writes none, but
`run` puts dxrun's own fault reports in that section. A crash on either side therefore shows as a difference.

What the root needed for swiftc. The first try with the root of 10.INIX-703 failed: `swiftc` is a link to `swift-frontend`, and the closure kept only the target. That started the legacy driver, and without the toolchain's clang resource headers the SDK's `_c_standard_library_obsolete` module rejected the search path. `root/data.txt` now adds the following Xcode files from the tart image (approved source):

- `swiftc` (the link)
- `swift-driver`
- `lib/swift/host/lib_InternalSwiftScan.dylib`
- `lib/clang` and the link `lib/swift/clang`
- `lib/swift/macosx` (its prebuilt modules are what the Mac's swiftc uses)

With those, the build is silent as on the Mac, and takes 36 s per source under qemu. `sysvol.py closure` now accepts a link to a directory: it makes the link and leaves the files to a `tree` line.

The mapping of a PAC failure (rc 132 or 138 on Linux against 138/139 on the Mac) is not needed here: no 448 image fails on the Mac.

Offline CI cells (`scripts/runner/manifest.json`): `darwinuser-pac723-selftest` and `darwinuser-pac723-compare`. They check the committed transcripts and the checker against broken copies. The live lane is run by hand (section 6), as for 686 to 705.

## 2. `codesign-verify-inix-206.yml`: kept (10.INIX-724)

**Update (10.INIX-724):** every cell below now has a Linux lane, and the workflow is deleted: `docs/research/inix-724-retire-206.md`.

`scripts/signing/vm_arm64e_pac.sh`, cell by cell:

| Mac cell | Linux lane | Verdict |
| --- | --- | --- |
| run of the 19 arm64e images (206/429/448 fixtures) | 686 `pac676.py compare nopatch` (19/19, rc 132 mapped to 138/139 explicitly); 701 `compare exact` (18/19 rc 138, `swb-s5_closure` 138 vs 139 asserted as the FPACCOMBINE case) | EQ (mapping asserted) |
| `codesign -dv`, `-s - -f`, `--verify` (30 calls) | 701 `pac701.py compare-tools` | EQ |
| `lipo`, `otool`, `vtool`, `dyld_info` on 20 images (220 calls) | 703 `pac703.py compare-tools` | EQ |
| `objdump --macho --chained-fixups` | none: Xcode's `llvm-objdump` is not in the root (703) | GAP |
| Apple ld link of the 206 objects, of the native `pac-native.o`, and of the 429 ABI and Swift-bisect objects | none (703 compares the Mac-linked images, not a dxrun link) | GAP |
| Apple clang builds (`pac.m`, `plain.c` arm64e/arm64), Apple swiftc control `s1_print` | none | GAP |
| `arch -arm64e IMAGE`, `arch -arm64 IMAGE` | none | GAP |
| ptrauth ABI-version rule: images with cpusubtype 0x80/0x81/... killed by XNU (rc 137) | dxrun does not apply the rule (676, section 2) | DIFF |
| the arm64e images in the iOS simulator | none | GAP |
| lldb on the crashing images (`run`, `bt 12`, `register read`, `disassemble -p -c 8`, `image list`) | 705/709 cover lldb on this repo's own program only | GAP; `disassemble` at a pc in Apple code is outside the black-box rule and needs an owner decision (drop the call from the Mac job or refuse it for good) |
| crash reports | 701 selftest reads the Mac reports for the mapping only | GAP |
| host probes (`nvram boot-args`, `sysctl`, `csrutil status`, `sudo -n true`) | not comparable: properties of the Mac VM | REFUSED (decide at 682) |

The 448 lane above shows that Apple ld runs under dxrun, so the link GAPs are the cheapest to close.

## 3. `codesign-verify-inix-267.yml`: kept (10.INIX-725)

`scripts/install/sim_watchvision.py` and `scripts/install/sim_pair.py`:

| Mac cell | Linux lane | Verdict |
| --- | --- | --- |
| watchOS-only WatchLab: codesign verify, install, listapps, container, uninstall | 674 (`wv674`), 690 | EQ |
| watchOS WatchLab `simctl launch`, alive after 3 s, terminate | refused under dxrun: no LaunchServices record (694), MobileInstallationHelperService needs the real launchd (706, blocked) | REFUSED |
| visionOS VisionLab: install, uninstall, spawn | 674 | EQ |
| visionOS launch, alive, terminate (and the stock Preferences control) | no oracle: the Mac VM's SurfBoard crashes (691, 485) | GAP |
| companion pair: pairing steps | 675: 61 EQ, 4 refused (`pair_activate` with the phone booted; WatchLab launch on the pair) | REFUSED (4 steps) |
| install-side log lines (`log show` of installd/amfid) | none | GAP |

## 4. `gatekeeper.yml`: deleted (10.INIX-736)

`scripts/gatekeeper/vm_check.sh`, `rosetta.sh`, `enforce.sh`. The live lanes are `live693.py`, `live697.py` and `live698.py` (693, 697, 698 and 707): 18 EQ, 1 refused over the 19 `vm_check.sh` steps.

| Mac cell | Verdict |
| --- | --- |
| codesign, spctl assess (app, notarised, ad hoc), quarantine xattr, stapler staple/validate (apps and dmg, live CloudKit look-up), hdiutil verify, `arch` "Bad CPU type" | EQ (18) |
| `hdiutil attach`, the mounted volume, `hdiutil detach` | EQ since 10.INIX-726 (`attach726.py`, `live726.py compare`: 6 of 6) |
| the launch of the notarised app from the mounted dmg | EQ since 10.INIX-729 (`live726.py launch`, `mac688.py jobs catalyst-trustd`: ALIVE after 5 s, 143 after SIGTERM, as on the Mac; 4 of 4) |
| `enforce.sh`: `spctl --status`, `sudo spctl --global-enable` | EQ since 10.INIX-726 and 10.INIX-728 |
| first launch: `open`, translocation (`SecTranslocateURLShouldRunTranslocated`), `lsappinfo` | 10.INIX-730: decision EQ; secure directory EQ (10.INIX-734); `open` launch, `lsappinfo` proposed Mac-only for 10.INIX-682 |
| `log show syspolicyd` | EQ since 10.INIX-731 (`live731.py`: 2 of 2 shared line classes); its exec-time scan and Sandbox report lines are Mac-only |
| the first-launch prompt *answered* (a GUI click) | Mac-only (no window server; a person's answer) |
| `rosetta.sh`: the x86_64 slice under `arch -x86_64` and `open --arch x86_64` | Mac-only (tests Apple's translator; no-Rosetta answers EQ since 693) |
| `enforce.sh`: user, console user, sudo, MDM, Managed Preferences | Mac-only (facts of the runner VM) |

After 10.INIX-729 (2026-11-10), `gatekeeper.yml` stays RETAINED for 730 and 10.INIX-733 (spctl --assess rejects the notarised app in the 726 job set; the 697/698 lanes accept it). Every other cell is EQ or Mac-only. After 10.INIX-733 (2026-11-10), the spctl cell is EQ offline and online (`inix-733-gatekeeper-assess-dmg-app.md`), so only 730 keeps it RETAINED.

After 10.INIX-734 (2026-11-11) every cell is EQ on Linux or Mac-only. The Mac runners are retired fully (coordinator call, dropped row
10.INIX-735), so 10.INIX-736 deleted `gatekeeper.yml` and its RETAINED entry. The Linux lanes are the offline cells `gatekeeper-726-*`,
`gatekeeper-729-launch-*`, `gatekeeper-730-*` (which also carry 734's secure directory step), `gatekeeper-731-*` and `gatekeeper-733-*`
in `scripts/runner/manifest.json`, run by `ci.yml`.

**Dropped with the Mac:**

- Rosetta translation (`rosetta.sh`): it tests Apple's translator, not iNIX's output; dxrun runs arm64 code only and the no-Rosetta answers are EQ (726 section 5).
- The answered first-launch prompt: a person's click in CoreServicesUIAgent's dialog; Linux has no window server (726).
- `enforce.sh`'s VM facts (user, console user, sudo, MDM, Managed Preferences): facts of the runner VM, with no product output to match (726 section 6).
- `log show`'s exec-time scan and Sandbox report lines: they need the kernel's AppleSystemPolicy exec hook (private interface) and a MACF sandbox, which dxrun does not have (731).
- The `open -n -a` launch with the translocated run: runningboardd submits the app to launchd as a job, and launchd's reply cannot be observed (dtrace refused under SIP, launchd not open source) (730); the translocation decision and secure directory are EQ (730, 734).
- `lsappinfo` of the app started by `open`: it depends on the `open` launch (730).

## 5. `xctest-oracle.yml`: kept (10.INIX-727)

The workflow runs whichever script its `script` input names.

| Mac script | Cell | Linux lane | Verdict |
| --- | --- | --- | --- |
| `oracle_run.sh` | macOS `xctest` on UnitTests, SwiftTests, UITests | 678 `mac678.py compare` | EQ |
| `oracle_run.sh` | iOS simulator `simctl spawn xctest` | 597 | EQ |
| `oracle_run.sh`, `runner_oracle.sh`, `runner_reference.sh`, `oracle27*.sh` | iOS XCUITest through a Linux-assembled runner (`xcodebuild test-without-building`) | none | GAP |
| `oracle27*.sh`, `oracle490*.sh`, `oracle500*.sh`, `oracle506*.sh` | VoiceOver UI test (XCUIVoiceOverService) on iOS 27 | none | GAP |
| `oracle524.sh` | tvOS/watchOS hostless and hosted XCTest and Swift Testing | 673, 674 | EQ |
| `oracle539.sh` | tvOS/watchOS LaunchUITests and UITests | refused: no FrontBoard scene on tvOS (699), watch launch refused (694/706) | REFUSED |
| `scripts/catalyst-lab/vm_check.sh` | Catalyst launch, alive | 713 (#851) under `DXRUN_TASKTOKENS=1` | EQ |
| `vm_check.sh` | the foreground/UI part | blocked on the Mac too (10.INIX-507) | GAP |

`xctest-oracle.yml` is also the Mac side of many Linux rows: its `script` input runs, among others, `scripts/darwinuser/oracle*.sh` (699, 713), `scripts/metal-wine/*.sh`, `scripts/catalyst-lab/vm_*.sh` and `scripts/ext-run/oracle.sh`. Deleting it would remove the Mac oracle that open rows still dispatch, and the 448 oracle (`scripts/signing/oracle448.sh`) now runs through it too. It goes at 10.INIX-682, when no row needs a Mac oracle.

## 6. Reproduce

On <ci-node> (x86_64), with 703's root hard-linked and the layer cache of 701:

```sh
W=/var/tmp/inix-723; T=<data-dir>/toolchains/qemu-11.1.3-inix
sh scripts/darwinuser/build.sh $W/bin/dxrun && sh scripts/darwinuser/dxtrap/build.sh $W/bin/dxtrap.so
cp -al /var/tmp/inix-703/troot $W/troot; cp -al /var/tmp/inix-701/layers $W/layers
export INIX_PYDEPS=/var/tmp/inix-643/pydeps INIX_LIBLZFSE=/var/tmp/inix-643/lib/liblzfse.so INIX_LAYER_CACHE=$W/layers
tail -6 scripts/darwinuser/root/data.txt | sed "s#\$ROOT#$W/troot#g" | SYSVOL_NAME=Data python3 -I scripts/darwinuser/sysvol.py many
gh run view 42797223520 --log > $W/mac.log && python3 -I scripts/darwinuser/pac723.py extract $W/mac.log $W/mac-448-x27.txt
DXRUN=$W/bin/dxrun DXTRAP=$W/bin/dxtrap.so DXROOT=$W/troot QEMU=$T/bin/qemu-aarch64 python3 -I scripts/darwinuser/pac723.py run $W/out
python3 -I scripts/darwinuser/pac723.py compare $W/out/dx-448.txt $W/mac-448-x27.txt
```

The 448 workflow is gone. While the Mac runners are up, a fresh Mac oracle is `gh workflow run xctest-oracle.yml -f ref=<branch> -f script=scripts/signing/oracle448.sh -f runner=xcode27` (same markers, so `pac723.py extract` reads it).

## Safety

No Apple binary was disassembled, decompiled or byte-patched. Apple's tools ran unchanged under dxrun on an extract-only cache, and only their outputs were read. The added root files come from the public Xcode 27 tart image (pin `xcode-27-cirrus`), as for 703 and 709.
