# INIX-206: pointer authentication of the patched ld64.lld against Apple ld

Task: INIX-206 in `TASKS.md`. Date: 2026-10-23. Rescoped by the owner on 2026-10-21: macOS VM and Apple's tools, no device. Linux side: x86-64, LLVM 23.1.3, patched `ld64.lld` (`scripts/lld-arm64e`, INIX-155), Xcode 27.0 SDKs. Mac side: `mac-vm-apple` runner, macOS 26.0 (25A354) on an Apple silicon guest, Xcode 26.0 (17A324), Apple ld 1221.4. Evidence: `docs/research/evidence/inix-206-evidence.json`. Mac log: `docs/research/artifacts/inix-206/mac-vm-results.txt` (workflow run https://github.com/DynacomSolutions/iNIX/actions/runs/39899906770, `codesign-verify-inix-206.yml`).

## 1. Method

- `scripts/lld-arm64e/pac.m` and `pac.swift` are compiled once per platform to arm64e objects on Linux (`pac_build.py`): macOS, iOS, iOS simulator (no Swift for the simulator: swiftc 6.4.1 cannot load a standard library for the arm64e simulator triple, because the iOS 27 simulator SDK ships no arm64e swiftinterface).
- Each object is linked as an executable and as a dylib by the patched ld64.lld (Linux) and by Apple ld on the Mac, with the same arguments. Only the linker differs. Apple ld runs against the Xcode 26.0 SDK and lld against the Xcode 27.0 SDK, so the `sdk` field of `LC_BUILD_VERSION` differs (26.0 against 27.0).
- The Objective-C fixture holds: IA function pointers with diversity 0, constant diversity 0x1234 and address diversity 0x4321; DA and DB data pointers (0x55 constant, 0x66 with address diversity); two auth binds to `strlen` (one with address diversity 0x77); `__cfstring` isa words; an Objective-C class. The Swift fixture holds a class vtable, a protocol witness table, a closure and an `NSObject` subclass.
- `scripts/lld-arm64e/pac_compare.py` decodes `DYLD_CHAINED_PTR_ARM64E_USERLAND24` chains (kind, key, diversity, address diversity, target) and compares two images without layout (addresses, import order). It is checked against Apple's own `dyld_info -fixups`: all 20 images (10 lld, 10 Apple) give the same fixup count and the same set of (key, diversity, address diversity) for signed fixups (`crosscheck.txt`).

## 2. Result: the signed fixups are equal

`compare-auth.txt`, signed fixups only:

| Fixture | Signed fixups lld against Apple ld |
|---|---|
| Objective-C, all 6 images (macOS, iOS, iOS simulator; exe and dylib) | identical: kind, key, diversity, address diversity and target section of every auth bind and auth rebase |
| Swift, all 4 images (macOS, iOS; exe and dylib) | identical apart from 2 IA-signed IMP words, see below |

Identical items, read from the Apple tools (`dyld_info -fixups`, `otool -s`):

- `__cfstring` isa: auth bind to `___CFConstantStringClassReference`, DA key, diversity 0x6ae1, address diversity 1.
- `__auth_got`: auth binds, IA key, diversity 0, address diversity 1, same raw words (`c0090000` high word); only the import ordinals differ (import order).
- `__auth_stubs` exists in both.
- `__auth_ptr` (Swift images): words such as `000011a0 8008489b`, IA key, same diversities (0x489b, 0xd983, 0x5fbb); the chain `next` bits differ with layout.
- Class metadata: DA key with address diversity 1 and diversities 0x6ae1, 0xb5ab, 0x61f8, 0xc310 (class, metaclass, `ro`, method list) equal.
- The IA/DA/DB fixtures with constant and address diversity equal (0x1234, 0x4321, 0x55, 0x66, 0x77).
- Apple's `dyld_info -validate_only` accepts all ten lld images (rc 0); `codesign` signs and verifies the lld executables ad hoc.

Differences, all outside pointer authentication except two:

