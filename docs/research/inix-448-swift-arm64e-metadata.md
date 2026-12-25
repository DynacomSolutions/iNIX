# INIX-448: Linux Swift arm64e executables crash (unsigned Objective-C class metadata)

Task: INIX-448 in `TASKS.md`, follow-up of INIX-429. Date: 2026-10-25. Mac side: `mac-vm-apple`, macOS 26.0, Xcode 26.0. Linux side: swift-6.4.1-RELEASE-ubuntu24.04, Xcode 27 macOS SDK, patched ld64.lld (`scripts/lld-arm64e`). Mac logs: see section 5.

## 1. Causes (two, both in the swift.org Linux compiler, neither in the linker)

1. Objective-C class metadata is not signed. `swift-frontend` 6.4.1 and the 2026-10-17 main snapshot (6.5-dev) both emit plain `ptr`/`ptrtoint` operands for the class and metaclass `isa`, `superclass`, the class_ro word and the ro `baseMethods` pointer. IRGen does not use the Clang `ptrauth_objc_*` features that are compiled into the same binary, and `-Xcc -fptrauth-objc-isa|class-ro|interface-sel` changes nothing. Apple's swiftc emits key DA, address-diversified, discriminators 0x6AE1 (isa), 0xB5AB (superclass), 0x61F8 (ro word), 0xC310 (baseMethods). libobjc `readClass` authenticates them: PAC fault before `main` (rc 138). The next snapshot does not help (same IR, checked on `swift-DEVELOPMENT-SNAPSHOT-2026-10-17-a`; the release/6.4.x snapshot was not tried because the main one is newer in IRGen).
2. The closure crash (rc 139), isolated: a signed constant used by code (the closure function pointer stored into a global) is a `GOT_LOAD` of a `l_<fn>$auth_ptr$ia$<disc>` slot in `__auth_ptr`. Apple ld and lld both relax the load of a locally defined symbol to `add x9, x9, #0x48`, so the program calls the address of the slot (pc `0x...4048` with PAC bits, the `__auth_ptr` slot of the lld image). Apple's swiftc signs inline (`adrp`, `add`, `mov x17, #0x489b`, `pacia x16, x17`). The crash is therefore also identical under both linkers.

## 2. Fix

`scripts/lld-arm64e/swift_ptrauth_ir.py` (wrapper around the Linux swiftc): `swiftc -emit-ir`, textual rewrite, `clang -x ir -c`. The rewrite (a) replaces every `llvm.ptrauth` global by a `ptrauth` constant, so LLVM signs inline and data words become `ARM64_RELOC_AUTHENTICATED_POINTER`; (b) wraps the Objective-C fields above in address-diversified DA `ptrauth` constants. Self-test: `python3 -I scripts/lld-arm64e/swift_ptrauth_ir.py --self-test`. A real fix belongs in IRGen; the issue text is `docs/research/upstream/inix-448-swift-arm64e-objc-metadata.md` (not posted).

Limits (shortcut): non-generic, non-resilient classes in the Swift 6.4 IR shapes; categories, protocols with Objective-C metadata, generic and resilient classes were not exercised.

## 3. Evidence on the Mac

Fixtures: `scripts/lld-arm64e/swbisect/*.swift`, `scripts/lld-arm64e/swfix/objc_closure.swift`. Objects and lld images: `docs/research/artifacts/inix-448/{objs,lld}`. Script: `scripts/signing/vm_arm64e_swift.sh`, workflow `codesign-verify-inix-448.yml`.

Run 40175634367 (and 40191527146 after the `.ptrauth.N` name fix), rc of each image, Apple ld and lld alike:

| Fixture | plain swiftc | with swift_ptrauth_ir.py |
|---|---|---|
| s2 final class | bus error 138 | runs, rc 0 |
| s5 closure | segfault 139 | runs, rc 0 |
| s6 NSObject subclass | bus error 138 | runs, rc 0 |
| s3 class + subclass with vtable | bus error 138 | segmentation fault 139 (open) |
| objc_closure (Obj, Base/Square, protocol, closures) | bus error 138 | bus error 138 (open) |

