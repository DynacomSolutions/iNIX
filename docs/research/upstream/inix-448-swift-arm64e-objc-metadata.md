# Upstream issue text (not posted): swift.org toolchains do not sign Objective-C class metadata or inline-sign closures for arm64e-apple-macos

Repository: swiftlang/swift (IRGen). Reproduced with swift-6.4.1-RELEASE-ubuntu24.04 and swift-DEVELOPMENT-SNAPSHOT-2026-10-17-a (6.5-dev), both x86_64 Linux hosts cross-compiling with an Xcode 26 macOS SDK. Apple's swiftc from Xcode 26.0 does not show either defect.

## Reproducer

```
// a.swift
import Foundation
final class Obj: NSObject { @objc dynamic func hello() -> String { "obj" } }
let k = 5
let f: (Int) -> Int = { $0 + k }
print(Obj().hello(), f(1))
```

```
swiftc -target arm64e-apple-macos26.0 -sdk MacOSX.sdk -c a.swift -o a.o
ld -arch arm64e -platform_version macos 26.0 26.0 -syslibroot MacOSX.sdk -lSystem -framework Foundation -L MacOSX.sdk/usr/lib/swift a.o -o a   # Apple ld or ld64.lld, same result
codesign -s - a && ./a        # on an arm64e-capable macOS 26 host
```

## 1. Objective-C class metadata is not signed

The process dies before `main` with `EXC_BAD_ACCESS (EXC_ARM_PAC_FAIL)` in `libobjc readClass(objc_class*, bool, bool)` (rc 138). `llvm-objdump -r a.o` shows `ARM64_RELOC_UNSIGNED` for these words where Apple's swiftc emits `ARM64_RELOC_AUTHENTICATED_POINTER` (key DA, address diversified):

| Word | Discriminator |
|---|---|
| `isa` of the class and of the metaclass | 0x6AE1 |
| `superclass` of the class and of the metaclass | 0xB5AB |
| class_ro word (`bits`, class data pointer plus the Swift flag) of the class and the metaclass | 0x61F8 |
| `baseMethods` of class_ro_t | 0xC310 |

The IR shows why: `@"$s...CMf"` and `@"OBJC_METACLASS_$_..."` hold plain `ptr`/`ptrtoint` operands; IRGen never consults the Clang `ptrauth_objc_isa`, `ptrauth_objc_class_ro` or `ptrauth_objc_method_list_pointer` language features (they are compiled into swift-frontend, `-Xcc -fptrauth-objc-*` changes nothing). Expected: IRGen wraps those fields in `ptrauth` constants (GenClass.cpp, GenMeta.cpp, the `%objc_class` and `_DATA_` emitters).

## 2. A signed constant used by code goes through an `$auth_ptr$` slot

For `let f: (Int) -> Int = { ... }` the closure function pointer is a `llvm.ptrauth` global. The AArch64 Mach-O backend loads it with `ARM64_RELOC_GOT_LOAD_PAGE21/PAGEOFF12` against a `l_<fn>$auth_ptr$ia$<disc>` symbol in `__auth_ptr`. Apple ld and ld64.lld both treat a GOT load of a symbol defined in the image as relaxable and rewrite the `ldr` to `add`, so the program calls the address of the slot: `EXC_BAD_ACCESS` with a PAC-poisoned pc (rc 139). Apple's swiftc signs inline (`adrp`, `add`, `mov x17, #disc`, `pacia x16, x17`). Using `ptrauth (ptr @fn, i32 0, i64 disc)` constants instead of the `llvm.ptrauth` globals makes LLVM do the same.

Either IRGen should stop using the `llvm.ptrauth` global form for Mach-O, or the Mach-O backend should not emit GOT_LOAD for `$auth_ptr$` slots.

## Workaround

`scripts/lld-arm64e/swift_ptrauth_ir.py` in DynacomSolutions/iNIX rewrites the textual IR (`swiftc -emit-ir`, rewrite, `clang -x ir -c`).