1. `LC_BUILD_VERSION` sdk 27.0 against 26.0, `LC_SOURCE_VERSION` (Apple only), `ld` tool version, UUID, library current versions: expected.
2. **ptrauth ABI version of macOS executables.** Apple ld writes cpusubtype `0x81000002` (`otool` `E USR01`, `dyld_info` `arm64e.v1`) for the macOS executables, and `0x80000002` (`USR00`) for iOS executables, simulator executables and all dylibs. The patched lld always writes `0x80000002`. Objects from clang 23.1.3 and from Apple clang are both `USR00`, so Apple ld chooses the version at link time.
3. Swift images only: lld keeps the old-style Objective-C method list of the `NSObject` subclass in `__objc_data`, with 2 IA-signed IMP words (address diversity 1), where Apple ld rewrites it to the relative list in `__TEXT,__objc_methlist`, which has no signed words.
4. Section layout, not pointer authentication: Apple ld splits `__cstring` into `__objc_classname` and `__objc_methtype` and drops `__objc_classrefs`; lld keeps them merged (`compare-all.txt`).

## 3. What runs where

All results are in the log. Host: `boot-args` empty, `hw.cpusubtype` 2 (arm64e), SIP disabled.

| Run | Result |
|---|---|
| Apple clang `-arch arm64e` plus Apple ld, macOS executable | runs, `pac two 29` (every signed call authenticates: the sum 29 needs all of them) |
| Same, `arch -arm64e` and `arch -arm64` | runs |
| Apple-linked `pac-macos.exe` (lld objects) | runs, `pac two 29` |
| lld-linked `pac-macos.exe` (cpusubtype `0x80000002`) | killed, rc 137 (`Killed: 9`), also under `arch -arm64e` |
| lld-linked `pac-macos.exe` with the header word set to `0x81000002`, re-signed | runs, `pac two 29` |
| Apple-linked `pac-macos.exe` with the header word set back to `0x80000002`, re-signed | killed, rc 137 |
| Swift fixture, Apple-linked or lld-linked, macOS | bus error, rc 138 with both linkers (also at version 1) |
| plain arm64 executable, `arch -arm64e` | `Bad CPU type in executable` |
| plain arm64 simulator executable, `simctl spawn` | runs |
| any arm64e simulator executable (lld-linked, Apple-linked, plain Apple-linked), `simctl spawn` | `Process spawn via launchd failed ... Invalid or missing Program/ProgramArguments`, rc 111 |
| iOS and iOS simulator executables on macOS | not runnable (wrong platform) |

Reading:

- arm64e processes run on the Apple silicon macOS 26.0 VM without any boot-arg (`-arm64e_preview_abi` was not needed and `boot-args` is empty), but only with ABI version 1 in the header. The kill of the version 0 image and the run after the header change, in both directions, show that the cause is the header word. The kernel message was not captured: `log show` on the kill returned nothing relevant.
- With version 1 in the header, an lld-linked Objective-C image authenticates every pointer in the fixture at run time on real (virtualised) Apple silicon: IA calls with zero, constant and address diversity, DA and DB data pointers, auth binds into libSystem, and the signed cfstring isa through `NSLog`. That is the run-time proof the row asked for, for macOS. It is a VM, not a device.
- The simulator runs plain arm64 and cannot spawn arm64e at all, so there is no simulator step for pointer authentication.
- The Swift crash is not the linker (Apple ld crashes the same way). The probable origin is the Swift 6.4.1 Linux compiler's arm64e output against the macOS 26.0 runtime; it was not diagnosed (7.INIX-429).

## 4. Gaps

- No device. Owner 2026-10-21.
- iOS, tvOS, watchOS and visionOS images were compared statically only. Only macOS executables run.
- The version 1 header was set by editing the cpusubtype word of the linked image; the patched lld does not write it (7.INIX-429).
- The Apple side is Xcode 26.0 and the SDK 26.0; lld used the 27.0 SDK. Apple ld 27 was not available (7.INIX-419).
- Swift run time and the relative method list rewrite are not matched (7.INIX-429).
- The decoder handles `pointer_format` 12 only; arm64e.x1 uses the same format (7.INIX-235), but no x1 image was compared here.

## 5. Reproduce

```
eval "$(scripts/lld-arm64e/provision.sh WORK DOWNLOADS)"
python3 -I scripts/lld-arm64e/pac_build.py --downloads DOWNLOADS --lld "$INIX_LLD_ARM64E" --out WORK/out
gh workflow run codesign-verify-inix-206.yml --ref BRANCH -f ref=BRANCH   # needs objs/ and lld/ under docs/research/artifacts/inix-206
python3 -I scripts/lld-arm64e/pac_compare.py compare docs/research/artifacts/inix-206/lld docs/research/artifacts/inix-206/apple --auth
python3 -I scripts/lld-arm64e/pac_compare.py --self-test     # runner cell lld-arm64e-pac-compare-selftest
```
