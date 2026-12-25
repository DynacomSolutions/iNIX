# INIX-429: ptrauth ABI version of macOS executables, and the Swift arm64e crash

Task: INIX-429 in `TASKS.md`, follow-up of INIX-206. Date: 2026-10-23. Mac side: `mac-vm-apple`, macOS 26.0 (25A354), Xcode 26.0, Apple ld 1221.4. Linux side: patched `ld64.lld` (`scripts/lld-arm64e`), LLVM 23.1.3, Swift 6.4.1. Evidence: `docs/research/evidence/inix-429-evidence.json`. Mac log: `docs/research/artifacts/inix-429/mac-vm-results.txt` (workflow `codesign-verify-inix-206.yml`, runs 39909578413, 39912310567 and 39913596693; the log joins the ABI and unpatched-run sections of 39913596693 with the Swift sections of 39912310567).

## 1. The rule, from Apple ld

`abi_build.py` links one object per platform with Apple ld and with lld (same arguments). `otool -hv` of the Apple output:

| Output | Apple ld 1221.4 | lld before | lld now |
|---|---|---|---|
| macOS executable, minimum OS 11, 14, 26 | USR01 | USR00 | USR01 |
| Mac Catalyst executable | USR01 | USR00 | USR01 (not re-run on the Mac) |
| macOS bundle, macOS dylib | USR00 | USR00 | USR00 |
| iOS, tvOS, xrOS executable (iOS simulator: INIX-206) | USR00 | USR00 | USR00 |
| macOS kext (`-kext`) | KER00 (arm64e.kernel) | not supported | not supported |

So version 1 is chosen by file type (executable) and platform (macOS family), not by minimum OS. The patch writes version 1 for arm64e (not `arm64e.x1`) `MH_EXECUTE` on macOS and Mac Catalyst. x1 is left alone: no Apple x1 macOS executable was compared. `-preload` and kexts are not implemented in lld. The Catalyst case was set after the last Mac run showed Apple writing USR01; the lld header word for it is checked by the lit test only.

Run time: the lld-linked `pac-macos.exe` with the header as written by the linker (USR01) runs and prints `pac two 29`, with no header patching. The lld macOS 14 executable runs too.

The run found a second bug. At minimum OS 11 lld wrote old bind opcodes (it defaults to chained fixups from macOS 13), and dyld aborted with `bad bind opcode 0x00`. The patch now always uses chained fixups for arm64e, as Apple ld does; the lit test covers it.

Tests: `lld/test/MachO/arm64e-ptrauth-version.s` (new, in `lld-arm64e.patch`) and `arm64e-x1.s` (macOS executable now PAC01). `python3 -I scripts/lld-arm64e/lit.py ...`: 12 of 12 pass. The CI cell `lld-arm64e toolchain cells` rebuilds the linker from the patch and runs them.

## 2. Swift 6.4.1 arm64e executables crash

Six small fixtures (`scripts/lld-arm64e/swbisect`), objects from the Linux swiftc 6.4.1, each linked by Apple ld and by lld, plus Apple's swiftc 6.2 build of the same source as control:

| Fixture | Linux swiftc, either linker | Apple swiftc |
|---|---|---|
| print only; protocol witness table | runs | runs |
| final class; class with vtable; Foundation `NSObject` subclass | bus error, rc 138 | runs |
| closure with a capture | segmentation fault, rc 139 | runs |

Results are identical under both linkers, so it is not a linker bug. The crash reports of the three class fixtures show `EXC_BAD_ACCESS`, `EXC_ARM_PAC_FAIL`, in `libobjc readClass` during `map_images`, before `main`. Relocations of the class metadata (`__DATA,__data`) differ: Apple's compiler emits AUTH relocations for the metaclass pointers, `_OBJC_CLASS_$__TtCs12_SwiftObject`, the `ro` data and the class pointers (`_$s4main1ACMm`), where the Linux compiler emits UNSIGND for them. libobjc authenticates them, so the load fails. Extra `-Xcc -fptrauth-objc-*` flags did not change the object.

Cause: the Linux-hosted swift.org toolchain does not sign Objective-C class metadata for the Apple arm64e triple. It is not in our linker. The closure crash (a jump to an unauthenticated pointer at `dyld start`) is not isolated. Because the toolchain is the pinned upstream release, nothing is changed here; the follow-up is INIX-448 (compare `-Xfrontend` ptrauth options, test the next swift.org snapshot, and isolate the closure case).

## 3. Method lists and sections: not matched

Apple ld rewrites old Objective-C method lists to `__TEXT,__objc_methlist` and splits `__objc_classname` and `__objc_methtype`; lld keeps the old lists with IA-signed IMP words and a merged `__cstring`. Not implemented, because acceptance does not need it: `dyld_info -validate_only` accepts all lld images, the signed fixups of the Objective-C fixture are identical to Apple's, and the lld Objective-C executable runs and authenticates every pointer. The layout difference only matters for byte equality with Apple's output, which is not a goal.

## 4. Gaps

- Device: none, a VM only (owner 2026-10-21).
- Mac Catalyst: the lld output was not run on the Mac after the rule was extended.
- x1 macOS executables, kexts and `-preload` were not compared or implemented.
- The Swift cause is a diagnosis from relocations and crash reports, not a fix; the closure crash is open.

## 5. Reproduce

```
eval "$(scripts/lld-arm64e/provision.sh WORK DOWNLOADS)"
python3 -I scripts/lld-arm64e/abi_build.py --downloads DOWNLOADS --lld "$INIX_LLD_ARM64E" --out WORK/abi   # then copy lld/, objs/, variants.json into docs/research/artifacts/inix-429
gh workflow run codesign-verify-inix-206.yml --ref BRANCH -f ref=BRANCH
python3 -I scripts/lld-arm64e/make_evidence_429.py --downloads DOWNLOADS --lld "$INIX_LLD_ARM64E" --out docs/research/evidence/inix-429-evidence.json
```