Apple swiftc control prints `inix448 [9] square obj obj control.Obj`, rc 0.

Run 40192307478 (after the `.ptrauth.N` fix, Apple ld and lld alike): the class data of `fixed-s3_vtable.o` has the same relocation list as Apple swiftc's object (`otool -rv`, same AUTH/UNSIGND at every offset; the word contents differ only in the vtable discriminators, which hash the module name). Class loading no longer fails. Two failures remain, from Mac crash reports:

- s3 (Swift subclass with vtable): `EXC_BAD_ACCESS` at `0x000e0001048bc250` in `main`, which is `isa + 0x50` with PAC bits in the isa: the Swift runtime signs the isa word of a Swift object, and the Linux compiler loads it and indexes the vtable without stripping. Apple's swiftc strips/authenticates it. The rewrite now strips (`llvm.ptrauth.strip`, key DA) after the isa load of a vtable dispatch. Not yet run on the Mac.
- objc_closure: `EXC_ARM_PAC_FAIL` (an `autda`) in `libswiftCore swift_getWitnessTable`, from the lazy witness table accessor for `[Shape]`. Suspect: the Linux IR puts the plain conformance descriptor (`ptr @...Mc`) in slot 0 of the protocol witness table (`...WP`), where Apple's runtime expects a DA-signed one. Not confirmed; needs Apple swiftc's object for the same source.

Run 40235553517 (isa strip): s3 now runs, rc 0. Run 40236110401 (witness table slot 0 signed DA 0xC6EB, read from Apple's object): s2, s3, s4, s5, s6 all run rc 0 under Apple ld and lld. `objc_closure` (class + subclass + protocol witness + Obj + closures) still dies with bus error rc 138 under both linkers; the set of AUTH relocations in our object equals Apple's by symbol (names differ only by module prefix), so the difference is in discriminators or in code. The run did not print a crash report for it.

Offline diff of Apple swiftc's object against ours for `objc_closure` (run 40236110401, `otool -rv`, `-tvV`, `__data`): the data words and AUTH relocations are equal (only the module-name hashed discriminators differ, and Apple's stdlib inlines differently). The code differs in the lazy witness table accessor `$sSay..Shape_pGSayxGSlsWl`: Apple loads the stdlib conformance descriptor (`$sSayxGSlsMc`, via GOT) and signs it, `mov x17, #0xc6eb; pacda x16, x17`, before `swift_getWitnessTable`; the Linux compiler passes it unsigned, so the runtime's `autda` fails (the PAC_FAIL in `swift_getWitnessTable`). The rewrite now signs the conformance descriptor argument of `swift_getWitnessTable` (DA 0xC6EB, no address diversity). Not yet run on the Mac.

## 4. Result: proven

Run 40248528137 (mac-vm-apple, macOS 26.0, Xcode 26.0): every fixture built by the Linux swiftc 6.4.1 plus `swift_ptrauth_ir.py` runs rc 0 under Apple ld and under the patched lld: s2 to s6, `part_witness`, `part_objc`, `part_subclass`, and the full `objc_closure` (prints `inix448 [9] square obj obj m.Obj`, same as Apple swiftc's own build). Plain swiftc output of the same sources crashes (rc 138/139, runs 40175634367 and earlier). The fixes are the five rewrite rules listed in `swift_ptrauth_ir.py`. The compiler defects are upstream; issue text in `docs/research/upstream/inix-448-swift-arm64e-objc-metadata.md` (not posted; needs the owner).

Limits: text rewrite for Swift 6.4 IR shapes; the isa is stripped, not authenticated; other runtime calls taking descriptors (`swift_getAssociatedConformanceWitness`), categories, ObjC protocols, generic and resilient classes were not exercised.

## 5. Reproduce

`python3 -I scripts/lld-arm64e/swift_ptrauth_ir.py compile OUT.o --clang CLANG -- SWIFTC -target arm64e-apple-macos26.0 -sdk SDK ... SOURCE.swift`, then `gh workflow run codesign-verify-inix-448.yml --ref BRANCH -f ref=BRANCH`.
